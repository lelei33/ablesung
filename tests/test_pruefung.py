import pytest

from app.pruefung import auf_monatsersten, lies_zahl, pruefe
from app.zaehler import EingabeFehler, neuer, setze_stand
from tests.conftest import D


@pytest.mark.parametrize("text,erwartet", [("3,112", 3.112), ("3.112", 3.112), ("1.234,5", 1234.5),
                                           ("1,234.5", 1234.5), (" 194 ", 194), ("12 345,6", 12345.6), ("0", 0)])
def test_lies_zahl(text, erwartet):
    assert lies_zahl(text) == erwartet


@pytest.mark.parametrize("text", ["", "abc", "-5", "1,2,3", "1.2.3", "nan", "inf", "1e5", ",", "1.234,5,6"])
def test_lies_zahl_lehnt_ab(text):
    with pytest.raises(EingabeFehler):
        lies_zahl(text)


def codes(hinweise):
    return [(h.stufe, h.code) for h in hinweise]


def test_kleinerer_stand_fragt_nach_tausch(db):
    neuer(db, "wasser", "TEST-W1", D("2026-01-01"), 0)
    setze_stand(db, "wasser", D("2026-01-01"), 100, "hand")
    assert codes(pruefe(db, "wasser", D("2026-02-01"), 99)) == [("frage", "zaehlertausch")]
    assert codes(pruefe(db, "wasser", D("2026-02-01"), 100)) == []


def vorjahre(db):
    """Januar 2025 und Januar 2026 je 10 m³."""
    neuer(db, "wasser", "TEST-W1", D("2025-01-01"), 0)
    for tag, wert in (("2025-01-01", 0), ("2025-02-01", 10), ("2026-01-01", 100), ("2026-02-01", 110),
                      ("2027-01-01", 200)):
        setze_stand(db, "wasser", D(tag), wert, "hand")


@pytest.mark.parametrize("menge,erwartet", [(15.1, True), (14.9, False), (4.9, True), (5.1, False)])
def test_warnung_ab_50_prozent_abweichung(db, menge, erwartet):
    vorjahre(db)
    assert (codes(pruefe(db, "wasser", D("2027-02-01"), 200 + menge)) == [("warnung", "ungewoehnlich")]) is erwartet


def test_ohne_vorjahr_keine_warnung(db):
    neuer(db, "wasser", "TEST-W1", D("2026-01-01"), 0)
    setze_stand(db, "wasser", D("2026-01-01"), 0, "hand")
    assert pruefe(db, "wasser", D("2026-02-01"), 5000) == []


def test_ablesung_am_3_bleibt_unveraendert(db):
    assert auf_monatsersten(db, "wasser", D("2027-02-03"), 200) == (D("2027-02-01"), 200, False)


def test_ablesung_am_11_wird_zurueckgerechnet(db):
    neuer(db, "wasser", "TEST-W1", D("2027-01-01"), 0)
    setze_stand(db, "wasser", D("2027-01-01"), 100, "hand")
    assert auf_monatsersten(db, "wasser", D("2027-02-11"), 182) == (D("2027-02-01"), pytest.approx(162), True)


def test_spaete_ablesung_ohne_vorstand_wird_abgelehnt(db):
    neuer(db, "wasser", "TEST-W1", D("2027-01-01"), 0)
    with pytest.raises(EingabeFehler):
        auf_monatsersten(db, "wasser", D("2027-02-11"), 182)


def test_spaete_ablesung_nach_tausch(db):
    from app.zaehler import tausche
    neuer(db, "wasser", "TEST-W1", D("2027-01-01"), 0)
    setze_stand(db, "wasser", D("2027-01-01"), 100, "hand")
    tausche(db, "wasser", D("2027-01-22"), 142, "TEST-W2", 0)
    # 42 bis zum Tausch, 40 danach: 82 in 41 Tagen, bis 01.02. also 62, davon 20 auf dem neuen Zähler
    assert auf_monatsersten(db, "wasser", D("2027-02-11"), 40) == (D("2027-02-01"), pytest.approx(20), True)
