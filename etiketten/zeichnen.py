"""Zeichnet ein Etikett als Raster aus schwarzen und weißen Punkten.

Der Druckkopf ist grob: 30 Zeilen auf 4,8 mm. Längs ist das Raster knapp doppelt so fein. Damit
kleine Schrift scharf bleibt, richtet FreeType die Buchstaben senkrecht am Raster aus, und längs
malt cairo in Achtelspalten, aus denen am Ende schwarz oder weiß wird.

Jede Funktion hier gibt ein Feld aus Wahrheitswerten zurück (Zeilen x Spalten, True ist schwarz).
"""

import base64
import binascii
import functools
import io
import math
from typing import NamedTuple

import cairo
import gi
import numpy as np
from PIL import Image, ImageOps

gi.require_version("Pango", "1.0")
gi.require_version("PangoCairo", "1.0")
from gi.repository import Pango, PangoCairo  # noqa: E402

from . import codes, symbole  # noqa: E402
from .fehler import Fehler  # noqa: E402
from .masse import STRECKUNG, ZEILEN, mm, spalten  # noqa: E402

FEIN = 8                # Teilschritte je Spalte beim Malen
KACHEL = 4000           # so viele Spalten auf einmal
KLEINSTE_SCHRIFT = 6.0  # in Zeilen, darunter ist nichts mehr zu lesen
STAUCHEN_BIS = 0.85     # so weit wird Text schmaler, bevor er kleiner wird


# Schrift -----------------------------------------------------------------


def _kontext(hinting):
    optionen = cairo.FontOptions()
    optionen.set_antialias(cairo.ANTIALIAS_GRAY)
    optionen.set_hint_style(cairo.HINT_STYLE_SLIGHT if hinting else cairo.HINT_STYLE_NONE)
    optionen.set_hint_metrics(cairo.HINT_METRICS_OFF)
    # Gesetzt wird ohne Streckung und erst beim Malen gestreckt, sonst stimmen die Abstände nicht
    kontext = PangoCairo.create_context(cairo.Context(cairo.ImageSurface(cairo.FORMAT_A8, 1, 1)))
    PangoCairo.context_set_font_options(kontext, optionen)
    kontext.set_round_glyph_positions(False)
    return kontext


def _satz(text, schrift, groesse, fett=False, kursiv=False, hinting=True, ersatz=True):
    satz = Pango.Layout.new(_kontext(hinting))
    form = Pango.FontDescription.from_string(schrift)
    if fett:
        form.set_weight(Pango.Weight.BOLD)
    if kursiv:
        form.set_style(Pango.Style.ITALIC)
    form.set_absolute_size(groesse * Pango.SCALE)
    satz.set_font_description(form)
    satz.set_single_paragraph_mode(True)
    if not ersatz:
        merkmale = Pango.AttrList()
        merkmale.insert(Pango.attr_fallback_new(False))
        satz.set_attributes(merkmale)
    satz.set_text(text, -1)
    return satz


def _tinte(satz):
    kasten, _ = satz.get_extents()
    return tuple(v / Pango.SCALE for v in (kasten.x, kasten.y, kasten.width, kasten.height))


def _male(breite, hoehe, malen, schwelle, fein_quer=FEIN):
    """Lässt cairo fein malen und entscheidet dann je Druckpunkt, ob er schwarz wird.

    Gemalt wird in Kacheln, denn breiter als 32767 Bildpunkte darf eine Fläche nicht sein.
    """
    kacheln = []
    for links in range(0, breite, KACHEL):
        b = min(KACHEL, breite - links)
        flaeche = cairo.ImageSurface(cairo.FORMAT_A8, b * FEIN, hoehe * fein_quer)
        stift = cairo.Context(flaeche)
        stift.translate(-links * FEIN, 0)
        malen(stift)
        flaeche.flush()
        werte = np.ndarray((hoehe * fein_quer, flaeche.get_stride()), np.uint8, flaeche.get_data())[:, :b * FEIN]
        kacheln.append(werte.reshape(hoehe, fein_quer, b, FEIN).mean(axis=(1, 3)) >= 255 * schwelle)
    return np.hstack(kacheln)


