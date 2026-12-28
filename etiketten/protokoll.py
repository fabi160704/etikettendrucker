"""Die Sprache des LetraTag 200B: aus einem Raster werden die Pakete für Bluetooth.

DYMO hat sie nie veröffentlicht. Beschrieben haben sie unter anderem ysfchn/dymo-bluetooth und
renaudallard/homeassistant_letratag, Einzelheiten und Belege stehen in PROTOKOLL.md.
"""

import numpy as np

from .masse import ZEILEN, ZEILEN_GESENDET

DIENST = "be3dd650-2b3d-42f1-99c1-f0f749dd0678"
AUFTRAG = "be3dd651-2b3d-42f1-99c1-f0f749dd0678"   # hierhin schreibt der Rechner
ANTWORT = "be3dd652-2b3d-42f1-99c1-f0f749dd0678"   # hier meldet sich der Drucker

ESC = b"\x1b"
MARKE = b"\x12\x34"
STUECK = 241            # Datenbytes je Paket, mit dieser Größe ist ein Druck unter Linux belegt
STUECKE_MAX = 255       # die laufende Nummer ist ein Byte und überspringt die 27


def verpacke(raster):
    """Raster (30 Zeilen x Spalten) -> Bytes, je Spalte vier.

    Die oberste Zeile steckt im letzten Byte ganz links. Zeile 0 und 31 des Druckkopfs erreichen
    das Papier nicht, deshalb rutscht unser Bild um eine Zeile nach unten. Nur der Testdruck gibt
    alle 32 Zeilen vor.
    """
    if raster.shape[0] == ZEILEN:
        raster = np.pad(raster, ((1, 1), (0, 0)))
    return np.packbits(raster, axis=0)[::-1].T.tobytes()


def auftrag(raster, stueck=STUECK):
    """Alle Bluetooth-Pakete für einen Druck, in der Reihenfolge zum Senden."""
    breite = raster.shape[1]
    inhalt = b"".join([
        ESC + b"s" + bytes([0x9A, 0x02, 0x00, 0x00]),     # Beginn, die Auftragsnummer ist immer dieselbe
        ESC + b"D" + bytes([0x01, 0x02])                  # Bild: 1 Bit je Punkt, mittig
        + breite.to_bytes(4, "little") + ZEILEN_GESENDET.to_bytes(4, "little") + verpacke(raster),
        ESC + b"E",                                       # Band vorschieben
        ESC + b"A",                                       # Rückmeldung erbeten
        ESC + b"Q",                                       # Ende
    ])
    return pakete(inhalt, stueck)


def pakete(inhalt, stueck=STUECK):
    kopf = b"\xff\xf0" + MARKE + len(inhalt).to_bytes(4, "little")
    kopf += bytes([sum(kopf) & 0xFF])
    stuecke = [inhalt[i:i + stueck] for i in range(0, len(inhalt), stueck)]
    if len(stuecke) > STUECKE_MAX:
        raise ValueError("Der Auftrag ist zu lang.")
    fertig = [kopf]
    for n, daten in enumerate(stuecke):
        nummer = n if n < 27 else n + 1                   # 27 ist das Steuerzeichen ESC
        fertig.append(bytes([nummer]) + daten + (MARKE if n == len(stuecke) - 1 else b""))
    return fertig


# Rückmeldungen -------------------------------------------------------------

FERTIG, DRUCKT, SCHWACH = 0, 1, 3
GUT = {FERTIG, DRUCKT, SCHWACH}  # "druckt" allein nimmt auch die DYMO-App als Erfolg
MELDUNGEN = {
    0: "Gedruckt.",
    1: "Druckt.",
    2: "Der Drucker lehnt ab. Meistens ist das Band zu Ende oder es klemmt.",
    3: "Gedruckt, aber die Batterien sind schwach.",
    4: "Am Drucker abgebrochen.",
    5: "Der Drucker hat den Auftrag verworfen.",
    6: "Die Batterien sind zu schwach zum Drucken.",
    7: "Der Drucker meldet, dass keine Kassette eingelegt ist.",
    8: "Der Drucker meldet, dass die Klappe offen ist.",
    9: "Der Drucker meldet, dass das Messer klemmt.",
}


def deute(antwort):
    """1B 52 xx -> xx, alles andere None."""
    return antwort[2] if len(antwort) >= 3 and antwort[:2] == b"\x1bR" else None
