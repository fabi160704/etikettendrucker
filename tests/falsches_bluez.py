"""Ein nachgebauter Bluetooth-Dienst mit einem LetraTag 200B, für Tests über eine direkte D-Bus-Verbindung.

Aufruf: falsches_bluez.py ZIELORDNER [MACKE ...], die Adresse steht in der ersten Zeile der Ausgabe.
Was das Gerät "druckt", landet als druck-N.npy im Zielordner, Auffälliges in klagen.txt.

Macken: connect-scheitert   die ersten zwei Verbindungsversuche brechen ab
        suche-belegt        die ersten drei Suchstarts melden InProgress
        nur-ohne-antwort    das Merkmal kennt nur write-without-response
        kleine-mtu          der Drucker handelt nur 64 Bytes aus
        riss-N              beim N-ten Paket reißt die Verbindung, danach geht alles
        langsam             druckt halb so schnell wie erwartet
        stumm               druckt, meldet sich aber nicht
        haengt-noch         ein abgebrochener Lauf hat die Verbindung offen gelassen
        aus                 funkt erst nach zwei Sekunden Suche
        kein-strom          der Bluetooth-Adapter ist aus
"""

import sys
import time
from pathlib import Path

import dbus
import dbus.mainloop.glib
import dbus.server
import dbus.service
import numpy as np
from gi.repository import GLib

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from etiketten.drucker import Probeleitung  # noqa: E402

ADAPTER = "/org/bluez/hci0"
GERAET = ADAPTER + "/dev_DC_54_75_00_00_01"
UUIDS = {0: "be3dd650-2b3d-42f1-99c1-f0f749dd0678", 1: "be3dd651-2b3d-42f1-99c1-f0f749dd0678",
         2: "be3dd652-2b3d-42f1-99c1-f0f749dd0678", 3: "be3dd653-2b3d-42f1-99c1-f0f749dd0678"}
EIGEN = "org.freedesktop.DBus.Properties"

ziel, macken = Path(sys.argv[1]), set(sys.argv[2:])
riss = next((int(m.split("-")[1]) for m in macken if m.startswith("riss-")), None)


def fehler(art, text):
    return dbus.exceptions.DBusException(text, name=f"org.bluez.Error.{art}")


def klage(text):
    with (ziel / "klagen.txt").open("a") as datei:
        datei.write(text + "\n")


class Knoten(dbus.service.Object):
    schnittstelle = None

    def __init__(self, bus, pfad, werte):
        super().__init__(bus, pfad)
        self.pfad, self.werte = pfad, werte

    @dbus.service.method(EIGEN, in_signature="ss", out_signature="v")
    def Get(self, schnittstelle, name):
        if name not in self.werte:
            raise dbus.exceptions.DBusException("No such property", name="org.freedesktop.DBus.Error.InvalidArgs")
        return self.werte[name]

    @dbus.service.signal(EIGEN, signature="sa{sv}as")
    def PropertiesChanged(self, schnittstelle, neu, weg):
        pass

    def setze(self, **neu):
        self.werte.update(neu)
        self.PropertiesChanged(self.schnittstelle, neu, [])


class Adapter(Knoten):
    schnittstelle = "org.bluez.Adapter1"
    sucht_seit = None
    abgewiesen = 0

    @dbus.service.method("org.bluez.Adapter1", in_signature="a{sv}")
    def SetDiscoveryFilter(self, filter_):
        if filter_.get("Transport") != "le":
            klage("Die Suche ist nicht auf LE beschränkt")

    @dbus.service.method("org.bluez.Adapter1")
    def StartDiscovery(self):
        if "suche-belegt" in macken and self.abgewiesen < 3:
            self.abgewiesen += 1
            raise fehler("InProgress", "Operation already in progress")
        self.sucht_seit = time.monotonic()
        GLib.timeout_add(150, self._funke)

    def _funke(self):
        if self.sucht_seit is None:
            return False
        if "aus" in macken and time.monotonic() - self.sucht_seit < 2:
            return True
        if not geraet.werte["Connected"]:
            geraet.setze(RSSI=dbus.Int16(-58))
        return True

    @dbus.service.method("org.bluez.Adapter1")
    def StopDiscovery(self):
        if self.sucht_seit is None:
            raise fehler("Failed", "No discovery started")
        self.sucht_seit = None
        geraet.werte.pop("RSSI", None)


class Geraet(Knoten):
    schnittstelle = "org.bluez.Device1"
    versuche = 0

    @dbus.service.method("org.bluez.Device1")
    def Connect(self):
        if adapter.sucht_seit is not None:
            klage("Verbindet, während die Suche noch läuft")
        self.versuche += 1
        if "connect-scheitert" in macken and self.versuche <= 2:
            raise fehler("Failed", "le-connection-abort-by-local")
        self.setze(Connected=dbus.Boolean(True))
        GLib.timeout_add(250, self._aufgeloest)

    def _aufgeloest(self):
        self.setze(ServicesResolved=dbus.Boolean(True))
        return False

    @dbus.service.method("org.bluez.Device1")
    def Disconnect(self):
        self.weg()

    def weg(self):
        leitung.trenne()
        antwort.werte["Notifying"] = dbus.Boolean(False)
        self.setze(Connected=dbus.Boolean(False), ServicesResolved=dbus.Boolean(False))


