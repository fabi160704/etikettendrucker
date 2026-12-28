"""Symbole für Etiketten: welche es gibt, wie sie auf Deutsch heißen und in welcher Schrift sie stehen.

Die deutschen Namen kommen aus den Unicode-Daten (CLDR), die Zeichnungen aus den einfarbigen
Schriften Noto Emoji und Symbola.
"""

import functools
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

from fontTools.ttLib import TTFont

_NAMEN = Path("/usr/share/unicode/cldr/common/annotations/de.xml")
SCHRIFTEN = ("Noto Emoji", "Symbola", "Noto Sans Symbols 2", "DejaVu Sans")
_FARBZEICHEN = "\ufe0f"  # bittet um die bunte Fassung, beim Drucken ohne Bedeutung

# Was beim Öffnen der Auswahl oben steht
GRUPPEN = {
    "Haus": "🏠🚪🔑🔒🛏🛋🚿🛁🚽🧻🧹🧺🧽🧴🗑♻🪴🕯💡🖼",
    "Werkstatt": "🔧🔨🪛🪚🔩🧰🪜🧲⚙🔗✂📏📐🎨🖌🪣🧱🪵⛏🛠",
    "Technik": "🔌🔋💻🖥⌨🖱🖨📱📷🎧🎤🎮📡💾💿📺📻🛜⏻⚡",
    "Küche": "🍴🔪🍳🥄🍽☕🍵🍺🍷🧂🌶🍞🧀🥚🥛🍎🥕🥫🍪🧊",
    "Büro": "📁📂📎📌✏🖊📓📚✉📦🏷📅🗂🗃🗄🧾💶💳🎓📖",
    "Draußen": "🚗🚲🔥❄☀🌧🌱🌳🌻🎒⛺🏕🥾⛷🏊⚽🐱🐶🐦🐟",
    "Gesundheit": "💊🩹🩺🌡🦷🧼🪥💉❤🧪👓🧤🧦👕👖👟👶🧸🎂🎁",
    "Zeichen": "←→↑↓↔⬅➡⬆⬇✓✗★☆♥●■▲⚠⛔☢☣⚕♀♂",
}


@functools.cache
def datei(schrift):
    """Wo eine Schrift auf diesem Rechner liegt, oder None. fontconfig kennt den Ort bei jeder Distribution."""
    try:
        lauf = subprocess.run(["fc-list", "-f", "%{style}\t%{file}\n", schrift], capture_output=True, text=True, timeout=20)
    except OSError:
        return None
    funde = sorted((("Regular" not in stil.split(","), pfad) for stil, _, pfad in (z.partition("\t") for z in lauf.stdout.splitlines())))
    return funde[0][1] if funde else None


@functools.cache
def _zeichen(schrift):
    pfad = datei(schrift)
    if not pfad:
        return frozenset()
    with TTFont(pfad, lazy=True, fontNumber=0) as offen:
        return frozenset(offen.getBestCmap())


def schriften(zeichen):
    """Alle Schriften, die das Zeichen einfarbig zeichnen können, die beste zuerst."""
    noetig = [ord(z) for z in zeichen if z != _FARBZEICHEN]
    return [s for s in SCHRIFTEN if noetig and all(n in _zeichen(s) for n in noetig)]


@functools.cache
def _verzeichnis():
    """Zeichen -> (Name, Suchwörter)"""
    if not _NAMEN.exists():
        return {}
    namen, woerter = {}, {}
    for eintrag in ET.parse(_NAMEN).getroot().iter("annotation"):
        zeichen, text = eintrag.get("cp"), eintrag.text or ""
        if len(zeichen) > 1:
            continue  # Hautfarben, Flaggen und Zusammengesetztes gibt es einfarbig nicht
        if eintrag.get("type") == "tts":
            namen[zeichen] = text
        else:
            woerter[zeichen] = [w.strip() for w in text.split("|")]
    return {z: (n, woerter.get(z, [])) for z, n in namen.items() if schriften(z)}


def name(zeichen):
    return _verzeichnis().get(zeichen.replace(_FARBZEICHEN, ""), (zeichen, []))[0]


def suche(anfrage, hoechstens=60):
    """Findet Symbole nach deutschem Namen. Treffer im Namen stehen vor Treffern in den Suchwörtern."""
    teile = anfrage.casefold().split()
    if not teile:
        return []
    treffer = []
    for zeichen, (bezeichnung, woerter) in _verzeichnis().items():
        n, alle = bezeichnung.casefold(), " ".join([bezeichnung, *woerter]).casefold()
        if all(t in alle for t in teile):
            ganz = " ".join(teile)
            rang = 0 if n == ganz else 1 if n.startswith(ganz) else 2 if ganz in n else 3
            treffer.append((rang, len(n), zeichen, bezeichnung))
    return [{"zeichen": z, "name": n} for _, _, z, n in sorted(treffer)[:hoechstens]]


def auswahl():
    return [
        {"gruppe": gruppe, "symbole": [{"zeichen": z, "name": name(z)} for z in reihe if schriften(z)]}
        for gruppe, reihe in GRUPPEN.items()
    ]
