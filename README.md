# Etikettendrucker

Webseite und Befehl für den DYMO LetraTag 200B unter Linux. Der Hersteller sieht für diesen Drucker nur die Handy-App vor. Hiermit gestaltest du Etiketten am Rechner, druckst ganze Listen auf einmal und kannst eine KI wie Claude Code drucken lassen.

![Die Webseite: oben liegen die Etiketten maßstäblich auf einer Schneidematte, darunter der Editor](docs/seite.jpg)

In English: a web page and command line tool for the DYMO LetraTag 200B label printer on Linux. It talks to the printer over BlueZ, no phone app needed. You can design labels with your installed fonts, symbols, images, barcodes and QR codes, print whole lists from text or CSV, and let an AI agent print through a documented command. Interface and documentation are in German. The Bluetooth protocol, with sources and my own measurements, is described in [PROTOKOLL.md](PROTOKOLL.md). Tested with one printer on Fedora 45.

## Was es kann

- Text in allen installierten Schriften, dazu 1759 Symbole mit deutscher Suche, Rahmen, eigene Bilder, Strichcodes und QR-Codes
- Listen: `Kiste {1..12}` ergibt zwölf Etiketten, eine Tabelle füllt Platzhalter wie `{Name}`
- Streifen mit Schnittmarken. Das spart je Etikett rund 1 cm Band
- eine Vorschau, die jeden Druckpunkt zeigt, in echten Millimetern
- eine Warteschlange, die einen Neustart übersteht, und ein Zähler für das restliche Band

![Zehn Musteretiketten](docs/muster.png)

## Stand

2026-12-28: Läuft auf Fedora 45 mit einem LetraTag 200B (Firmware RUTEP20220628). Längen, Serien und QR-Codes sind am Gerät geprüft, die ersten Etiketten trafen ihre Länge auf 0,1 mm. Andere Distributionen und sehr lange Listen sind noch nicht ausprobiert.

## Installieren

Auf Fedora:

```bash
sudo dnf install git bluez pango xdg-utils python3-gobject python3-cairo python3-numpy python3-pillow python3-fonttools python3-fastapi python3-uvicorn qrencode google-noto-emoji-fonts gdouros-symbola-fonts google-noto-sans-symbols-2-fonts cldr-emoji-annotation
git clone https://github.com/fabi160704/etikettendrucker.git
cd etikettendrucker
./etikett einrichten
```

Der letzte Befehl legt den Eintrag im Anwendungsmenü an und sagt, was noch fehlt.

Andere Distributionen brauchen dasselbe unter eigenen Paketnamen: BlueZ ab 5.62, PyGObject mit Pango und Cairo, die genannten Python-Pakete, qrencode, fontconfig, xdg-utils und die Schrift Noto Sans. Ohne die Schriften Noto Emoji (einfarbig) und Symbola gibt es weniger Symbole, ohne die Unicode-Daten unter `/usr/share/unicode/cldr` keine Symbolsuche. Entwickelt ist das Programm mit Python 3.15.

## Der erste Druck

1. Vier frische Alkali-Batterien einlegen. DYMO rät von Akkus ab, und eine schwache Zelle reicht für blassen Druck. Die Kassette muss einrasten, die Klappe zu sein.
2. Einschalten und den Knopf drei Sekunden halten. Der Drucker druckt dann seine Bluetooth-Adresse. Klappt das, sind Gerät, Band und Batterien in Ordnung.
3. "Etikettendrucker" im Anwendungsmenü öffnen, oben rechts auf "Drucker" und dann auf "Testdruck".
4. Ein Lineal neben den Streifen legen und vier Dinge ansehen:
   - Die aufgedruckten Zentimeter passen zum echten Lineal.
   - Rechts vom Lineal stehen zwei kurze Striche, einer oben und einer unten. Bei vier Strichen druckt das Gerät mehr Zeilen als gedacht.
   - Ganz am Ende steht ein schwarzer Balken. Fehlt er, kommen lange Aufträge nicht vollständig an.
   - Vor und nach dem Druck sind je rund 9 mm leer.

Passt die Länge nicht, legst du die Datei `~/.config/etikettendrucker/masse.json` an und trägst dort deine Werte ein, Zahlen mit Punkt statt Komma. Beim nächsten Öffnen übernimmt das Programm sie. Misst das aufgedruckte 12-cm-Lineal in echt 116,3 mm, ist `spalten_je_mm` der alte Wert mal 120 / 116,3. Bei meinem Gerät steht dort:

```json
{"spalten_je_mm": 12.79, "druck_oben_mm": 4.4}
```

Vorgegeben sind 12,4 Spalten je Millimeter, drei andere Besitzer haben 12,4 bis 12,6 gemessen. `druck_oben_mm` ist der Abstand vom oberen Bandrand bis zur ersten Linie und zählt nur für die Vorschau. Außerdem gibt es `vorlauf_mm` und `nachlauf_mm` für das leere Band.

## Benutzen

Die Webseite öffnest du im Anwendungsmenü oder mit `./etikett`, sie läuft unter <http://localhost:8775> und ist nur vom selben Rechner aus erreichbar. Ohne Gerät kannst du sie mit dem Probedrucker ausprobieren (oben rechts auf "Drucker").

