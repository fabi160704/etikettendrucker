"""Der Webserver: die Oberfläche aus static/ und die JSON-Schnittstelle unter /api."""

import asyncio
import base64
import functools
import json
import subprocess
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import ablage, fassung, symbole, testdruck, vorschau
from .anfrage import aufbereiten, festgehalten
from .druckerei import Druckerei
from .etikett import kurzname, pruefe
from .fehler import Fehler
from .masse import BAND_MM, SPALTEN_JE_MM, WERTE, ZEILE_MM, ZEILEN
from .zeichnen import symbol

STATIC = Path(__file__).resolve().parent.parent / "static"
BILDER_HOECHSTENS = 200     # mehr verschiedene Etiketten zeigt die Vorschau nicht einzeln
_LOKAL = {"localhost", "127.0.0.1", "::1"}

# Pango legt je Thread eigene Schriftlisten an, deshalb zeichnet immer derselbe
_zeichner = ThreadPoolExecutor(1, "zeichner")


async def _zeichne(tu, *werte):
    return await asyncio.get_running_loop().run_in_executor(_zeichner, tu, *werte)


@functools.cache
def schriften():
    """Alle Schriften mit deutschen Umlauten, die bewährten zuerst."""
    lieblinge = ["Noto Sans", "Montserrat", "Poppins", "Open Sans", "Liberation Sans Narrow", "Nimbus Sans Narrow", "Comfortaa",
                 "DejaVu Sans", "Source Code Pro", "Caladea", "C059", "Z003"]
    try:
        lauf = subprocess.run(["fc-list", ":lang=de", "family"], capture_output=True, text=True, timeout=20)
    except OSError:
        return lieblinge[:1]  # ohne fontconfig bleibt die Vorgabe
    alle = {z.split(",")[0].replace("\\-", "-").strip() for z in lauf.stdout.splitlines()} - {"", "Noto Color Emoji"}
    return [s for s in lieblinge if s in alle] + sorted(alle - set(lieblinge), key=str.casefold)


def _daten_url(raster):
    return "data:image/png;base64," + base64.b64encode(vorschau.png(raster)).decode()


def _vorschau(anfrage):
    alle, satz, titel = aufbereiten(anfrage)
    bilder, stelle = [], {}
    for raster in satz.bilder:  # gleiche Etiketten teilen sich ein Feld, das Bild reist nur einmal
        if id(raster) not in stelle and len(bilder) < BILDER_HOECHSTENS:
            stelle[id(raster)] = len(bilder)
            bilder.append(_daten_url(raster))
    return {
        "titel": titel, "bilder": bilder,
        "etiketten": [{"bild": stelle.get(id(r)), "spalten": r.shape[1], "laenge_mm": round(mm, 1), "name": kurzname(e), "kopien": e["kopien"]}
                      for e, r, mm in zip(alle, satz.bilder, satz.laengen)],
        "teile": len(satz.teile), "anzahl": sum(len(t.etiketten) for t in satz.teile),
        "band_mm": round(satz.band_mm), "dauer": round(satz.dauer), "rest_mm": ablage.band()["rest_mm"],
    }


def _anfrage(daten):
    if not isinstance(daten, dict):
        raise Fehler("Erwartet wird ein JSON-Objekt.")
    return daten