class Merkmal(Knoten):
    schnittstelle = "org.bluez.GattCharacteristic1"
    pakete = 0

    @dbus.service.method("org.bluez.GattCharacteristic1")
    def StartNotify(self):
        if not geraet.werte["ServicesResolved"]:
            raise fehler("Failed", "Not connected")
        self.werte["Notifying"] = dbus.Boolean(True)
        leitung.verbinde()

    @dbus.service.method("org.bluez.GattCharacteristic1", in_signature="a{sv}", out_signature="ay")
    def ReadValue(self, _optionen):
        if self.werte["UUID"].startswith("00002a24"):
            return dbus.ByteArray(b"LT200B")
        # BlueZ meldet auch einen gelesenen Wert als Änderung, noch vor der Antwort
        wert = dbus.ByteArray(leitung.lies())
        if self.werte["Notifying"]:
            self.setze(Value=wert)
        return wert

    @dbus.service.method("org.bluez.GattCharacteristic1", in_signature="aya{sv}", byte_arrays=True)
    def WriteValue(self, daten, optionen):
        global riss
        if not geraet.werte["Connected"]:
            raise fehler("Failed", "Not connected")
        if not antwort.werte["Notifying"]:
            klage("Schreibt, bevor die Meldungen bestellt sind")
        erwartet = "command" if "nur-ohne-antwort" in macken else "request"
        if optionen.get("type") != erwartet:
            klage(f"Schreibt als {optionen.get('type')} statt {erwartet}")
        if len(daten) > self.werte["MTU"] - 3:
            klage(f"Paket mit {len(daten)} Bytes passt nicht in MTU {self.werte['MTU']}")
        self.pakete += 1
        if riss is not None and self.pakete == riss:
            riss = None
            geraet.weg()
            raise fehler("Failed", "Operation failed with ATT error: 0x0e")
        leitung.schreibe(bytes(daten))


class Wurzel(dbus.service.Object):
    @dbus.service.method("org.freedesktop.DBus.ObjectManager", out_signature="a{oa{sa{sv}}}")
    def GetManagedObjects(self):
        sichtbar = [adapter, geraet] + (merkmale if geraet.werte["ServicesResolved"] else [])
        return {k.pfad: {k.schnittstelle: k.werte} for k in sichtbar}


class Leitung(Probeleitung):
    """Prüft wie der Probedrucker. Dessen Obergrenze von 244 Bytes gilt hier nicht, das prüft die MTU."""

    def nutzlast(self):
        return 512


def verteile():
    """Bringt fällige Meldungen des Geräts auf den Bus und speichert fertige Drucke."""
    while (meldung := leitung.meldung(0)) is not None:
        if antwort.werte["Notifying"] and "stumm" not in macken:
            antwort.setze(Value=dbus.ByteArray(meldung))
    for n in range(verteile.gespeichert, len(leitung.gedruckt)):
        np.save(ziel / f"druck-{n}.npy", leitung.gedruckt[n])
        verteile.gespeichert += 1
    while leitung.klagen:
        klage(leitung.klagen.pop(0))
    return True


verteile.gespeichert = 0
haengt = "haengt-noch" in macken
leitung = Leitung(tempo=0.5 if "langsam" in macken else 1.0)
dienst = GERAET + "/service0028"


def verbunden(bus):
    """Der Test hat sich gemeldet, erst jetzt gibt es eine Verbindung für die Objekte."""
    global adapter, geraet, merkmale, antwort

    def merkmal(pfad, uuid, *flags):
        return Merkmal(bus, pfad, {"UUID": uuid, "MTU": dbus.UInt16(64 if "kleine-mtu" in macken else 247), "Notifying": dbus.Boolean(False), "Flags": dbus.Array(flags, "s")})

    adapter = Adapter(bus, ADAPTER, {"Powered": dbus.Boolean("kein-strom" not in macken), "Address": "00:00:00:00:00:00"})
    geraet = Geraet(bus, GERAET, {
        "Name": "Letratag DC5475000001", "Alias": "Letratag DC5475000001", "Address": "DC:54:75:00:00:01", "Paired": dbus.Boolean(False),
        "Connected": dbus.Boolean(haengt), "ServicesResolved": dbus.Boolean(haengt), "UUIDs": dbus.Array([], "s")})
    merkmale = [
        merkmal(f"{dienst}/char0029", UUIDS[1], "write-without-response" if "nur-ohne-antwort" in macken else "write"),
        merkmal(f"{dienst}/char002b", UUIDS[2], "read", "notify"),
        merkmal(f"{dienst}/char002e", UUIDS[3], "read", "write"),
        merkmal(f"{GERAET}/service0010/char0011", "00002a24-0000-1000-8000-00805f9b34fb", "read"),
    ]
    antwort = merkmale[1]
    Wurzel(bus, "/")
    GLib.timeout_add(20, verteile)


dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
server = dbus.server.Server("unix:tmpdir=" + str(ziel))
server.on_connection_added.append(verbunden)
print(server.address, flush=True)
GLib.MainLoop().run()
