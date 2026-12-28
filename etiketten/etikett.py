"""Die Beschreibung eines Etiketts: prüfen, Kurzformen ausschreiben, Platzhalter füllen.

Ein Etikett ist eine Reihe von Bausteinen von links nach rechts (Text, Symbol, QR-Code,
Strichcode, Bild, Linie, Abstand) mit Rahmen und Länge. Kurzformen für den schnellen Weg:

  "Restmüll"
  {"text": "Zählerschrank", "untertitel": "UG links", "symbol": "⚡", "rahmen": "rund"}
"""

import copy
import datetime as dt
import itertools
import re
import unicodedata

from .fehler import Fehler
from .zeichnen import RAHMEN

AUSRICHTUNGEN = ("links", "mitte", "rechts")
SCHRIFT = "Noto Sans"

# Feld -> (Vorgabe, Prüfung). Eine Prüfung ist ein Typ, eine Auswahl oder ein Bereich (von, bis)
_ZEILE = {"text": ("", str), "anteil": (1.0, (0.3, 3.0)), "fett": (True, bool), "kursiv": (False, bool), "unterstrichen": (False, bool)}
_BAUSTEINE = {
    "text": {"zeilen": ([], list), "schrift": (SCHRIFT, str), "breite": (1.0, (0.5, 2.0)), "groesse": (None, (0.2, 1.0)), "ausrichtung": ("mitte", AUSRICHTUNGEN)},
    "symbol": {"zeichen": ("", str), "groesse": (1.0, (0.3, 1.0)), "variante": (0, (0, 9))},
    "qr": {"inhalt": ("", str)},
    "strichcode": {"inhalt": ("", str), "typ": ("code128", ("code128", "ean")), "strich": (3, (2, 6)), "beschriftung": (True, bool)},
    "bild": {"daten": ("", str), "modus": ("schwelle", ("schwelle", "raster")), "schwelle": (50, (1, 99)), "groesse": (1.0, (0.3, 1.0)), "umkehren": (False, bool)},
    "linie": {},
    "abstand": {"mm": (3.0, (0.2, 100.0))},
}
_ETIKETT = {
    "rahmen": ("ohne", tuple(RAHMEN)), "negativ": (False, bool), "abstand_mm": (1.5, (0.0, 30.0)),
    "laenge_mm": (None, (5.0, 640.0)), "ausrichtung": ("mitte", AUSRICHTUNGEN), "kopien": (1, (1, 200)),
}
_KURZ_TEXT = ("schrift", "breite", "groesse")
_KURZ_ZEILE = ("fett", "kursiv", "unterstrichen")
_KURZ = ("text", "untertitel", "symbol", "bild", "strichcode", "ean", "qr", *_KURZ_TEXT, *_KURZ_ZEILE)

_JA, _NEIN = {"ja", "true", "wahr", "1", "x"}, {"nein", "false", "falsch", "0", ""}
HOECHSTENS = 1000   # so viele Etiketten auf einmal
_ZEILEN_MAX = 6


def einheitlich(text):
    """Umlaute als ein Zeichen. Text aus PDFs und vom Mac setzt sie aus Buchstabe und Punkten zusammen."""
    return unicodedata.normalize("NFC", str(text))


def _wert(name, wert, vorgabe, regel):
    if wert is None:
        return vorgabe
    if regel is bool:
        if isinstance(wert, bool):
            return wert
        if str(wert).strip().lower() in _JA | _NEIN:
            return str(wert).strip().lower() in _JA
        raise Fehler(f"\"{name}\" ist ja oder nein, nicht \"{wert}\".")
    if regel is str:
        if isinstance(wert, (dict, list)):
            raise Fehler(f"\"{name}\" ist ein Text.")
        return str(wert)
    if regel is list:
        if not isinstance(wert, list):
            raise Fehler(f"\"{name}\" ist eine Liste.")
        return wert
    if isinstance(regel[0], str):
        if wert not in regel:
            raise Fehler(f"\"{name}\" kann {', '.join(regel)} sein, nicht \"{wert}\".")
        return wert
    try:
        zahl = float(str(wert).replace(",", "."))
    except ValueError:
        raise Fehler(f"\"{name}\" ist eine Zahl, nicht \"{wert}\".") from None
    if not regel[0] <= zahl <= regel[1]:
        raise Fehler(f"\"{name}\" liegt zwischen {regel[0]:g} und {regel[1]:g}, nicht bei {zahl:g}.")
    return int(zahl) if isinstance(vorgabe, int) else zahl