class Zeile(NamedTuple):
    punkte: np.ndarray
    ueber: int   # Zeilen über der Grundlinie
    unter: int   # Zeilen darunter


@functools.lru_cache(maxsize=4000)
def _zeile(text, schrift, groesse, fett, kursiv, breite=1.0):
    satz = _satz(text, schrift, groesse, fett, kursiv)
    x, y, b, h = _tinte(satz)
    if b <= 0 or h <= 0:
        return Zeile(np.zeros((0, 0), bool), 0, 0)
    grundlinie = satz.get_baseline() / Pango.SCALE
    ueber, unter = math.ceil(max(0, grundlinie - y)) + 2, math.ceil(max(0, y + h - grundlinie)) + 2
    streckung = STRECKUNG * breite
    spaltenzahl = math.ceil(b * streckung) + 4

    def malen(stift):
        stift.scale(streckung * FEIN, 1)
        stift.translate(-x + 2 / streckung, ueber - grundlinie)
        PangoCairo.show_layout(stift, satz)

    # Unter 12 Zeilen sind dünne Striche schmaler als ein Punkt. Eine niedrigere Schwelle rettet sie
    punkte = _male(spaltenzahl, ueber + unter, malen, 0.36 if groesse < 12 else 0.45, fein_quer=1)
    zeilen, reihen = np.flatnonzero(punkte.any(axis=1)), np.flatnonzero(punkte.any(axis=0))
    if not len(zeilen):
        return Zeile(np.zeros((0, 0), bool), 0, 0)
    oben, unten = zeilen[0], zeilen[-1] + 1
    return Zeile(punkte[oben:unten, reihen[0]:reihen[-1] + 1], int(ueber - oben), int(unten - ueber))


def _aufteilung(zeilen, schrift, groesse, bezug):
    """Grundlinien aller Zeilen und die Höhe, die sie zusammen brauchen."""
    hoehen = []
    for zeile, probe in zip(zeilen, bezug):
        gross = groesse * zeile["anteil"]
        z = _zeile(probe, schrift, gross, zeile["fett"], zeile["kursiv"])
        strich = 1 + _strichstaerke(gross) if zeile["unterstrichen"] else 0
        hoehen.append((z.ueber, max(z.unter, strich), gross))
    abstaende = [
        u + max(1, round(max(g1, g2) * 0.12)) + o
        for (_, u, g1), (o, _, g2) in zip(hoehen, hoehen[1:])
    ]
    if len({g for *_, g in hoehen}) == 1 and abstaende:
        abstaende = [max(abstaende)] * len(abstaende)  # gleich große Zeilen stehen im gleichen Abstand
    grundlinien = [hoehen[0][0]]
    for abstand in abstaende:
        grundlinien.append(grundlinien[-1] + abstand)
    return grundlinien, grundlinien[-1] + hoehen[-1][1]


def _strichstaerke(groesse):
    return 2 if groesse >= 18 else 1


def _groesste(zeilen, schrift, hoehe, breite, breite_max, bezug):
    """Die größte Schrift, mit der alle Zeilen in die Höhe und, falls begrenzt, in die Länge passen."""
    probe = _aufteilung(zeilen, schrift, 20.0, bezug)[1] / 20
    groesse = math.ceil((hoehe / max(probe, 0.1) + 3) * 4) / 4
    while groesse >= KLEINSTE_SCHRIFT:
        if _aufteilung(zeilen, schrift, groesse, bezug)[1] <= hoehe:
            if breite_max is None:
                return groesse
            laengste = max(
                _zeile(z["text"], schrift, groesse * z["anteil"], z["fett"], z["kursiv"], breite).punkte.shape[1]
                for z in zeilen)
            if laengste * STAUCHEN_BIS <= breite_max:
                return groesse
        groesse -= 0.25
    raise Fehler("Der Text passt so nicht aufs Etikett. Weniger Zeilen oder mehr Länge helfen.")


