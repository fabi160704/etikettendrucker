"""Etiketten auf dem DYMO LetraTag 200B gestalten und drucken."""

import hashlib
from pathlib import Path

PORT = 8775


def fassung():
    """Ein Fingerabdruck von Programm und Maßen. Weicht er vom laufenden Server ab, ist der veraltet."""
    from .masse import CONFIG
    dateien = [*sorted(Path(__file__).parent.glob("*.py")), CONFIG / "masse.json"]
    return hashlib.sha256("".join(f"{d.name}{d.stat().st_mtime_ns}" for d in dateien if d.exists()).encode()).hexdigest()[:12]