def _felder(roh, regeln, was, ausser=()):
    if not isinstance(roh, dict):
        raise Fehler(f"{was} ist ein Objekt mit Feldern wie {', '.join(list(regeln)[:3]) or 'art'}.")
    fremd = sorted(set(roh) - set(regeln) - set(ausser))
    if fremd:
        raise Fehler(f"{was} kennt das Feld \"{fremd[0]}\" nicht. Es gibt: {', '.join([*ausser, *regeln])}.")
    return {name: _wert(name, roh.get(name), copy.copy(vorgabe), regel) for name, (vorgabe, regel) in regeln.items()}


def _zeilen(roh, **stil):
    """Aus "A\\nB" oder ["A", {"text": "B", "anteil": 0.6}] werden vollständige Zeilen."""
    if isinstance(roh, (str, int, float)):
        roh = str(roh).split("\n")
    if not isinstance(roh, list):
        raise Fehler("\"text\" ist ein Text oder eine Liste von Zeilen.")
    zeilen = []
    for zeile in roh:
        zeile = {"text": zeile} if not isinstance(zeile, dict) else zeile
        zeilen.append(_felder({**stil, **zeile}, _ZEILE, "Eine Textzeile"))
    for zeile in zeilen:
        zeile["text"] = einheitlich(zeile["text"]).replace("\t", " ").replace("\r", "").replace("\n", " ")
    return _nicht_zu_viel(zeilen)


def _nicht_zu_viel(zeilen):
    if len(zeilen) > _ZEILEN_MAX:
        raise Fehler("Mehr als sechs Zeilen kann auf 4,8 mm niemand lesen.")
    if any(len(z["text"]) > 400 for z in zeilen):
        raise Fehler("Eine Textzeile hat höchstens 400 Zeichen.")
    return zeilen


def _baustein(roh):
    if not isinstance(roh, dict) or roh.get("art") not in _BAUSTEINE:
        raise Fehler(f"Ein Baustein braucht \"art\": {', '.join(_BAUSTEINE)}.")
    roh = dict(roh)
    if roh["art"] == "text" and "text" in roh:  # Kurzform innerhalb eines Bausteins
        stil = {k: roh.pop(k) for k in _KURZ_ZEILE if k in roh}
        roh["zeilen"] = _zeilen(roh.pop("text"), **stil)
    b = {"art": roh["art"], **_felder(roh, _BAUSTEINE[roh["art"]], f"Der Baustein \"{roh['art']}\"", ("art",))}
    if b["art"] == "text":
        b["zeilen"] = _zeilen(b["zeilen"])
    for feld in ("inhalt", "zeichen"):
        if feld in b:
            b[feld] = einheitlich(b[feld])
    return b


def _aus_kurzform(roh):
    stil = {k: roh.pop(k) for k in _KURZ_ZEILE if k in roh}
    text = {k: roh.pop(k) for k in _KURZ_TEXT if k in roh}
    bausteine = []
    if roh.get("symbol"):
        bausteine.append({"art": "symbol", "zeichen": str(roh["symbol"])})
    if roh.get("bild"):
        bausteine.append({"art": "bild", "daten": str(roh["bild"])})
    zeilen = _zeilen(roh["text"], **stil) if roh.get("text") not in (None, "") else []
    if roh.get("untertitel"):
        zeilen += _zeilen(str(roh["untertitel"]), **{**stil, "fett": False, "anteil": 0.62})
    if zeilen:
        neben = any(roh.get(k) for k in ("symbol", "bild"))
        bausteine.append({"art": "text", "zeilen": zeilen, **text, **({"ausrichtung": "links"} if neben else {})})
    for art, typ in (("strichcode", "code128"), ("ean", "ean")):
        if roh.get(art):
            bausteine.append({"art": "strichcode", "typ": typ, "inhalt": str(roh[art])})
    if roh.get("qr"):
        bausteine.append({"art": "qr", "inhalt": str(roh["qr"])})
    return {"bausteine": bausteine, **{k: v for k, v in roh.items() if k not in _KURZ}}


