"""Prüft Zeichnen, Listen, Protokoll, Warteschlange und Webserver, alles ohne Drucker."""

import csv
import datetime as dt
import hashlib
import importlib.machinery
import importlib.util
import io
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unicodedata
import unittest
from pathlib import Path
from unittest import mock

import numpy as np
from PIL import Image

HIER = Path(__file__).resolve().parent
sys.path[:0] = [str(HIER.parent), str(HIER)]
_daten = tempfile.TemporaryDirectory()
os.environ["ETIKETTEN_DATEN"] = _daten.name + "/daten"
os.environ["ETIKETTEN_CONFIG"] = _daten.name + "/config"

from fastapi.testclient import TestClient  # noqa: E402

import leser  # noqa: E402
from etiketten import ablage, codes, drucker, druckerei, etikett, masse, protokoll, satz, symbole, testdruck, web, zeichnen  # noqa: E402
from etiketten.anfrage import aufbereiten, etiketten as aus_anfrage  # noqa: E402
from etiketten.druckerei import Druckerei  # noqa: E402
from etiketten.fehler import Fehler  # noqa: E402

pruefe = etikett.pruefe


def wie_gedruckt(raster, je_mm=32):
    """Das Etikett auf weißem Band in echten Proportionen, so wie eine Kamera es sähe."""
    breite, hoehe = round(raster.shape[1] / masse.SPALTEN_JE_MM * je_mm), round(masse.ZEILEN * masse.ZEILE_MM * je_mm)
    druck = Image.fromarray(np.where(raster, 0, 255).astype(np.uint8)).resize((breite, hoehe), Image.Resampling.BOX)
    band = Image.new("L", (breite + 6 * je_mm, 12 * je_mm), 255)
    band.paste(druck, (3 * je_mm, round(3.6 * je_mm)))
    return np.array(band)


class Protokoll(unittest.TestCase):
    """Vergleichswerte aus PROTOKOLL.md. Sie stammen nicht aus diesem Code."""

    leer = staticmethod(lambda n: np.zeros((30, n), bool))

    def test_kleiner_auftrag_byte_fuer_byte(self):
        bild = self.leer(3)
        bild[0, 0] = True
        kopf, paket = protokoll.auftrag(bild)
        self.assertEqual(kopf.hex(" "), "ff f0 12 34 24 00 00 00 59")
        self.assertEqual(paket.hex(" "), "00 1b 73 9a 02 00 00 1b 44 01 02 03 00 00 00 20 00 00 00 "
                                         "00 00 00 40 00 00 00 00 00 00 00 00 1b 45 1b 41 1b 51 12 34")

    def test_langer_auftrag_ueberspringt_27(self):
        pakete = protokoll.auftrag(self.leer(2000))
        self.assertEqual(hashlib.sha256(b"".join(pakete)).hexdigest(), "ae9d8b7aba6834bda4d5858300daf928de05034e6bbbb762eee474ec19f89f94")
        self.assertEqual([p[0] for p in pakete[1:]], [*range(27), *range(28, 35)])

    def test_letztes_paket_kann_fast_leer_sein(self):
        pakete = protokoll.auftrag(self.leer(1621))
        self.assertEqual((pakete[0].hex(), pakete[-1].hex()), ("fff012346c190000ba", "1c511234"))

    def test_zeilen_im_byte(self):
        for zeile, erwartet in ((0, "00000040"), (6, "00000001"), (7, "00008000"), (29, "02000000")):
            bild = self.leer(1)
            bild[zeile] = True
            self.assertEqual(protokoll.verpacke(bild).hex(), erwartet)
        self.assertEqual(protokoll.verpacke(~self.leer(1)).hex(), "feffff7f")

    def test_laengster_auftrag_passt_auch_in_kleine_pakete(self):
        self.assertEqual(len(protokoll.auftrag(self.leer(masse.SPALTEN_MAX))), 137)
        with self.assertRaises(ValueError):
            protokoll.auftrag(self.leer(masse.SPALTEN_MAX), 58)

    def test_druckdauer_wie_gemessen(self):
        for spalten, gemessen in ((150, 4.3), (400, 7.24), (1364, 18.19), (2000, 25)):
            self.assertAlmostEqual(masse.druckdauer(spalten), gemessen, delta=0.7)


class Codes(unittest.TestCase):
    def gelesen(self, etikett_, breite_max=None):
        return leser.lies(wie_gedruckt(zeichnen.zeichne(pruefe(etikett_), breite_max)))

    def test_strichcodes_auf_dem_band(self):
        for inhalt in ("KISTE-0007", "12345678", "a1b2c3", "Fach 12/3", "0815", "7"):
            self.assertEqual(self.gelesen({"strichcode": inhalt}), ("Code128", inhalt))
        self.assertEqual(self.gelesen({"ean": "400638133393"}), ("EAN-13", "4006381333931"))
        self.assertEqual(self.gelesen({"ean": "96385074"}), ("EAN-8", "96385074"))

    def test_strichcode_neben_text_im_rahmen_und_negativ(self):
        self.assertEqual(self.gelesen({"text": "Bohrer", "strichcode": "INV-0042", "rahmen": "eckig"})[1], "INV-0042")
        self.assertEqual(self.gelesen({"text": "Bohrer", "strichcode": "INV-0042", "negativ": True})[1], "INV-0042")

    def test_qr_codes_auf_dem_band(self):
        for inhalt in ("https://example.org/k7", "Größe: Ü 40", "x" * 53):
            self.assertEqual(self.gelesen({"qr": inhalt}), ("QRCode", inhalt))
        self.assertEqual(self.gelesen({"text": "Anleitung", "qr": "HTTPS://EXAMPLE.ORG", "symbol": "📖"})[1], "HTTPS://EXAMPLE.ORG")

    def test_grenzen(self):
        for falsch in ({"qr": "x" * 54}, {"strichcode": "Größe"}, {"ean": "4006381333932"}, {"ean": "12"}, {"strichcode": "INV", "rahmen": "schild", "text": "x", "qr": "zu viel fuer den Rahmen hier"}):
            with self.subTest(falsch), self.assertRaises(Fehler):
                zeichnen.zeichne(pruefe(falsch))

    def test_qr_im_rahmen_nennt_die_richtige_grenze(self):
        zeichnen.zeichne(pruefe({"qr": "x" * 17, "rahmen": "rund"}))
        for inhalt, rahmen, hinweis in (("x" * 18, "rund", "nur 17"), ("x" * 54, "ohne", "Etwa 50"), ("x", "doppelt", "kein Platz")):
            with self.assertRaisesRegex(Fehler, hinweis):
                zeichnen.zeichne(pruefe({"qr": inhalt, "rahmen": rahmen}))

    def test_ziffern_kompakt(self):
        self.assertLess(len(codes.code128("12345678")), len(codes.code128("ABCDEFGH")))


