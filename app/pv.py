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


def setze_berechnet(db, datum: dt.date, schaetzung: float, wer: str) -> None:
    """Letzter Stand plus Schätzung. Ein abgelesener Stand wird nie überschrieben."""
    vorhanden = zaehler.stand(db, "pv", datum)
    vorher = zaehler.fortlaufend(db, "pv", voriger(datum))
    if vorher is None or (vorhanden and vorhanden["quelle"] != "berechnet"):
        return
    _merke(db, voriger(datum), schaetzung)
    wert = zaehler.stand_aus_fortlaufend(db, "pv", datum, vorher + schaetzung)
    zaehler.setze_stand(db, "pv", datum, round(wert, 2), "berechnet", wer)


def gleiche_aus(db, datum: dt.date, stand: float, letzte_schaetzung: float | None, wer: str,
                quelle: str = "hand", **ablesung) -> float | None:
    """Setzt den abgelesenen Stand und verteilt die Differenz auf die Monate seit der letzten Ablesung.

    Liefert die Differenz zur Schätzung in kWh oder None, wenn für einen Monat keine Schätzung vorliegt.
    """
    letzte = db.execute("SELECT max(a.datum) FROM ablesung a JOIN zaehler z ON z.id=a.zaehler_id WHERE z.art='pv'"
                        " AND a.quelle<>'berechnet' AND a.datum<?", (datum.isoformat(),)).fetchone()[0]
    if letzte_schaetzung is not None:
        _merke(db, voriger(datum), letzte_schaetzung)
    if letzte is None:
        zaehler.setze_stand(db, "pv", datum, stand, quelle, wer, **ablesung)
        return None
    von = dt.date.fromisoformat(letzte)
    anfang = zaehler.fortlaufend(db, "pv", von)
    zuwachs = zaehler.fortlaufend(db, "pv", datum, stand) - anfang
    if zuwachs < 0:
        raise EingabeFehler("Der Stand liegt unter der letzten Ablesung des PV-Zählers.")
    monate = []
    m = von.replace(day=1)
    while m < datum:
        monate.append(m)
        m = naechster(m)
    roh = [db.execute("SELECT wert FROM verbrauchswert WHERE monat=? AND art=?",
                      (m.isoformat(), SCHAETZUNG)).fetchone() for m in monate]
    geschaetzt = sum(z[0] for z in roh) if all(roh) else None
    if geschaetzt:
        anteile = [z[0] / geschaetzt for z in roh]
    else:
        anteile = [(naechster(m) - max(m, von)).days / (datum - von).days for m in monate]
    wert = anfang
    for m, anteil in zip(monate[:-1], anteile):
        wert += zuwachs * anteil
        tag = naechster(m)
        zaehler.setze_stand(db, "pv", tag, round(zaehler.stand_aus_fortlaufend(db, "pv", tag, wert), 2),
                            "berechnet", wer)
    zaehler.setze_stand(db, "pv", datum, stand, quelle, wer, **ablesung)
    return None if geschaetzt is None else round(zuwachs - geschaetzt, 2)
