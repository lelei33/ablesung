"""Preise und Monatskosten. Ein Monat wird durch seinen ersten Tag bezeichnet."""
import calendar
import datetime as dt
from dataclasses import dataclass

from app import zaehler
from app.db import protokolliere
from app.zaehler import EingabeFehler

KOSTENARTEN = ("strom", "wasser", "waerme")
PREISARTEN = KOSTENARTEN + ("einspeisung",)


@dataclass
class Kosten:
    arbeit: float
    grund: float
    gesamt: float


def naechster(monat: dt.date) -> dt.date:
    return (monat.replace(day=1) + dt.timedelta(days=32)).replace(day=1)


def voriger(monat: dt.date) -> dt.date:
    return (monat.replace(day=1) - dt.timedelta(days=1)).replace(day=1)


def gueltiger_preis(db, art: str, monat: dt.date):
    ende = naechster(monat) - dt.timedelta(days=1)
    zeile = db.execute("SELECT * FROM preis WHERE art=? AND ab<=? ORDER BY ab DESC LIMIT 1",
                       (art, monat.isoformat())).fetchone()
    return zeile if zeile and (zeile["bis"] is None or zeile["bis"] >= ende.isoformat()) else None


def berechne(db, art: str, monat: dt.date) -> Kosten | None:
    preis = gueltiger_preis(db, art, monat)
    menge = zaehler.verbrauch(db, art, monat, naechster(monat))
    if preis is None or menge is None:
        return None
    steuer = 1 + preis["mwst"] / 100
    grund = preis["grund"]
    if preis["grund_je"] == "jahr":
        grund *= (naechster(monat) - monat).days / (366 if calendar.isleap(monat.year) else 365)
    arbeit = menge * preis["arbeit"] * steuer
    return Kosten(arbeit, grund * steuer, arbeit + grund * steuer)


def halte_fest(db, monat: dt.date, wer: str, arten: tuple[str, ...] = KOSTENARTEN) -> None:
    """Schreibt die berechneten Kosten eines Monats fest. Beträge aus Excel oder Rechnung bleiben unberührt."""
    for art in arten:
        alt = db.execute("SELECT * FROM monatskosten WHERE monat=? AND art=?", (monat.isoformat(), art)).fetchone()
        neu = berechne(db, art, monat)
        if neu is None or (alt and alt["quelle"] != "berechnet"):
            continue
        if alt and abs(alt["gesamt"] - neu.gesamt) < 1e-9:
            continue
        db.execute("INSERT INTO monatskosten(monat, art, arbeit, grund, gesamt, quelle) VALUES(?,?,?,?,?,'berechnet')"
                   " ON CONFLICT(monat, art) DO UPDATE SET arbeit=excluded.arbeit, grund=excluded.grund,"
                   " gesamt=excluded.gesamt", (monat.isoformat(), art, neu.arbeit, neu.grund, neu.gesamt))
        protokolliere(db, wer, "kosten", f"{art} {monat.isoformat()}", round(alt["gesamt"], 2) if alt else None,
                      round(neu.gesamt, 2))


def _pruefe_preis(preis: dict) -> dict:
    if preis.get("art") not in PREISARTEN:
        raise EingabeFehler("Unbekannte Preisart.")
    if preis.get("grund_je") not in ("jahr", "monat"):
        raise EingabeFehler("Bitte angeben, ob der Grundpreis je Jahr oder je Monat gilt.")
    try:
        ab = dt.date.fromisoformat(preis["ab"])
        bis = dt.date.fromisoformat(preis["bis"]) if preis.get("bis") else None
        werte = [float(preis[k]) for k in ("arbeit", "grund", "mwst")]
    except (KeyError, TypeError, ValueError):
        raise EingabeFehler("Der Preis ist unvollständig.") from None
    if min(werte) < 0:
        raise EingabeFehler("Preise dürfen nicht negativ sein.")
    if ab.day != 1:
        raise EingabeFehler("Ein Preis beginnt immer am Monatsersten.")
    if bis and (bis < ab or (bis + dt.timedelta(days=1)).day != 1):
        raise EingabeFehler("Das Ende muss der letzte Tag eines Monats nach dem Beginn sein.")
    if preis["art"] == "waerme" and bis is None:
        raise EingabeFehler("Bei Fernwärme bitte das Ende angeben, damit ein fehlender neuer Preis auffällt.")
    return dict(art=preis["art"], ab=ab.isoformat(), bis=bis.isoformat() if bis else None, arbeit=werte[0],
                grund=werte[1], grund_je=preis["grund_je"], mwst=werte[2], quelle=preis.get("quelle") or None)


