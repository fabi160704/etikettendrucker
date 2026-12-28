"""Ein Streifen, der zeigt, ob Maße und Ausrichtung stimmen. Gedacht für den ersten Druck.

Darauf ist ein Lineal von 12 cm. Liegt ein echtes daneben und passt, stimmt "spalten_je_mm" in
masse.py. Rechts stehen vier Striche in den Druckzeilen 0, 1, 30 und 31, von denen nur die
mittleren zwei zu sehen sein dürfen. Der Balken ganz am Ende beweist, dass lange Aufträge
vollständig ankommen: Ab 27 Paketen überspringt das Protokoll eine Nummer.
"""

import numpy as np

from .etikett import pruefe
from .masse import ZEILEN_GESENDET, mm, spalten
from .satz import Satz, Teil
from .zeichnen import text


def _setze(feld, zeichen, zeile, spalte, hoehe, fett=True):
    baustein = pruefe({"text": zeichen, "fett": fett})["bausteine"][0]
    bild = text(baustein, hoehe)
    feld[zeile:zeile + hoehe, spalte:spalte + bild.shape[1]] |= bild
    return bild.shape[1]


def raster():
    feld = np.zeros((ZEILEN_GESENDET, spalten(141)), bool)
    null = spalten(2)
    for strich in range(121):
        x = null + spalten(strich)
        hoch = 9 if strich % 10 == 0 else 6 if strich % 5 == 0 else 4
        feld[31 - hoch:31, x:x + 2] = True
        if strich % 10 == 0:
            _setze(feld, str(strich // 10), 12, x + (4 if strich < 120 else -24), 9)
    feld[30, null:null + spalten(120) + 2] = True
    feld[1, null:null + spalten(120) + 2] = True
    _setze(feld, "Lineal daneben halten, die Zahlen sind Zentimeter", 3, null + spalten(4), 8)
    for n, zeile in enumerate((0, 1, 30, 31)):
        x = null + spalten(124 + 3 * n)
        feld[zeile, x:x + spalten(2)] = True
    feld[1:31, -spalten(1):] = True
    return feld


def satz():
    bild = raster()
    return Satz([Teil(bild, [0])], [bild[1:31]], [mm(bild.shape[1])])