`Kiste {1..12}` ergibt zwölf Etiketten, auch in einem Strichcode. `{datum}` setzt das heutige Datum ein, `{nr}` zählt durch.

Eine Liste gibst du unter "Ganze Liste" ein, je Zeile ein Etikett. `|` beginnt eine neue Zeile auf dem Etikett. Eine aus LibreOffice kopierte Tabelle füllt Platzhalter wie `{Name}`, wenn ihre erste Zeile die Spalten benennt. Eine Spalte `Anzahl` bestimmt die Kopien.

Im Terminal:

| Befehl | Was er macht |
|---|---|
| `./etikett drucken "Fach {A..C}{1..4}"` | druckt zwölf Etiketten als Streifen |
| `./etikett drucken Kiste --untertitel Keller --symbol 📦` | ein Etikett mit Symbol und zwei Zeilen |
| `./etikett drucken --liste teile.csv --vorlage Kiste` | füllt eine auf der Webseite gespeicherte Vorlage |
| `./etikett vorschau ... -o bild.png` | malt nur ein Bild |
| `./etikett status` | Drucker, Band und Warteschlange |
| `./etikett beenden` | schaltet den Server aus, er startet bei Bedarf von selbst wieder |
| `./etikett symbole müll` | sucht Symbole |
| `./etikett drucken --help` | alle Schalter |

## Drucken mit einer KI

[CLAUDE.md](CLAUDE.md) erklärt den Befehl so, dass Claude Code ohne weitere Hilfe druckt: erst als Bild ansehen, dann drucken, bei langen Listen zuerst ein Probeetikett. Dort steht auch das JSON-Format für beliebig gestaltete Etiketten. Andere Agenten können mit derselben Datei arbeiten.

## Was du über den Drucker wissen solltest

- Er bedruckt nur einen 4,8 mm hohen Streifen etwas unter der Mitte des 12-mm-Bands. Zwei Zeilen sind gut lesbar, drei gehen bei kurzem Text.
- Vor und nach jedem Auftrag schiebt er rund 9 mm leeres Band vor. Deshalb druckt die Seite Listen als Streifen mit Schnittmarken, die du mit der Schere trennst. Zwölf Etiketten "Kiste 1" bis "Kiste 12" brauchen so 35 statt 47 cm.
- Er meldet "fertig", auch wenn die Kassette fehlt oder die Klappe offen ist. Vor einer langen Liste lohnt sich ein einzelnes Etikett zur Probe.
- Nach fünf Minuten ohne Arbeit schaltet er sich aus. Ein Auftrag wartet dann bis zu zehn Minuten, bis du ihn wieder einschaltest.
- Geht der Rechner mitten in einer Liste aus, fragt die Seite beim nächsten Start, wie es weitergehen soll. Fertige Stücke druckt sie nicht noch einmal.
- Er kennt nur eine Verbindung. Die DYMO-App am Handy muss zu sein, und in den Bluetooth-Einstellungen des Desktops wird er nicht gekoppelt.
- QR-Codes werden höchstens 4,6 mm groß, mit Punkten von 0,16 mm. Ein aktuelles Handy liest sie aus etwa 10 cm, geprüft bis 52 Zeichen. Mit Rahmen passen nur 17 Zeichen.

## Was hier liegt

| Datei | Inhalt |
|---|---|
| `etikett` | der Befehl, startet bei Bedarf auch den Server |
| `etiketten/` | das Programm: `zeichnen.py` malt, `satz.py` baut Streifen, `protokoll.py` übersetzt in Bluetooth-Pakete, `drucker.py` verbindet, `druckerei.py` ist die Warteschlange, `web.py` der Server |
| `static/` | die Webseite |
| `tests/` | Tests, dazu der nachgebaute Bluetooth-Dienst `falsches_bluez.py` |
| `PROTOKOLL.md` | die Sprache des Druckers mit Quellen, Messungen und offenen Fragen |
| `CLAUDE.md` | wie eine KI druckt, mit dem vollen Format für Etiketten |

Vorlagen, Verlauf und Bandstand liegen in `~/.local/share/etikettendrucker/`, das Protokoll des Servers in `~/.local/state/etikettendrucker/server.log`.

## Tests

```bash
python3 -W ignore -m unittest discover -s tests
```

Sie arbeiten in einem temporären Ordner und ohne echtes Bluetooth. Zusätzlich brauchen sie python3-httpx, python3-dbus und das GStreamer-Element `zxing` (auf Fedora in gstreamer1-plugins-bad-free-extras), das die gedruckten Codes gegenliest.

## Dank und Rechtliches

Ohne die Vorarbeit anderer gäbe es das hier nicht, vor allem [ysfchn/dymo-bluetooth](https://github.com/ysfchn/dymo-bluetooth), [renaudallard/homeassistant_letratag](https://github.com/renaudallard/homeassistant_letratag) und [VikingOwl91/letratag-linux](https://github.com/VikingOwl91/letratag-linux). Alle Quellen stehen in [PROTOKOLL.md](PROTOKOLL.md).

Der Code steht unter der [MIT-Lizenz](LICENSE). DYMO und LetraTag sind Marken ihrer Inhaber, dieses Projekt gehört nicht zu DYMO.