class Zeichnen(unittest.TestCase):
    def test_alles_kombiniert(self):
        bausteine = [{"art": "symbol", "zeichen": "🔧"}, {"art": "text", "text": "Ägypten\nqgjy"}, {"art": "linie"}, {"art": "abstand", "mm": 2}]
        for rahmen in zeichnen.RAHMEN:
            for negativ in (False, True):
                bild = zeichnen.zeichne(pruefe({"bausteine": bausteine, "rahmen": rahmen, "negativ": negativ}))
                self.assertEqual((bild.shape[0], bild.dtype), (30, bool))
                self.assertTrue(0.03 < bild.mean() < 0.97)

    def test_text_wird_nie_abgeschnitten(self):
        for schrift in ("Noto Sans", "Comfortaa", "Z003", "Source Code Pro", "DejaVu Sans"):
            for inhalt in ("ÄÖÜ", "gjpqy", "Ångström (ß)", "A\nÄg", "eins\nzwei\ndrei"):
                for hoehe in (30, 26, 24):
                    b = pruefe({"text": inhalt, "schrift": schrift})["bausteine"][0]
                    groesse = zeichnen.textgroesse(b, hoehe)
                    ganz = zeichnen.text(b, hoehe)
                    luft = zeichnen.text(b, hoehe + 20, groesse=groesse)  # dieselbe Größe mit viel Platz
                    self.assertEqual(ganz.sum(), luft.sum(), (schrift, inhalt, hoehe))

    def test_schrift_nutzt_die_hoehe(self):
        self.assertGreaterEqual(zeichnen.zeichne(pruefe("Haus")).any(axis=1).sum(), 28)

    def test_schmal_und_kleiner(self):
        lang = "Ein ziemlich langer Text"
        frei = zeichnen.zeichne(pruefe(lang)).shape[1]
        eng = zeichnen.zeichne(pruefe(lang), masse.spalten(40)).shape[1]
        self.assertGreater(frei, masse.spalten(40))
        self.assertTrue(masse.spalten(30) < eng <= masse.spalten(40))
        self.assertLess(zeichnen.zeichne(pruefe({"text": lang, "breite": 0.7})).shape[1], frei * 0.75)
        with self.assertRaisesRegex(Fehler, "passt"):
            zeichnen.zeichne(pruefe(lang * 5), masse.spalten(30))

    def test_sehr_langes_etikett(self):
        """Über 4000 Spalten wird in Kacheln gemalt, an den Nahtstellen darf nichts fehlen."""
        stueck = "Hagebuttenmarmelade "
        lang = zeichnen.zeichne(pruefe({"text": stueck * 20, "rahmen": "rund"}))
        self.assertGreater(lang.shape[1], 5000)
        self.assertTrue(lang[0, 200:-200].all() and lang[-1, 200:-200].all(), "Der Rahmen läuft durch")
        self.assertAlmostEqual(lang[3:27, 200:4200].mean(), lang[3:27, 1500:5500].mean(), delta=0.01)

    def test_leeres_etikett(self):
        for leer in ("", "   ", {"bausteine": []}, {"text": ["", " "]}):
            with self.subTest(leer), self.assertRaisesRegex(Fehler, "leer"):
                zeichnen.zeichne(pruefe(leer))

    def test_bilder(self):
        datei = Path(_daten.name) / "pfeil.png"
        bild = Image.new("RGBA", (400, 200), (0, 0, 0, 0))
        bild.paste((0, 0, 0, 255), (100, 50, 300, 150))
        bild.save(datei)
        raster = zeichnen.zeichne(pruefe({"bild": str(datei)}))
        self.assertTrue(raster.all(), "Das Motiv füllt nach dem Beschneiden die ganze Höhe")
        self.assertAlmostEqual(raster.shape[1] / (30 * masse.STRECKUNG), 2, delta=0.05)
        for falsch in ("gibtesnicht.png", __file__, "data:image/png;base64,quatsch"):
            with self.subTest(falsch), self.assertRaises(Fehler):
                zeichnen.zeichne(pruefe({"bild": falsch}))

    def test_symbole(self):
        self.assertEqual(symbole.suche("Schraubenschlüssel")[0]["zeichen"], "🔧")
        self.assertTrue(all(symbole.schriften(z) for reihe in symbole.GRUPPEN.values() for z in reihe))
        for zeichen in ("→", "—", "🔧", "❄️"):
            bild = zeichnen.symbol(zeichen, 30)
            self.assertTrue(bild.any() and bild.shape[1] < 100, zeichen)


class Beschreibung(unittest.TestCase):
    def test_kurzformen(self):
        kurz = pruefe({"text": "Kiste", "untertitel": "Keller", "symbol": "📦", "qr": "x", "rahmen": "rund", "fett": False})
        self.assertEqual([b["art"] for b in kurz["bausteine"]], ["symbol", "text", "qr"])
        self.assertEqual([(z["text"], z["anteil"], z["fett"]) for z in kurz["bausteine"][1]["zeilen"]], [("Kiste", 1.0, False), ("Keller", 0.62, False)])
        self.assertEqual(pruefe(kurz), kurz, "Eine vollständige Beschreibung bleibt, wie sie ist")
        self.assertEqual(pruefe(json.loads(json.dumps(kurz))), kurz)
        self.assertEqual(pruefe("A\nB")["bausteine"][0]["zeilen"][1]["text"], "B")

    def test_fehler_sagen_was_geht(self):
        for falsch, hinweis in (({"txt": "x"}, "txt.*text"), ({"text": "x", "rahmen": "oval"}, "rahmen.*rund"), ({"text": "x", "laenge_mm": 2}, "zwischen 5 und 640"),
                                ({"text": "x", "laenge_mm": "lang"}, "Zahl"), ({"bausteine": [{"art": "foto"}]}, "art.*text"), ({"bausteine": "x"}, "Liste"),
                                ({"text": "x", "negativ": "vielleicht"}, "ja oder nein"), ([1], "Text oder ein Objekt"), ({"text": "1\n2\n3\n4\n5\n6\n7"}, "sechs"), (None, "Objekt"), (True, "Objekt")):
            with self.subTest(falsch), self.assertRaisesRegex(Fehler, hinweis):
                pruefe(falsch)

    def test_platzhalter(self):
        e = pruefe({"text": "{Name} {nr:3}", "untertitel": "{raum} am {datum}", "qr": "INV-{2}"})
        self.assertEqual(etikett.platzhalter(e), ["Name", "raum", "2"])
        voll = etikett.nummeriere(etikett.fuelle(e, {"Name": "Säge", "Raum": "Keller"}), 7, dt.date(2026, 12, 28))
        self.assertEqual([z["text"] for z in voll["bausteine"][0]["zeilen"]], ["Säge 007", "Keller am 28.12.2026"])
        self.assertEqual(voll["bausteine"][1]["inhalt"], "INV-Keller")
        with self.assertRaisesRegex(Fehler, "Name.*Spalte"):
            etikett.fuelle(e, {"Titel": "x"})


