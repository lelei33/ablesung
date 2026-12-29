"""Zählertausch eintragen, vorher ansehen, berichtigen und zurücknehmen."""
import datetime as dt
from contextlib import contextmanager

from app import kosten, pv, zaehler
from app.db import protokolliere
from app.pruefung import auf_monatsersten
from app.zaehler import ARTEN, EingabeFehler, datum_text, zahl


@contextmanager
def _ganz_oder_gar_nicht(db, behalten: bool = True):
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    db.execute("SAVEPOINT tausch")
    gelungen = False
    try:
        yield
        gelungen = True
    finally:
        if not (gelungen and behalten):
            db.execute("ROLLBACK TO tausch")
        db.execute("RELEASE tausch")


def _vorgaenger(db, geraet):
    return db.execute("SELECT * FROM zaehler WHERE art=? AND ausgebaut=? AND id<>? ORDER BY id DESC LIMIT 1",
                      (geraet["art"], geraet["eingebaut"], geraet["id"])).fetchone()


def _letzter_tausch(db, zaehler_id: int):
    """Neuer und alter Zähler. Nur der jeweils letzte Tausch einer Art lässt sich ändern."""
    neu = db.execute("SELECT * FROM zaehler WHERE id=? AND ausgebaut IS NULL", (zaehler_id,)).fetchone()
    alt = _vorgaenger(db, neu) if neu else None
    if alt is None:
        raise EingabeFehler("Nur der letzte Tausch eines Zählers lässt sich ändern.")
    return neu, alt


def _text(alt_nummer, ende, neu_nummer, start) -> str:
    return f"{alt_nummer}, Endstand {zahl(ende)}, danach {neu_nummer}, Anfangsstand {zahl(start)}"


def tausche(db, art: str, am: dt.date, ende: float, nummer: str, start: float, wer: str = "web") -> int:
    with _ganz_oder_gar_nicht(db):
        bisher = zaehler.aktueller(db, art)
        if bisher is None:
            raise EingabeFehler(f"Für {ARTEN.get(art, (art,))[0]} ist noch kein Zähler angelegt.")
        davor = _vorgaenger(db, bisher)
        if davor and (bisher["eingebaut"], davor["ende"], bisher["nummer"], bisher["start"]) == (
                am.isoformat(), ende, nummer, start):
            return bisher["id"]         # noch einmal abgeschickt
        if am.isoformat() <= bisher["eingebaut"]:
            raise EingabeFehler(f"Der jetzige Zähler {bisher['nummer']} ist seit {datum_text(_tag(bisher['eingebaut']))}"
                                " eingetragen. Einen falschen Tausch kannst du unter „Zähler & Preise“ berichtigen.")
        neu = zaehler.neuer(db, art, nummer, am, start)
        db.execute("UPDATE zaehler SET ausgebaut=?, ende=? WHERE id=?", (am.isoformat(), ende, bisher["id"]))
        _ordne_staende(db, bisher["id"], neu, am)
        protokolliere(db, wer, "zaehlertausch", f"{art} {am.isoformat()}", None,
                      _text(bisher["nummer"], ende, nummer, start))
        _rechne_nach(db, art, am, wer)
        return neu


def berichtige(db, zaehler_id: int, am: dt.date, ende: float, nummer: str, start: float, wer: str) -> None:
    with _ganz_oder_gar_nicht(db):
        neu, alt = _letzter_tausch(db, zaehler_id)
        if (neu["eingebaut"], alt["ende"], neu["nummer"], neu["start"]) == (am.isoformat(), ende, nummer, start):
            return
        if am.isoformat() <= alt["eingebaut"]:
            raise EingabeFehler("Der Tausch liegt nicht nach dem Einbau des bisherigen Zählers.")
        gleich = am.isoformat() == neu["eingebaut"]
        db.execute("UPDATE zaehler SET ausgebaut=?, ende=? WHERE id=?", (am.isoformat(), ende, alt["id"]))
        db.execute("UPDATE zaehler SET eingebaut=?, start=?, nummer=?, ungenau=? WHERE id=?",
                   (am.isoformat(), start, nummer, neu["ungenau"] if gleich else 0, neu["id"]))
        _ordne_staende(db, alt["id"], neu["id"], am)
        protokolliere(db, wer, "zaehlertausch", f"{neu['art']} {am.isoformat()}",
                      f"{datum_text(_tag(neu['eingebaut']))}: " + _text(alt["nummer"], alt["ende"], neu["nummer"],
                                                                      neu["start"]),
                      _text(alt["nummer"], ende, nummer, start))
        _rechne_nach(db, neu["art"], min(am, _tag(neu["eingebaut"])), wer)


def nimm_zurueck(db, zaehler_id: int, wer: str) -> None:
    with _ganz_oder_gar_nicht(db):
        neu, alt = _letzter_tausch(db, zaehler_id)
        db.execute("UPDATE ablesung SET zaehler_id=? WHERE zaehler_id=?", (alt["id"], neu["id"]))
        db.execute("DELETE FROM zaehler WHERE id=?", (neu["id"],))
        db.execute("UPDATE zaehler SET ausgebaut=NULL, ende=NULL WHERE id=?", (alt["id"],))
        _pruefe_staende(db, alt["id"])
        protokolliere(db, wer, "zaehlertausch", f"{neu['art']} {neu['eingebaut']}",
                      _text(alt["nummer"], alt["ende"], neu["nummer"], neu["start"]), "zurückgenommen")
        _rechne_nach(db, neu["art"], _tag(neu["eingebaut"]), wer)


