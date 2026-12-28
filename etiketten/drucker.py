"""Drucken über eine Leitung zum Gerät. Es gibt zwei Leitungen:

BlueZ         spricht den echten LetraTag 200B über Bluetooth an
Probeleitung  versteht dieselben Pakete wie das Gerät und malt auf, was daraus würde

Der Drucker nimmt nur eine Verbindung gleichzeitig an und braucht kein Koppeln. Nach fünf Minuten
ohne Arbeit schaltet er sich aus, dann hilft nur der Knopf am Gerät.
"""

import re
import time

import numpy as np
from gi.repository import Gio, GLib

from . import protokoll
from .fehler import Fehler
from .masse import ZEILEN, druckdauer


class NichtDa(Fehler):
    """Der Drucker funkt nicht. Es ist noch nichts gedruckt, der Auftrag kann warten."""


class Unklar(Fehler):
    """Der Auftrag war schon unterwegs. Ob das Etikett herauskam, weiß nur, wer hinsieht."""


class Abgelehnt(Fehler):
    """Der Drucker hat geantwortet, dass er nicht gedruckt hat."""


class Drucker:
    """Schickt Raster an das Gerät und wartet, bis sie gedruckt sind."""

    def __init__(self, leitung):
        self.leitung = leitung

    def bereit(self, sekunden, abbruch=lambda: False):
        """Sorgt für eine Verbindung. Wirft NichtDa, wenn das Gerät in der Zeit nicht funkt."""
        if self.leitung.verbunden():
            return
        if not self.leitung.finde(sekunden, abbruch):
            raise NichtDa("Der Drucker ist nicht zu sehen. Bitte einschalten, die Handy-App muss zu sein.")
        self.leitung.verbinde()

    def trenne(self):
        self.leitung.trenne()

    def drucke(self, raster, fortschritt=lambda phase, anteil: None):
        """Druckt ein Raster und gibt den Rückmeldecode zurück (0 gut, 3 gut mit schwachen Batterien)."""
        leitung = self.leitung
        paketgroesse = min(protokoll.STUECK, leitung.nutzlast() - 3)  # Nummer vorn, Marke hinten
        try:
            pakete = protokoll.auftrag(raster, paketgroesse)
        except ValueError:
            raise Fehler("Für diese Verbindung ist der Streifen zu lang. Bitte in kürzere Stücke teilen.") from None
        try:
            for n, paket in enumerate(pakete):
                if n == len(pakete) - 1:
                    while leitung.meldung(0) is not None:
                        pass  # was vor dem letzten Paket kam, gehört nicht zu diesem Auftrag
                leitung.schreibe(paket)
                fortschritt("senden", (n + 1) / len(pakete))
        except Fehler as fehler:
            # Vor dem letzten Paket druckt das Gerät nicht. Es wirft den Rest weg, sobald die Leitung zu ist
            leitung.trenne()
            if n < len(pakete) - 1:
                raise NichtDa(f"Die Verbindung ist beim Senden abgerissen, gedruckt ist noch nichts. ({fehler})") from None
            raise Unklar("Die Verbindung ist beim letzten Paket abgerissen. Bitte nachsehen, ob das Etikett herauskam.") from None
        return self._warte(raster.shape[1], fortschritt)

    def _warte(self, spalten, fortschritt):
        leitung = self.leitung
        dauer = druckdauer(spalten) / leitung.tempo
        start = time.monotonic()
        verfrueht = None
        while (seit := time.monotonic() - start) < 10 + 1.5 * dauer:
            fortschritt("drucken", min(0.99, seit / dauer))
            code = protokoll.deute(leitung.meldung(0.25) or b"")
            seit = time.monotonic() - start
            if code in protokoll.GUT and seit < dauer / 2:
                verfrueht = code  # so schnell druckt er nicht. Zuhören, bis er fertig sein muss
                continue
            if code is None and seit > dauer + 2:
                time.sleep(0.5)
                code = protokoll.deute(leitung.lies() or b"")  # keine Meldung, also selbst nachfragen
                if code == protokoll.DRUCKT:
                    code = None  # er braucht länger als gedacht
                elif code is None:
                    code = verfrueht
            if code in protokoll.GUT:
                return code
            if code is not None:
                raise Abgelehnt(protokoll.MELDUNGEN.get(code, f"Der Drucker meldet den unbekannten Fehler {code}."))
            if not leitung.verbunden():
                raise Unklar("Die Verbindung ist beim Drucken abgerissen. Bitte nachsehen, ob das Etikett herauskam.")
        raise Unklar("Der Drucker hat sich nicht gemeldet. Bitte nachsehen, ob das Etikett herauskam.")


