import pytest

from app import monat, tausch
from app.kosten import halte_fest
from app.zaehler import EingabeFehler, neuer, setze_stand, stand, verbrauch
from tests import beispiel
from tests.conftest import D

SEP, OKT, NOV = D("2026-09-01"), D("2026-10-01"), D("2026-11-01")


@pytest.fixture
def wasser(db):
    neuer(db, "wasser", "TEST-W1", D("2026-01-01"), 0)
    setze_stand(db, "wasser", SEP, 783, "hand")
    return db


def anzahl(db):
    return db.execute("SELECT count(*) FROM zaehler").fetchone()[0]


def test_wiederholter_tausch_wird_nicht_doppelt_angelegt(wasser):
    erster = tausch.tausche(wasser, "wasser", D("2026-09-11"), 787, "TEST-W2", 0)
    assert tausch.tausche(wasser, "wasser", D("2026-09-11"), 787, "TEST-W2", 0) == erster
    setze_stand(wasser, "wasser", OKT, 7, "hand")
    assert anzahl(wasser) == 2 and verbrauch(wasser, "wasser", SEP, OKT) == 11


def test_abweichender_zweiter_tausch_am_selben_tag_wird_abgelehnt(wasser):
    tausch.tausche(wasser, "wasser", D("2026-09-11"), 787, "TEST-W2", 0)
    with pytest.raises(EingabeFehler):
        tausch.tausche(wasser, "wasser", D("2026-09-11"), 788, "TEST-W2", 0)
    assert anzahl(wasser) == 2


def test_spaeter_eingetragener_tausch_nimmt_spaetere_staende_mit(wasser):
    """Der Oktoberstand kam schon vom neuen Zähler, der Tausch wird erst danach eingetragen."""
    setze_stand(wasser, "wasser", OKT, 790, "hand")
    tausch.tausche(wasser, "wasser", D("2026-09-11"), 787, "TEST-W2", 780)
    assert verbrauch(wasser, "wasser", SEP, OKT) == 14
    z = stand(wasser, "wasser", OKT)
    assert wasser.execute("SELECT nummer FROM zaehler WHERE id=?", (z["zaehler_id"],)).fetchone()[0] == "TEST-W2"


def test_endstand_und_tag_berichtigen(wasser):
    neu = tausch.tausche(wasser, "wasser", D("2026-09-11"), 7870, "TEST-W2", 0)
    setze_stand(wasser, "wasser", OKT, 7, "hand")
    setze_stand(wasser, "wasser", NOV, 20, "hand")
    tausch.berichtige(wasser, neu, D("2026-09-12"), 787, "TEST-W3", 1, "web")
    assert verbrauch(wasser, "wasser", SEP, OKT) == 10 and verbrauch(wasser, "wasser", OKT, NOV) == 13
    assert [tuple(z) for z in wasser.execute("SELECT nummer, eingebaut, ausgebaut, start, ende FROM zaehler ORDER BY id")] == [
        ("TEST-W1", "2026-01-01", "2026-09-12", 0, 787), ("TEST-W3", "2026-09-12", None, 1, None)]
    assert wasser.execute("SELECT count(*) FROM verlauf WHERE was='zaehlertausch'").fetchone()[0] == 2


@pytest.mark.parametrize("am,ende,start", [("2026-09-11", 700, 0), ("2026-09-11", 787, 8), ("2025-12-01", 787, 0),
                                          ("2026-10-15", 787, 0)])
def test_unmoegliche_berichtigung_aendert_nichts(wasser, am, ende, start):
    neu = tausch.tausche(wasser, "wasser", D("2026-09-11"), 787, "TEST-W2", 0)
    setze_stand(wasser, "wasser", OKT, 7, "hand")
    if am == "2026-10-15":      # der Oktoberstand 7 gehörte dann zum alten Zähler und läge unter 783
        ende = 6
    with pytest.raises(EingabeFehler):
        tausch.berichtige(wasser, neu, D(am), ende, "TEST-W2", start, "web")
    assert verbrauch(wasser, "wasser", SEP, OKT) == 11


def test_oktoberstand_faellt_nicht_auf_den_alten_zaehler_zurueck(wasser):
    neu = tausch.tausche(wasser, "wasser", D("2026-09-11"), 787, "TEST-W2", 0)
    setze_stand(wasser, "wasser", OKT, 7, "hand")
    with pytest.raises(EingabeFehler):
        tausch.berichtige(wasser, neu, D("2026-10-15"), 787, "TEST-W2", 0, "web")


