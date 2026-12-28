"""Maße des LetraTag 200B und Umrechnung zwischen Millimetern und Druckpunkten.

Ein Etikett ist ein Raster aus Zeilen (quer zum Band) und Spalten (längs). Die Werte stammen aus
Messungen anderer Leute, Quellen stehen in PROTOKOLL.md. Wer am eigenen Gerät nachmisst, trägt
Abweichungen in ~/.config/etikettendrucker/masse.json ein, dann bleibt der Code unverändert.
"""

import json
import os
from pathlib import Path

from .fehler import Fehler

CONFIG = Path(os.environ.get("ETIKETTEN_CONFIG") or Path.home() / ".config/etikettendrucker")

_WERTE = {
    "zeile_mm": 25.4 / 160,    # Abstand der Druckzeilen, 160 dpi
    "spalten_je_mm": 12.4,     # Druckspalten je Millimeter Band, rund 315 dpi
    "vorlauf_mm": 9.0,         # leeres Band, das der Drucker vor jedem Auftrag vorschiebt
    "nachlauf_mm": 9.0,        # und danach, damit das Etikett am Messer vorbei ist
    "druck_oben_mm": 4.4,      # vom oberen Bandrand bis zur ersten Druckzeile, nur für die Vorschau
    "tempo_mm_s": 7.0,         # Druckgeschwindigkeit laut Datenblatt, passt zu vier Messungen
    "streifen_max_mm": 300.0,  # längere Listen verteilen sich auf mehrere Streifen
}


def _laden():
    datei = CONFIG / "masse.json"
    try:
        text = datei.read_text()
    except OSError:
        return dict(_WERTE)  # die meisten kommen ohne eigene Maße aus
    try:
        eigene = json.loads(text)
        fremd = sorted(set(eigene) - set(_WERTE))
        werte = {name: float(wert) for name, wert in dict(eigene).items() if name in _WERTE}
    except (ValueError, TypeError):
        raise Fehler(f"{datei} ist nicht lesbar. Richtig wäre zum Beispiel {{\"spalten_je_mm\": 12.79}}, Zahlen mit Punkt statt Komma.") from None
    if fremd:
        raise Fehler(f"{datei} kennt \"{fremd[0]}\" nicht. Es gibt: {', '.join(_WERTE)}.")
    for name, wert in werte.items():
        if not _WERTE[name] / 3 <= wert <= _WERTE[name] * 3:
            raise Fehler(f"In {datei} ist {name} = {wert:g} unmöglich, üblich ist etwa {_WERTE[name]:.4g}.")
    return {**_WERTE, **werte}


WERTE = _laden()

ZEILEN = 30                    # so viele Zeilen druckt der Kopf wirklich
ZEILEN_GESENDET = 32           # so viele will das Protokoll, die erste und die letzte bleiben leer
ZEILE_MM = WERTE["zeile_mm"]
SPALTEN_JE_MM = WERTE["spalten_je_mm"]
STRECKUNG = SPALTEN_JE_MM * ZEILE_MM  # Spalten, die so breit sind wie eine Zeile hoch, knapp 2
VORLAUF_MM = WERTE["vorlauf_mm"]
NACHLAUF_MM = WERTE["nachlauf_mm"]

BAND_MM = 12
KASSETTE_MM = 4000             # Papier, Plastik und Metallic. Aufbügelband hat nur 2 m

SPALTEN_MIN = 150              # kürzere Aufträge verschluckt der Drucker manchmal
SPALTEN_MAX = 8186             # mehr schickt auch die DYMO-App nicht, das sind 66 cm


def spalten(mm):
    return round(mm * SPALTEN_JE_MM)


def mm(anzahl_spalten):
    return anzahl_spalten / SPALTEN_JE_MM


def druckdauer(anzahl_spalten):
    """Sekunden vom letzten Paket bis zur Fertigmeldung."""
    return (mm(anzahl_spalten) + VORLAUF_MM + NACHLAUF_MM) / WERTE["tempo_mm_s"]