def _schreibe_preis(db, p: dict) -> int:
    vortag = (dt.date.fromisoformat(p["ab"]) - dt.timedelta(days=1)).isoformat()
    db.execute("UPDATE preis SET bis=? WHERE id=(SELECT id FROM preis WHERE art=? AND ab<? ORDER BY ab DESC LIMIT 1)"
               " AND (bis IS NULL OR bis>?)", (vortag, p["art"], p["ab"], vortag))
    db.execute("INSERT INTO preis(art, ab, bis, arbeit, grund, grund_je, mwst, quelle)"
               " VALUES(:art,:ab,:bis,:arbeit,:grund,:grund_je,:mwst,:quelle) ON CONFLICT(art, ab) DO UPDATE SET"
               " bis=excluded.bis, arbeit=excluded.arbeit, grund=excluded.grund, grund_je=excluded.grund_je,"
               " mwst=excluded.mwst, quelle=excluded.quelle", p)
    return db.execute("SELECT id FROM preis WHERE art=? AND ab=?", (p["art"], p["ab"])).fetchone()[0]


def preis_vorschau(db, preis: dict) -> list[dict]:
    """Welche festgehaltenen Monate hätten mit diesem Preis andere Kosten? Schreibt nichts."""
    p = _pruefe_preis(preis)
    db.execute("SAVEPOINT vorschau")
    try:
        _schreibe_preis(db, p)
        ergebnis = []
        for zeile in db.execute("SELECT * FROM monatskosten WHERE art=? AND quelle='berechnet' AND monat>=?"
                                " ORDER BY monat", (p["art"], p["ab"])).fetchall():
            neu = berechne(db, p["art"], dt.date.fromisoformat(zeile["monat"]))
            if neu and abs(neu.gesamt - zeile["gesamt"]) >= 0.005:
                ergebnis.append(dict(monat=zeile["monat"], alt=zeile["gesamt"], neu=neu.gesamt))
        return ergebnis
    finally:
        db.execute("ROLLBACK TO vorschau")
        db.execute("RELEASE vorschau")


def preis_eintragen(db, preis: dict, monate_neu: list[dt.date], wer: str) -> int:
    p = _pruefe_preis(preis)
    alt = db.execute("SELECT * FROM preis WHERE art=? AND ab=?", (p["art"], p["ab"])).fetchone()
    nummer = _schreibe_preis(db, p)
    if wer != "import":
        def text(z):
            return (f"{z['arbeit']} + {z['grund']} je {z['grund_je']}, {z['mwst']} % MwSt., "
                    f"bis {z['bis'] or 'offen'}")
        protokolliere(db, wer, "preis", f"{p['art']} ab {p['ab']}", text(alt) if alt else None, text(p))
    offen = db.execute("SELECT monat FROM monat WHERE fertig_am IS NOT NULL AND monat>=? AND monat NOT IN"
                       " (SELECT monat FROM monatskosten WHERE art=?)", (p["ab"], p["art"])).fetchall()
    for monat in {*monate_neu, *(dt.date.fromisoformat(z[0]) for z in offen)}:
        halte_fest(db, monat, wer, (p["art"],))
    return nummer


def ersparnis(db, monat: dt.date) -> float | None:
    """Wert des selbst verbrauchten PV-Stroms zum Arbeitspreis brutto.

    Ohne hinterlegten Preis gilt der Durchschnitt aus dem festgehaltenen Rechnungsbetrag des Monats.
    """
    ende = naechster(monat)
    eigen = zaehler.eigenverbrauch(db, monat, ende)
    if eigen is None:
        return None
    preis = gueltiger_preis(db, "strom", monat)
    if preis:
        return eigen * preis["arbeit"] * (1 + preis["mwst"] / 100)
    fest = db.execute("SELECT arbeit FROM monatskosten WHERE monat=? AND art='strom'", (monat.isoformat(),)).fetchone()
    bezug = zaehler.verbrauch(db, "strom", monat, ende)
    return eigen * fest["arbeit"] / bezug if fest and fest["arbeit"] is not None and bezug else None