def inhalte(anfrage):
    """Je Etikett alle Textzeilen und Codeinhalte."""
    return [[z["text"] for b in e["bausteine"] if b["art"] == "text" for z in b["zeilen"]] + [b["inhalt"] for b in e["bausteine"] if "inhalt" in b]
            for e in aus_anfrage(anfrage)]


class Listen(unittest.TestCase):
    def texte(self, vorlage, text):
        return inhalte({"liste": {"vorlage": vorlage, "text": text}})

    def test_einfache_zeilen(self):
        self.assertEqual(self.texte({"text": "x"}, "Salz\n\nPfeffer | grob\r\nZucker, braun"), [["Salz"], ["Pfeffer", "grob"], ["Zucker, braun"]])

    def test_dezimalkomma_ist_keine_tabelle(self):
        for zeilen in (["1,5 mm²", "2,5 mm²", "4,0 mm²"], ["Spax 3,5x40", "Spax 4,0x50"], ["Kabel 1,5 mm²", "Kabel 10 mm²"]):
            self.assertEqual(self.texte({"text": "x"}, "\n".join(zeilen)), [[z] for z in zeilen])

    def test_reihen(self):
        self.assertEqual(self.texte({"text": "x"}, "Kiste {08..11}"), [["Kiste 08"], ["Kiste 09"], ["Kiste 10"], ["Kiste 11"]])
        self.assertEqual(inhalte({"etiketten": ["{A..B}{1..2}", "T{3..1}"]}), [["A1"], ["A2"], ["B1"], ["B2"], ["T3"], ["T2"], ["T1"]])
        for falsch in ("{1..5000}", "{1..100}{1..100}", "{1..B}"):
            with self.subTest(falsch), self.assertRaises(Fehler):
                inhalte({"etiketten": [falsch]})

    def test_reihe_laeuft_im_strichcode_mit(self):
        self.assertEqual(inhalte({"etiketten": [{"text": "Kiste {1..2}", "strichcode": "K-{1..2}"}]}), [["Kiste 1", "K-1"], ["Kiste 2", "K-2"]])
        self.assertEqual(len(inhalte({"etiketten": [{"text": "Regal {1..3} Fach {1..3}"}]})), 9, "in einem Text sind es alle Kombinationen")
        self.assertEqual(len(inhalte({"etiketten": [{"text": "Kiste {1..2}", "qr": "K-{A..C}"}]})), 6)

    def test_nummer_und_datum(self):
        heute = dt.date.today().strftime("%d.%m.%Y")
        self.assertEqual(inhalte({"etiketten": ["Salz", {"text": "Suppe {nr:3}", "untertitel": "{datum}"}]}), [["Salz"], ["Suppe 002", heute]])
        self.assertEqual(self.texte({"text": "Nr. {nr:3}"}, "a\nb"), [["Nr. 001"], ["Nr. 002"]])
        self.assertEqual(self.texte({"text": "Kiste", "untertitel": "{datum}"}, "a\nb"), [["a", heute], ["b", heute]])
        self.assertEqual(self.texte({"qr": "INV-{nr:3}"}, "a\nb"), [["INV-001"], ["INV-002"]])

    def test_tabellen(self):
        for trenner in ";\t":
            text = "Name;Raum;Anzahl\nSäge;Keller;2\nBohrer;;\nNagel;Flur;0\nZange;Flur".replace(";", trenner)
            alle = aus_anfrage({"liste": {"vorlage": {"text": "{Name}\n{Raum}"}, "text": text}})
            self.assertEqual([(e["bausteine"][0]["zeilen"][0]["text"], e["kopien"]) for e in alle], [("Säge", 2), ("Bohrer", 1), ("Zange", 1)])
        self.assertEqual(self.texte({"text": "{1} aus {2}"}, "Säge\tKeller\nBohrer\tFlur"), [["Säge aus Keller"], ["Bohrer aus Flur"]])
        self.assertEqual(self.texte({"text": "{Name}"}, "\ufeffName,Raum\nSäge,Keller"), [["Säge"]])
        self.assertEqual(self.texte({"text": "x"}, "Säge;Keller\nBohrer;Flur"), [["Säge", "Keller"], ["Bohrer", "Flur"]])
        self.assertEqual(self.texte({"text": "x"}, "Säge,Keller\nBohrer,Flur"), [["Säge", "Keller"], ["Bohrer", "Flur"]])
        self.assertEqual(self.texte({"text": "{Name}"}, "Name\nSäge, klein\nBohrer"), [["Säge, klein"], ["Bohrer"]])

    def test_spalten_nr_datum_und_menge(self):
        """Eine Spalte der Liste geht vor der laufenden Nummer und dem heutigen Datum."""
        self.assertEqual(self.texte({"text": "{Name}\n{Datum}"}, "Name;Datum\nMarmelade;12.08.2026"), [["Marmelade", "12.08.2026"]])
        self.assertEqual(self.texte({"text": "{nr} {datum}"}, "Nr;Datum\n12;morgen\n14;bald"), [["12 morgen"], ["14 bald"]])
        self.assertEqual(self.texte({"text": "{nr:03}"}, "a\nb"), [["001"], ["002"]])
        self.assertEqual(self.texte({"text": "{*}"}, "Schrauben;50;Stück\nNägel;20;Stück"), [["Schrauben", "50", "Stück"], ["Nägel", "20", "Stück"]])
        self.assertEqual(self.texte({"text": "{Zutat}\n{Menge}"}, "Zutat;Menge\nMehl;500 g"), [["Mehl", "500 g"]])

    def test_ungleiche_tabellen(self):
        self.assertEqual(self.texte({"text": "x"}, "Name;Anzahl\nSäge;2\nBohrer"), [["Säge"], ["Bohrer"]])
        self.assertEqual(self.texte({"text": "{Name}"}, "Name;Raum\nSäge;Keller\nBohrer"), [["Säge"], ["Bohrer"]])
        self.assertEqual(self.texte({"text": "{Name}\n{2}\n{3}"}, "Name;Maß;Maß\nBrett;200;30"), [["Brett", "200", "30"]])
        self.assertEqual(self.texte({"text": "{1}\n{2}"}, "F12,16 A\nF13,10 A"), [["F12", "16 A"], ["F13", "10 A"]])
        self.assertEqual(self.texte({"text": "{1}\n{2}"}, "Herd,Küche"), [["Herd", "Küche"]])
        self.assertEqual(inhalte({"liste": {"vorlage": {"text": "{1}\n{2}"}, "zeilen": [["Säge", "Keller"]]}}), [["Säge", "Keller"]])

    def test_nummer_in_eigenem_baustein(self):
        vorlage = {"bausteine": [{"art": "text", "text": "{nr:2}"}, {"art": "linie"}, {"art": "text", "text": "Muster"}]}
        self.assertEqual(self.texte(vorlage, "Säge\nBohrer"), [["01", "Säge"], ["02", "Bohrer"]])

    def test_leere_zelle_beim_symbol(self):
        e = aus_anfrage({"liste": {"vorlage": {"text": "{Name}", "symbol": "{Symbol}"}, "text": "Name;Symbol\nSäge;🪚\nSäge;"}})
        breit, schmal = (zeichnen.zeichne(x).shape[1] for x in e)
        self.assertGreater(breit, schmal)

    def test_csv_aus_libreoffice(self):
        """Zellen mit Komma, Anführungszeichen und Zeilenumbruch, mit allen Trennzeichen geschrieben und gelesen."""
        zeilen = [["Name", "Raum", "Anzahl"], ["Schrauben, Dübel", "Keller", "2"], ['3" Rohr', "Flur", "1"], ["Säge\ngroß", "Bad;WC", "1"]]
        for trenner in ",;\t":
            datei = io.StringIO()
            csv.writer(datei, delimiter=trenner).writerows(zeilen)
            self.assertEqual(self.texte({"text": "{Name}", "untertitel": "{Raum}"}, datei.getvalue()),
                             [["Schrauben, Dübel", "Keller"], ['3" Rohr', "Flur"], ["Säge", "groß", "Bad;WC"]], repr(trenner))
        self.assertEqual(self.texte({"text": "x"}, 'Name,Anzahl\n"Säge, groß",2'), [["Säge, groß"]])

    def test_werte_mit_umbruch_und_strich(self):
        zeilen = [{"Name": "Säge\ngroß"}, {"Name": "Bohrer | klein"}, "frei\nzwei"]
        self.assertEqual(inhalte({"liste": {"vorlage": {"text": "{1}", "untertitel": "Keller"}, "zeilen": zeilen}}),
                         [["Säge", "groß", "Keller"], ["Bohrer", "klein", "Keller"], ["frei", "zwei", "Keller"]])
        self.assertEqual(self.texte({"text": "{*}", "qr": "{2}"}, "Säge;Keller"), [["Säge", "Keller", "Keller"]])

    def test_umlaute_vom_mac(self):
        def alle(form):
            text = unicodedata.normalize(form, "Äpfel\nÖl\nÜbung\nZucker")
            return aufbereiten({"liste": {"vorlage": {"text": unicodedata.normalize(form, "{*} für Öl")}, "text": text}})[1].teile[0].raster
        np.testing.assert_array_equal(alle("NFD"), alle("NFC"))

    def test_vorlage_gibt_das_aussehen(self):
        alle = aus_anfrage({"liste": {"vorlage": {"text": "Muster", "untertitel": "klein", "symbol": "📦"}, "text": "Kiste {1..2} | Keller"}})
        self.assertEqual([z["anteil"] for z in alle[1]["bausteine"][1]["zeilen"]], [1.0, 0.62])
        with self.assertRaisesRegex(Fehler, "Platzhalter"):
            aus_anfrage({"liste": {"vorlage": {"qr": "x"}, "zeilen": [{"1": "a"}]}})


