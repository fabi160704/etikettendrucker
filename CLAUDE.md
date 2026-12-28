# Etiketten drucken

So druckst du Etiketten auf dem LetraTag 200B, wenn dich jemand darum bittet. Alle Befehle laufen in diesem Ordner. Die Bedienung für Menschen steht in der README, die Sprache des Druckers in PROTOKOLL.md. Persönliche Ergänzungen stehen in CLAUDE.local.md, die nicht mit ins Repo geht.

## Ablauf

1. Male die Etiketten zuerst als Bild und sieh es dir mit Read an: `./etikett vorschau ... -o <Scratchpad>/etiketten.png`. Das geht in der Sandbox und nennt Anzahl, Bandlänge und Druckzeit.
2. Ist der Druck beauftragt, druckst du. Sonst zeigst du das Bild, nennst Anzahl und Zentimeter und fragst einmal. Warnt die Vorschau, dass das Band nicht reicht, teilst du die Liste oder bittest vorher um eine neue Kassette.
3. Drucke mit `./etikett drucken ... --herkunft Claude --warten`, und zwar außerhalb der Sandbox, denn dort liegt Bluetooth. Lange Listen startest du ohne `--warten` und fragst mit `./etikett status` nach.
4. Bei mehr als 20 Etiketten druckst du zuerst eins davon und fragst, ob es gut aussieht. Der Drucker meldet auch dann "fertig", wenn die Kassette fehlt.

`drucken --warten` endet mit 0, wenn alles gedruckt ist, mit 1 nach einem Abbruch oder bei falschen Angaben und mit 2, wenn am Drucker jemand gebraucht wird (abschneiden, Band wechseln, nachsehen, beim Auftrag davor entscheiden) oder der Server unterwegs ausging. Bei "unklar" entscheidet der Mensch, ob noch einmal gedruckt wird, denn das Etikett kann schon da sein. Ist der Drucker aus, wartet der Auftrag zehn Minuten. Bitte dann darum, den Knopf am Gerät zu drücken.

## Schnell

```bash
./etikett drucken "Dim{01..02}"
./etikett drucken "Fach {A..C}{1..4}" --rahmen rund
./etikett drucken "INV-{0001..0020}" --strichcode "INV-{0001..0020}"
./etikett drucken Zählerschrank --untertitel "UG links" --symbol ⚡
./etikett drucken --liste teile.csv --vorlagentext "{Name}\n{Raum}" --symbol 📦
./etikett drucken --liste teile.csv --vorlage Kiste
./etikett symbole schraube
```

Diese Platzhalter gehen überall, wo Text steht, auch in Strichcodes, QR-Codes und JSON:

- `{1..12}` und `{A..F}` machen aus einem Etikett eine Reihe. Zwei Reihen in einem Text ergeben alle Kombinationen. Steht dieselbe Reihe noch einmal im Strichcode oder QR-Code, läuft sie dort mit. Der Untertitel gehört zum Text.
- `{nr}` zählt die Etiketten durch, `{nr:3}` mit führenden Nullen, `{datum}` ist heute. Hat die Liste eine Spalte Nr oder Datum, gilt die Spalte.
- `|` beginnt eine neue Zeile, im Befehl und in Listen.

`--liste` liest Text (je Zeile ein Etikett) oder eine Tabelle mit Semikolon, Tab oder Komma. `{Name}` holt die Spalte Name, `{2}` die zweite Spalte (Anzahl zählt nicht mit), `{*}` die ganze Zeile. Die erste Zeile gilt als Kopf, wenn ein Platzhalter oder `Anzahl` darin vorkommt, sonst wird sie mitgedruckt. `Anzahl` bestimmt die Kopien. Vorlagen entstehen auf der Webseite, `./etikett vorlagen` listet sie auf.

## Alles: --json

`--json DATEI` oder `--json -` nimmt ein Etikett, eine Liste von Etiketten oder eine ganze Anfrage. Jedes Etikett ist ein Text, eine Kurzform oder eine Reihe von Bausteinen. Unbekannte Felder und falsche Werte beantwortet das Programm mit einer Meldung, die sagt, was es gibt.