# Der echte Drucker ----------------------------------------------------------

_ADAPTER, _GERAET, _MERKMAL = "org.bluez.Adapter1", "org.bluez.Device1", "org.bluez.GattCharacteristic1"
_AUSKUNFT = {"00002a24-0000-1000-8000-00805f9b34fb": "modell", "00002a26-0000-1000-8000-00805f9b34fb": "firmware"}


class BlueZ:
    """Leitung über den Bluetooth-Dienst von Linux. Gehört immer genau einem Thread."""

    tempo = 1.0
    probe = False

    def __init__(self, bus=None):
        # Meldungen des Geräts landen im Kontext des Threads, der sie bestellt hat
        self._kontext = GLib.MainContext.new()
        self._kontext.push_thread_default()
        try:
            self._bus = bus or Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        except GLib.Error as fehler:
            raise Fehler(f"Der Bluetooth-Dienst ist nicht erreichbar. ({_kurz(fehler)})") from None
        # Die Tests sprechen ohne Vermittler mit einem nachgebauten Dienst, der hat dann keinen Namen
        self._dienst = "org.bluez" if self._bus.get_flags() & Gio.DBusConnectionFlags.MESSAGE_BUS_CONNECTION else None
        self._pfad = None
        self._merkmale = {}
        self._meldungen = []
        self._abo = None
        self.info = {}

    # Bus

    def _ruf(self, pfad, schnittstelle, methode, args=None, sekunden=10):
        return self._bus.call_sync(self._dienst, pfad, schnittstelle, methode, args, None,
                                   Gio.DBusCallFlags.NONE, int(sekunden * 1000), None)

    def _objekte(self):
        try:
            return self._ruf("/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects").unpack()[0]
        except GLib.Error as fehler:
            raise Fehler(f"Der Bluetooth-Dienst antwortet nicht. ({_kurz(fehler)})") from None

    def _eigenschaft(self, pfad, schnittstelle, name):
        try:
            return self._ruf(pfad, "org.freedesktop.DBus.Properties", "Get", GLib.Variant("(ss)", (schnittstelle, name))).unpack()[0]
        except GLib.Error:
            return None

    def _adapter(self):
        for pfad, teile in self._objekte().items():
            if _ADAPTER in teile:
                if not teile[_ADAPTER].get("Powered", True):
                    raise Fehler("Bluetooth ist am Rechner ausgeschaltet.")
                return pfad
        raise Fehler("Der Rechner hat gerade keinen Bluetooth-Adapter.")

    # Suchen und verbinden

    @staticmethod
    def _ist_drucker(geraet):
        name = geraet.get("Name") or geraet.get("Alias") or ""
        return name.lower().startswith("letratag") or any(u.startswith("be3dd650-") for u in geraet.get("UUIDs", []))

    def finde(self, sekunden, abbruch=lambda: False):
        """Wartet, bis der Drucker funkt. Alte Einträge von früher zählen nicht."""
        adapter = self._adapter()
        for pfad, teile in self._objekte().items():
            if _GERAET in teile and self._ist_drucker(teile[_GERAET]) and teile[_GERAET].get("Connected"):
                self._pfad = pfad
                self.trenne()  # Rest von einem abgebrochenen Lauf, sonst funkt er nicht
        self._suche_starten(adapter)
        try:
            ende = time.monotonic() + sekunden
            while True:
                for pfad, teile in self._objekte().items():
                    geraet = teile.get(_GERAET)
                    if geraet and "RSSI" in geraet and self._ist_drucker(geraet):
                        self._pfad = pfad
                        self.info = {"name": geraet.get("Name") or geraet.get("Alias"), "adresse": geraet.get("Address"), "signal": geraet["RSSI"]}
                        return True
                if abbruch() or time.monotonic() >= ende:
                    return False
                time.sleep(0.3)
        finally:
            try:
                self._ruf(adapter, _ADAPTER, "StopDiscovery")
            except GLib.Error:
                pass

    def _suche_starten(self, adapter):
        for versuch in range(12):
            try:
                self._ruf(adapter, _ADAPTER, "SetDiscoveryFilter", GLib.Variant("(a{sv})", ({"Transport": GLib.Variant("s", "le")},)))
                self._ruf(adapter, _ADAPTER, "StartDiscovery")
                return
            except GLib.Error as fehler:
                # kurz nach dem Trennen ist BlueZ manchmal noch beschäftigt
                if "InProgress" not in _name(fehler) or versuch == 11:
                    raise Fehler(f"Die Bluetooth-Suche startet nicht. ({_kurz(fehler)})") from None
                time.sleep(0.5)

    def verbinde(self):
        letzter = None
        for versuch in range(4):
            if versuch:
                self._loesen()
                time.sleep(0.7)
            try:
                self._ruf(self._pfad, _GERAET, "Connect", None, 40)
                self._dienste_abwarten()
                self._melden_lassen()
                return
            except GLib.Error as fehler:
                letzter = _kurz(fehler)
                if "UnknownObject" in _name(fehler):  # BlueZ vergisst fremde Geräte nach 30 Sekunden
                    break
            except Fehler as fehler:
                letzter = str(fehler)
        self._loesen()
        raise NichtDa(f"Der Drucker ist da, aber das Verbinden klappt nicht. ({letzter})")

    def _dienste_abwarten(self):
        ende = time.monotonic() + 20
        while time.monotonic() < ende:
            objekte = self._objekte()
            geraet = objekte.get(self._pfad, {}).get(_GERAET, {})
            if geraet.get("ServicesResolved"):
                break
            if not geraet.get("Connected"):
                raise Fehler("Die Verbindung ist gleich wieder abgerissen.")
            time.sleep(0.1)
        else:
            raise Fehler("Der Drucker nennt seine Dienste nicht.")
        self._merkmale = {
            teile[_MERKMAL]["UUID"].lower(): (pfad, teile[_MERKMAL])
            for pfad, teile in objekte.items() if pfad.startswith(self._pfad + "/") and _MERKMAL in teile
        }
        self._auftrag, self._antwort = self._merkmal(protokoll.AUFTRAG), self._merkmal(protokoll.ANTWORT)

    def _merkmal(self, uuid):
        # Die Handy-App setzt einen Teil der Kennung erst beim Verbinden ein, fest ist nur der Anfang
        for name, gefunden in self._merkmale.items():
            if name.startswith(uuid[:9]):
                return gefunden
        raise Fehler("Dem Gerät fehlt der Druckdienst. Ist das wirklich ein LetraTag 200B?")

    def _melden_lassen(self):
        self._abbestellen()
        self._meldungen.clear()
        self._abo = self._bus.signal_subscribe(
            self._dienst, "org.freedesktop.DBus.Properties", "PropertiesChanged", self._antwort[0], None,
            Gio.DBusSignalFlags.NONE, self._gemeldet)
        self._ruf(self._antwort[0], _MERKMAL, "StartNotify", None, 35)
        for uuid, feld in _AUSKUNFT.items():
            if uuid in self._merkmale and (wert := self._lies(self._merkmale[uuid][0])):
                self.info[feld] = wert.decode(errors="replace").strip("\0 ")

    def _gemeldet(self, _bus, _von, _pfad, _schnittstelle, _signal, werte):
        neu = werte.unpack()[1].get("Value")
        if neu is not None:
            self._meldungen.append(bytes(neu))

    def verbunden(self):
        return bool(self._pfad and self._merkmale and self._eigenschaft(self._pfad, _GERAET, "Connected"))

    def _abbestellen(self):
        if self._abo is not None:
            self._bus.signal_unsubscribe(self._abo)
            self._abo = None

    def _loesen(self):
        self._abbestellen()
        self._merkmale = {}
        if self._pfad:
            try:
                self._ruf(self._pfad, _GERAET, "Disconnect")
            except GLib.Error:
                pass

    def trenne(self):
        """Trennt sauber. Bleibt die Verbindung offen, findet der nächste Lauf den Drucker nicht."""
        self._loesen()
        ende = time.monotonic() + 6
        while self._pfad and time.monotonic() < ende and self._eigenschaft(self._pfad, _GERAET, "Connected"):
            time.sleep(0.1)
        self._pfad = None

    # Daten

    def nutzlast(self):
        mtu = self._eigenschaft(self._auftrag[0], _MERKMAL, "MTU") or 23
        return mtu - 3

    def schreibe(self, paket):
        pfad, merkmal = self._auftrag
        art = "request" if "write" in merkmal.get("Flags", ["write"]) else "command"
        try:
            self._ruf(pfad, _MERKMAL, "WriteValue", GLib.Variant("(aya{sv})", (paket, {"type": GLib.Variant("s", art)})), 40)
        except GLib.Error as fehler:
            raise Fehler(_kurz(fehler)) from None
        if art == "command":
            time.sleep(0.02)  # ohne Bestätigung verliert ein voller Puffer sonst Pakete

    def meldung(self, sekunden):
        ende = time.monotonic() + sekunden
        while True:
            while self._kontext.iteration(False):
                pass
            if self._meldungen:
                return self._meldungen.pop(0)
            if time.monotonic() >= ende:
                return None
            time.sleep(0.01)

    def _lies(self, pfad):
        try:
            return bytes(self._ruf(pfad, _MERKMAL, "ReadValue", GLib.Variant("(a{sv})", ({},)), 35).unpack()[0])
        except GLib.Error:
            return None

    def lies(self):
        """Fragt nach der letzten Rückmeldung.

        BlueZ meldet auch einen gelesenen Wert als Änderung. Dieses Echo ist keine neue Meldung des Druckers.
        """
        wert = self._lies(self._antwort[0])
        while self._kontext.iteration(False):
            pass
        if wert in self._meldungen:
            self._meldungen.remove(wert)
        return wert


