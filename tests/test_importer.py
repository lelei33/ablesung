import pytest

from app import db as datenbank
from app.importer import importiere
from app.zaehler import EingabeFehler, setze_stand, stand, verbrauch
from tests import beispiel
from tests.conftest import D


def anzahl(db, tabelle):
    return db.execute(f"SELECT count(*) FROM {tabelle}").fetchone()[0]


def test_import_uebernimmt_staende_und_kosten(db):
    bericht = importiere(db, beispiel.excel(), beispiel.startdaten())
    assert (bericht.monate, bericht.verbrauch, bericht.kosten, bericht.fehler) == (2, [], [], [])
    assert bericht.autarkie == pytest.approx(1 - 180 / 380)
    assert stand(db, "waerme", D("2026-03-01"))["quelle"] == "excel"
    k = db.execute("SELECT * FROM monatskosten WHERE art='wasser' AND monat='2026-01-01'").fetchone()
    assert (k["arbeit"], k["grund"], k["gesamt"], k["quelle"]) == (20, 10, 30, "excel")
    assert db.execute("SELECT wert FROM verbrauchswert WHERE art='wallbox' AND monat='2026-02-01'").fetchone()[0] == 10
    assert db.execute("SELECT count(*) FROM monat WHERE fertig_am IS NOT NULL").fetchone()[0] == 2
    assert datenbank.hole(db, "ha")["strom"] == "sensor.test_bezug"


def test_startdaten_ersetzen_stand_bei_tausch(db):
    importiere(db, beispiel.excel(), beispiel.startdaten())
    assert stand(db, "wasser", D("2026-03-01"))["stand"] == 6
    assert verbrauch(db, "wasser", D("2026-02-01"), D("2026-03-01")) == 19


def test_abweichender_verbrauch_steht_im_bericht(db):
    z = beispiel.zeilen()
    z[2]["k_einspeisung"] = 97
    bericht = importiere(db, beispiel.excel(z), beispiel.startdaten())
    assert bericht.verbrauch == [dict(monat="2026-02-01", art="einspeisung", excel=97, app=100)]


@pytest.mark.parametrize("cent,gemeldet", [(9, 0), (11, 1)])
def test_kostenabweichung_erst_ueber_10_cent(db, cent, gemeldet):
    z = beispiel.zeilen()
    z[1]["s_gesamt"] = 50 + cent / 100
    assert len(importiere(db, beispiel.excel(z), beispiel.startdaten()).kosten) == gemeldet


def test_monate_ohne_preis_werden_beim_kostenvergleich_uebersprungen(db):
    start = beispiel.startdaten()
    start["preise"] = []
    assert importiere(db, beispiel.excel(), start).kosten == []


def test_erneuter_import_ersetzt_alten_import(db):
    importiere(db, beispiel.excel(), beispiel.startdaten())
    vorher = {t: anzahl(db, t) for t in ("ablesung", "zaehler", "preis", "monatskosten")}
    importiere(db, beispiel.excel(), beispiel.startdaten())
    assert {t: anzahl(db, t) for t in vorher} == vorher


def test_import_abgelehnt_wenn_schon_erfasst_wurde(db):
    importiere(db, beispiel.excel(), beispiel.startdaten())
    setze_stand(db, "wasser", D("2026-04-01"), 15, "hand")
    db.commit()
    with pytest.raises(EingabeFehler):
        importiere(db, beispiel.excel(), beispiel.startdaten())
    assert stand(db, "wasser", D("2026-04-01"))["stand"] == 15


def test_kaputte_datei_aendert_nichts(db):
    importiere(db, beispiel.excel(), beispiel.startdaten())
    vorher = anzahl(db, "ablesung")
    kaputt = beispiel.startdaten()
    kaputt["zaehler"] = kaputt["zaehler"][:3]
    for excel, start in ((b"kein excel", beispiel.startdaten()), (beispiel.excel(blatt="X"), beispiel.startdaten()),
                         (beispiel.excel(), kaputt), (beispiel.excel(), {"zaehler": [{"art": "wasser"}]})):
        with pytest.raises(EingabeFehler):
            importiere(db, excel, start)
    assert anzahl(db, "ablesung") == vorher


def test_nicht_berechnete_formeln_werden_gemeldet(db):
    """Eine Zahl, die nur als Formel ohne gespeichertes Ergebnis vorliegt, darf nicht still fehlen."""
    z = beispiel.zeilen()
    z[1]["pv"] = "=100+50"
    with pytest.raises(EingabeFehler, match="F4"):
        importiere(db, beispiel.excel(z), beispiel.startdaten())


def test_ersetzen_ueberschreibt_erfasste_werte_nur_auf_wunsch(db):
    importiere(db, beispiel.excel(), beispiel.startdaten())
    setze_stand(db, "wasser", D("2026-04-01"), 15, "hand")
    importiere(db, beispiel.excel(), beispiel.startdaten(), ersetzen=True)
    assert stand(db, "wasser", D("2026-04-01")) is None