```json
[
  "Salz",
  {"text": "Zählerschrank", "untertitel": "UG links", "symbol": "⚡", "rahmen": "rund", "kopien": 2},
  {"rahmen": "eckig", "laenge_mm": 60, "bausteine": [
    {"art": "symbol", "zeichen": "🔌"},
    {"art": "text", "zeilen": [{"text": "F12"}]},
    {"art": "linie"},
    {"art": "text", "ausrichtung": "links", "zeilen": [{"text": "Herd", "anteil": 1.2}, {"text": "3 x 16 A", "fett": false}]}
  ]}
]
```

Kurzform: `text` (mit `\n` oder als Liste von Zeilen), `untertitel`, `symbol`, `bild` (Dateipfad), `qr`, `strichcode`, `ean`, dazu `schrift`, `fett`, `kursiv`, `unterstrichen`, `breite`, `groesse`.

Für jedes Etikett:

| Feld | Werte |
|---|---|
| `rahmen` | `ohne`, `eckig`, `dick`, `rund`, `doppelt`, `gestrichelt`, `balken`, `schild` |
| `negativ` | weiß auf schwarz |
| `laenge_mm` | fertige Länge von Schnitt zu Schnitt, sonst so lang wie nötig. Der Text schrumpft, bis er passt. Einzelne Etiketten unter 31 mm brauchen Schnittmarken (`--marken linie`) |
| `ausrichtung` | `links`, `mitte`, `rechts` bei fester Länge |
| `abstand_mm` | Luft zwischen den Bausteinen, Vorgabe 1.5 |
| `kopien` | 1 bis 200 |

Bausteine:

| `art` | Felder |
|---|---|
| `text` | `zeilen` (je `text`, `anteil` 0.3 bis 3, `fett`, `kursiv`, `unterstrichen`), `schrift`, `breite` 0.5 bis 2, `groesse` 0.2 bis 1, `ausrichtung` |
| `symbol` | `zeichen`, `groesse` 0.3 bis 1, `variante` für eine andere Zeichnung |
| `qr` | `inhalt`, bis etwa 50 Zeichen, im Rahmen nur 17. Ein aktuelles Handy liest sie |
| `strichcode` | `inhalt`, `typ` `code128` oder `ean`, `strich` 2 bis 6, `beschriftung` |
| `bild` | `daten` (Dateipfad), `modus` `schwelle` oder `raster`, `schwelle` 1 bis 99, `groesse`, `umkehren` |
| `linie`, `abstand` | `abstand` hat `mm` |

Eine Anfrage bündelt Etiketten mit den Angaben zum Druck: `{"etiketten": [...], "art": "streifen", "marken": "linie", "rand_mm": 2.5, "gleich": true, "pause": true, "titel": "Gewürze"}`. Statt `etiketten` geht `"liste": {"vorlage": {...}, "zeilen": [{"Name": "Säge", "Raum": "Keller"}]}`.

## Was gut aussieht

- Bedruckt werden 4,8 mm Höhe. Eine Zeile ist groß, zwei sind gut lesbar, drei nur bei kurzem Text.
- Titel und kleiner Untertitel lesen sich besser als zwei gleich große Zeilen.
- Listen druckt der Befehl als Streifen mit Schnittmarken und mit gleich großer Schrift, das spart je Etikett rund 1 cm Band.
- Rahmen kosten Schriftgröße. Für kleine Etiketten an Geräten passt `ohne` am besten.

## Am Code arbeiten

- Tests: `python3 -W ignore -m unittest discover -s tests`. `test_bluez.py` läuft außerhalb der Sandbox.
- Die Seite siehst du dir mit dem Probedrucker an: `python3 -m etiketten --probe --port 8776`, mit `ETIKETTEN_DATEN` auf einem Ordner in `/tmp`.
- Maße, die am echten Gerät anders sind, kommen in `~/.config/etikettendrucker/masse.json` und nach PROTOKOLL.md.
- Nach einer Änderung startet der Befehl den Server beim nächsten Druck neu, sobald nichts mehr offen ist.