class Zusammensetzen(unittest.TestCase):
    def setze(self, *etiketten, **mehr):
        return satz.setze([pruefe(e) for e in etiketten], **mehr)

    def test_feste_laenge_stimmt_auf_den_punkt(self):
        einzeln = self.setze({"text": "Kurz", "laenge_mm": 60})
        self.assertAlmostEqual(einzeln.laengen[0], 60, delta=0.1)
        self.assertAlmostEqual(einzeln.teile[0].band_mm, 60, delta=0.1)
        streifen = self.setze(*[{"text": t, "laenge_mm": 35} for t in ("Kurz", "Ein langer Text")], art="streifen")
        self.assertTrue(all(abs(mm - 35) < 0.1 for mm in streifen.laengen))
        for kurz in (20, 25, 30):
            with self.assertRaisesRegex(Fehler, "31 mm.*Schnittmarken"):
                self.setze({"text": "x", "laenge_mm": kurz})
        self.setze({"text": "x", "laenge_mm": 31})
        self.assertAlmostEqual(self.setze({"text": "x", "laenge_mm": 20}, marken="linie").laengen[0], 20, delta=0.1)

    def test_streifen_spart_band(self):
        namen = [f"Kiste {n}" for n in range(1, 13)]
        streifen, einzeln = self.setze(*namen, art="streifen"), self.setze(*namen, art="einzeln")
        self.assertEqual((len(einzeln.teile), sum(len(t.etiketten) for t in streifen.teile)), (12, 12))
        self.assertLess(streifen.band_mm, einzeln.band_mm - 100)
        self.assertTrue(all(t.raster.shape[1] <= masse.spalten(300) for t in streifen.teile))
        self.assertEqual([n for t in streifen.teile for n in t.etiketten], list(range(12)))

    def test_streifen_besteht_aus_den_etiketten(self):
        s = self.setze("Salz", {"text": "Pfeffer", "kopien": 2}, art="streifen")
        self.assertEqual(s.teile[0].etiketten, [0, 1, 1])
        x = 2
        for n in s.teile[0].etiketten:
            breite = s.bilder[n].shape[1]
            np.testing.assert_array_equal(s.teile[0].raster[:, x:x + breite], s.bilder[n])
            x += breite + 2
        self.assertEqual(x, s.teile[0].raster.shape[1])

    def test_gleiche_schriftgroesse(self):
        def hoehe_des_a(s, n):  # das "a" steht am Anfang, also die ersten Spalten
            return s.bilder[n][:, masse.spalten(2.5):][:, :8].any(axis=1).sum()
        gleich, frei = (self.setze("anna", "aqua Ö", art="streifen", gleich=g) for g in (True, False))
        self.assertEqual(hoehe_des_a(gleich, 0), hoehe_des_a(gleich, 1))
        self.assertGreater(hoehe_des_a(frei, 0), hoehe_des_a(frei, 1))

    def test_kurz_und_lang(self):
        self.assertGreaterEqual(self.setze("i").teile[0].raster.shape[1], masse.SPALTEN_MIN)
        for s in (self.setze("i", art="streifen"), self.setze({"text": "i", "laenge_mm": 8}, marken="linie"), self.setze("i", {"text": "Säge", "laenge_mm": 298}, art="streifen")):
            self.assertTrue(all(t.raster.shape[1] >= masse.SPALTEN_MIN for t in s.teile))
        with self.assertRaisesRegex(Fehler, "cm lang"):
            self.setze("Sehr langer Text " * 20)
        with self.assertRaisesRegex(Fehler, r"Etikett 2 \(B"):
            self.setze("A", {"text": "B " * 60, "laenge_mm": 30}, art="streifen")

    def test_testdruck_kommt_vollstaendig_an(self):
        teil = testdruck.satz().teile[0]
        self.assertGreater(len(protokoll.auftrag(teil.raster)), 28)
        self.assertEqual(teil.raster.shape[0], 32)
        leitung = drucker.Probeleitung(tempo=200)
        gegenueber = drucker.Drucker(leitung)
        gegenueber.bereit(1)
        self.assertEqual(gegenueber.drucke(teil.raster), 0)
        np.testing.assert_array_equal(leitung.gedruckt[0], teil.raster[1:31])