def baue(probe=False, probe_tempo=8.0):
    gestartet_mit = fassung()

    @asynccontextmanager
    async def lebenszyklus(app):
        app.state.druckerei = Druckerei(probe, probe_tempo)
        yield
        await asyncio.to_thread(app.state.druckerei.beende)

    app = FastAPI(title="Etikettendrucker", lifespan=lebenszyklus, docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def nur_von_hier(anfrage: Request, weiter):
        """Fremde Webseiten im selben Browser sollen nicht drucken können."""
        herkunft = anfrage.headers.get("origin")
        fremd = anfrage.url.hostname not in _LOKAL or (herkunft and herkunft != f"{anfrage.url.scheme}://{anfrage.url.netloc}")
        if not fremd and anfrage.method not in ("GET", "HEAD"):
            fremd = anfrage.headers.get("content-type", "").split(";")[0] != "application/json"
        if fremd:
            return JSONResponse({"fehler": "Diese Seite antwortet nur auf Anfragen vom selben Rechner."}, 403)
        antwort = await weiter(anfrage)
        antwort.headers.setdefault("Cache-Control", "no-cache")
        return antwort

    @app.exception_handler(Fehler)
    async def _fehler(_anfrage, fehler):
        return JSONResponse({"fehler": str(fehler)}, 400)

    @app.exception_handler(json.JSONDecodeError)
    @app.exception_handler(UnicodeDecodeError)
    async def _kein_json(_anfrage, _fehler):
        return JSONResponse({"fehler": "Die Anfrage ist kein gültiges JSON."}, 400)

    def druckerei():
        return app.state.druckerei

    @app.get("/api/status")
    def status():
        return {**druckerei().status(), "band": ablage.band(), "fassung": gestartet_mit}

    @app.get("/api/grunddaten")
    def grunddaten():
        return {
            "schriften": schriften(), "symbole": symbole.auswahl(), "farben": ablage.FARBEN,
            "masse": {"band_mm": BAND_MM, "druck_mm": ZEILEN * ZEILE_MM, "oben_mm": WERTE["druck_oben_mm"], "spalten_je_mm": SPALTEN_JE_MM,
                      "zeilen": ZEILEN, "vorlauf_mm": WERTE["vorlauf_mm"], "nachlauf_mm": WERTE["nachlauf_mm"]},
        }

    @app.get("/api/symbole")
    def symbolsuche(suche: str = ""):
        return symbole.suche(suche)

    @app.get("/api/symbol.png")
    async def symbolbild(zeichen: str, variante: int = 0):
        """Ein Symbol so, wie es gedruckt wird. Der Browser nähme sonst seine bunten Emojis."""
        bild = vorschau.png(await _zeichne(symbol, zeichen, ZEILEN, max(0, variante)))
        return Response(bild, media_type="image/png", headers={"Cache-Control": "max-age=604800"})

    @app.post("/api/vorschau")
    async def zeige(anfrage: Request):
        return await _zeichne(_vorschau, _anfrage(await anfrage.json()))

    @app.post("/api/ausschreiben")
    async def ausschreiben(anfrage: Request):
        return pruefe(await anfrage.json())

    @app.post("/api/drucken")
    async def drucken(anfrage: Request):
        daten = dict(_anfrage(await anfrage.json()))
        herkunft = str(daten.pop("herkunft", "Webseite"))[:40]
        daten = festgehalten(daten)
        _, satz, titel = await _zeichne(aufbereiten, daten)
        return druckerei().nimm(titel, satz, daten, herkunft)

    @app.post("/api/testdruck")
    async def teste():
        return druckerei().nimm("Testdruck mit Lineal", await _zeichne(testdruck.satz), {}, "Testdruck")

    @app.post("/api/auftraege/{nr}/{aktion}")
    def tu(nr: int, aktion: str):
        return druckerei().tu(nr, aktion)

    @app.post("/api/drucker/{was}")
    def drucker(was: str):
        if was in ("suchen", "trennen"):
            druckerei().wuensche(was)
        elif was in ("probe", "echt"):
            druckerei().probe(was == "probe")
        else:
            raise Fehler("Der Drucker kennt suchen, trennen, probe und echt.")
        return status()

    @app.post("/api/beenden")
    def beende():
        if druckerei().druckt_gerade():
            raise Fehler("Es druckt gerade. Bitte warten, bis das Stück fertig ist.")
        app.state.beende()
        return {}

    @app.get("/api/probestreifen/{n}.png")
    def probestreifen(n: int):
        return Response(vorschau.png(druckerei().probestreifen(n)), media_type="image/png")

    @app.get("/api/vorlagen")
    def vorlagen():
        return ablage.vorlagen()

    @app.put("/api/vorlagen/{name:path}")
    async def merke(name: str, anfrage: Request):
        ablage.merke_vorlage(name, pruefe(_anfrage(await anfrage.json())))
        return ablage.vorlagen()

    @app.delete("/api/vorlagen/{name:path}")
    def vergiss(name: str):
        ablage.vergiss_vorlage(name)
        return ablage.vorlagen()

    @app.get("/api/verlauf")
    def verlauf():
        return ablage.verlauf()[::-1]

    @app.put("/api/band")
    async def band(anfrage: Request):
        daten = _anfrage(await anfrage.json())
        zahlen = {k: daten.get(k) for k in ("laenge_mm", "rest_mm")}
        if any(v is not None and not isinstance(v, (int, float)) for v in zahlen.values()):
            raise Fehler("Längen sind Zahlen in Millimetern.")
        return ablage.neues_band(daten.get("farbe"), **zahlen)

    app.mount("/", StaticFiles(directory=STATIC, html=True))
    return app
