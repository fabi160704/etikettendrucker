"""Setzt Etiketten zu Druckaufträgen zusammen.

Der Drucker schiebt vor und nach jedem Auftrag rund 9 mm leeres Band vor. Einzelne Etiketten kosten
deshalb jedes Mal 18 mm extra. Ein Streifen aus vielen Etiketten mit Schnittmarken braucht das nur
einmal, dafür schneidet man ihn mit der Schere.
"""

import math
from typing import NamedTuple

import numpy as np

from .etikett import kurzname
from .fehler import Fehler
from .masse import NACHLAUF_MM, SPALTEN_MAX, SPALTEN_MIN, VORLAUF_MM, WERTE, ZEILEN, druckdauer, mm, spalten
from .zeichnen import schriftgroessen, zeichne

ARTEN = ("einzeln", "streifen")
MARKEN = ("ohne", "linie", "ecken")
KLEINSTER_RAND_MM = 1.0


class Teil(NamedTuple):
    """Was in einem Zug aus dem Drucker kommt."""
    raster: np.ndarray
    etiketten: list      # Nummern der Etiketten (ab 0), jede Kopie einzeln

    @property
    def band_mm(self):
        return mm(self.raster.shape[1]) + VORLAUF_MM + NACHLAUF_MM

    @property
    def dauer(self):
        return druckdauer(self.raster.shape[1])


class Satz(NamedTuple):
    teile: list
    bilder: list         # je Etikett das Raster zwischen den Schnitten, für die Vorschau
    laengen: list        # je Etikett die fertige Länge in mm

    @property
    def band_mm(self):
        # Teile eines Streifens hängen aneinander, der Vor- und Nachlauf fällt trotzdem höchstens je Teil an
        return sum(t.band_mm for t in self.teile)

    @property
    def dauer(self):
        return sum(t.dauer for t in self.teile)


def _aufbau(etikett):
    """Etiketten mit gleichem Aufbau sollen auch gleich große Schrift bekommen."""
    teile = [etikett["rahmen"], etikett["negativ"], etikett["laenge_mm"]]
    for b in etikett["bausteine"]:
        if b["art"] == "text":
            zeilen = tuple((z["anteil"], z["fett"], z["kursiv"], z["unterstrichen"], bool(z["text"].strip())) for z in b["zeilen"])
            teile.append(("text", b["schrift"], b["breite"], b["groesse"], zeilen))
        else:
            teile.append(b["art"])
    return tuple(teile)


def _bezug(gruppe):
    """Alle Zeichen, die in einer Textzeile irgendwo in der Gruppe vorkommen. Sie bestimmen Höhe und Grundlinie."""
    return {n: ["".join(sorted({z for e in gruppe for z in e["bausteine"][n]["zeilen"][i]["text"]})) for i in range(len(b["zeilen"]))]
            for n, b in enumerate(gruppe[0]["bausteine"]) if b["art"] == "text"}


def _innenlaenge(etikett, mit_marken, rand):
    """Wie viele Spalten für den Inhalt bleiben, wenn die fertige Länge feststeht."""
    if etikett["laenge_mm"] is None:
        return None, None
    ganz = spalten(etikett["laenge_mm"] if mit_marken else etikett["laenge_mm"] - VORLAUF_MM - NACHLAUF_MM)
    if not mit_marken and ganz < SPALTEN_MIN:
        raise Fehler(
            f"Der Drucker lässt vorn und hinten je {VORLAUF_MM:.0f} mm leer. Kürzer als {math.ceil(mm(SPALTEN_MIN) + VORLAUF_MM + NACHLAUF_MM)} mm "
            "wird ein Etikett deshalb nur mit Schnittmarken und Schere.")
    return ganz, ganz - 2 * (max(rand, spalten(KLEINSTER_RAND_MM)) if mit_marken else 0)