class Rueckmeldungen(unittest.TestCase):
    def setUp(self):
        self.leitung = drucker.Probeleitung(tempo=60)
        self.drucker = drucker.Drucker(self.leitung)
        self.drucker.bereit(1)
        self.bild = np.random.default_rng(3).random((30, 1700)) < 0.4

    def test_langer_auftrag_kommt_unveraendert_an(self):
        self.assertEqual(self.drucker.drucke(self.bild), 0)
        np.testing.assert_array_equal(self.leitung.gedruckt[0], self.bild)
        self.assertEqual(self.leitung.klagen, [])

    def test_codes(self):
        self.leitung.naechster_code = 3
        self.assertEqual(self.drucker.drucke(self.bild), 3)
        for code in (2, 4, 5, 6, 7, 8, 9, 77):
            self.leitung.naechster_code = code
            with self.subTest(code), self.assertRaises(drucker.Abgelehnt):
                self.drucker.drucke(self.bild)

    def test_verfruehte_meldung_zaehlt_nicht(self):
        echt = self.leitung._fuehre_aus
        self.leitung.tempo = 20
        for vorher in (0, 1, 3):
            def mit_vorspiel(daten, code=vorher):
                self.leitung._melde(code, 0)
                echt(daten)
            self.leitung._fuehre_aus = mit_vorspiel
            start = time.monotonic()
            self.assertEqual(self.drucker.drucke(self.bild), 0)
            self.assertGreaterEqual(time.monotonic() - start, masse.druckdauer(1700) / 20 * 0.95)

    def test_probedrucker_ist_streng(self):
        kopf, *rest = protokoll.auftrag(self.bild[:, :200])
        for pakete in ([kopf[:-1] + b"\0", *rest], [kopf, rest[1]], [kopf, *rest[:-1], rest[-1][:-2]]):
            self.leitung.klagen.clear()
            self.leitung._soll = None
            for paket in pakete:
                self.leitung.schreibe(paket)
            self.assertTrue(self.leitung.klagen)


class Echtleitung(drucker.Probeleitung):
    """Der Probedrucker in der Rolle des echten, damit auch Band, Verlauf und offene Aufträge mitlaufen."""

    probe = False
    langsam = 0.0

    def __init__(self):
        super().__init__(tempo=200)

    def verbinde(self):
        time.sleep(self.langsam)
        super().verbinde()


class Warteschlange(unittest.TestCase):
    probe = True

    def setUp(self):
        shutil.rmtree(ablage.DATEN, ignore_errors=True)
        patch = mock.patch.object(druckerei, "BlueZ", Echtleitung)
        patch.start()
        self.addCleanup(patch.stop)
        self.d = Druckerei(self.probe, probe_tempo=200)
        self.addCleanup(lambda: self.d.beende())

    def nimm(self, *namen, **mehr):
        anfrage = {"etiketten": list(namen), **mehr}
        _, s, titel = aufbereiten(anfrage)
        return self.d.nimm(titel, s, anfrage, "Test")["nr"]

    def warte(self, nr, *staende, sekunden=8):
        ende = time.monotonic() + sekunden
        while time.monotonic() < ende:
            if self.d.auftrag(nr).stand in staende:
                return self.d.auftrag(nr)
            time.sleep(0.01)
        self.fail(f"Auftrag blieb bei {self.d.auftrag(nr).als_dict()}")

    @property
    def leitung(self):
        while self.d._drucker is None:
            time.sleep(0.01)
        return self.d._drucker.leitung

    def test_der_reihe_nach(self):
        a, b = self.nimm("eins"), self.nimm("zwei", "drei")
        self.warte(b, "fertig")
        self.assertEqual(self.d.auftrag(a).stand, "fertig")
        self.assertEqual(len(self.leitung.gedruckt), 2)
        self.assertEqual(self.leitung.klagen, [])

    def test_abschneiden_und_weiter(self):
        nr = self.nimm("eins", "zwei", "drei", art="einzeln")
        self.warte(nr, "schneiden")
        self.assertEqual(len(self.leitung.gedruckt), 1)
        with self.assertRaises(Fehler):
            self.d.tu(nr, "nochmal")
        self.d.tu(nr, "weiter")
        time.sleep(0.3)
        self.warte(nr, "schneiden")
        self.d.tu(nr, "abbrechen")
        self.assertIn("2 von 3", self.warte(nr, "abgebrochen").meldung)
        self.assertEqual(len(self.leitung.gedruckt), 2)

    def test_ohne_pause(self):
        self.warte(self.nimm("eins", "zwei", art="einzeln", pause=False), "fertig")
        self.assertEqual(len(self.leitung.gedruckt), 2)

    def test_band_zu_ende_dann_nochmal(self):
        self.leitung.naechster_code = 2
        nr = self.nimm("eins", "zwei")
        self.assertIn("Band", self.warte(nr, "fehler").meldung)
        self.d.tu(nr, "nochmal")
        self.warte(nr, "fertig")
        self.assertEqual(len(self.leitung.gedruckt), 1)

    def test_wartet_auf_ausgeschalteten_drucker(self):
        self.leitung.fehlt = True
        nr = self.nimm("eins")
        self.warte(nr, "sucht")
        danach = self.nimm("zwei")
        self.leitung.fehlt = False
        self.warte(danach, "fertig")
        self.assertEqual(self.d.auftrag(nr).stand, "fertig")

    def test_abbrechen_beim_suchen_und_warten(self):
        self.leitung.fehlt = True
        a, b = self.nimm("eins"), self.nimm("zwei")
        self.warte(a, "sucht")
        self.d.tu(b, "abbrechen")
        self.d.tu(a, "abbrechen")
        self.warte(a, "abgebrochen", sekunden=2)
        self.leitung.fehlt = False
        self.warte(self.nimm("drei"), "fertig")
        self.assertEqual(len(self.leitung.gedruckt), 1)

    def test_unklar_fragt_nach(self):
        leitung = self.leitung
        echt = leitung._fuehre_aus

        def reisst_ab(daten):
            leitung._fuehre_aus = echt
            leitung.trenne()
        leitung._fuehre_aus = reisst_ab
        nr = self.nimm("eins", "zwei", art="einzeln", pause=False)
        self.warte(nr, "unklar")
        self.assertFalse(leitung.verbunden(), "Eine kaputte Leitung gibt den Drucker frei")
        self.assertEqual(self.d.status()["drucker"]["stand"], "ruht")
        self.d.tu(nr, "weiter")
        self.warte(nr, "fertig")
        self.assertEqual(len(leitung.gedruckt), 1)

    def test_testdruck_auf_dem_probedrucker(self):
        nr = self.d.nimm("Testdruck", testdruck.satz(), {}, "Test")["nr"]
        self.warte(nr, "fertig")

    def test_abbruch_beim_drucken_gilt_auch_nach_einem_fehler(self):
        self.leitung.naechster_code = 2
        echt = self.leitung._fuehre_aus
        self.leitung._fuehre_aus = lambda daten: (self.d.tu(nr, "abbrechen"), echt(daten))
        nr = self.nimm("eins", "zwei", art="einzeln", pause=False)
        self.warte(nr, "abgebrochen")
        self.assertEqual(self.leitung.gedruckt, [])


