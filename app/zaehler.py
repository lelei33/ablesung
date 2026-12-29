"""Zähler, Stände, Zählertausch und Verbrauch.

Jeder Stand wird in einen fortlaufenden Wert über alle Zähler einer Art umgerechnet. Der Verbrauch ist die
Differenz zweier fortlaufender Werte. Ein Stand am Tag des Tauschs gehört zum alten Zähler.
"""
import datetime as dt
import sqlite3

from app.db import jetzt, protokolliere

ARTEN = {
    "wasser": ("Wasser", "m³"), "garten": ("Gartenwasser", "m³"), "strom": ("Strombezug", "kWh"),
    "einspeisung": ("Einspeisung", "kWh"), "pv": ("PV-Produktion", "kWh"), "waerme": ("Fernwärme", "MWh"),
}


class EingabeFehler(ValueError):
    """Fehler, dessen Text dem Nutzer angezeigt wird."""


def zahl(wert: float) -> str:
    text = f"{wert:,.3f}".rstrip("0").rstrip(".")
    return text.replace(",", "#").replace(".", ",").replace("#", ".")


def datum_text(datum: dt.date) -> str:
    return datum.strftime("%d.%m.%Y")


def neuer(db, art: str, nummer: str, eingebaut: dt.date, start: float, ungenau: bool = False) -> int:
    if art not in ARTEN:
        raise EingabeFehler(f"Unbekannte Zählerart: {art}")
    return db.execute("INSERT INTO zaehler(art, nummer, eingebaut, start, ungenau) VALUES(?,?,?,?,?)",
                      (art, nummer, eingebaut.isoformat(), start, int(ungenau))).lastrowid


def aktueller(db, art: str) -> sqlite3.Row | None:
    return db.execute("SELECT * FROM zaehler WHERE art=? AND ausgebaut IS NULL ORDER BY eingebaut DESC, id DESC",
                      (art,)).fetchone()


def _zustaendig(db, art: str, datum: dt.date) -> sqlite3.Row | None:
    tag = datum.isoformat()
    return db.execute("SELECT * FROM zaehler WHERE art=? AND eingebaut<=? AND (ausgebaut IS NULL OR ausgebaut>=?)"
                      " ORDER BY eingebaut, id LIMIT 1", (art, tag, tag)).fetchone()


def tausche(db, art: str, am: dt.date, ende: float, nummer: str, start: float, ungenau: bool = False,
            wer: str = "web") -> int:
    alt = aktueller(db, art)
    if alt is None:
        raise EingabeFehler(f"Für {ARTEN[art][0]} ist noch kein Zähler angelegt.")
    if am.isoformat() < alt["eingebaut"]:
        raise EingabeFehler("Der Tausch liegt vor dem Einbau des bisherigen Zählers.")
    letzter = db.execute("SELECT * FROM ablesung WHERE zaehler_id=? ORDER BY datum DESC LIMIT 1",
                         (alt["id"],)).fetchone()
    if letzter and letzter["datum"] > am.isoformat():
        raise EingabeFehler("Für den bisherigen Zähler gibt es schon einen Stand nach diesem Tag. "
                            "Bitte das Datum prüfen oder den Stand zuerst berichtigen.")
    mindestens = max(alt["start"], letzter["stand"] if letzter else alt["start"])
    if ende < mindestens:
        raise EingabeFehler(f"Der Endstand liegt unter dem letzten Stand ({zahl(mindestens)}).")
    db.execute("UPDATE zaehler SET ausgebaut=?, ende=? WHERE id=?", (am.isoformat(), ende, alt["id"]))
    neu = neuer(db, art, nummer, am, start, ungenau)
    protokolliere(db, wer, "zaehlertausch", f"{art} {am.isoformat()}", f"{alt['nummer']}, Endstand {ende}",
                  f"{nummer}, Anfangsstand {start}")
    return neu


def setze_stand(db, art: str, datum: dt.date, stand: float, quelle: str, wer: str = "web",
                abgelesen_am: dt.date | None = None, abgelesen_stand: float | None = None,
                notiz: str | None = None) -> int:
    geraet = _zustaendig(db, art, datum)
    if geraet is None:
        raise EingabeFehler(f"Für {ARTEN.get(art, (art,))[0]} ist am {datum_text(datum)} kein Zähler angelegt.")
    if geraet["ausgebaut"] and stand > geraet["ende"]:
        raise EingabeFehler(f"Der Stand liegt über dem Endstand des ausgebauten Zählers ({zahl(geraet['ende'])}).")
    stand = float(stand)
    am = abgelesen_am.isoformat() if abgelesen_am else None
    alt = db.execute("SELECT * FROM ablesung WHERE zaehler_id=? AND datum=?",
                     (geraet["id"], datum.isoformat())).fetchone()
    if alt and (alt["stand"], alt["quelle"], alt["abgelesen_am"], alt["abgelesen_stand"]) == (
            stand, quelle, am, abgelesen_stand):
        return alt["id"]
    if alt:
        db.execute("UPDATE ablesung SET stand=?, quelle=?, abgelesen_am=?, abgelesen_stand=?, notiz=coalesce(?, notiz),"
                   " geaendert=? WHERE id=?", (stand, quelle, am, abgelesen_stand, notiz, jetzt(), alt["id"]))
        nummer = alt["id"]
    else:
        nummer = db.execute("INSERT INTO ablesung(zaehler_id, datum, stand, quelle, abgelesen_am, abgelesen_stand,"
                            " notiz, geaendert) VALUES(?,?,?,?,?,?,?,?)",
                            (geraet["id"], datum.isoformat(), stand, quelle, am, abgelesen_stand, notiz,
                             jetzt())).lastrowid
    if wer != "import":
        protokolliere(db, wer, "stand", f"{art} {datum.isoformat()}", alt["stand"] if alt else None, stand)
    return nummer


