import pytest

from app import kosten
from app.zaehler import EingabeFehler, neuer, setze_stand
from tests.conftest import D


def preis(art="strom", ab="2025-01-01", bis=None, arbeit=0.30, grund=20, grund_je="monat", mwst=0):
    return dict(art=art, ab=ab, bis=bis, arbeit=arbeit, grund=grund, grund_je=grund_je, mwst=mwst, quelle="Test")


def monate(db, art, erster, *staende):
    """Zähler mit Ständen an aufeinanderfolgenden Monatsersten."""
    tag = D(erster)
    neuer(db, art, "TEST-" + art, tag, staende[0])
    for wert in staende:
        setze_stand(db, art, tag, wert, "hand")
        tag = kosten.naechster(tag)


def test_waerme_brutto(db):
    monate(db, "waerme", "2025-11-01", 0, 1)
    kosten.preis_eintragen(db, preis("waerme", "2025-10-01", "2026-03-31", 80, 730, "jahr", 19), [], "web")
    k = kosten.berechne(db, "waerme", D("2025-11-01"))
    assert (k.arbeit, k.grund, k.gesamt) == pytest.approx((95.2, 71.4, 166.6))


def test_schaltjahr(db):
    monate(db, "wasser", "2024-02-01", 0, 0)
    kosten.preis_eintragen(db, preis("wasser", "2024-01-01", None, 1, 366, "jahr", 0), [], "web")
    assert kosten.berechne(db, "wasser", D("2024-02-01")).gesamt == pytest.approx(29)


def test_grund_je_monat(db):
    monate(db, "strom", "2025-03-01", 0, 100)
    kosten.preis_eintragen(db, preis(), [], "web")
    assert kosten.berechne(db, "strom", D("2025-03-01")).gesamt == pytest.approx(50)


def test_abgelaufener_preis_ergibt_none(db):
    monate(db, "strom", "2026-12-01", 0, 100, 200)
    kosten.preis_eintragen(db, preis(ab="2026-01-01", bis="2026-12-31"), [], "web")
    assert kosten.berechne(db, "strom", D("2026-12-01")) is not None
    assert kosten.berechne(db, "strom", D("2027-01-01")) is None


def gefuellt(db):
    monate(db, "strom", "2025-10-01", 0, 100, 200)
    kosten.preis_eintragen(db, preis(), [], "web")
    for m in ("2025-10-01", "2025-11-01"):
        kosten.halte_fest(db, D(m), "web")


def fest(db, monat):
    return db.execute("SELECT gesamt FROM monatskosten WHERE art='strom' AND monat=?", (monat,)).fetchone()[0]


def test_neuer_preis_aendert_festgehaltenen_monat_nicht(db):
    gefuellt(db)
    kosten.preis_eintragen(db, preis(ab="2025-10-01", arbeit=1), [], "web")
    assert fest(db, "2025-10-01") == pytest.approx(50)


def test_vorschau_nennt_alt_und_neu_und_schreibt_nichts(db):
    gefuellt(db)
    liste = kosten.preis_vorschau(db, preis(ab="2025-11-01", arbeit=1))
    assert [(z["monat"], round(z["alt"], 2), round(z["neu"], 2)) for z in liste] == [("2025-11-01", 50, 120)]
    assert db.execute("SELECT count(*) FROM preis").fetchone()[0] == 1


def test_nur_ausgewaehlte_monate_neu(db):
    gefuellt(db)
    kosten.preis_eintragen(db, preis(ab="2025-10-01", arbeit=1), [D("2025-10-01")], "web")
    assert (fest(db, "2025-10-01"), fest(db, "2025-11-01")) == pytest.approx((120, 50))


def test_excel_kosten_bleiben(db):
    monate(db, "strom", "2025-10-01", 0, 100)
    kosten.preis_eintragen(db, preis(), [], "web")
    db.execute("INSERT INTO monatskosten VALUES('2025-10-01','strom',1,2,3,'excel')")
    kosten.halte_fest(db, D("2025-10-01"), "web")
    assert fest(db, "2025-10-01") == 3


def test_waerme_ohne_bis_wird_abgelehnt(db):
    with pytest.raises(EingabeFehler):
        kosten.preis_eintragen(db, preis("waerme"), [], "web")


def test_preis_mitten_im_monat_wird_abgelehnt(db):
    with pytest.raises(EingabeFehler):
        kosten.preis_eintragen(db, preis(ab="2025-10-15"), [], "web")


def test_neuer_preis_beendet_den_offenen_vorgaenger(db):
    kosten.preis_eintragen(db, preis(), [], "web")
    kosten.preis_eintragen(db, preis(ab="2025-11-01", arbeit=1), [], "web")
    assert [z["bis"] for z in db.execute("SELECT bis FROM preis ORDER BY ab")] == ["2025-10-31", None]


def test_ohne_preis_werden_keine_kosten_festgehalten(db):
    monate(db, "strom", "2025-10-01", 0, 100)
    kosten.halte_fest(db, D("2025-10-01"), "web")
    assert db.execute("SELECT count(*) FROM monatskosten").fetchone()[0] == 0


def test_ersparnis(db):
    for art, ende in (("pv", 400), ("einspeisung", 100)):
        monate(db, art, "2025-10-01", 0, ende)
    kosten.preis_eintragen(db, preis(arbeit=0.2, mwst=19), [], "web")
    assert kosten.ersparnis(db, D("2025-10-01")) == pytest.approx(300 * 0.2 * 1.19)


def test_ersparnis_aus_rechnungsbetrag_wenn_kein_preis_da_ist(db):
    for art, ende in (("pv", 400), ("einspeisung", 100), ("strom", 50)):
        monate(db, art, "2025-10-01", 0, ende)
    db.execute("INSERT INTO monatskosten VALUES('2025-10-01','strom',15,20,35,'excel')")
    assert kosten.ersparnis(db, D("2025-10-01")) == pytest.approx(300 * 15 / 50)
