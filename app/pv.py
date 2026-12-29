"""PV-Zähler: berechnete Stände zwischen den Quartalsablesungen und Ausgleich bei einer Ablesung."""
import datetime as dt

from app import zaehler
from app.kosten import naechster, voriger
from app.zaehler import EingabeFehler

SCHAETZUNG = "pv_schaetzung"    # Rohwert je Monat, damit eine Korrektur wieder vom Original rechnet


def schaetze(ha_kwh: float, faktor: float, abzug: float) -> float:
    return max(0.0, ha_kwh * faktor - abzug)


def ist_quartal(datum: dt.date) -> bool:
    return datum.month in (1, 4, 7, 10)


def _merke(db, monat: dt.date, wert: float) -> None:
    db.execute("INSERT INTO verbrauchswert VALUES(?,?,?,'berechnet') ON CONFLICT(monat, art) DO UPDATE SET"
               " wert=excluded.wert", (monat.isoformat(), SCHAETZUNG, wert))


def _abgelesen(db) -> list[dt.date]:
    return [dt.date.fromisoformat(z[0]) for z in db.execute(
        "SELECT a.datum FROM ablesung a JOIN zaehler z ON z.id=a.zaehler_id WHERE z.art='pv'"
        " AND a.quelle<>'berechnet' ORDER BY a.datum")]


def abgeschlossen(db, datum: dt.date) -> bool:
    """Gibt es nach diesem Tag schon eine echte Ablesung?"""
    return any(d > datum for d in _abgelesen(db))


def _schreibe(db, tag: dt.date, fortlaufend: float, wer: str) -> None:
    wert = round(zaehler.stand_aus_fortlaufend(db, "pv", tag, fortlaufend), 2)
    ende = zaehler._zustaendig(db, "pv", tag)["ende"]
    zaehler.setze_stand(db, "pv", tag, wert if ende is None else min(wert, ende), "berechnet", wer)


def _roh(db, monat: dt.date) -> float | None:
    zeile = db.execute("SELECT wert FROM verbrauchswert WHERE monat=? AND art=?",
                       (monat.isoformat(), SCHAETZUNG)).fetchone()
    return zeile[0] if zeile else None


def _verteile(db, von: dt.date, bis: dt.date, wer: str) -> float | None:
    """Verteilt den Zuwachs zwischen zwei Ablesungen auf die Monate dazwischen. Liefert die Differenz zur Schätzung."""
    anfang = zaehler.fortlaufend(db, "pv", von)
    zuwachs = zaehler.fortlaufend(db, "pv", bis) - anfang
    monate, m = [], von.replace(day=1)
    while m < bis:
        monate.append(m)
        m = naechster(m)
    roh = [_roh(db, m) for m in monate]
    geschaetzt = None if None in roh else sum(roh)
    if geschaetzt:
        anteile = [r / geschaetzt for r in roh]
    else:
        anteile = [(naechster(m) - max(m, von)).days / (bis - von).days for m in monate]
    wert = anfang
    for m, anteil in zip(monate[:-1], anteile):
        wert += zuwachs * anteil
        _schreibe(db, naechster(m), wert, wer)
    return None if geschaetzt is None else round(zuwachs - geschaetzt, 2)


def rechne_neu(db, ab: dt.date, wer: str) -> None:
    """Bestimmt alle berechneten Stände seit der letzten Ablesung vor diesem Tag neu."""
    echte = _abgelesen(db)
    if not echte:
        return
    beginn = max((d for d in echte if d < ab), default=echte[0])
    echte = [d for d in echte if d >= beginn]
    for von, bis in zip(echte, echte[1:]):
        _verteile(db, von, bis, wer)
    tag = naechster(echte[-1])          # danach gibt es nur Schätzungen
    while zaehler.stand(db, "pv", tag) and (menge := _roh(db, voriger(tag))) is not None:
        vorher = zaehler.fortlaufend(db, "pv", voriger(tag))
        if vorher is None:
            return
        _schreibe(db, tag, vorher + menge, wer)
        tag = naechster(tag)


def setze_berechnet(db, datum: dt.date, schaetzung: float, wer: str) -> None:
    """Letzter Stand plus Schätzung. Ein abgelesener Stand wird nie überschrieben."""
    vorhanden = zaehler.stand(db, "pv", datum)
    vorher = zaehler.fortlaufend(db, "pv", voriger(datum))
    if vorher is None or (vorhanden and vorhanden["quelle"] != "berechnet"):
        return
    _merke(db, voriger(datum), schaetzung)
    if not abgeschlossen(db, datum):
        _schreibe(db, datum, vorher + schaetzung, wer)
    rechne_neu(db, datum, wer)


def gleiche_aus(db, datum: dt.date, stand: float, letzte_schaetzung: float | None, wer: str,
                quelle: str = "hand", **ablesung) -> float | None:
    """Setzt den abgelesenen Stand und verteilt die Differenz auf die Monate seit der letzten Ablesung.

    Liefert die Differenz zur Schätzung in kWh oder None, wenn für einen Monat keine Schätzung vorliegt.
    """
    letzte = max((d for d in _abgelesen(db) if d < datum), default=None)
    if letzte_schaetzung is not None:
        _merke(db, voriger(datum), letzte_schaetzung)
    if letzte and zaehler.fortlaufend(db, "pv", datum, stand) < zaehler.fortlaufend(db, "pv", letzte):
        raise EingabeFehler("Der Stand liegt unter der letzten Ablesung des PV-Zählers.")
    zaehler.setze_stand(db, "pv", datum, stand, quelle, wer, **ablesung)
    differenz = _verteile(db, letzte, datum, wer) if letzte else None
    rechne_neu(db, naechster(datum), wer)
    return differenz