class WarteschlangeMitEchtemDrucker(Warteschlange):
    """Dieselben Tests noch einmal in der Rolle des echten Druckers, dazu alles, was auf die Platte geht."""

    probe = False

    def neustart(self, hart=False):
        """Beendet den Server und startet ihn neu. Hart heißt, dass er mitten im Drucken stirbt."""
        if hart:
            self.d._gesetzt = lambda: None
            self.d._schliesse = lambda *_: None
        else:
            self.d.beende()
        self.d = Druckerei()

    def test_abbruch_waehrend_des_verbindens(self):
        with mock.patch.object(Echtleitung, "langsam", 0.5):
            nr = self.nimm("eins")
            self.warte(nr, "sucht")
            time.sleep(0.2)
            self.d.tu(nr, "abbrechen")
            self.warte(nr, "abgebrochen")
        self.assertEqual(self.leitung.gedruckt, [])
        self.assertEqual(self.d.status()["drucker"]["stand"], "verbunden")
        self.assertEqual(ablage.verlauf(), [])

    def test_verlauf_zaehlt_nur_was_gedruckt_ist(self):
        nr = self.nimm(*(f"Kiste {n}" for n in range(12)), art="einzeln")
        self.warte(nr, "schneiden")
        self.d.tu(nr, "abbrechen")
        eintrag = ablage.verlauf()[-1]
        self.assertEqual((eintrag["anzahl"], eintrag["von"]), (1, 12))
        self.assertAlmostEqual(4000 - ablage.band()["rest_mm"], eintrag["band_mm"], delta=1)

    def test_offene_auftraege_ueberstehen_einen_neustart(self):
        self.leitung.fehlt = True
        self.nimm("eins {datum}", "zwei", art="einzeln")
        self.nimm("drei")
        time.sleep(0.2)
        self.neustart()
        self.assertEqual([(a["stand"], a["titel"]) for a in self.d.status()["auftraege"]][1], ("angehalten", "drei"))
        neu = self.nimm("vier")
        self.warte(neu, "fertig")  # Altes hält Neues nicht auf und druckt nicht von selbst los
        self.assertEqual(len(self.leitung.gedruckt), 1)
        self.d.tu(1, "weiter")
        self.warte(1, "schneiden")
        self.neustart()
        drei, eins = self.d._auftraege  # der fortgesetzte Auftrag hat sich hinten angestellt
        self.assertEqual((drei.titel, eins.stand, eins.teil), ("drei", "angehalten", 1))
        self.d.tu(eins.nr, "weiter")
        self.warte(eins.nr, "fertig")
        self.d.tu(drei.nr, "abbrechen")
        self.neustart()
        self.assertEqual(self.d.status()["auftraege"], [])
        self.assertEqual(list(ablage.DATEN.glob("auftrag-*")), [])
        self.assertEqual([(e["anzahl"], e["von"]) for e in ablage.verlauf()], [(1, 1), (2, 2)])

    def test_absturz_beim_drucken_fragt_nach(self):
        self.leitung.tempo = 1.0
        nr = self.nimm("eins", "zwei", art="einzeln")
        self.warte(nr, "druckt")
        self.neustart(hart=True)
        self.assertEqual(self.d.auftrag(1).stand, "unklar")
        verbraucht = 4000 - ablage.band()["rest_mm"]
        self.assertGreater(verbraucht, 20)
        self.neustart()
        self.assertEqual((self.d.auftrag(1).stand, 4000 - ablage.band()["rest_mm"]), ("unklar", verbraucht), "Das Band zählt nur einmal")
        self.d.tu(1, "nochmal")
        self.assertEqual(self.warte(1, "schneiden").gedruckt, [0])

    def test_wartender_auftrag_nennt_den_davor(self):
        self.leitung.naechster_code = 2
        a = self.nimm("eins")
        self.warte(a, "fehler")
        b = self.nimm("zwei")
        self.assertEqual([x["haengt_an"] for x in self.d.status()["auftraege"]], [None, a])
        self.d.tu(a, "abbrechen")
        self.warte(b, "fertig")

    def test_abbruch_im_letzten_moment(self):
        """Der Auftrag ist schon ausgewählt, der Klick kommt vor dem ersten Paket."""
        naechster = self.d._naechster

        def ausgewaehlt():
            a = naechster()
            if a and threading.current_thread() is self.d._thread:
                self.d._naechster = naechster
                self.d._schliesse(a, "abgebrochen")
            return a
        self.d._naechster = ausgewaehlt
        nr = self.nimm("eins")
        time.sleep(0.4)
        self.assertEqual((self.d.auftrag(nr).stand, self.leitung.gedruckt), ("abgebrochen", []))

    def test_alter_auftrag_draengelt_nicht(self):
        self.leitung.fehlt = True
        self.nimm("alt")
        time.sleep(0.2)
        self.neustart()
        neu = self.nimm("neu 1", "neu 2", art="einzeln")
        self.warte(neu, "schneiden")
        self.d.tu(1, "weiter")
        time.sleep(0.4)
        self.assertEqual(self.d.auftrag(1).stand, "wartet")
        self.d.tu(neu, "weiter")
        self.warte(1, "fertig")

    def test_volle_platte_haelt_den_drucker_nicht_an(self):
        self.leitung
        with mock.patch.object(ablage, "_schreibe", side_effect=OSError(28, "Kein Platz")):
            with self.assertRaises(OSError):
                self.nimm("eins")
            self.d._auftraege.append(druckerei.Auftrag(99, "zwei", aufbereiten({"etiketten": ["zwei"]})[1].teile, {}, "Test", False))
            time.sleep(1.6)
        self.assertTrue(self.d._thread.is_alive())
        self.warte(self.nimm("drei") if not self.d.auftrag(99).offen else 99, "fertig", "unklar", "fehler")

    def test_probedrucker_waehrend_der_suche(self):
        self.leitung.fehlt = True
        self.d.wuensche("suchen")
        time.sleep(0.1)
        self.d.probe(True)
        self.d.wuensche("suchen")
        self.leitung.fehlt = False
        time.sleep(0.6)
        self.warte(self.nimm("eins"), "fertig")
        self.assertTrue(self.leitung.probe)
        self.assertEqual(ablage.verlauf(), [])