def pruefe(roh):
    """Macht aus einer Kurz- oder Langform ein vollständiges Etikett oder erklärt, was nicht stimmt."""
    if isinstance(roh, (str, int, float)) and not isinstance(roh, bool):
        roh = {"text": str(roh)}
    if not isinstance(roh, dict):
        raise Fehler("Ein Etikett ist ein Text oder ein Objekt.")
    if "bausteine" not in roh:
        fremd = sorted(set(roh) - set(_KURZ) - set(_ETIKETT))
        if fremd:
            raise Fehler(f"Ein Etikett kennt das Feld \"{fremd[0]}\" nicht. Es gibt: {', '.join([*_KURZ, *_ETIKETT, 'bausteine'])}.")
        roh = _aus_kurzform(dict(roh))
    etikett = _felder(roh, _ETIKETT, "Ein Etikett", ("bausteine",))
    if not isinstance(roh["bausteine"], list) or len(roh["bausteine"]) > 20:
        raise Fehler("\"bausteine\" ist eine Liste mit höchstens 20 Einträgen.")
    return {"bausteine": [_baustein(b) for b in roh["bausteine"]], **etikett}


# Platzhalter ---------------------------------------------------------------
#
# {Name}      Spalte einer Liste, {1} die erste Spalte, {*} die ganze Zeile
# {1..12}     eine Reihe, das Etikett entsteht für jeden Wert einmal
# {nr} {nr:3} laufende Nummer, {datum} heute. Hat die Liste eine Spalte Nr oder Datum, gilt die Spalte
#
# Sie werden in dieser Reihenfolge ersetzt: fuelle, reihen, nummeriere.

_PLATZHALTER = re.compile(r"\{([^{}\n]{1,60})\}")
_NUMMER = re.compile(r"\{nr(?::(\d{1,2}))?\}", re.IGNORECASE)
_DATUM = re.compile(r"\{datum\}", re.IGNORECASE)
_REIHE = re.compile(r"\{(\d{1,6}|[A-Za-z])\.\.(\d{1,6}|[A-Za-z])\}")


def _texte(baustein):
    """Alle Stellen eines Bausteins, an denen Text steht, als (Behälter, Schlüssel)."""
    if baustein["art"] == "text":
        return [(z, "text") for z in baustein["zeilen"]]
    return [(baustein, feld) for feld in ("inhalt", "zeichen") if feld in baustein]


def alle_texte(etikett):
    return [stelle for b in etikett["bausteine"] for stelle in _texte(b)]


def zaehlt(text):
    """Enthält der Text eine laufende Nummer oder das Datum?"""
    return bool(_NUMMER.search(text) or _DATUM.search(text))


def platzhalter(etikett, auch_automatische=False):
    """Die Namen aller Platzhalter, die aus einer Liste kommen müssen, auf Wunsch auch {nr} und {datum}."""
    namen = []
    for behaelter, schluessel in alle_texte(etikett):
        for fund in _PLATZHALTER.finditer(behaelter[schluessel]):
            if (auch_automatische or not zaehlt(fund[0])) and not _REIHE.fullmatch(fund[0]) and fund[1] not in namen:
                namen.append(fund[1])
    return namen


def in_zeilen(wert):
    """Ein Wert aus einer Liste, | und Zeilenumbruch beginnen auf dem Etikett eine neue Zeile."""
    return [z.strip() for z in re.split(r"\||\r?\n", str(wert).replace("\t", " "))]


