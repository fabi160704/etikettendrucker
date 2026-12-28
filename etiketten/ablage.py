"""Merkt sich Vorlagen, Verlauf, offene Aufträge und das eingelegte Band als JSON-Dateien."""

import datetime as dt
import json
import os
import threading
from pathlib import Path

from .fehler import Fehler
from .masse import KASSETTE_MM

DATEN = Path(os.environ.get("ETIKETTEN_DATEN") or Path.home() / ".local/share/etikettendrucker")
VERLAUF_LAENGE = 100
_schloss = threading.RLock()


def _lies(name, vorgabe):
    try:
        return json.loads((DATEN / f"{name}.json").read_text())
    except FileNotFoundError:
        return vorgabe
    except ValueError:
        # Beschädigte Datei beiseitelegen statt überschreiben
        kaputt = DATEN / f"{name}.json"
        kaputt.rename(kaputt.with_suffix(f".kaputt-{dt.datetime.now():%Y-%m-%d-%H%M%S}"))
        return vorgabe


def _schreibe(name, inhalt):
    DATEN.mkdir(parents=True, exist_ok=True)
    neu = DATEN / f"{name}.json.neu"
    neu.write_text(json.dumps(inhalt, ensure_ascii=False, indent=1))
    neu.replace(DATEN / f"{name}.json")


# Vorlagen


def vorlagen():
    with _schloss:
        return _lies("vorlagen", {})


def vorlage(name):
    alle = vorlagen()
    if name not in alle:
        raise Fehler(f"Die Vorlage \"{name}\" gibt es nicht. Es gibt: {', '.join(sorted(alle)) or 'noch keine'}.")
    return alle[name]


def merke_vorlage(name, etikett):
    name = name.strip()
    if not 1 <= len(name) <= 60:
        raise Fehler("Der Name einer Vorlage hat 1 bis 60 Zeichen.")
    with _schloss:
        alle = vorlagen()
        alle[name] = etikett
        _schreibe("vorlagen", alle)


def vergiss_vorlage(name):
    with _schloss:
        alle = vorlagen()
        if alle.pop(name, None) is not None:
            _schreibe("vorlagen", alle)


# Verlauf


def verlauf():
    with _schloss:
        return _lies("verlauf", [])


def merke_druck(titel, anzahl, von, band_mm, anfrage, herkunft):
    """anzahl Etiketten von so vielen geplanten sind herausgekommen."""
    with _schloss:
        alle = verlauf()
        nummer = max((e["nr"] for e in alle), default=0) + 1
        alle.append({"nr": nummer, "zeit": dt.datetime.now().isoformat(timespec="seconds"), "titel": titel, "anzahl": anzahl, "von": von,
                     "band_mm": round(band_mm), "herkunft": herkunft, "anfrage": anfrage})
        _schreibe("verlauf", alle[-VERLAUF_LAENGE:])


# Offene Aufträge überstehen so einen Neustart. Der Inhalt ändert sich nie und steht je Auftrag in
# einer eigenen Datei, der Stand aller Aufträge zusammen in offen.json.


def merke_auftrag(kennung, inhalt):
    with _schloss:
        _schreibe(f"auftrag-{kennung}", inhalt)


def merke_staende(staende):
    """staende ist {Kennung: Stand}. Aufträge, die darin fehlen, sind erledigt."""
    with _schloss:
        _schreibe("offen", staende)
        for datei in DATEN.glob("auftrag-*.json"):
            if datei.stem.removeprefix("auftrag-") not in staende:
                datei.unlink()


def offene():
    """[(Kennung, Stand, Inhalt)] der Aufträge, die beim letzten Mal nicht fertig wurden."""
    with _schloss:
        alle = [(kennung, stand, _lies(f"auftrag-{kennung}", None)) for kennung, stand in _lies("offen", {}).items()]
        return [eintrag for eintrag in alle if eintrag[2]]


# Band. Der Drucker weiß selbst nicht, wie viel noch auf der Kassette ist, deshalb zählen wir mit.

FARBEN = ("weiß", "transparent", "gelb", "rot", "grün", "blau", "silber")


def band():
    with _schloss:
        return _lies("band", {"farbe": "weiß", "laenge_mm": KASSETTE_MM, "rest_mm": KASSETTE_MM})


def neues_band(farbe=None, laenge_mm=None, rest_mm=None):
    with _schloss:
        stand = band()
        if farbe is not None:
            if farbe not in FARBEN:
                raise Fehler(f"Bandfarben: {', '.join(FARBEN)}.")
            stand["farbe"] = farbe
        if laenge_mm is not None:
            if not 100 <= laenge_mm <= 20000:
                raise Fehler("Eine Kassette hat meist 4000 mm, Aufbügelband 2000 mm.")
            stand["laenge_mm"] = stand["rest_mm"] = laenge_mm
        if rest_mm is not None:
            stand["rest_mm"] = max(0, min(rest_mm, stand["laenge_mm"]))
        _schreibe("band", stand)
        return stand


def band_verbraucht(mm):
    with _schloss:
        stand = band()
        stand["rest_mm"] = max(0, round(stand["rest_mm"] - mm, 1))
        _schreibe("band", stand)
