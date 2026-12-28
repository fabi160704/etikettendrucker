"""Prüft die Bluetooth-Leitung gegen den nachgebauten Dienst aus falsches_bluez.py."""

import subprocess
import sys
import tempfile
import time
import unittest
import warnings
from pathlib import Path
from unittest import mock

import numpy as np

HIER = Path(__file__).resolve().parent
sys.path.insert(0, str(HIER.parent))

from gi.repository import Gio  # noqa: E402

from etiketten import drucker, masse  # noqa: E402

class BluezTest(unittest.TestCase):
    def setUp(self):
        warnings.filterwarnings("ignore", category=DeprecationWarning)  # PyGObject 3.58 mit Python 3.15

    def starte(self, *macken):
        ordner = tempfile.TemporaryDirectory()
        self.addCleanup(ordner.cleanup)
        self.ziel = Path(ordner.name)
        with (self.ziel / "fehler.txt").open("w") as fehler:
            dienst = subprocess.Popen([sys.executable, str(HIER / "falsches_bluez.py"), ordner.name, *macken], stdout=subprocess.PIPE, stderr=fehler, text=True)
        self.addCleanup(self.stoppe, dienst)
        adresse = dienst.stdout.readline().strip()
        if not adresse:
            grund = (self.ziel / "fehler.txt").read_text().strip().splitlines()[-1:] or ["ohne Meldung"]
            self.skipTest(f"Der nachgebaute Dienst startet nicht ({grund[0]}). Er braucht python3-dbus und lokale Sockets, die manche Sandbox sperrt.")
        bus = Gio.DBusConnection.new_for_address_sync(adresse, Gio.DBusConnectionFlags.AUTHENTICATION_CLIENT, None, None)
        self.leitung = drucker.BlueZ(bus)
        self.drucker = drucker.Drucker(self.leitung)

    @staticmethod
    def stoppe(prozess):
        prozess.kill()
        prozess.wait()
        prozess.stdout.close()

    def klagen(self):
        datei = self.ziel / "klagen.txt"
        return datei.read_text().splitlines() if datei.exists() else []

    def gedruckt(self, n):
        time.sleep(0.1)
        return np.load(self.ziel / f"druck-{n}.npy")

    @staticmethod
    def bild(spalten, saat=1):
        return np.random.default_rng(saat).random((masse.ZEILEN, spalten)) < 0.4

    def drucke_und_pruefe(self, spalten=160, n=0):
        bild = self.bild(spalten, n)
        self.drucker.bereit(6)
        self.assertEqual(self.drucker.drucke(bild), 0)
        np.testing.assert_array_equal(self.gedruckt(n), bild)

    def test_zwei_drucke_und_sauberes_trennen(self):
        self.starte()
        self.drucke_und_pruefe()
        self.assertEqual(self.leitung.info["modell"], "LT200B")
        self.assertEqual(self.leitung.info["signal"], -58)
        self.drucke_und_pruefe(n=1)  # ohne neue Suche über dieselbe Verbindung
        self.drucker.trenne()
        self.assertFalse(self.leitung.verbunden())
        self.drucke_und_pruefe(n=2)
        self.assertEqual(self.klagen(), [])

    def test_macken_die_andere_gemeldet_haben(self):
        self.starte("connect-scheitert", "suche-belegt", "aus")
        self.drucke_und_pruefe()
        self.assertEqual(self.klagen(), [])

    def test_haengende_verbindung_von_frueher(self):
        self.starte("haengt-noch")
        self.drucke_und_pruefe()
        self.assertEqual(self.klagen(), [])

    def test_kleine_pakete_ohne_bestaetigung(self):
        self.starte("kleine-mtu", "nur-ohne-antwort")
        self.drucke_und_pruefe(400)
        self.assertEqual(self.klagen(), [])

    def test_riss_beim_senden_ist_gefahrlos(self):
        self.starte("riss-3")
        self.drucker.bereit(6)
        with self.assertRaises(drucker.NichtDa):
            self.drucker.drucke(self.bild(400))
        self.assertFalse(self.leitung.verbunden())
        self.drucke_und_pruefe()  # der zweite Versuch klappt
        self.assertEqual(self.klagen(), [])

    def test_riss_beim_letzten_paket_ist_unklar(self):
        self.starte("riss-4")  # 160 Spalten sind Kopf und drei Pakete
        self.drucker.bereit(6)
        with self.assertRaises(drucker.Unklar):
            self.drucker.drucke(self.bild(160))

    def test_stummer_drucker_wird_gefragt(self):
        self.starte("stumm")
        self.drucke_und_pruefe()

    def test_langsamer_drucker_wird_abgewartet(self):
        """Wer nachfragt, bekommt "druckt" auch noch als Meldung. Das darf nicht als fertig zählen."""
        self.starte("langsam")
        start = time.monotonic()
        self.drucke_und_pruefe(400)
        self.assertGreater(time.monotonic() - start, 2 * masse.druckdauer(400))

    def test_nicht_da_und_bluetooth_aus(self):
        self.starte("aus")
        start = time.monotonic()
        with self.assertRaises(drucker.NichtDa):
            self.drucker.bereit(0.6)
        self.assertLess(time.monotonic() - start, 3)
        self.starte("kein-strom")
        with self.assertRaisesRegex(drucker.Fehler, "ausgeschaltet"):
            self.drucker.bereit(1)

    def test_abbruch_beendet_die_suche(self):
        self.starte("aus")
        with mock.patch.object(drucker.time, "sleep", time.sleep), self.assertRaises(drucker.NichtDa):
            start = time.monotonic()
            self.drucker.bereit(30, lambda: time.monotonic() - start > 0.5)
        self.assertLess(time.monotonic() - start, 3)


if __name__ == "__main__":
    unittest.main()
