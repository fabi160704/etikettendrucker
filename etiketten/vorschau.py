"""Bilder zum Anschauen: das nackte Raster für die Webseite und ein Blatt mit Band und Maßen."""

import io

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from . import symbole
from .masse import BAND_MM, SPALTEN_JE_MM, WERTE, ZEILE_MM, ZEILEN

HOECHSTENS = 60   # so viele Etiketten zeigt ein Blatt
_GRUND, _BAND, _KANTE, _TEXT, _TINTE = (232, 234, 238), (253, 252, 248), (200, 203, 210), (80, 88, 102), (24, 24, 26)


def png(raster):
    """Schwarz auf durchsichtig für die Webseite, jeder Druckpunkt 2 x 4 Bildpunkte groß und damit fast quadratisch.

    So groß, damit der Browser immer verkleinert. Beim Vergrößern würden Linien ungleich dick.
    """
    punkte = np.repeat(np.repeat(raster, 4, axis=0), 2, axis=1)
    bild = Image.fromarray(np.where(punkte, 0, 255).astype(np.uint8)).convert("1")
    puffer = io.BytesIO()
    bild.save(puffer, "PNG", optimize=True, transparency=1)
    return puffer.getvalue()


def _schrift(groesse):
    pfad = symbole.datei("DejaVu Sans") or symbole.datei("Noto Sans")
    return ImageFont.truetype(pfad, groesse) if pfad else ImageFont.load_default(groesse)


def _band(raster, px_je_mm):
    """Das Raster auf einem Stück Band in richtigen Proportionen."""
    breite = max(1, round(raster.shape[1] / SPALTEN_JE_MM * px_je_mm))
    hoehe, druck = round(BAND_MM * px_je_mm), round(ZEILEN * ZEILE_MM * px_je_mm)
    stueck = Image.new("RGB", (breite, hoehe), _BAND)
    tinte = Image.fromarray(np.where(raster, 255, 0).astype(np.uint8)).resize((breite, druck), Image.Resampling.BOX)
    stueck.paste(_TINTE, (0, round(WERTE["druck_oben_mm"] * px_je_mm)), tinte)
    return stueck


def blatt(satz, namen=None, breite=1500, px_je_mm=12.4, hoechstens=HOECHSTENS):
    """Alle Etiketten eines Satzes untereinander, mit Nummer und fertiger Länge."""
    klein, rand, abstand = _schrift(15), 14, 12
    stuecke = []
    for n, (raster, laenge) in enumerate(zip(satz.bilder[:hoechstens], satz.laengen)):
        band = _band(raster, px_je_mm)
        kopf = f"{n + 1}  {laenge:.0f} mm" + (f"  {namen[n]}" if namen else "")
        # was breiter ist als das Blatt, läuft in der nächsten Reihe weiter
        for k, x in enumerate(range(0, band.width, breite - 2 * rand)):
            stuecke.append((kopf if k == 0 else "… weiter", band.crop((x, 0, min(x + breite - 2 * rand, band.width), band.height))))
    x, y, zeilenhoehe, plaetze = rand, rand, 0, []
    for kopf, band in stuecke:
        b, h = max(band.width, round(klein.getlength(kopf))), band.height + 22
        if x > rand and x + b > breite - rand:
            x, y, zeilenhoehe = rand, y + zeilenhoehe + abstand, 0
        plaetze.append((x, y, kopf, band))
        x, zeilenhoehe = x + b + abstand, max(zeilenhoehe, h)
    ganz = Image.new("RGB", (breite, y + zeilenhoehe + rand + 22), _GRUND)
    stift = ImageDraw.Draw(ganz)
    for x, y, kopf, band in plaetze:
        stift.text((x, y), kopf, font=klein, fill=_TEXT)
        ganz.paste(band, (x, y + 21))
        stift.rectangle((x - 1, y + 20, x + band.width, y + 21 + band.height), outline=_KANTE)
    stift.text((rand, ganz.height - 26), zusammenfassung(satz)
               + (f"  (nur die ersten {hoechstens} abgebildet)" if len(satz.bilder) > hoechstens else ""), font=klein, fill=_TEXT)
    return ganz


def zusammenfassung(satz):
    anzahl = sum(len(t.etiketten) for t in satz.teile)
    sekunden = round(satz.dauer)
    zeit = f"{sekunden} Sekunden" if sekunden < 100 else f"{sekunden / 60:.0f} Minuten"
    return f"{anzahl} Etikett{'en' if anzahl != 1 else ''}, {satz.band_mm / 10:.0f} cm Band, rund {zeit} Druckzeit"
