"""Liest QR- und Strichcodes aus einem Bild, mit dem Codeleser zxing aus GStreamer.

Er stammt aus einer anderen Quelle als unser Code und prüft ihn deshalb unabhängig.
"""

import gi
import numpy as np

gi.require_version("Gst", "1.0")
from gi.repository import Gst  # noqa: E402

Gst.init(None)


def lies(grau):
    """Gibt (Art, Inhalt) des ersten Codes im Graustufenbild zurück oder None."""
    hoehe, breite = grau.shape
    breite4 = (breite + 3) // 4 * 4  # GStreamer erwartet Zeilen in Vielfachen von vier Bytes
    voll = np.full((hoehe, breite4), 255, np.uint8)
    voll[:, :breite] = grau
    leitung = Gst.parse_launch(
        f"appsrc name=quelle format=time caps=video/x-raw,format=GRAY8,width={breite4},height={hoehe},framerate=1/1 "
        "! videoconvert ! zxing attach-frame=false ! fakesink"
    )
    quelle, bus = leitung.get_by_name("quelle"), leitung.get_bus()
    leitung.set_state(Gst.State.PLAYING)
    try:
        for n in range(2):
            puffer = Gst.Buffer.new_wrapped(voll.tobytes())
            puffer.pts, puffer.duration = n * Gst.SECOND, Gst.SECOND
            quelle.emit("push-buffer", puffer)
        quelle.emit("end-of-stream")
        while True:
            nachricht = bus.timed_pop_filtered(
                5 * Gst.SECOND, Gst.MessageType.ELEMENT | Gst.MessageType.EOS | Gst.MessageType.ERROR)
            if nachricht is None or nachricht.type == Gst.MessageType.EOS:
                return None
            if nachricht.type == Gst.MessageType.ERROR:
                raise RuntimeError(nachricht.parse_error()[0].message)
            inhalt = nachricht.get_structure()
            if inhalt and inhalt.get_name() == "barcode":
                return inhalt.get_string("type"), inhalt.get_string("symbol")
    finally:
        leitung.set_state(Gst.State.NULL)
