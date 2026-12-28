"""QR-Codes und Strichcodes als Punktraster.

Den QR-Code rechnet das Programm qrencode.
Code 128 und EAN entstehen hier.
"""

import subprocess

import numpy as np

from .fehler import Fehler
from .masse import ZEILEN

# Strichbreiten je Zeichen, abwechselnd Strich und Lücke. Der Platz in der Liste ist der Zeichenwert.
_CODE128 = """
212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132
122231 113222 123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212
322112 322211 212123 212321 232121 111323 131123 131321 112313 132113 132311 211313 231113 231311
112133 112331 132131 113123 113321 133121 313121 211331 231131 213113 213311 213131 311123 311321
331121 312113 312311 332111 314111 221411 431111 111224 111422 121124 121421 141122 141221 112214
112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 111242 121142 121241 114212
124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 114311 411113
411311 113141 114131 311141 411131 211412 211214 211232 2331112
""".split()
_START_B, _START_C, _STOP = 104, 105, 106
_NACH_C, _NACH_B = 99, 100

_EAN_L = "0001101 0011001 0010011 0111101 0100011 0110001 0101111 0111011 0110111 0001011".split()
_EAN_MUSTER = "LLLLLL LLGLGG LLGGLG LLGGGL LGLLGG LGGLLG LGGGLL LGLGLG LGLGGL LGGLGL".split()


def _breiten_zu_punkten(breiten):
    punkte, strich = [], True
    for breite in breiten:
        punkte += [strich] * int(breite)
        strich = not strich
    return punkte


def code128(inhalt):
    """Code 128 als Reihe aus Strich (True) und Lücke (False), ohne Ruhezone."""
    if not inhalt:
        raise Fehler("Der Strichcode ist leer.")
    fremd = sorted({z for z in inhalt if not 32 <= ord(z) <= 126})
    if fremd:
        raise Fehler(f"Ein Strichcode kann nur einfache Zeichen ohne Umlaute, hier stört: {' '.join(fremd)}")

    def ziffern_ab(stelle):
        ende = stelle
        while ende < len(inhalt) and inhalt[ende] in "0123456789":
            ende += 1
        return ende - stelle

    # Satz C packt zwei Ziffern in ein Zeichen. Der Wechsel lohnt sich ab vier Ziffern am Rand
    # und ab sechs in der Mitte.
    werte, i, satz = [], 0, None
    while i < len(inhalt):
        lauf = ziffern_ab(i)
        am_rand = i == 0 or i + lauf == len(inhalt)
        if satz != "C" and (lauf >= (4 if am_rand else 6) or (i == 0 and lauf == len(inhalt) == 2)):
            if lauf % 2 and satz is not None:
                werte.append(ord(inhalt[i]) - 32)
                i += 1
            werte.append(_START_C if satz is None else _NACH_C)
            satz = "C"
        elif satz == "C" and lauf >= 2:
            werte.append(int(inhalt[i:i + 2]))
            i += 2
        elif satz != "B":
            werte.append(_START_B if satz is None else _NACH_B)
            satz = "B"
        else:
            werte.append(ord(inhalt[i]) - 32)
            i += 1
    pruefwert = (werte[0] + sum(stelle * wert for stelle, wert in enumerate(werte[1:], 1))) % 103
    return _breiten_zu_punkten("".join(_CODE128[w] for w in [*werte, pruefwert, _STOP]))


def _ean_pruefziffer(ziffern):
    summe = sum(int(z) * (3 if n % 2 == 0 else 1) for n, z in enumerate(reversed(ziffern)))
    return str(-summe % 10)


def ean(inhalt):
    """EAN-13 oder EAN-8. Fehlt die Prüfziffer, kommt sie dazu. Gibt Punkte und vollständige Nummer zurück."""
    ziffern = inhalt.replace(" ", "").replace("-", "")
    if not (ziffern.isascii() and ziffern.isdigit()) or len(ziffern) not in (7, 8, 12, 13):
        raise Fehler("Eine EAN hat 8 oder 13 Ziffern (oder 7 und 12, dann rechne ich die Prüfziffer aus).")
    if len(ziffern) in (7, 12):
        ziffern += _ean_pruefziffer(ziffern)
    elif _ean_pruefziffer(ziffern[:-1]) != ziffern[-1]:
        raise Fehler(f"Die Prüfziffer der EAN stimmt nicht, am Ende müsste {_ean_pruefziffer(ziffern[:-1])} stehen.")

    def rechts(z):
        return _EAN_L[int(z)].translate(str.maketrans("01", "10"))

    def links(z, art):
        return _EAN_L[int(z)] if art == "L" else rechts(z)[::-1]

    if len(ziffern) == 13:
        haelfte = "".join(links(z, a) for z, a in zip(ziffern[1:7], _EAN_MUSTER[int(ziffern[0])]))
        rest = ziffern[7:]
    else:
        haelfte, rest = "".join(links(z, "L") for z in ziffern[:4]), ziffern[4:]
    folge = "101" + haelfte + "01010" + "".join(rechts(z) for z in rest) + "101"
    return [z == "1" for z in folge], ziffern


def qr(inhalt, hoechstens):
    """QR-Code als Raster aus Modulen, höchstens so hoch wie angegeben.

    Ein Modul ist auf dem Band immer eine Druckzeile hoch, größer geht es nicht. Deshalb kostet eine
    stärkere Fehlerkorrektur nur etwas Länge, und es gewinnt die stärkste, die noch passt.
    """
    if not inhalt:
        raise Fehler("Der QR-Code ist leer.")
    for stufe in "HQML":
        try:
            lauf = subprocess.run(
                ["qrencode", "-t", "ASCIIi", "-m", "0", "-l", stufe, "-o", "-"],
                input=inhalt.encode(), capture_output=True, timeout=10,
            )
        except FileNotFoundError:
            raise Fehler("Das Programm qrencode fehlt. Es steckt meist in einem Paket gleichen Namens.") from None
        if lauf.returncode:
            continue
        zeilen = lauf.stdout.decode().splitlines()
        if len(zeilen) <= hoechstens:
            # qrencode schreibt jedes Modul als zwei Zeichen, bei ASCIIi ist das Leerzeichen dunkel
            return np.array([[z == " " for z in zeile[::2]] for zeile in zeilen])
    if hoechstens < 21:
        raise Fehler("In diesem Rahmen ist für einen QR-Code kein Platz. Nimm einen anderen oder keinen.")
    raise Fehler(f"Für den QR-Code ist der Inhalt mit {len(inhalt.encode())} Zeichen zu lang. "
                 + ("Mit Rahmen passen nur 17, ohne Rahmen etwa 50." if hoechstens < ZEILEN else "Etwa 50 passen, ein Kurzlink hilft."))
