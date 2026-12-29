import pytest

from app import pv
from app.zaehler import EingabeFehler, neuer, setze_stand, stand
from tests.conftest import D


def test_schaetzung():
    assert pv.schaetze(539.9, 0.984, 3.6) == pytest.approx(527.66, abs=0.01)
    assert pv.schaetze(2, 0.984, 3.6) == 0


def test_quartal():
    assert [m for m in range(1, 13) if pv.ist_quartal(D(f"2027-{m:02}-01"))] == [1, 4, 7, 10]


def werte(db, *tage):
    return [stand(db, "pv", D(t))["stand"] for t in tage]


def anfang(db):
    neuer(db, "pv", "TEST-P1", D("2027-01-01"), 0)
    setze_stand(db, "pv", D("2027-01-01"), 1000, "hand")


def test_ausgleich_anteilig(db):
    anfang(db)
    pv.setze_berechnet(db, D("2027-02-01"), 100, "web")
    pv.setze_berechnet(db, D("2027-03-01"), 200, "web")
    assert werte(db, "2027-02-01", "2027-03-01") == [1100, 1300]
    assert pv.gleiche_aus(db, D("2027-04-01"), 1440, 100, "web") == pytest.approx(40)
    assert werte(db, "2027-02-01", "2027-03-01", "2027-04-01") == [1110, 1330, 1440]
    assert stand(db, "pv", D("2027-02-01"))["quelle"] == "berechnet"
    assert stand(db, "pv", D("2027-04-01"))["quelle"] == "hand"


def test_zweiter_ausgleich_rechnet_vom_ersten_weiter(db):
    """Korrigierte Quartalsablesung: das Verhältnis der Monate bleibt gleich."""
    anfang(db)
    pv.setze_berechnet(db, D("2027-02-01"), 100, "web")
    pv.setze_berechnet(db, D("2027-03-01"), 200, "web")
    pv.gleiche_aus(db, D("2027-04-01"), 1440, 100, "web")
    pv.gleiche_aus(db, D("2027-04-01"), 1400, 100, "web")
    assert werte(db, "2027-02-01", "2027-03-01", "2027-04-01") == pytest.approx([1100, 1300, 1400])


def test_ausgleich_ohne_schaetzung_nach_tagen(db):
    anfang(db)
    assert pv.gleiche_aus(db, D("2027-04-01"), 1900, None, "web") is None
    assert werte(db, "2027-02-01", "2027-03-01", "2027-04-01") == [1310, 1590, 1900]


def test_abgelesene_staende_bleiben(db):
    anfang(db)
    setze_stand(db, "pv", D("2027-02-01"), 1150, "hand")
    pv.setze_berechnet(db, D("2027-03-01"), 200, "web")
    pv.gleiche_aus(db, D("2027-04-01"), 1550, 200, "web")
    assert werte(db, "2027-02-01", "2027-03-01", "2027-04-01") == [1150, 1350, 1550]


def test_ablesung_unter_letztem_echten_stand_wird_abgelehnt(db):
    anfang(db)
    pv.setze_berechnet(db, D("2027-02-01"), 100, "web")
    with pytest.raises(EingabeFehler):
        pv.gleiche_aus(db, D("2027-04-01"), 990, 100, "web")


def quartal(db):
    anfang(db)
    setze_stand(db, "pv", D("2027-04-01"), 1210, "hand")
    for tag in ("2027-05-01", "2027-06-01"):
        pv.setze_berechnet(db, D(tag), 150, "web")


def test_korrigierte_ablesung_verschiebt_auch_die_monate_danach(db):
    quartal(db)
    pv.gleiche_aus(db, D("2027-07-01"), 1660, 150, "web")
    pv.gleiche_aus(db, D("2027-04-01"), 1360, None, "web")
    assert werte(db, "2027-05-01", "2027-06-01", "2027-07-01") == [1460, 1560, 1660]


def test_korrigierte_ablesung_ohne_spaetere_rechnet_schaetzungen_weiter(db):
    quartal(db)
    pv.gleiche_aus(db, D("2027-04-01"), 1410, None, "web")
    assert werte(db, "2027-05-01", "2027-06-01") == [1560, 1710]


def test_neue_schaetzung_im_abgeschlossenen_quartal_hebt_ausgleich_nicht_auf(db):
    quartal(db)
    pv.gleiche_aus(db, D("2027-07-01"), 1810, 150, "web")
    pv.setze_berechnet(db, D("2027-05-01"), 150, "web")
    assert werte(db, "2027-05-01", "2027-06-01", "2027-07-01") == [1410, 1610, 1810]


def test_neue_schaetzung_im_offenen_quartal_schiebt_folgemonat(db):
    quartal(db)
    pv.setze_berechnet(db, D("2027-05-01"), 170, "web")
    assert werte(db, "2027-05-01", "2027-06-01") == [1380, 1530]
