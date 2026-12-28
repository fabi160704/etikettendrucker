"""Die Warteschlange: ein Drucker, ein Thread, ein Auftrag nach dem anderen.

Ein Auftrag besteht aus Stücken, jedes kommt in einem Zug aus dem Drucker. Nach jedem Stück steht
der Auftrag in einem dieser Stände:

  wartet       ist an der Reihe, sobald der Drucker frei ist
  sucht        der Drucker ist noch nicht verbunden
  druckt       ein Stück ist unterwegs
  schneiden    das Etikett muss erst abgeschnitten werden
  fehler       nicht gedruckt, der Mensch entscheidet
  unklar       vielleicht gedruckt, der Mensch sieht nach
  angehalten   stammt aus der Zeit vor einem Neustart
  fertig, abgebrochen

Offene Aufträge stehen auch auf der Platte. So weiß die Seite nach einem Neustart noch, was fehlt.
"""

import base64
import itertools
import logging
import threading
import time
import uuid

import numpy as np

from . import ablage
from .drucker import Abgelehnt, BlueZ, Drucker, NichtDa, Probeleitung, Unklar
from .fehler import Fehler
from .satz import Teil

WARTEN_HOECHSTENS = 600  # so lange sucht ein Auftrag nach einem ausgeschalteten Drucker
RUHE_BIS_TRENNEN = 45    # danach ist der Drucker wieder frei fürs Handy
_log = logging.getLogger("etiketten")

# Stand eines Auftrags -> was man mit ihm tun kann
AKTIONEN = {
    "wartet": ("abbrechen",), "sucht": ("abbrechen",), "druckt": ("abbrechen",), "schneiden": ("weiter", "abbrechen"),
    "fehler": ("nochmal", "abbrechen"), "unklar": ("weiter", "nochmal", "abbrechen"), "angehalten": ("weiter", "abbrechen"),
    "fertig": (), "abgebrochen": (),
}


class Auftrag:
    def __init__(self, nr, titel, teile, anfrage, herkunft, probe, kennung=None):
        self.nr, self.titel, self.teile, self.anfrage, self.herkunft, self.probe = nr, titel, teile, anfrage, herkunft, probe
        self.kennung = kennung or uuid.uuid4().hex
        self.pause = anfrage.get("pause", True) is not False and anfrage.get("art") == "einzeln"
        self.stand, self.meldung = "wartet", ""
        self.teil, self.anteil = 0, 0.0    # das Stück, das gerade dran ist, und wie weit es ist
        self.gedruckt = []                 # Nummern der Stücke, die herausgekommen sind
        self.abbruch = False               # "abbrechen" kam, während das Stück unterwegs war
        self.blockiert = True              # eine offene Frage hält auch die Aufträge dahinter auf

    @property
    def offen(self):
        return bool(AKTIONEN[self.stand])

    def als_dict(self):
        return {
            "nr": self.nr, "titel": self.titel, "herkunft": self.herkunft, "stand": self.stand, "meldung": self.meldung,
            "teil": min(self.teil + 1, len(self.teile)), "teile": len(self.teile), "anteil": round(self.anteil, 3),
            "anzahl": sum(len(t.etiketten) for t in self.teile), "band_mm": round(sum(t.band_mm for t in self.teile)),
            "dauer": round(sum(t.dauer for t in self.teile)), "aktionen": AKTIONEN[self.stand],
        }

    # Für die Platte. Gespeichert sind die fertigen Raster, denn neu gezeichnet könnten sie anders ausfallen

    def inhalt(self):
        return {"titel": self.titel, "anfrage": self.anfrage, "herkunft": self.herkunft, "teile": [
            {"zeilen": t.raster.shape[0], "spalten": t.raster.shape[1], "etiketten": t.etiketten,
             "punkte": base64.b64encode(np.packbits(t.raster)).decode()} for t in self.teile]}

    @classmethod
    def von_platte(cls, nr, kennung, stand, inhalt):
        teile = []
        for t in inhalt["teile"]:
            punkte = np.unpackbits(np.frombuffer(base64.b64decode(t["punkte"]), np.uint8), count=t["zeilen"] * t["spalten"])
            teile.append(Teil(punkte.reshape(t["zeilen"], t["spalten"]).astype(bool), t["etiketten"]))
        auftrag = cls(nr, inhalt["titel"], teile, inhalt["anfrage"], inhalt["herkunft"], False, kennung)
        auftrag.teil, auftrag.gedruckt, auftrag.blockiert = stand["teil"], stand["gedruckt"], False
        if stand["stand"] in ("druckt", "unklar"):
            auftrag.stand = "unklar"
            auftrag.meldung = "Der Server ging beim Drucken aus. Bitte nachsehen, ob dieses Stück herauskam."
        else:
            auftrag.stand, auftrag.meldung = "angehalten", "Vom letzten Mal übrig."
        return auftrag