def fuelle(etikett, werte):
    """Setzt eine Zeile der Liste ein. Wird ein Wert mehrzeilig, bekommt der Text mehr Zeilen im selben Stil."""
    werte = {einheitlich(k).strip(): einheitlich(v) for k, v in werte.items()}
    nach_name = {k.casefold(): v for k, v in werte.items()}
    nach_stelle = list(werte.values())

    def wert(fund):
        name = einheitlich(fund[1]).strip()
        if name.casefold() in nach_name:
            return nach_name[name.casefold()]
        if zaehlt(fund[0]) or _REIHE.fullmatch(fund[0]):
            return fund[0]
        if name == "*":
            return "\n".join(w for w in nach_stelle if w)
        if name.isdigit() and 1 <= int(name) <= len(nach_stelle):
            return nach_stelle[int(name) - 1]
        raise Fehler(f"Für den Platzhalter {{{name}}} hat die Liste keine Spalte. Es gibt: {', '.join(werte) or 'keine'}.")

    neu = copy.deepcopy(etikett)
    for b in neu["bausteine"]:
        if b["art"] == "text":
            b["zeilen"] = _nicht_zu_viel([
                {**z, "text": t} for z in b["zeilen"]
                for t in _PLATZHALTER.sub(lambda fund: "\n".join(in_zeilen(wert(fund))), z["text"]).split("\n")])
        else:
            for behaelter, schluessel in _texte(b):
                behaelter[schluessel] = _PLATZHALTER.sub(wert, behaelter[schluessel])
    return neu


def _folge(von, bis):
    if von.isdigit() != bis.isdigit():
        raise Fehler(f"In {{{von}..{bis}}} sind Zahl und Buchstabe gemischt.")
    if not von.isdigit():
        a, b = ord(von), ord(bis)
        return [chr(n) for n in (range(a, b + 1) if a <= b else range(a, b - 1, -1))]
    a, b, stellen = int(von), int(bis), len(von) if von.startswith("0") else 1
    folge = range(a, b + 1) if a <= b else range(a, b - 1, -1)
    if len(folge) > HOECHSTENS:
        raise Fehler(f"{{{von}..{bis}}} wären {len(folge)} Etiketten, bei {HOECHSTENS} ist Schluss.")
    return [str(n).zfill(stellen) for n in folge]


def reihen(etikett):
    """"Kiste {1..3}" ergibt drei Etiketten, "Fach {A..C}{1..4}" alle zwölf Kombinationen.

    Steht dieselbe Reihe auch in einem anderen Baustein, etwa im Strichcode, läuft sie dort mit.
    """
    folgen, stellen = [], []   # die Reihen selbst und je Fund die Nummer seiner Reihe
    for b in etikett["bausteine"]:
        mitlaeufer = list(range(len(folgen)))
        for behaelter, schluessel in _texte(b):
            for fund in _REIHE.finditer(behaelter[schluessel]):
                n = next((i for i in mitlaeufer if folgen[i][0] == fund[0]), None)
                if n is None:
                    folgen.append((fund[0], _folge(*fund.groups())))
                    n = len(folgen) - 1
                else:
                    mitlaeufer.remove(n)
                stellen.append(n)
    if not folgen:
        return [etikett]
    anzahl = 1
    for _, folge in folgen:
        anzahl *= len(folge)
    if anzahl > HOECHSTENS:
        raise Fehler(f"\"{kurzname(etikett)}\" ergäbe {anzahl} Etiketten, bei {HOECHSTENS} ist Schluss.")
    ergebnis = []
    for werte in itertools.product(*(folge for _, folge in folgen)):
        neu, naechste = copy.deepcopy(etikett), iter(stellen)
        for behaelter, schluessel in alle_texte(neu):
            behaelter[schluessel] = _REIHE.sub(lambda _: werte[next(naechste)], behaelter[schluessel])
        ergebnis.append(neu)
    return ergebnis


def nummeriere(etikett, nummer, heute=None):
    heute = (heute or dt.date.today()).strftime("%d.%m.%Y")
    if not any(zaehlt(behaelter[schluessel]) for behaelter, schluessel in alle_texte(etikett)):
        return etikett
    neu = copy.deepcopy(etikett)
    for behaelter, schluessel in alle_texte(neu):
        text = _NUMMER.sub(lambda fund: str(nummer).zfill(int(fund[1] or 1)), behaelter[schluessel])
        behaelter[schluessel] = _DATUM.sub(heute, text)
    return neu


def kurzname(etikett):
    """Ein Name für Verlauf und Warteschlange."""
    for b in etikett["bausteine"]:
        if b["art"] == "text" and (t := " / ".join(z["text"].strip() for z in b["zeilen"] if z["text"].strip())):
            return t[:60]
    for b in etikett["bausteine"]:
        if b.get("inhalt") or b.get("zeichen"):
            return (b.get("inhalt") or b["zeichen"])[:60]
    return "Bild" if any(b["art"] == "bild" for b in etikett["bausteine"]) else "Etikett"