def test_tausch_zuruecknehmen(wasser):
    neu = tausch.tausche(wasser, "wasser", D("2026-09-11"), 787, "TEST-W2", 0)
    setze_stand(wasser, "wasser", OKT, 795, "hand")
    tausch.nimm_zurueck(wasser, neu, "web")
    assert anzahl(wasser) == 1 and verbrauch(wasser, "wasser", SEP, OKT) == 12
    with pytest.raises(EingabeFehler):
        tausch.nimm_zurueck(wasser, 1, "web")


def test_zuruecknehmen_mit_kleinerem_stand_wird_abgelehnt(wasser):
    neu = tausch.tausche(wasser, "wasser", D("2026-09-11"), 787, "TEST-W2", 0)
    setze_stand(wasser, "wasser", OKT, 7, "hand")
    with pytest.raises(EingabeFehler):
        tausch.nimm_zurueck(wasser, neu, "web")
    assert anzahl(wasser) == 2


def test_vorschau_schreibt_nichts(wasser):
    setze_stand(wasser, "wasser", OKT, 790, "hand")
    v = tausch.vorschau(wasser, "wasser", D("2026-09-11"), 787, "TEST-W2", 780)
    assert v == dict(menge=4, seit="2026-09-01", verschoben=1)
    assert anzahl(wasser) == 1 and stand(wasser, "wasser", OKT)["zaehler_id"] == 1


def test_berichtigung_rechnet_kosten_neu_aber_nicht_die_aus_excel(db):
    from app.importer import importiere
    importiere(db, beispiel.excel(), beispiel.startdaten())
    setze_stand(db, "wasser", D("2026-04-01"), 16, "hand")
    neu = tausch.tausche(db, "wasser", D("2026-04-10"), 50, "TEST-W3", 0)
    setze_stand(db, "wasser", D("2026-05-01"), 4, "hand")
    db.execute("INSERT INTO monat(monat, fertig_am, version) VALUES('2026-04-01','x',1)")
    halte_fest(db, D("2026-04-01"), "web")

    def betrag(m):
        return db.execute("SELECT gesamt FROM monatskosten WHERE monat=? AND art='wasser'", (m,)).fetchone()[0]
    assert betrag("2026-04-01") == pytest.approx(10 + 2 * 38)
    excel = betrag("2026-02-01")
    tausch.berichtige(db, neu, D("2026-04-10"), 20, "TEST-W3", 0, "web")
    assert betrag("2026-04-01") == pytest.approx(10 + 2 * 8) and betrag("2026-02-01") == excel


def test_spaete_ablesung_wird_nach_tausch_neu_umgerechnet(wasser):
    """Am 11.10. standen auf dem neuen Zähler 30. Der Tausch wird erst danach eingetragen."""
    setze_stand(wasser, "wasser", OKT, 785, "geschaetzt", abgelesen_am=D("2026-10-11"), abgelesen_stand=30)
    tausch.tausche(wasser, "wasser", D("2026-09-11"), 793, "TEST-W2", 0)
    assert verbrauch(wasser, "wasser", SEP, OKT) == pytest.approx(30)      # 40 m³ in 40 Tagen


def test_pv_zwischenstaende_folgen_dem_tausch(db):
    from app import pv
    neuer(db, "pv", "TEST-P1", D("2027-01-01"), 0)
    setze_stand(db, "pv", D("2027-01-01"), 1000, "hand")
    pv.setze_berechnet(db, D("2027-02-01"), 100, "web")
    pv.setze_berechnet(db, D("2027-03-01"), 200, "web")
    tausch.tausche(db, "pv", D("2027-02-10"), 1150, "TEST-P2", 0)
    assert [verbrauch(db, "pv", D(a), D(b)) for a, b in (("2027-01-01", "2027-02-01"), ("2027-02-01", "2027-03-01"))
            ] == [100, 200]


def test_stand_am_tauschtag_fragt_nicht_nach_einem_neuen_tausch(wasser):
    from app.pruefung import pruefe
    tausch.tausche(wasser, "wasser", OKT, 790, "TEST-W2", 0)
    h = pruefe(wasser, "wasser", OKT, 0)[0]
    assert (h.stufe, h.code) == ("frage", "tauschtag") and "790" in h.text
    assert pruefe(wasser, "wasser", OKT, 790) == []