def vorschau(db, art: str, am: dt.date, ende: float, nummer: str, start: float, zaehler_id: int | None = None) -> dict:
    """Verbrauch am alten Zähler bis zum Tausch und Zahl der Stände, die den Zähler wechseln. Schreibt nichts."""
    with _ganz_oder_gar_nicht(db, behalten=False):
        vorher = {z["id"]: z["zaehler_id"] for z in db.execute("SELECT id, zaehler_id FROM ablesung")}
        if zaehler_id is None:
            zaehler_id = tausche(db, art, am, ende, nummer, start)
        else:
            berichtige(db, zaehler_id, am, ende, nummer, start, "web")
        _, alt = _letzter_tausch(db, zaehler_id)
        letzter = db.execute("SELECT datum, stand FROM ablesung WHERE zaehler_id=? AND quelle<>'berechnet'"
                             " ORDER BY datum DESC LIMIT 1", (alt["id"],)).fetchone()
        seit, von = (letzter["datum"], letzter["stand"]) if letzter else (alt["eingebaut"], alt["start"])
        verschoben = sum(vorher.get(z["id"], z["zaehler_id"]) != z["zaehler_id"]
                         for z in db.execute("SELECT id, zaehler_id FROM ablesung WHERE quelle<>'berechnet'"))
        return dict(menge=round(ende - von, 3), seit=seit, verschoben=verschoben)


def _tag(text: str) -> dt.date:
    return dt.date.fromisoformat(text)


def _ordne_staende(db, alt_id: int, neu_id: int, am: dt.date) -> None:
    """Stände bis zum Tag des Tauschs gehören zum alten Zähler, spätere zum neuen."""
    db.execute("UPDATE ablesung SET zaehler_id=CASE WHEN datum<=? THEN ? ELSE ? END WHERE zaehler_id IN (?,?)",
               (am.isoformat(), alt_id, neu_id, alt_id, neu_id))
    for nummer in (alt_id, neu_id):
        _pruefe_staende(db, nummer)


def _pruefe_staende(db, zaehler_id: int) -> None:
    """Berechnete und umgerechnete Stände zählen nicht, sie werden danach neu bestimmt."""
    geraet = db.execute("SELECT * FROM zaehler WHERE id=?", (zaehler_id,)).fetchone()
    if geraet["ende"] is not None and geraet["ende"] < geraet["start"]:
        raise EingabeFehler(f"Der Endstand liegt unter dem Anfangsstand des Zählers ({zahl(geraet['start'])}).")
    letzter = geraet["start"]
    for z in db.execute("SELECT * FROM ablesung WHERE zaehler_id=? AND quelle NOT IN ('berechnet','geschaetzt')"
                        " ORDER BY datum", (zaehler_id,)).fetchall():
        wann = f"Stand {zahl(z['stand'])} vom {datum_text(_tag(z['datum']))}"
        if z["stand"] < geraet["start"] or (z["quelle"] != "excel" and z["stand"] < letzter):
            raise EingabeFehler(f"Das passt nicht zum {wann} auf Zähler {geraet['nummer']}. Bitte Tag und Stände prüfen.")
        if geraet["ende"] is not None and z["stand"] > geraet["ende"]:
            raise EingabeFehler(f"Der Endstand liegt unter dem {wann}.")
        letzter = max(letzter, z["stand"])


def _rechne_nach(db, art: str, ab: dt.date, wer: str) -> None:
    """Umgerechnete Stände, PV-Zwischenstände und berechnete Kosten ab dem Tausch."""
    for z in db.execute("SELECT a.* FROM ablesung a JOIN zaehler z ON z.id=a.zaehler_id WHERE z.art=? AND"
                        " a.quelle='geschaetzt' AND a.abgelesen_stand IS NOT NULL AND a.abgelesen_am>=?"
                        " ORDER BY a.datum", (art, ab.isoformat())).fetchall():
        am, tag = _tag(z["abgelesen_am"]), _tag(z["datum"])
        stand = auf_monatsersten(db, art, am, z["abgelesen_stand"], tag)[1]
        if stand < (zaehler.untergrenze(db, art, tag) or 0):
            raise EingabeFehler(f"Das passt nicht zur Ablesung {zahl(z['abgelesen_stand'])} vom {datum_text(am)}.")
        zaehler.setze_stand(db, art, tag, stand, "geschaetzt", wer, am, z["abgelesen_stand"])
    if art == "pv":
        pv.rechne_neu(db, ab, wer)
    if art in kosten.KOSTENARTEN:
        for m in db.execute("SELECT monat FROM monat WHERE fertig_am IS NOT NULL AND monat>=? ORDER BY monat",
                            (kosten.voriger(ab).isoformat(),)).fetchall():
            kosten.halte_fest(db, _tag(m["monat"]), wer, (art,))