def _name(fehler):
    return Gio.DBusError.get_remote_error(fehler) or ""


def _kurz(fehler):
    return re.sub(r"^GDBus\.Error:[\w.]+: ", "", fehler.message)


# Der Probedrucker -----------------------------------------------------------


class Probeleitung:
    """Spielt den Drucker nach: prüft jedes Paket so streng wie möglich und zeichnet das Ergebnis."""

    probe = True

    def __init__(self, tempo=8.0):
        self.tempo = tempo
        self.info = {"name": "Probedrucker", "modell": "nur auf dem Bildschirm"}
        self.gedruckt = []       # Raster, wie sie auf dem Band stünden
        self.klagen = []         # was an den Paketen falsch war
        self.fehlt = False       # so tun, als wäre der Drucker aus
        self.naechster_code = 0  # Rückmeldung für den nächsten Auftrag
        self._offen = False
        self._post = []          # (Zeitpunkt, Meldung)
        self._soll = None
        self._puffer = b""

    def finde(self, sekunden, abbruch=lambda: False):
        ende = time.monotonic() + sekunden
        while self.fehlt:
            if abbruch() or time.monotonic() >= ende:
                return False
            time.sleep(0.05)
        return True

    def verbinde(self):
        self._offen, self._soll, self._puffer = True, None, b""
        self._melde(0, 0)  # das echte Gerät meldet sich auch gleich nach dem Verbinden

    def verbunden(self):
        return self._offen and not self.fehlt

    def trenne(self):
        self._offen = False
        self._post.clear()

    def nutzlast(self):
        return 244

    def _melde(self, code, sekunden):
        self._post.append((time.monotonic() + sekunden, bytes([0x1B, 0x52, code])))

    def meldung(self, sekunden):
        ende = time.monotonic() + sekunden
        while True:
            if self._post and self._post[0][0] <= time.monotonic():
                return self._post.pop(0)[1]
            if time.monotonic() >= ende:
                return None
            time.sleep(0.005)

    def lies(self):
        return bytes([0x1B, 0x52, 1 if self._post else 0])

    def schreibe(self, paket):
        if not self.verbunden():
            raise Fehler("Der Probedrucker ist aus.")
        if len(paket) > self.nutzlast():
            raise Fehler(f"Paket mit {len(paket)} Bytes ist zu groß.")
        if self._soll is None:
            if len(paket) != 9 or paket[:4] != b"\xff\xf0\x12\x34" or sum(paket[:8]) % 256 != paket[8]:
                return self._klage(f"Kopf {paket.hex(' ')} stimmt nicht")
            self._soll, self._puffer, self._folge = int.from_bytes(paket[4:8], "little"), b"", 0
            return None
        if paket[0] != self._folge:
            return self._klage(f"Paket {paket[0]} kam statt {self._folge}")
        self._folge += 2 if self._folge == 26 else 1
        self._puffer += paket[1:]
        if len(self._puffer) >= self._soll:
            if len(self._puffer) != self._soll + 2 or self._puffer[-2:] != b"\x12\x34":
                return self._klage("Am Ende fehlt die Marke 12 34, oder die Länge stimmt nicht")
            befehle, self._soll = self._puffer[:-2], None
            self._fuehre_aus(befehle)
        return None

    def _klage(self, text):
        self.klagen.append(text)
        self._soll = None
        self._melde(5, 0)

    def _fuehre_aus(self, daten):
        reihenfolge, bild, i = "", None, 0
        while i < len(daten):
            if daten[i] != 0x1B or i + 1 >= len(daten):
                return self._klage(f"An Stelle {i} fehlt ein Befehl")
            befehl = chr(daten[i + 1])
            reihenfolge += befehl
            if befehl == "D":
                tiefe, lage = daten[i + 2], daten[i + 3]
                breite, hoehe = (int.from_bytes(daten[i + a:i + a + 4], "little") for a in (4, 8))
                roh = daten[i + 12:i + 12 + 4 * breite]
                if tiefe not in (0x01, 0x81) or lage != 2 or hoehe != 32 or len(roh) != 4 * breite:
                    return self._klage("Das Bild ist falsch beschrieben")
                # Bit 0 des ersten Bytes ist die unterste Zeile, das oberste Bit des letzten Bytes die oberste
                bild = np.array([[int.from_bytes(roh[4 * x:4 * x + 4], "big") >> (7 - y % 8 + 8 * (y // 8)) & 1 for x in range(breite)]
                                 for y in range(32)], bool)
                i += 12 + 4 * breite
            else:
                i += {"s": 6, "E": 2, "A": 2, "Q": 2}.get(befehl, 10**9)
        if reihenfolge != "sDEAQ" or bild is None:
            return self._klage(f"Die Befehle kamen als {reihenfolge}")
        code, self.naechster_code = self.naechster_code, 0
        if code in (0, 3):
            self.gedruckt.append(bild[1:1 + ZEILEN])  # die Zeilen 0 und 31 erreichen das Band nicht
        self._melde(code, druckdauer(bild.shape[1]) / self.tempo if code in (0, 3) else 0.05)
        return None
