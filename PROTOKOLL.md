# Protokoll des LetraTag 200B

DYMO hat nie veröffentlicht, wie der Drucker funkt. Diese Beschreibung fasst zusammen, was andere aus der Handy-App gelesen und am Gerät gemessen haben. Der Code hier ist neu geschrieben, übernommen sind nur die Fakten.

## Quellen

| Quelle | Was daraus stammt |
|---|---|
| [ysfchn/dymo-bluetooth](https://github.com/ysfchn/dymo-bluetooth) | erste Beschreibung von Paketen, Befehlen und Rückmeldungen, viele Berichte von echten Geräten |
| [renaudallard/homeassistant_letratag](https://github.com/renaudallard/homeassistant_letratag) | Auswertung der App LetraTag Connect 2.1.0, gemessene Druckzeiten |
| [VikingOwl91/letratag-linux](https://github.com/VikingOwl91/letratag-linux) | Druck unter Linux, vermessenes Etikett, Paketgrößen |
| [thermal-label/letratag](https://github.com/thermal-label/letratag) | verschluckte Kurzaufträge, Mitschnitt der Funksignale |
| [andymantell/dymo-letratag-200B](https://github.com/andymantell/dymo-letratag-200B) | welche Zeilen wirklich drucken |
| [simonebortolin/Letra200bSharp](https://github.com/simonebortolin/Letra200bSharp) | unabhängige Messung der Spalten je Millimeter |
| [toolicious/labler, Meldung 19](https://github.com/toolicious/labler/issues/19) | dritte Messung, echte Fehlermeldungen |
| Datenblatt und Bedienungsanleitung von DYMO | Druckgeschwindigkeit, Bandlängen, Abschaltzeit |

## Verbindung

Bluetooth LE ohne Koppeln. Der Name beginnt mit "Letratag", danach folgt manchmal die Adresse. Batterie, Kassette und Klappe verrät das Gerät nirgends, drei Leute haben danach gesucht.

| Kennung | Zweck |
|---|---|
| `be3dd650-2b3d-42f1-99c1-f0f749dd0678` | Dienst |
| `be3dd651-…` | Auftrag, der Rechner schreibt |
| `be3dd652-…` | Rückmeldung, der Drucker meldet sich, lesen geht auch |
| `be3dd653-…` | Kassettentyp, zum Drucken unnötig |

Reihenfolge: suchen, Suche beenden, verbinden, Dienste abwarten, Rückmeldungen bestellen, Auftrag schreiben, trennen. Bleibt die Verbindung offen, findet der nächste Lauf den Drucker nicht mehr.

## Pakete

Das erste Paket ist der Kopf mit neun Bytes: `FF F0 12 34`, die Länge des Inhalts (vier Bytes, das kleinste zuerst) und die Summe der acht Bytes davor.

Danach kommt der Inhalt in Stücken von höchstens 241 Bytes, jedes mit einer laufenden Nummer davor. Die Nummer 27 fällt aus, weil sie das Steuerzeichen ESC ist. An das letzte Stück hängt der Rechner `12 34`. Bis zu 500 Bytes je Stück sind erlaubt, belegt ist ein Druck unter Linux mit 241.

Der Inhalt besteht aus fünf Befehlen:

| Bytes | Bedeutung |
|---|---|
| `1B 73 9A 02 00 00` | Beginn |
| `1B 44 01 02` + Breite + Höhe 32 + Bild | Bild, Breite und Höhe mit je vier Bytes. Statt `01` geht auch `81` |
| `1B 45` | Band vorschieben |
| `1B 41` | Rückmeldung erbeten |
| `1B 51` | Ende |

Den Befehl für Kopien (`1B 23`) beachtet das Gerät nicht.

## Bild

Je Spalte vier Bytes, die Spalten in Druckrichtung von links nach rechts. Zeile y (0 ist oben) steckt in Byte 3 minus y/8, Bit 7 minus y mod 8. Die Zeilen 0 und 31 erreichen das Band nicht, es bleiben 30.

Beispiel mit drei Spalten, nur der Punkt oben links ist schwarz:

```
FF F0 12 34 24 00 00 00 59
00 1B 73 9A 02 00 00 1B 44 01 02 03 00 00 00 20 00 00 00 00 00 00 40 00 00 00 00 00 00 00 00 1B 45 1B 41 1B 51 12 34
```

## Rückmeldung

`1B 52` und ein Code, einmal nach dem Drucken. Was vor dem letzten Paket kommt, gehört noch zum Auftrag davor. Ein "fertig" vor der halben erwarteten Zeit zählt ebenfalls nicht, dann fragt das Programm nach.

| Code | Bedeutung | Am Gerät gesehen |
|---|---|---|
| 0 | fertig, auch ohne Kassette oder mit offener Klappe | ja |
| 1 | druckt, für die App ebenfalls ein Erfolg | ja |
| 2 | abgelehnt, meist ist das Band zu Ende | ja |
| 3 | fertig, Batterien schwach | nein |
| 4 | am Gerät abgebrochen | ja |
| 5 | verworfen, bei sehr kurzen Aufträgen jeder zweite | ja |
| 6 bis 9 | Batterien zu schwach, keine Kassette, Klappe offen, Messer klemmt | nein |

## Maße

| Größe | Wert | Woher |
|---|---|---|
| Abstand der Zeilen | 0,159 mm (160 dpi), 30 Zeilen sind 4,76 mm | zwei Messungen mit 4,65 bis 4,75 mm |
| Spalten je Millimeter | 12,4 (rund 315 dpi), am eigenen Gerät 12,79 | drei Messungen anderer zwischen 12,4 und 12,6, dazu die eigene |
| Leerband je Auftrag | 9 mm davor, 9 mm danach | eine Messung anderer und die eigene, dazu passen die Druckzeiten von drei Geräten |
| Druckzeit | (Länge + 18 mm) / 7 mm je Sekunde | trifft vier gemessene Zeiten auf 0,6 s genau |
| kürzester Auftrag | 150 Spalten | so kurz hat es sicher geklappt, unter 30 wird es unzuverlässig |
| längster Auftrag | 8186 Spalten, 66 cm | Grenze der Handy-App, das längste bekannte Etikett hatte 2000 |

Die 200 dpi aus dem Datenblatt passen zu keiner Messung.

## Am eigenen Gerät gesehen

Ausgelesen und gemessen am 2026-12-28, Modell LT200B, Firmware RUTEP20220628:

- Name "Letratag" mit angehängter Adresse, Dienst `be3dd650` im Funksignal, keine Herstellerdaten. Gefunden nach 0,4 s, verbunden nach weiteren 1,7 s, ohne Koppeln.
- `be3dd651` kann nur Schreiben mit Bestätigung, `be3dd652` Lesen und Melden. Ausgehandelt sind Pakete bis 497 Bytes.
- Gleich nach dem Bestellen der Rückmeldungen kommt einmal `1B 52 00`, obwohl nichts gedruckt wurde.
- Ein Auftrag mit 1748 Spalten ging in 31 Paketen und 2,4 s hinüber. Die einzige Rückmeldung danach war `1B 52 00` nach 22,5 s, erwartet waren 22,7 s.
- Der Streifen war vollständig und richtig herum. Die übersprungene Nummer 27 stimmt also.
- 1488 Spalten waren 116,3 mm lang, das sind 12,79 Spalten je Millimeter. Gemessen an zwei Fotos mit einem Maßstab daneben, über alle 121 Striche, mit 12,80 und 12,78 im Ergebnis. Die Teilung ist über die ganze Länge gleich.
- Die oberste Druckzeile liegt 4,4 mm unter dem Bandrand, darunter bleiben 2,9 mm. Der Druck sitzt damit 0,7 mm unter der Mitte.
- Der zweite Druck, zwei Etiketten als Streifen mit diesen Werten, war 23,7 und 24,5 mm lang (Soll 23,6 und 24,4). Vorn blieben 9,2 mm leer, hinten 9,1 mm. Gemessen an einem Foto mit angelegtem Maßstab.
- QR-Codes mit einer Zeile und zwei Spalten je Punkt liest ein aktuelles Android-Handy in allen vier geprüften Stufen: Fassung 1 mit Fehlerkorrektur M, 2 mit Q, 3 mit H und 3 mit L bei 52 Zeichen.
- Zeile 0 druckt nicht, Zeile 1 und 30 drucken. Zeile 31 lag auf den Fotos unter dem Lineal.

## Was noch offen ist

- Was der Drucker bei sehr langen Serien macht. Zu Hitze oder Batterieverbrauch gibt es keine Angaben.
