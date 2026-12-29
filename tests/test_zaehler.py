import pytest

from app.zaehler import (EingabeFehler, autarkie, neuer, setze_stand, stand, tausche, verbrauch)
from tests.conftest import D


def test_verbrauch_ohne_tausch(db):
    neuer(db, "wasser", "TEST-W1", D("2025-08-01"), 100)
    setze_stand(db, "wasser", D("2025-08-01"), 100, "hand")
    setze_stand(db, "wasser", D("2025-09-01"), 112, "hand")
    assert verbrauch(db, "wasser", D("2025-08-01"), D("2025-09-01")) == 12


def test_verbrauch_ueber_tausch(db):
    neuer(db, "wasser", "TEST-W1", D("2025-09-01"), 783)
    setze_stand(db, "wasser", D("2025-09-01"), 783, "hand")
    tausche(db, "wasser", D("2025-09-11"), 787, "TEST-W2", 0)
    setze_stand(db, "wasser", D("2025-10-01"), 7, "hand")
    assert verbrauch(db, "wasser", D("2025-09-01"), D("2025-10-01")) == 11


def test_stand_am_tauschtag_gehoert_zum_alten_zaehler(db):
    neuer(db, "waerme", "TEST-F1", D("2026-03-01"), 35)
    tausche(db, "waerme", D("2026-04-01"), 35.929, "TEST-F2", 0)
    setze_stand(db, "waerme", D("2026-04-01"), 35.929, "hand")
    setze_stand(db, "waerme", D("2026-05-01"), 0.457, "hand")
    assert verbrauch(db, "waerme", D("2026-04-01"), D("2026-05-01")) == pytest.approx(0.457)


def test_tausch_mit_ende_unter_letztem_stand_wird_abgelehnt(db):
    neuer(db, "wasser", "TEST-W1", D("2025-09-01"), 0)
    setze_stand(db, "wasser", D("2025-09-01"), 783, "hand")
    with pytest.raises(EingabeFehler):
        tausche(db, "wasser", D("2025-09-11"), 780, "TEST-W2", 0)
    assert db.execute("SELECT count(*) FROM zaehler").fetchone()[0] == 1


def test_tausch_vor_vorhandenen_staenden_wird_abgelehnt(db):
    neuer(db, "wasser", "TEST-W1", D("2025-09-01"), 0)
    setze_stand(db, "wasser", D("2025-10-01"), 20, "hand")
    with pytest.raises(EingabeFehler):
        tausche(db, "wasser", D("2025-09-11"), 25, "TEST-W2", 0)


def test_fehlender_stand_ergibt_none(db):
    neuer(db, "wasser", "TEST-W1", D("2025-08-01"), 100)
    setze_stand(db, "wasser", D("2025-08-01"), 100, "hand")
    assert verbrauch(db, "wasser", D("2025-08-01"), D("2025-09-01")) is None


def test_stand_ohne_zaehler_wird_abgelehnt(db):
    with pytest.raises(EingabeFehler):
        setze_stand(db, "garten", D("2025-08-01"), 1, "hand")


def test_autarkie(db):
    for art, ende in (("strom", 100), ("pv", 400), ("einspeisung", 100)):
        neuer(db, art, "TEST-" + art, D("2025-01-01"), 0)
        setze_stand(db, art, D("2025-01-01"), 0, "hand")
        setze_stand(db, art, D("2025-02-01"), ende, "hand")
    assert autarkie(db, D("2025-01-01"), D("2025-02-01")) == pytest.approx(0.75)


def test_aenderung_steht_im_verlauf(db):
    neuer(db, "wasser", "TEST-W1", D("2025-08-01"), 100)
    setze_stand(db, "wasser", D("2025-09-01"), 112, "hand")
    setze_stand(db, "wasser", D("2025-09-01"), 113, "hand")
    zeile = db.execute("SELECT * FROM verlauf WHERE was='stand' ORDER BY id DESC").fetchone()
    assert (zeile["alt"], zeile["neu"], zeile["wer"]) == ("112.0", "113.0", "web")
    assert stand(db, "wasser", D("2025-09-01"))["stand"] == 113