class Druckerei:
    def __init__(self, probe=False, probe_tempo=8.0):
        self._wechsel = threading.Condition(threading.RLock())
        self._nummern = itertools.count(1)
        self._probe, self._probe_tempo = probe, probe_tempo
        self._wunsch = None
        self._drucker = None
        self._zuletzt = 0.0
        self._ende = False
        self._stand, self._meldung, self._info = "ruht", "", {}
        self._auftraege = self._von_frueher()
        self._gesetzt()
        self._thread = threading.Thread(target=self._lauf, name="druckerei", daemon=True)
        self._thread.start()

    def _von_frueher(self):
        alle = []
        for kennung, stand, inhalt in ablage.offene():
            try:
                auftrag = Auftrag.von_platte(next(self._nummern), kennung, stand, inhalt)
                if stand["stand"] == "druckt":
                    self._verbraucht(auftrag, auftrag.teile[auftrag.teil])
                alle.append(auftrag)
            except (KeyError, IndexError, ValueError, TypeError):
                _log.exception("Der gespeicherte Auftrag %s ist nicht lesbar", kennung)
        return alle

    # Von außen

    def nimm(self, titel, satz, anfrage, herkunft):
        with self._wechsel:
            auftrag = Auftrag(next(self._nummern), titel, satz.teile, anfrage, herkunft, self._probe)
            if not auftrag.probe:
                ablage.merke_auftrag(auftrag.kennung, auftrag.inhalt())
            self._auftraege.append(auftrag)
            for alt in [a for a in self._auftraege if not a.offen][:-20]:
                self._auftraege.remove(alt)
            self._gesetzt()
            return auftrag.als_dict()

    def auftrag(self, nr):
        for a in self._auftraege:
            if a.nr == nr:
                return a
        raise Fehler(f"Auftrag {nr} gibt es nicht mehr.")

    def tu(self, nr, aktion):
        with self._wechsel:
            a = self.auftrag(nr)
            if aktion not in AKTIONEN[a.stand]:
                raise Fehler("Das geht gerade nicht, der Auftrag ist schon weiter.")
            if aktion != "abbrechen" and a.probe != self._probe:
                raise Fehler("Dieser Auftrag gehört zum echten Drucker. Bitte erst den Probedrucker ausschalten.")
            if aktion == "abbrechen":
                if a.stand in ("sucht", "druckt"):
                    a.abbruch = True
                    a.meldung = "Hört nach diesem Stück auf." if a.stand == "druckt" else "Bricht ab."
                else:
                    self._schliesse(a, "abgebrochen")
            elif aktion == "weiter" and a.stand == "unklar":
                self._stueck_fertig(a)
            else:
                if a.stand == "angehalten":  # hinten anstellen, sonst drängelt er sich vor ein ungeschnittenes Etikett
                    self._auftraege.remove(a)
                    self._auftraege.append(a)
                a.stand, a.meldung, a.blockiert = "wartet", "", True
            self._gesetzt()
            return a.als_dict()

    def wuensche(self, was):
        """suchen oder trennen"""
        with self._wechsel:
            self._wunsch = was
            if was == "suchen" and self._stand not in ("verbunden", "druckt"):
                self._stand, self._meldung = "sucht", ""
            self._wechsel.notify_all()

    def probe(self, an):
        with self._wechsel:
            if any(a.offen and a.blockiert for a in self._auftraege):
                raise Fehler("Erst die laufenden Aufträge fertig drucken oder abbrechen.")
            if an != self._probe:
                self._probe = an
                self._stand, self._meldung, self._info = "ruht", "", {}
                self._wechsel.notify_all()

    def druckt_gerade(self):
        with self._wechsel:
            return any(a.stand == "druckt" for a in self._auftraege)

    def status(self):
        with self._wechsel:
            leitung = self._drucker.leitung if self._drucker else None
            return {
                "drucker": {"stand": self._stand, "meldung": self._meldung, "probe": self._probe, **self._info},
                "auftraege": [{**a.als_dict(), "haengt_an": self._haengt_an(a)} for a in self._auftraege],
                "probestreifen": len(leitung.gedruckt) if isinstance(leitung, Probeleitung) else 0,
            }

    def probestreifen(self, n):
        leitung = self._drucker.leitung if self._drucker else None
        if not isinstance(leitung, Probeleitung) or not 0 <= n < len(leitung.gedruckt):
            raise Fehler("Diesen Streifen gibt es nicht.")
        return leitung.gedruckt[n]

    def beende(self):
        with self._wechsel:
            self._ende = True
            self._wechsel.notify_all()
        self._thread.join(12)

    # Stände

    def _gesetzt(self):
        """Nach jeder Änderung an einem Auftrag: auf die Platte schreiben und den Thread wecken."""
        with self._wechsel:
            if any(not a.probe for a in self._auftraege):
                ablage.merke_staende({a.kennung: {"stand": a.stand, "teil": a.teil, "gedruckt": a.gedruckt} for a in self._auftraege if a.offen and not a.probe})
            self._wechsel.notify_all()

    def _schliesse(self, a, stand, meldung=""):
        a.stand = stand
        a.meldung = meldung or (f"{len(a.gedruckt)} von {len(a.teile)} Stücken gedruckt." if stand == "abgebrochen" and len(a.teile) > 1 else "")
        self._zuletzt = time.monotonic()
        if a.gedruckt and not a.probe:
            stuecke = [a.teile[n] for n in a.gedruckt]
            ablage.merke_druck(a.titel, sum(len(t.etiketten) for t in stuecke), sum(len(t.etiketten) for t in a.teile),
                               sum(t.band_mm for t in stuecke), a.anfrage, a.herkunft)

    def _stueck_fertig(self, a):
        a.gedruckt.append(a.teil)
        a.teil, a.anteil, a.blockiert = a.teil + 1, 0.0, True
        if a.teil == len(a.teile):
            a.anteil = 1.0
            self._schliesse(a, "fertig")
        elif a.abbruch:
            self._schliesse(a, "abgebrochen")
        elif a.pause and a.stand == "druckt":
            a.stand, a.meldung = "schneiden", "Etikett am Drucker abschneiden, dann weiter."
        else:
            a.stand, a.meldung = "wartet", ""

    def _naechster(self):
        """Der Auftrag, der jetzt drucken darf. Eine offene Frage hält alle dahinter auf."""
        for a in self._auftraege:
            if a.stand == "wartet":
                return a
            if a.offen and a.blockiert:
                return None
        return None

    def _haengt_an(self, a):
        """Die Nummer des Auftrags davor, der erst eine Entscheidung braucht."""
        if a.stand != "wartet":
            return None
        davor = self._auftraege[:self._auftraege.index(a)]
        return next((b.nr for b in davor if b.blockiert and b.stand in ("schneiden", "fehler", "unklar")), None)

    def _setze(self, stand, meldung=""):
        with self._wechsel:
            self._stand, self._meldung = stand, meldung
            self._info = dict(self._drucker.leitung.info) if self._drucker else {}

    # Im Thread

    def _lauf(self):
        while True:
            with self._wechsel:
                auftrag, wunsch = self._naechster(), self._wunsch
                self._wunsch = None
                if self._ende:
                    break
                falsch = self._drucker is None or self._drucker.leitung.probe != self._probe
                if not auftrag and not wunsch and not falsch:
                    self._wechsel.wait(2)
            try:
                if falsch:
                    self._neuer_drucker()
                if auftrag:
                    self._drucke_stueck(auftrag)
                elif wunsch == "suchen":
                    self._drucker.bereit(15, lambda: self._ende)
                    self._zuletzt = time.monotonic()
                    self._setze("verbunden")
                elif wunsch == "trennen" or (self._stand == "verbunden" and time.monotonic() - self._zuletzt > RUHE_BIS_TRENNEN):
                    self._drucker.trenne()
                    self._setze("ruht")
            except NichtDa as fehler:
                self._setze("fehlt", str(fehler))
            except Fehler as fehler:
                self._setze("fehler", str(fehler))
                with self._wechsel:
                    if self._drucker is None and not self._ende:
                        self._wechsel.wait(3)  # ohne Bluetooth-Dienst in Ruhe weiter versuchen
            except Exception as fehler:  # der Thread darf nie sterben, sonst druckt nichts mehr
                _log.exception("Unerwarteter Fehler in der Druckerei")
                self._setze("fehler", f"Unerwarteter Fehler: {fehler}")
                try:
                    if auftrag and auftrag.offen:
                        self._frage(auftrag, "unklar" if auftrag.stand == "druckt" else "fehler", f"Unerwarteter Fehler: {fehler}")
                except OSError:
                    _log.exception("Der Stand lässt sich nicht speichern, vielleicht ist die Platte voll")
                time.sleep(1)
        if self._drucker:
            self._drucker.trenne()

    def _neuer_drucker(self):
        if self._drucker:
            self._drucker.trenne()
            self._drucker = None
        self._drucker = Drucker(Probeleitung(self._probe_tempo) if self._probe else BlueZ())
        self._setze("ruht")

    def _frage(self, a, stand, meldung):
        """Der Mensch muss etwas entscheiden. Wer schon abgebrochen hat, wird nicht noch einmal gefragt."""
        with self._wechsel:
            if a.abbruch:
                self._schliesse(a, "abgebrochen", meldung if stand == "unklar" else "")
            else:
                a.stand, a.meldung = stand, meldung
            self._gesetzt()

    def _stell(self, a, stand, meldung=""):
        with self._wechsel:
            if (a.stand, a.meldung) != (stand, meldung):
                a.stand, a.meldung = stand, meldung
                self._gesetzt()

    def _drucke_stueck(self, a):
        with self._wechsel:
            if a.stand != "wartet":  # gerade noch abgebrochen
                return None
            a.stand, a.meldung = "sucht", ""
        teil = a.teile[a.teil]
        seit, abgerissen = time.monotonic(), 0

        def abbruch():
            return a.abbruch or self._ende

        while True:
            try:
                if not self._drucker.leitung.verbunden():
                    self._setze("sucht")
                    self._stell(a, "sucht", "Bitte den Drucker einschalten." if time.monotonic() - seit > 6 else "Sucht den Drucker.")
                self._drucker.bereit(6, abbruch)
                self._setze("verbunden")
                with self._wechsel:  # ab hier gilt ein Abbruch erst nach dem Stück
                    if abbruch():
                        break
                    self._stell(a, "druckt")
                self._setze("druckt")

                def fortschritt(phase, anteil):
                    # Das Senden dauert ein paar Sekunden, das Drucken bestimmt den Rest
                    a.anteil = anteil * 0.15 if phase == "senden" else 0.15 + anteil * 0.85

                code = self._drucker.drucke(teil.raster, fortschritt)
            except NichtDa as fehler:
                self._setze("fehlt", str(fehler))
                abgerissen += "abgerissen" in str(fehler)
                if abbruch():
                    break
                if abgerissen > 2 or time.monotonic() - seit > WARTEN_HOECHSTENS:
                    return self._frage(a, "fehler", str(fehler))
                continue  # gedruckt ist noch nichts, also gefahrlos noch einmal
            except Abgelehnt as fehler:
                self._setze("verbunden", str(fehler))
                return self._frage(a, "fehler", str(fehler))
            except Fehler as fehler:
                # Frisch verbinden, sonst hält eine kaputte Leitung den Drucker fest
                self._drucker.trenne()
                self._setze("ruht")
                if isinstance(fehler, Unklar):
                    self._verbraucht(a, teil)
                return self._frage(a, "unklar" if isinstance(fehler, Unklar) else "fehler", str(fehler))
            finally:
                self._zuletzt = time.monotonic()
            self._verbraucht(a, teil)
            self._setze("verbunden", "Die Batterien sind schwach." if code == 3 else "")
            with self._wechsel:
                self._stueck_fertig(a)
                self._gesetzt()
            return None
        # Abgebrochen, bevor das Stück unterwegs war. Beim Ausschalten bleibt der Auftrag für das nächste Mal liegen
        with self._wechsel:
            if a.abbruch:
                self._schliesse(a, "abgebrochen")
            else:
                a.stand = "wartet"
            self._gesetzt()
        return None

    @staticmethod
    def _verbraucht(a, teil):
        if not a.probe:
            ablage.band_verbraucht(teil.band_mm)