def _auf_laenge(raster, ganz, ausrichtung, rand):
    frei = ganz - raster.shape[1]
    links = {"links": min(rand, frei), "mitte": frei // 2, "rechts": frei - min(rand, frei)}[ausrichtung]
    feld = np.zeros((ZEILEN, ganz), bool)
    feld[:, links:links + raster.shape[1]] = raster
    return feld


def _marke(art):
    feld = np.zeros((ZEILEN, 2), bool)
    if art == "linie":
        feld[np.arange(ZEILEN) % 6 < 3] = True
    elif art == "ecken":
        feld[:4] = feld[-4:] = True
    return feld


def _lang_genug(raster):
    """Hängt hinter der letzten Schnittmarke leeres Band an, denn sehr kurze Aufträge verschluckt der Drucker."""
    return np.pad(raster, ((0, 0), (0, max(0, SPALTEN_MIN - raster.shape[1]))))


def setze(etiketten, art="einzeln", marken=None, rand_mm=2.5, gleich=True):
    """Zeichnet alle Etiketten und verteilt sie auf Aufträge. Erwartet geprüfte Etiketten."""
    if art not in ARTEN:
        raise Fehler(f"Gedruckt wird {' oder '.join(ARTEN)}, nicht \"{art}\".")
    marken = marken or ("linie" if art == "streifen" else "ohne")
    if marken not in MARKEN:
        raise Fehler(f"Schnittmarken gibt es als {', '.join(MARKEN)}.")
    if not etiketten:
        raise Fehler("Es ist kein Etikett da.")
    mit_marken = art == "streifen" or marken != "ohne"
    rand = spalten(rand_mm) if mit_marken else 0

    def benannt(nummer, tu, *werte):
        """Bei mehreren Etiketten sagt die Fehlermeldung, um welches es geht."""
        try:
            return tu(*werte)
        except Fehler as fehler:
            if len(etiketten) == 1:
                raise
            raise Fehler(f"Etikett {nummer + 1} ({kurzname(etiketten[nummer])}): {fehler}") from None

    laenge = [benannt(n, _innenlaenge, e, mit_marken, rand) for n, e in enumerate(etiketten)]
    bezug, groessen = {}, {}
    if gleich and len(etiketten) > 1:
        gruppen = {}
        for n, e in enumerate(etiketten):
            gruppen.setdefault(_aufbau(e), []).append(n)
        for aufbau, nummern in gruppen.items():
            bezug[aufbau] = _bezug([etiketten[n] for n in nummern])
            # ohne feste Länge kommt bei allen dieselbe Größe heraus, sonst gibt der längste Text sie vor
            proben = nummern if etiketten[nummern[0]]["laenge_mm"] else nummern[:1]
            je_etikett = [benannt(n, schriftgroessen, etiketten[n], laenge[n][1], bezug[aufbau]) for n in proben]
            groessen[aufbau] = {n: min(g[n] for g in je_etikett) for n in je_etikett[0]}

    bilder, laengen, fertig = [], [], {}
    for n, e in enumerate(etiketten):
        schluessel = repr({k: v for k, v in e.items() if k != "kopien"})  # Gleiches nur einmal zeichnen
        if schluessel not in fertig:
            ganz, innen = laenge[n]
            raster = benannt(n, zeichne, e, innen, bezug.get(_aufbau(e)), groessen.get(_aufbau(e)))
            ganz = ganz or max(raster.shape[1] + 2 * rand, SPALTEN_MIN if art == "einzeln" else 0)
            if ganz > SPALTEN_MAX - 4:
                raise Fehler(f"Etikett {n + 1} ({kurzname(e)}) wäre {mm(ganz) / 10:.0f} cm lang, höchstens {mm(SPALTEN_MAX) / 10:.0f} cm gehen.")
            fertig[schluessel] = _auf_laenge(raster, ganz, e["ausrichtung"], rand)
        bilder.append(fertig[schluessel])
        laengen.append(mm(bilder[-1].shape[1]) + (0 if mit_marken else VORLAUF_MM + NACHLAUF_MM))

    folge = [n for n, e in enumerate(etiketten) for _ in range(e["kopien"])]
    strich = _marke(marken)
    if art == "einzeln":
        teile = [Teil(_lang_genug(np.hstack([strich, bilder[n], strich])) if mit_marken else bilder[n], [n]) for n in folge]
        return Satz(teile, bilder, laengen)

    teile, stuecke, nummern, breite = [], [strich], [], 2
    for n in folge:
        if nummern and breite + bilder[n].shape[1] + 2 > spalten(WERTE["streifen_max_mm"]):
            teile.append(Teil(_lang_genug(np.hstack(stuecke)), nummern))
            stuecke, nummern, breite = [strich], [], 2
        stuecke += [bilder[n], strich]
        nummern.append(n)
        breite += bilder[n].shape[1] + 2
    teile.append(Teil(_lang_genug(np.hstack(stuecke)), nummern))
    return Satz(teile, bilder, laengen)