def _sichtbar(baustein, bezug):
    """Die nicht leeren Zeilen und die Texte, an denen sich ihre Höhe ausrichtet."""
    paare = [(z, b or z["text"]) for z, b in zip(baustein["zeilen"], bezug or [None] * len(baustein["zeilen"])) if z["text"].strip()]
    return [z for z, _ in paare], [b for _, b in paare]


def textgroesse(baustein, hoehe, breite_max=None, bezug=None):
    zeilen, bezug = _sichtbar(baustein, bezug)
    groesse = _groesste(zeilen, baustein["schrift"], hoehe, baustein["breite"], breite_max, bezug)
    return max(KLEINSTE_SCHRIFT, groesse * baustein["groesse"]) if baustein["groesse"] else groesse


def text(baustein, hoehe, breite_max=None, bezug=None, groesse=None):
    """Ein Textblock mit einer oder mehreren Zeilen, senkrecht in der Mitte."""
    groesse = groesse or textgroesse(baustein, hoehe, breite_max, bezug)
    zeilen, bezug = _sichtbar(baustein, bezug)
    schrift, breite = baustein["schrift"], baustein["breite"]
    grundlinien, gesamt = _aufteilung(zeilen, schrift, groesse, bezug)
    oben = max(0, hoehe - gesamt) // 2

    gemalt = []
    for zeile in zeilen:
        werte = (zeile["text"], schrift, groesse * zeile["anteil"], zeile["fett"], zeile["kursiv"])
        z = _zeile(*werte, breite)
        if breite_max and z.punkte.shape[1] > breite_max:
            z = _zeile(*werte, breite * (breite_max - 1) / z.punkte.shape[1])
        gemalt.append(z)
    gesamtbreite = max(z.punkte.shape[1] for z in gemalt)
    feld = np.zeros((hoehe, gesamtbreite), bool)
    for zeile, z, grundlinie in zip(zeilen, gemalt, grundlinien):
        b = z.punkte.shape[1]
        links = {"links": 0, "mitte": (gesamtbreite - b) // 2, "rechts": gesamtbreite - b}[baustein["ausrichtung"]]
        start = oben + grundlinie - z.ueber
        a, e = max(0, start), min(hoehe, start + z.punkte.shape[0])
        feld[a:e, links:links + b] |= z.punkte[a - start:e - start]
        if zeile["unterstrichen"]:
            dick = _strichstaerke(groesse * zeile["anteil"])
            strich = min(oben + grundlinie + 1, hoehe - dick)
            feld[strich:strich + dick, links:links + b] = True
    return feld


# Symbole, Codes und Bilder -------------------------------------------------


@functools.lru_cache(maxsize=1000)
def symbol(zeichen, hoehe, variante=0):
    """Ein Symbol in voller Höhe. Sehr breite Zeichen wie Pfeile werden etwas niedriger."""
    zeichen = zeichen.replace("\ufe0f", "").strip()
    moeglich = symbole.schriften(zeichen)
    if not moeglich:
        raise Fehler(f"Für das Symbol {zeichen or '(leer)'} hat keine Schrift auf dem Rechner eine Zeichnung. Noto Emoji und Symbola haben die meisten.")
    schrift = moeglich[variante % len(moeglich)]
    _, _, b, h = _tinte(_satz(zeichen, schrift, 100, hinting=False, ersatz=False))
    groesse = 100 * min(hoehe / h, 1.3 * hoehe / b)
    satz = _satz(zeichen, schrift, groesse, hinting=False, ersatz=False)
    x, y, b, h = _tinte(satz)

    def malen(stift):
        stift.scale(STRECKUNG * FEIN, FEIN)
        stift.translate(-x, (hoehe - h) / 2 - y)
        PangoCairo.show_layout(stift, satz)

    return _male(math.ceil(b * STRECKUNG), hoehe, malen, 0.38)


def _strichcode(baustein, hoehe):
    beschriftung = baustein["inhalt"]
    if baustein["typ"] == "ean":
        reihe, beschriftung = codes.ean(beschriftung)
    else:
        reihe = codes.code128(beschriftung)
    strich = baustein["strich"]
    reihe = np.repeat(np.array(reihe, bool), strich)
    ruhe = np.zeros((hoehe, 10 * strich), bool)
    feld = np.tile(reihe, (hoehe, 1))
    if baustein["beschriftung"]:
        if hoehe < 18:
            raise Fehler("Für einen Strichcode mit Beschriftung ist hier zu wenig Höhe. Rahmen oder Beschriftung weglassen.")
        schrift = {"art": "text", "schrift": "Noto Sans", "breite": 1.0, "groesse": None, "ausrichtung": "mitte",
                   "zeilen": [{"text": beschriftung, "anteil": 1.0, "fett": False, "kursiv": False, "unterstrichen": False}]}
        zeile = text(schrift, 7, breite_max=feld.shape[1])
        feld[-9:] = False
        links = (feld.shape[1] - zeile.shape[1]) // 2
        feld[-7:, links:links + zeile.shape[1]] = zeile
    return np.hstack([ruhe, feld, ruhe])


def _qr(baustein, hoehe):
    module = codes.qr(baustein["inhalt"], hoehe)
    feld = np.zeros((hoehe, module.shape[1] * 2 + 16), bool)
    oben = (hoehe - module.shape[0]) // 2
    feld[oben:oben + module.shape[0], 8:-8] = np.repeat(module, 2, axis=1)
    return feld


def _bild(baustein, hoehe):
    quelle = baustein["daten"]
    try:
        if quelle.startswith("data:"):
            bild = Image.open(io.BytesIO(base64.b64decode(quelle.partition(",")[2], validate=True)))
        else:
            bild = Image.open(quelle)
        bild.load()
    except FileNotFoundError:
        raise Fehler(f"Das Bild {quelle} gibt es nicht.") from None
    except (OSError, ValueError, binascii.Error, Image.DecompressionBombError):
        raise Fehler("Das Bild lässt sich nicht lesen. PNG und JPG gehen.") from None
    bild = ImageOps.exif_transpose(bild).convert("RGBA")
    grau = Image.alpha_composite(Image.new("RGBA", bild.size, "white"), bild).convert("L")
    if baustein["umkehren"]:
        grau = ImageOps.invert(grau)
    # leeren Rand abschneiden, damit das Motiv die ganze Höhe bekommt
    kasten = grau.point(lambda v: 255 if v < 245 else 0).getbbox()
    if kasten is None:
        raise Fehler("Auf dem Bild ist nichts Dunkles, es bliebe leer.")
    grau = grau.crop(kasten)
    ziel = max(1, round(hoehe * baustein["groesse"]))
    breite = max(1, round(grau.width / grau.height * ziel * STRECKUNG))
    if mm(breite) > 400:
        raise Fehler(f"Das Bild wäre {mm(breite) / 10:.0f} cm lang. Bitte zuschneiden.")
    grau = grau.resize((breite, ziel), Image.Resampling.LANCZOS)
    if baustein["modus"] == "raster":
        punkte = ~np.array(ImageOps.autocontrast(grau).convert("1"))
    else:
        punkte = np.array(grau) < 255 * baustein["schwelle"] / 100
    feld = np.zeros((hoehe, breite), bool)
    oben = (hoehe - ziel) // 2
    feld[oben:oben + ziel] = punkte
    return feld


# Rahmen ------------------------------------------------------------------

# Name -> (Strichstärke in Zeilen, Luft bis zum Inhalt oben und unten, Luft links und rechts in mm)
RAHMEN = {
    "ohne": (0, 0, 0.0),
    "eckig": (1, 2, 1.2),
    "dick": (2, 2, 1.4),
    "rund": (1, 2, 1.6),
    "doppelt": (3, 2, 1.4),
    "gestrichelt": (1, 2, 1.2),
    "balken": (1, 2, 0.0),
    "schild": (1, 2, 1.2),
}


def _pfad(stift, form, breite, hoehe, einzug):
    """Legt den Umriss an, in Einheiten einer Zeile."""
    links, oben, rechts, unten = einzug, einzug, breite - einzug, hoehe - einzug
    if form == "rund":
        r = max(1.0, hoehe * 0.27 - einzug)
        stift.new_sub_path()
        stift.arc(rechts - r, oben + r, r, -math.pi / 2, 0)
        stift.arc(rechts - r, unten - r, r, 0, math.pi / 2)
        stift.arc(links + r, unten - r, r, math.pi / 2, math.pi)
        stift.arc(links + r, oben + r, r, math.pi, 1.5 * math.pi)
        stift.close_path()
    else:  # Schild mit Spitze nach rechts
        spitze = hoehe / 2
        for x, y in ((links, oben), (rechts - spitze, oben), (rechts, hoehe / 2), (rechts - spitze, unten), (links, unten)):
            stift.line_to(x, y)
        stift.close_path()


def _form(form, breite, hoehe, gefuellt):
    def malen(stift):
        stift.scale(STRECKUNG * FEIN, FEIN)
        if gefuellt:
            _pfad(stift, form, breite / STRECKUNG, hoehe, 0)
            stift.fill()
        else:
            stift.set_line_width(1)
            _pfad(stift, form, breite / STRECKUNG, hoehe, 0.5)
            stift.stroke()

    return _male(breite, hoehe, malen, 0.45)


def _rahmen(form, breite, hoehe, gefuellt):
    """Der Rahmen allein, oder bei weißer Schrift auf Schwarz die ganze Fläche."""
    if form in ("rund", "schild"):
        return _form(form, breite, hoehe, gefuellt)
    if gefuellt:
        return np.ones((hoehe, breite), bool)
    feld = np.zeros((hoehe, breite), bool)
    if form == "ohne":
        return feld

    def kasten(dick, versatz=0):
        v, b = versatz, 2 * dick
        feld[v:v + dick, 2 * v:breite - 2 * v] = feld[hoehe - v - dick:hoehe - v, 2 * v:breite - 2 * v] = True
        if form != "balken":
            feld[v:hoehe - v, 2 * v:2 * v + b] = feld[v:hoehe - v, breite - 2 * v - b:breite - 2 * v] = True

    kasten(2 if form == "dick" else 1)
    if form == "doppelt":
        kasten(1, 2)
    if form == "gestrichelt":
        takt = np.arange(breite) % 14 >= 8
        feld[0, takt] = feld[-1, takt] = False
        quer = np.arange(hoehe) % 6 >= 4
        feld[quer, :2] = feld[quer, -2:] = False
    return feld


# Das ganze Etikett ---------------------------------------------------------


class _Platz(NamedTuple):
    """Wie sich ein Etikett aufteilt. Alle Breiten in Spalten, Höhen in Zeilen."""
    oben: int        # erste Zeile des Inhalts
    hoehe: int       # Höhe des Inhalts
    rand: int        # links und rechts zwischen Rahmenkante und Inhalt
    spitze: int      # zusätzlich rechts, beim Schild
    zwischen: int
    fest: dict       # Nummer -> fertiges Feld, für alles außer Text
    frei: dict       # Nummer -> erlaubte Breite, für jeden Text (None heißt beliebig)


def _platz(etikett, breite_max):
    strich, luft, seite = RAHMEN[etikett["rahmen"]]
    if etikett["negativ"]:
        strich, luft, seite = 0, 3 if etikett["rahmen"] in ("rund", "schild") else 2, max(seite, 1.2)
    oben = strich + luft
    hoehe = ZEILEN - 2 * oben
    rand = spalten(seite) + 2 * strich
    spitze = round(ZEILEN / 2 * STRECKUNG * 0.7) if etikett["rahmen"] == "schild" else 0
    zwischen = spalten(etikett["abstand_mm"])
    fest, texte = {}, {}
    for n, b in enumerate(etikett["bausteine"]):
        if b["art"] == "symbol" and not b["zeichen"].strip():
            continue  # in der Liste war die Zelle leer
        if b["art"] != "text":
            fest[n] = _baustein(b, hoehe)
        elif any(z["text"].strip() for z in b["zeilen"]):
            texte[n] = b
    if not fest and not texte:
        raise Fehler("Das Etikett ist noch leer.")
    frei = dict.fromkeys(texte)
    if breite_max is not None:
        belegt = sum(f.shape[1] for f in fest.values()) + zwischen * (len(fest) + len(texte) - 1) + 2 * rand + spitze
        uebrig = breite_max - belegt
        if uebrig < spalten(2) * len(texte):
            raise Fehler(f"Auf {mm(breite_max):.0f} mm passt das nicht, es braucht mindestens {mm(belegt) + 2 * len(texte):.0f} mm.")
        # mehrere Texte teilen sich die Länge im Verhältnis zu dem, was sie gern hätten
        wunsch = {n: max(1, text(b, hoehe).shape[1]) for n, b in texte.items()} if len(texte) > 1 else dict.fromkeys(texte, 1)
        frei = {n: int(uebrig * w / sum(wunsch.values())) for n, w in wunsch.items()}
    return _Platz(oben, hoehe, rand, spitze, zwischen, fest, frei)


def _baustein(b, hoehe):
    if b["art"] == "symbol":
        klein = max(6, round(hoehe * b["groesse"]))
        bild = symbol(b["zeichen"], klein, b["variante"])
        feld = np.zeros((hoehe, bild.shape[1]), bool)
        oben = (hoehe - klein) // 2
        feld[oben:oben + klein] = bild
        return feld
    if b["art"] == "qr":
        return _qr(b, hoehe)
    if b["art"] == "strichcode":
        return _strichcode(b, hoehe)
    if b["art"] == "bild":
        return _bild(b, hoehe)
    if b["art"] == "linie":
        return np.ones((hoehe, 2), bool)
    return np.zeros((hoehe, spalten(b["mm"])), bool)  # Abstand


def schriftgroessen(etikett, breite_max=None, bezug=None):
    """Welche Schriftgröße jeder Textbaustein bekäme, als {Nummer: Größe in Zeilen}."""
    platz = _platz(etikett, breite_max)
    return {n: textgroesse(etikett["bausteine"][n], platz.hoehe, frei, (bezug or {}).get(n)) for n, frei in platz.frei.items()}


def zeichne(etikett, breite_max=None, bezug=None, groessen=None):
    """Zeichnet ein geprüftes Etikett (siehe etikett.py) ohne leeren Rand links und rechts.

    Mit breite_max (in Spalten) schrumpft der Text, bis alles hineinpasst. bezug und groessen sorgen
    dafür, dass die Etiketten einer Liste gleich aussehen: {Nummer des Bausteins: Bezugstexte je Zeile}
    und {Nummer: Schriftgröße}.
    """
    platz = _platz(etikett, breite_max)
    felder = [(b, platz.fest[n] if n in platz.fest else text(b, platz.hoehe, platz.frei[n], (bezug or {}).get(n), (groessen or {}).get(n)))
              for n, b in enumerate(etikett["bausteine"]) if n in platz.fest or n in platz.frei]
    breite = sum(f.shape[1] for _, f in felder) + platz.zwischen * (len(felder) - 1) + 2 * platz.rand + platz.spitze
    ganz = _rahmen(etikett["rahmen"], breite, ZEILEN, etikett["negativ"])
    x = platz.rand
    for baustein, feld in felder:
        ziel = ganz[platz.oben:platz.oben + platz.hoehe, x:x + feld.shape[1]]
        if etikett["negativ"] and baustein["art"] in ("qr", "strichcode"):
            ganz[:, x:x + feld.shape[1]] = False  # Codes brauchen Schwarz auf Weiß
            ziel |= feld
        elif etikett["negativ"]:
            ziel &= ~feld
        else:
            ziel |= feld
        x += feld.shape[1] + platz.zwischen
    return ganz