class Ablage(unittest.TestCase):
    def setUp(self):
        shutil.rmtree(ablage.DATEN, ignore_errors=True)

    def test_band_zaehlt_mit(self):
        ablage.neues_band("gelb", 4000)
        ablage.band_verbraucht(1234.5)
        self.assertEqual(ablage.band(), {"farbe": "gelb", "laenge_mm": 4000, "rest_mm": 2765.5})
        ablage.band_verbraucht(9999)
        self.assertEqual(ablage.band()["rest_mm"], 0)

    def test_kaputte_datei_bleibt_erhalten(self):
        ablage.merke_vorlage("Test", pruefe("x"))
        (ablage.DATEN / "vorlagen.json").write_text("{kaputt")
        self.assertEqual(ablage.vorlagen(), {})
        self.assertTrue(list(ablage.DATEN.glob("vorlagen.kaputt-*")))


class Webseite(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.kunde = TestClient(web.baue(probe=True, probe_tempo=200), base_url="http://localhost:8775")
        cls.kunde.__enter__()
        cls.addClassCleanup(cls.kunde.__exit__, None, None, None)

    def test_seite_und_grunddaten(self):
        self.assertIn("Etikettendrucker", self.kunde.get("/").text)
        g = self.kunde.get("/api/grunddaten").json()
        self.assertIn("Noto Sans", g["schriften"])
        self.assertEqual(self.kunde.get("/api/symbol.png", params={"zeichen": "🔧"}).headers["content-type"], "image/png")
        self.assertEqual(self.kunde.get("/api/symbol.png", params={"zeichen": ""}).status_code, 400)

    def test_vorschau_und_druck(self):
        anfrage = {"liste": {"vorlage": {"text": "x"}, "text": "Kiste {1..3}\nKiste 1"}}
        v = self.kunde.post("/api/vorschau", json=anfrage).json()
        self.assertEqual((v["anzahl"], len(v["bilder"]), v["etiketten"][3]["bild"]), (4, 3, 0))
        nr = self.kunde.post("/api/drucken", json={**anfrage, "herkunft": "Claude"}).json()["nr"]
        for _ in range(400):
            stand = self.kunde.get("/api/status").json()
            auftrag = next(a for a in stand["auftraege"] if a["nr"] == nr)
            if auftrag["stand"] == "fertig":
                break
            time.sleep(0.02)
        self.assertEqual((auftrag["stand"], auftrag["herkunft"]), ("fertig", "Claude"))
        self.assertEqual(self.kunde.get(f"/api/probestreifen/{stand['probestreifen'] - 1}.png").status_code, 200)

    def test_fehler_sind_lesbar(self):
        for daten, hinweis in (({"etiketten": []}, "mindestens"), ({}, "entweder"), ({"etiketten": ["x"], "farbe": 1}, "farbe"), ({"etiketten": ["ok", {"rahmen": "x"}]}, "Etikett 2"), ([], "JSON-Objekt")):
            antwort = self.kunde.post("/api/vorschau", json=daten)
            self.assertEqual(antwort.status_code, 400)
            self.assertRegex(antwort.json()["fehler"], hinweis)
        self.assertEqual(self.kunde.post("/api/vorschau", content="{", headers={"Content-Type": "application/json"}).status_code, 400)

    def test_fremde_seiten_duerfen_nicht_drucken(self):
        daten = json.dumps({"etiketten": ["Spam"]})
        for kopf in ({"Origin": "https://boese.example", "Content-Type": "application/json"}, {"Content-Type": "text/plain"}, {}, {"Host": "boese.example", "Content-Type": "application/json"}):
            self.assertEqual(self.kunde.post("/api/drucken", content=daten, headers=kopf).status_code, 403, kopf)
        self.assertEqual(self.kunde.get("/api/verlauf", headers={"Host": "boese.example:8775"}).status_code, 403)
        self.assertEqual(self.kunde.post("/api/vorschau", content=daten, headers={"Origin": "http://localhost:8775", "Content-Type": "application/json"}).status_code, 200)

    def test_verlauf_behaelt_die_gedruckte_vorlage(self):
        self.kunde.put("/api/vorlagen/Kiste", json={"text": "{Name}", "symbol": "📦"})
        self.kunde.post("/api/drucken", json={"liste": {"vorlage": "Kiste", "zeilen": [{"Name": "Säge"}]}})
        anfrage = self.kunde.app.state.druckerei._auftraege[-1].anfrage
        self.kunde.put("/api/vorlagen/Kiste", json={"text": "Achtung {Name}"})
        self.assertEqual(inhalte(anfrage), [["Säge"]])
        antwort = self.kunde.post("/api/drucken", json={"liste": {"vorlage": "Fehlt", "text": "x"}})
        self.assertRegex(antwort.json()["fehler"], "Fehlt")

    def test_vorlagen_mit_schraegstrich(self):
        self.assertIn("Kiste 1/2 ü", self.kunde.put("/api/vorlagen/Kiste%201%2F2%20%C3%BC", json={"text": "{Name}"}).json())
        v = self.kunde.post("/api/vorschau", json={"liste": {"vorlage": "Kiste 1/2 ü", "text": "Name;x\nSäge;1\nBohrer;2"}}).json()
        self.assertEqual([e["name"] for e in v["etiketten"]], ["Säge", "Bohrer"])
        kopf = {"Content-Type": "application/json"}
        self.assertNotIn("Kiste 1/2 ü", self.kunde.delete("/api/vorlagen/Kiste%201%2F2%20%C3%BC", headers=kopf).json())


class Befehl(unittest.TestCase):
    def etikett(self, *werte, eingabe=None, **mehr):
        return subprocess.run([sys.executable, "-W", "ignore", str(HIER.parent / "etikett"), *werte], capture_output=True, text=True, input=eingabe, timeout=60, **mehr)

    def test_vorschau_und_fehler(self):
        ziel = Path(_daten.name) / "vor schäu.png"
        lauf = self.etikett("vorschau", "Fach {A..B}{1..2}", "--rahmen", "rund", "-o", str(ziel))
        self.assertEqual(lauf.returncode, 0, lauf.stderr)
        self.assertIn("4 Etiketten", lauf.stdout)
        self.assertGreater(Image.open(ziel).width, 1000)
        lauf = self.etikett("vorschau", "--json", "-", "-o", str(ziel), eingabe='[{"text": "Salz", "kopien": 2}, "Pfeffer"]')
        self.assertIn("3 Etiketten", lauf.stdout)
        lauf = self.etikett("vorschau", "Kabel {1..200} im Keller", "-o", str(ziel))
        self.assertIn("Achtung: Auf der Kassette", lauf.stdout)
        self.assertIn("die ersten 60 von 200", lauf.stdout)
        for werte, hinweis in ((["--json", "-"], "txt"), (["{Name}"], "--liste"), (["--vorlage", "Kiste"], "--liste"), ([], "Was soll")):
            lauf = self.etikett("vorschau", *werte, eingabe='{"txt": 1}')
            self.assertEqual((lauf.returncode, hinweis in lauf.stderr, "Traceback" in lauf.stderr), (1, True, False), lauf.stderr)

    def test_eigene_masse(self):
        ordner = Path(_daten.name) / "masse"
        ordner.mkdir()
        umgebung = {**os.environ, "ETIKETTEN_CONFIG": str(ordner)}
        ziel = ["-o", str(ordner / "x.png")]
        for inhalt, erwartet in (('{"spalten_je_mm": 12,79}', "Punkt statt Komma"), ('{"spalten_je_mm": "12,79"}', "Punkt statt Komma"), ("[1]", "Punkt statt Komma"),
                                 ('{"spalten": 12}', "kennt \"spalten\" nicht"), ('{"spalten_je_mm": 127.9}', "unmöglich")):
            (ordner / "masse.json").write_text(inhalt)
            lauf = self.etikett("vorschau", "Salz", *ziel, env=umgebung)
            self.assertEqual((lauf.returncode, erwartet in lauf.stderr, "Traceback" in lauf.stderr), (1, True, False), lauf.stderr)
        (ordner / "masse.json").write_text('{"spalten_je_mm": 24.8}')
        self.assertIn("6 cm Band", self.etikett("vorschau", "Salz und Pfeffer aus der Mühle", "--laenge", "60", *ziel, env=umgebung).stdout)

    def test_angaben_werden_richtig_uebersetzt(self):
        lader = importlib.machinery.SourceFileLoader("befehl", str(HIER.parent / "etikett"))
        befehl = importlib.util.module_from_spec(importlib.util.spec_from_loader("befehl", lader))
        lader.exec_module(befehl)
        teile = Path(_daten.name) / "teile.csv"
        teile.write_text("Name;Raum;Anzahl\nSäge;Keller;2\nBohrer;Flur;1\n")

        def aus(*werte):
            return inhalte(befehl.anfrage_aus(befehl.zerlege(["vorschau", *werte])))
        self.assertEqual(aus("Fach {1..2}", "--untertitel", "Keller"), [["Fach 1", "Keller"], ["Fach 2", "Keller"]])
        self.assertEqual(aus("Kiste 1 | Keller", "A\\nB"), [["Kiste 1", "Keller"], ["A", "B"]])
        self.assertEqual(aus("Kabel 1,5 mm² {1..2}", "Kabel 2,5 mm² {1..2}")[0], ["Kabel 1,5 mm² 1"])
        self.assertEqual(aus("--strichcode", "INV-{01..02}"), [["INV-01"], ["INV-02"]])
        self.assertEqual(aus("--liste", str(teile)), [["Säge", "Keller"], ["Bohrer", "Flur"]])
        self.assertEqual(aus("--liste", str(teile), "--untertitel", "Werkstatt"), [["Säge", "Keller", "Werkstatt"], ["Bohrer", "Flur", "Werkstatt"]])
        self.assertEqual(aus("--liste", str(teile), "--untertitel", "{Raum}"), [["Säge", "Keller"], ["Bohrer", "Flur"]])
        self.assertEqual(aus("--liste", str(teile), "--qr", "{Name}"), [["Säge", "Säge"], ["Bohrer", "Bohrer"]])
        self.assertEqual(aus("--liste", str(teile), "--vorlagentext", "{Name} | {Raum}"), [["Säge", "Keller"], ["Bohrer", "Flur"]])
        teile.write_bytes("Name;Raum\nSäge;Büro\n".encode("cp1252"))
        self.assertEqual(aus("--liste", str(teile), "--vorlagentext", "{Name}", "--untertitel", "{Raum} | links"), [["Säge", "Büro", "links"]])
        with self.assertRaisesRegex(Fehler, "gibt es nicht"):
            aus("--liste", "fehlt.csv")

    def test_drucken_ueber_den_server(self):
        with socket.create_server(("127.0.0.1", 0)) as frei:
            port = frei.getsockname()[1]
        umgebung = {**os.environ, "ETIKETTEN_ADRESSE": f"http://localhost:{port}"}
        umgebung.pop("SANDBOX_RUNTIME", None)
        server = subprocess.Popen([sys.executable, "-W", "ignore", "-m", "etiketten", "--probe", "--probe-tempo", "100", "--port", str(port)], cwd=HIER.parent, env=umgebung)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)
        ordner = Path(_daten.name) / "anderswo"
        ordner.mkdir()
        Image.new("L", (40, 40), 0).save(ordner / "logo.png")
        for _ in range(100):
            if "Probedrucker" in self.etikett("status", env=umgebung).stdout:
                break
            time.sleep(0.1)
        lauf = self.etikett("drucken", "--json", "-", "--warten", eingabe='{"bild": "logo.png", "text": "Firma"}', env=umgebung, cwd=ordner)
        self.assertEqual((lauf.returncode, lauf.stderr), (0, ""))
        lauf = self.etikett("drucken", "eins", "zwei", "--art", "einzeln", "--warten", env=umgebung)
        self.assertEqual(lauf.returncode, 2)
        self.assertIn("abschneiden", lauf.stdout)
        lauf = self.etikett("drucken", "dahinter", "--warten", env=umgebung)
        self.assertEqual(lauf.returncode, 2)
        self.assertIn("Davor ist noch etwas zu klären", lauf.stdout)
        for n in range(7):
            self.etikett("drucken", f"danach {n}", env=umgebung)
        self.assertIn("(eins", self.etikett("status", env=umgebung).stdout, "Der wartende Auftrag steht immer in der Liste")
        self.assertIn("geht weiter", self.etikett("weiter", env=umgebung).stdout)
        warten = subprocess.Popen([sys.executable, "-W", "ignore", str(HIER.parent / "etikett"), "drucken", "Kiste {1..300} im Keller", "--warten"],
                                  env=umgebung, stdout=subprocess.PIPE, text=True)
        time.sleep(1.5)
        server.kill()
        ausgabe, _ = warten.communicate(timeout=30)
        self.assertEqual(warten.returncode, 2, ausgabe)
        self.assertIn("Der Server ist weg", ausgabe)


if __name__ == "__main__":
    unittest.main()