def stand(db, art: str, datum: dt.date) -> sqlite3.Row | None:
    geraet = _zustaendig(db, art, datum)
    if geraet is None:
        return None
    return db.execute("SELECT * FROM ablesung WHERE zaehler_id=? AND datum=?",
                      (geraet["id"], datum.isoformat())).fetchone()


def letzter_vor(db, art: str, datum: dt.date) -> sqlite3.Row | None:
    """Letzte Ablesung vor diesem Tag, über alle Zähler der Art."""
    return db.execute("SELECT a.*, z.nummer, z.ausgebaut, z.ende FROM ablesung a JOIN zaehler z ON z.id=a.zaehler_id"
                      " WHERE z.art=? AND a.datum<? ORDER BY a.datum DESC LIMIT 1", (art, datum.isoformat())).fetchone()


def fortlaufend(db, art: str, datum: dt.date, stand_neu: float | None = None) -> float | None:
    """Stand über alle Zähler hinweg; mit stand_neu für einen noch nicht gespeicherten Stand."""
    geraet = _zustaendig(db, art, datum)
    if geraet is None:
        return None
    if stand_neu is None:
        zeile = stand(db, art, datum)
        if zeile is None:
            return None
        stand_neu = zeile["stand"]
    frueher = db.execute("SELECT coalesce(sum(ende - start), 0) FROM zaehler WHERE art=? AND ausgebaut IS NOT NULL"
                         " AND ausgebaut<? AND id<>?", (art, datum.isoformat(), geraet["id"])).fetchone()[0]
    return frueher + stand_neu - geraet["start"]


def verbrauch(db, art: str, von: dt.date, bis: dt.date) -> float | None:
    a, b = fortlaufend(db, art, von), fortlaufend(db, art, bis)
    return None if a is None or b is None else round(b - a, 6)


def eigenverbrauch(db, von: dt.date, bis: dt.date) -> float | None:
    pv, einspeisung = verbrauch(db, "pv", von, bis), verbrauch(db, "einspeisung", von, bis)
    return None if pv is None or einspeisung is None else round(pv - einspeisung, 6)


def autarkie(db, von: dt.date, bis: dt.date) -> float | None:
    bezug, eigen = verbrauch(db, "strom", von, bis), eigenverbrauch(db, von, bis)
    if bezug is None or eigen is None or bezug + eigen <= 0:
        return None
    return 1 - bezug / (bezug + eigen)


def stand_aus_fortlaufend(db, art: str, datum: dt.date, wert: float) -> float:
    """Umkehrung von fortlaufend(): Stand auf dem Zähler, der an diesem Tag zuständig ist."""
    geraet = _zustaendig(db, art, datum)
    if geraet is None:
        raise EingabeFehler(f"Für {ARTEN[art][0]} ist am {datum_text(datum)} kein Zähler angelegt.")
    return wert - fortlaufend(db, art, datum, geraet["start"]) + geraet["start"]


def untergrenze(db, art: str, datum: dt.date) -> float | None:
    """Kleinster möglicher Stand an diesem Tag: letzter abgelesener Stand oder Anfangsstand des Zählers."""
    geraet = _zustaendig(db, art, datum)
    if geraet is None:
        return None
    zeile = db.execute("SELECT max(stand) FROM ablesung WHERE zaehler_id=? AND datum<? AND quelle<>'berechnet'",
                       (geraet["id"], datum.isoformat())).fetchone()
    return geraet["start"] if zeile[0] is None else zeile[0]


def obergrenze(db, art: str, datum: dt.date) -> float | None:
    """Größter möglicher Stand an diesem Tag, wenn es schon spätere Stände oder einen Endstand gibt."""
    geraet = _zustaendig(db, art, datum)
    if geraet is None:
        return None
    zeile = db.execute("SELECT min(stand) FROM ablesung WHERE zaehler_id=? AND datum>? AND quelle<>'berechnet'",
                       (geraet["id"], datum.isoformat())).fetchone()
    werte = [w for w in (zeile[0], geraet["ende"]) if w is not None]
    return min(werte) if werte else None
