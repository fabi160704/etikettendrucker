"""Eine Druckanfrage, wie sie die Webseite und der Befehl etikett schicken.

  {"etiketten": ["Salz", "Kiste {1..12}", {"text": "Pfeffer", "rahmen": "rund"}]}
  {"liste": {"vorlage": {...} oder "Name einer Vorlage", "text": "Säge;Keller\\nBohrer;Flur"}, "art": "streifen"}
"""

from . import ablage, liste
from .etikett import HOECHSTENS, kurzname, nummeriere, platzhalter, pruefe, reihen
from .fehler import Fehler
from .satz import setze

_FELDER = {"etiketten", "liste", "art", "marken", "rand_mm", "gleich", "pause", "titel"}


def festgehalten(anfrage):
    """Dieselbe Anfrage mit der Vorlage selbst statt ihrem Namen, damit der Verlauf spätere Änderungen übersteht."""
    roh = anfrage.get("liste")
    if isinstance(roh, dict) and isinstance(roh.get("vorlage"), str):
        return {**anfrage, "liste": {**roh, "vorlage": ablage.vorlage(roh["vorlage"])}}
    return anfrage


def etiketten(anfrage):
    """Alle Etiketten einer Anfrage: Listen gefüllt, Reihen aufgeklappt, Nummern und Datum eingesetzt."""
    alle = []
    for e in _einzelne(anfrage):
        alle += reihen(e)
        if len(alle) > HOECHSTENS:
            raise Fehler(f"Mehr als {HOECHSTENS} Etiketten auf einmal gehen nicht.")
    return [nummeriere(e, n) for n, e in enumerate(alle, 1)]


def _einzelne(anfrage):
    if not isinstance(anfrage, dict) or set(anfrage) - _FELDER:
        fremd = sorted(set(anfrage) - _FELDER) if isinstance(anfrage, dict) else []
        raise Fehler(f"Eine Anfrage kennt {', '.join(sorted(_FELDER))}" + (f", aber nicht \"{fremd[0]}\"." if fremd else "."))
    if ("etiketten" in anfrage) == ("liste" in anfrage):
        raise Fehler("Eine Anfrage hat entweder \"etiketten\" oder \"liste\".")
    if "etiketten" in anfrage:
        roh = anfrage["etiketten"]
        if not isinstance(roh, list) or not roh:
            raise Fehler("\"etiketten\" ist eine Liste mit mindestens einem Etikett.")
        if len(roh) > HOECHSTENS:
            raise Fehler(f"Mehr als {HOECHSTENS} Etiketten auf einmal gehen nicht.")
        fertig = []
        for n, e in enumerate(roh, 1):
            try:
                fertig.append(pruefe(e))
            except Fehler as fehler:
                raise Fehler(f"Etikett {n}: {fehler}" if len(roh) > 1 else str(fehler)) from None
        return fertig
    roh = anfrage["liste"]
    if not isinstance(roh, dict) or set(roh) - {"vorlage", "text", "zeilen"} or ("text" in roh) == ("zeilen" in roh):
        raise Fehler("\"liste\" hat eine \"vorlage\" und dazu \"text\" oder \"zeilen\".")
    vorlage = roh.get("vorlage") or {"text": "{*}"}
    if isinstance(vorlage, str):
        vorlage = ablage.vorlage(vorlage)
    if "text" in roh:
        zeilen = liste.tabelle(str(roh["text"]), platzhalter(pruefe(vorlage), auch_automatische=True))
    elif isinstance(roh["zeilen"], list):
        zeilen = [z if isinstance(z, dict) else dict(enumerate(z if isinstance(z, list) else [z], 1)) for z in roh["zeilen"]]
    else:
        raise Fehler("\"zeilen\" ist eine Liste, etwa [{\"Name\": \"Säge\"}].")
    return liste.etiketten(vorlage, zeilen)


def aufbereiten(anfrage):
    """Gibt (Etiketten, Satz, Titel) zurück."""
    alle = etiketten(anfrage)
    viele = sum(e["kopien"] for e in alle) > 1
    rand = anfrage.get("rand_mm")
    if rand is not None and not (isinstance(rand, (int, float)) and 0 <= rand <= 30):
        raise Fehler("\"rand_mm\" liegt zwischen 0 und 30.")
    satz = setze(alle, anfrage.get("art") or ("streifen" if viele else "einzeln"), anfrage.get("marken"),
                 2.5 if rand is None else rand, anfrage.get("gleich", True) is not False)
    titel = str(anfrage.get("titel") or "").strip()[:80] or kurzname(alle[0]) + (f" und {len(alle) - 1} weitere{'s' if len(alle) == 2 else ''}" if len(alle) > 1 else "")
    return alle, satz, titel
