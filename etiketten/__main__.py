import argparse
import logging

import uvicorn

from . import PORT
from .web import baue

if __name__ == "__main__":
    p = argparse.ArgumentParser(prog="python3 -m etiketten", description="Startet nur den Server. Für alles andere gibt es ./etikett")
    p.add_argument("--port", type=int, default=PORT)
    p.add_argument("--probe", action="store_true", help="mit dem Probedrucker starten")
    p.add_argument("--probe-tempo", type=float, default=8.0, help="wie viel schneller als echt der Probedrucker arbeitet")
    a = p.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    app = baue(a.probe, a.probe_tempo)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=a.port, log_level="warning", timeout_graceful_shutdown=3))

    def beende():
        server.should_exit = True

    app.state.beende = beende
    server.run()
