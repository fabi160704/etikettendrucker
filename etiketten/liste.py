"""Aus einer Liste viele Etiketten machen.

Eine Liste ist Text (jede Zeile ein Etikett, | trennt Zeilen auf dem Etikett) oder eine Tabelle
(CSV oder aus LibreOffice kopiert, mit oder ohne Kopfzeile).
"""

import copy
import csv
import io
import re

from .etikett import alle_texte, einheitlich, fuelle, in_zeilen, platzhalter, pruefe, zaehlt
from .fehler import Fehler

_ANZAHL = "anzahl"


def _zellen(text, trenner):
    try:
        return [[w.strip() for w in z] for z in csv.reader(io.StringIO(text, newline=""), delimiter=trenner) if any(w.strip() for w in z)]
    except csv.Error:
        return []


def _ist_kopf(zeile, namen):
    return len(zeile) > 1 and any(w.casefold() in namen or w.casefold() == _ANZAHL for w in zeile)


def _als_tabelle(text, namen, spalten):
    """Die Zeilen der Tabelle, oder None bei einer einfachen Liste.

    Kopierte Tabellen haben Tabs, CSV aus LibreOffice meist Semikolons. Ein Komma steht auch in
    normalem Text ("Kabel 1,5 mm²"). Deshalb zählt es nur mit bekannter Kopfzeile, wenn die Vorlage
    nach weiteren Spalten fragt, oder wenn es nirgends wie ein Satzzeichen oder Dezimalkomma aussieht.
    """
    for trenner in "\t;":
        zeilen = _zellen(text, trenner)
        if zeilen and (_ist_kopf(zeilen[0], namen) or all(len(z) > 1 for z in zeilen)):
            return zeilen
    zeilen = _zellen(text, ",")
    if zeilen and len(zeilen[0]) > 1:
        gleich_breit = len({len(z) for z in zeilen}) == 1
        ohne_zitate = re.sub(r'"[^"]*"', "", text)
        if (_ist_kopf(zeilen[0], namen) or (gleich_breit and 1 < spalten <= len(zeilen[0]))
                or (gleich_breit and len(zeilen) > 1 and not re.search(r"\d,\d|, ", ohne_zitate))):
            return zeilen
    eine_spalte = _zellen(text, "\x1f")  # dieses Trennzeichen kommt nirgends vor
    if len(eine_spalte) > 1 and eine_spalte[0][0].casefold() in namen:
        return eine_spalte
    return None


def tabelle(text, gesucht=()):
    """Liest eine Liste und gibt je Etikett ein {Spalte: Wert} zurück.

    Die erste Zeile gilt als Kopf, wenn ein gesuchter Platzhalter oder "Anzahl" darin steht.
    """
    text = einheitlich(text).lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    namen = {einheitlich(g).strip().casefold() for g in gesucht if not g.isdigit() and g != "*"}
    zeilen = _als_tabelle(text, namen, max((int(g) for g in gesucht if g.isdigit()), default=0))
    if zeilen is None:
        return [{"1": z.strip()} for z in text.splitlines() if z.strip()]
    kopf = []
    if _ist_kopf(zeilen[0], namen) or len(zeilen[0]) == 1:  # eine einzelne Spalte ist nur mit Kopf eine Tabelle
        for n, w in enumerate(zeilen[0], 1):
            kopf.append(w if w and w.casefold() not in [k.casefold() for k in kopf] else str(n))  # leere und doppelte Namen
        zeilen = zeilen[1:]
    kopf += [str(n) for n in range(len(kopf) + 1, max(map(len, zeilen), default=0) + 1)]
    return [dict(zip(kopf, z + [""] * (len(kopf) - len(z)))) for z in zeilen]


def _anzahl(zeile):
    for spalte in list(zeile):
        if spalte.strip().casefold() == _ANZAHL:
            wert = zeile.pop(spalte).strip()
            if wert and not (wert.isascii() and wert.isdigit() and int(wert) <= 200):
                raise Fehler(f"\"{wert}\" ist keine Anzahl zwischen 0 und 200.")
            return int(wert) if wert else 1
    return None


def etiketten(vorlage, zeilen):
    """Füllt die Vorlage mit jeder Zeile der Liste.

    Hat die Vorlage Platzhalter, kommen die Werte dorthin. Sonst ersetzt die Zeile den Text im ersten
    Textbaustein, und die Vorlage gibt nur das Aussehen vor.
    """
    vorlage = pruefe(vorlage)
    hat_platz = bool(platzhalter(vorlage))
    namen = {n.strip().casefold() for n in platzhalter(vorlage, auch_automatische=True)}
    fertig = []
    for zeile in zeilen:
        zeile = {str(k): "" if v is None else str(v) for k, v in zeile.items()}
        anzahl = _anzahl(zeile)
        if anzahl == 0:
            continue
        if hat_platz or namen & {einheitlich(k).strip().casefold() for k in zeile}:
            etikett = fuelle(vorlage, zeile)
        else:
            etikett = _ersetze_text(vorlage, [w for w in zeile.values() if w])
        if anzahl:
            etikett["kopien"] = anzahl
        fertig.append(etikett)
    if not fertig:
        raise Fehler("Die Liste ist leer.")
    return fertig


def _ersetze_text(vorlage, werte):
    """Zeilen der Vorlage mit {nr} oder {datum} bleiben stehen, die anderen weichen dem Text aus der Liste."""
    etikett = copy.deepcopy(vorlage)
    neu = [t for w in werte for t in in_zeilen(einheitlich(w))]
    for b in etikett["bausteine"]:
        if b["art"] != "text":
            continue
        fest = [zaehlt(z["text"]) for z in b["zeilen"]]
        if fest and all(fest):
            continue
        muster = [z for z, bleibt in zip(b["zeilen"], fest) if not bleibt] or pruefe("x")["bausteine"][0]["zeilen"]
        ersatz = [{**muster[min(n, len(muster) - 1)], "text": t} for n, t in enumerate(neu)]
        stelle = fest.index(False) if fest else 0
        b["zeilen"] = [z for z, bleibt in zip(b["zeilen"][:stelle], fest) if bleibt] + ersatz + [z for z, bleibt in zip(b["zeilen"][stelle:], fest[stelle:]) if bleibt]
        return pruefe(etikett)
    if any(zaehlt(behaelter[schluessel]) for behaelter, schluessel in alle_texte(etikett)):
        return etikett
    raise Fehler("Die Vorlage hat weder einen Platzhalter noch einen Text, in den die Liste passt.")
