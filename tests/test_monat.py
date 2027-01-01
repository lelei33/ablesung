import pytest

from app import kosten, monat
from app.importer import importiere
from app.tausch import tausche
from app.zaehler import EingabeFehler, setze_stand, stand, verbrauch
from tests import beispiel
from tests.conftest import D

APRIL, MAI = D("2026-04-01"), D("2026-05-01")


class HAErsatz:
    """Stände und Monatsänderungen aus Wörterbüchern."""
    fehler = None

    def __init__(self, staende=None, aenderungen=None):
        self.staende, self.aenderungen = staende or {}, aenderungen or {}

    def stand(self, sensor, datum):
        return self.staende.get((sensor, datum.isoformat()))

    def aenderung(self, sensoren, von, bis):
        werte = [self.aenderungen.get((s, von.isoformat())) for s in sensoren]
        return None if None in werte else sum(werte)


@pytest.fixture
def daten(db):
    importiere(db, beispiel.excel(), beispiel.startdaten())
    db.commit()
    return db


@pytest.fixture
def ha():
    return HAErsatz(
        {("sensor.test_bezug", "2026-04-01"): 1230, ("sensor.test_einspeisung", "2026-04-01"): 350,
         ("sensor.test_bezug", "2026-05-01"): 1250, ("sensor.test_einspeisung", "2026-05-01"): 650},
        {("sensor.test_bezug_probe", "2026-03-01"): 50.4, ("sensor.test_einspeisung_probe", "2026-03-01"): 200.2,
         ("sensor.test_bezug_probe", "2026-04-01"): 20, ("sensor.test_einspeisung_probe", "2026-04-01"): 300,
         ("sensor.test_pv", "2026-03-01"): 400, ("sensor.test_pv", "2026-04-01"): 500,
         ("sensor.test_wallbox", "2026-03-01"): 33, ("sensor.test_wp1", "2026-03-01"): 1,
         ("sensor.test_wp2", "2026-03-01"): 2})


def feld(maske, art):
    return next(f for f in maske["felder"] if f["art"] == art)


def ein(wert, am="2026-04-01", quelle="hand", ok=()):
    return dict(wert=str(wert), abgelesen_am=am, quelle=quelle, bestaetigt=list(ok))


ALLES = dict(strom=ein(1230, quelle="ha"), einspeisung=ein(350, quelle="ha"), pv=ein(745), wasser=ein("16"),
             waerme=ein("2,4"), wallbox=ein(33, quelle="ha"), wp=ein(3, quelle="ha"))


def test_maske_fuellt_ha_werte_und_verbrauch(daten, ha):
    m = monat.maske(daten, ha, APRIL)
    assert (m["version"], m["fertig"], m["monat"]) == (0, False, "2026-03-01")
    s = feld(m, "strom")
    assert (s["wert"], s["quelle"], s["verbrauch"], s["letzter_stand"], s["hinweise"]) == (1230, "ha", 50, 1180, [])
    assert feld(m, "wasser")["wert"] is None
    assert (feld(m, "wallbox")["wert"], feld(m, "wp")["wert"]) == (33, 3)


@pytest.mark.parametrize("ersatz", [None, HAErsatz()])
def test_maske_ohne_ha_bleibt_leer(daten, ersatz):
    m = monat.maske(daten, ersatz, APRIL)
    assert feld(m, "strom")["wert"] is None and m["ha_fehler"]


def test_teilweise_speichern_laesst_monat_offen(daten, ha):
    e = monat.speichere(daten, ha, APRIL, dict(wasser=ein(16)), 0, "web")
    assert e["maske"]["fertig"] is False
    assert stand(daten, "wasser", APRIL)["stand"] == 16
    assert feld(e["maske"], "wasser")["ablesung_id"]


def test_vollstaendig_haelt_kosten_fest(daten, ha):
    e = monat.speichere(daten, ha, APRIL, ALLES, 0, "web")
    assert (e["fehler"], e["maske"]["fertig"], e["maske"]["version"]) == ({}, True, 1)
    k = {z["art"]: z["gesamt"] for z in daten.execute("SELECT * FROM monatskosten WHERE monat='2026-03-01'")}
    assert k == pytest.approx(dict(strom=35, wasser=30, waerme=108))
    assert daten.execute("SELECT wert, quelle FROM verbrauchswert WHERE monat='2026-03-01' AND art='wp'"
                         ).fetchone()[:] == (3, "ha")


def test_fehler_in_einem_feld_laesst_die_anderen_durch(daten, ha):
    e = monat.speichere(daten, ha, APRIL, dict(wasser=ein("abc"), waerme=ein("2,4")), 0, "web")
    assert list(e["fehler"]) == ["wasser"] and stand(daten, "waerme", APRIL)["stand"] == 2.4


def test_gegenprobe_muss_bestaetigt_werden(daten, ha):
    ha.staende["sensor.test_einspeisung", "2026-04-01"] = 345
    f = feld(monat.maske(daten, ha, APRIL), "einspeisung")
    assert (f["hinweise"][0]["code"], f["vorschlag"]) == ("gegenprobe", pytest.approx(350.2))
    e = monat.speichere(daten, ha, APRIL, dict(einspeisung=ein(345, quelle="ha")), 0, "web")
    assert "einspeisung" in e["fehler"] and stand(daten, "einspeisung", APRIL) is None
    e = monat.speichere(daten, ha, APRIL, dict(einspeisung=ein(345, quelle="ha", ok=["gegenprobe"])),
                        e["maske"]["version"], "web")
    assert e["fehler"] == {} and stand(daten, "einspeisung", APRIL)["stand"] == 345


def test_folgemonat_nach_korrektur_ohne_hinweis(daten, ha):
    ha.staende["sensor.test_einspeisung", "2026-04-01"] = 345
    monat.speichere(daten, ha, APRIL, dict(einspeisung=ein("350,2")), 0, "web")
    assert feld(monat.maske(daten, ha, MAI), "einspeisung")["hinweise"] == []


def test_kleinerer_stand_wird_nicht_gespeichert(daten, ha):
    e = monat.speichere(daten, ha, APRIL, dict(wasser=ein(5, ok=["zaehlertausch"])), 0, "web")
    assert "getauscht" in e["fehler"]["wasser"] and stand(daten, "wasser", APRIL) is None
    tausche(daten, "wasser", D("2026-03-20"), 14, "TEST-W3", 0)
    e = monat.speichere(daten, ha, APRIL, dict(wasser=ein(5)), e["maske"]["version"], "web")
    assert e["fehler"] == {} and verbrauch(daten, "wasser", D("2026-03-01"), APRIL) == 13


def test_stand_ueber_dem_naechsten_wird_abgelehnt(daten, ha):
    e = monat.speichere(daten, ha, D("2026-02-01"), dict(waerme=ein(5, am="2026-02-01")), 1, "web")
    assert "waerme" in e["fehler"]


def test_doppeltes_speichern_ist_folgenlos(daten, ha):
    monat.speichere(daten, ha, APRIL, ALLES, 0, "web")
    vorher = daten.execute("SELECT count(*) FROM verlauf").fetchone()[0]
    e = monat.speichere(daten, ha, APRIL, ALLES, 0, "web")
    assert e["maske"]["version"] == 1
    assert daten.execute("SELECT count(*) FROM verlauf").fetchone()[0] == vorher


def test_veraltete_version_ergibt_konflikt(daten, ha):
    monat.speichere(daten, ha, APRIL, dict(wasser=ein(16)), 0, "web")
    with pytest.raises(monat.Konflikt):
        monat.speichere(daten, ha, APRIL, dict(wasser=ein(17)), 0, "web")
    assert stand(daten, "wasser", APRIL)["stand"] == 16


def test_pv_wird_zwischen_den_quartalen_berechnet_und_dann_ausgeglichen(daten, ha):
    monat.speichere(daten, ha, APRIL, ALLES, 0, "web")
    f = feld(monat.maske(daten, ha, MAI), "pv")
    assert (f["quelle"], f["pflicht"], f["wert"]) == ("berechnet", False, pytest.approx(745 + 488.4))
    monat.speichere(daten, ha, MAI, dict(pv=ein(f["wert"], am="2026-05-01", quelle="ha")), 0, "web")
    assert stand(daten, "pv", MAI)["quelle"] == "berechnet"
    juli = D("2026-07-01")
    ha.aenderungen["sensor.test_pv", "2026-06-01"] = 500
    monat.speichere(daten, ha, D("2026-06-01"), dict(pv=ein("1721,8", am="2026-06-01", quelle="ha")), 0, "web")
    e = monat.speichere(daten, ha, juli, dict(pv=ein(745 + 3 * 490, am="2026-07-01")), 0, "web")
    assert e["pv_differenz"] == pytest.approx(3 * 490 - 3 * 488.4, abs=0.02)
    assert stand(daten, "pv", MAI)["stand"] == pytest.approx(1235)


def test_quartal_verlangt_pv(daten, ha):
    f = feld(monat.maske(daten, ha, APRIL), "pv")
    assert (f["pflicht"], f["wert"], f["quelle"]) == (True, None, None)
    ohne = {k: v for k, v in ALLES.items() if k != "pv"}
    assert monat.speichere(daten, ha, APRIL, ohne, 0, "web")["maske"]["fertig"] is False


def test_pv_ablesung_knapp_unter_berechnetem_vormonat_ist_erlaubt(daten, ha):
    monat.speichere(daten, ha, APRIL, ALLES, 0, "web")
    monat.speichere(daten, ha, D("2026-05-01"), dict(pv=ein(1233.4, am="2026-05-01", quelle="ha")), 0, "web")
    monat.speichere(daten, ha, D("2026-06-01"), dict(pv=ein(1240, am="2026-06-01", quelle="ha")), 0, "web")
    e = monat.speichere(daten, ha, D("2026-07-01"), dict(pv=ein(1238, am="2026-07-01")), 0, "web")
    assert e["fehler"] == {} and stand(daten, "pv", D("2026-06-01"))["stand"] <= 1238


def test_garten_in_jedem_monat_aber_nur_zum_1_februar_pflicht(daten, ha):
    f = feld(monat.maske(daten, ha, APRIL), "garten")
    assert (f["pflicht"], f["von_ha"]) == (False, False)
    assert feld(monat.maske(daten, ha, D("2027-02-01")), "garten")["pflicht"] is True


def test_freiwilliges_gartenfeld_nur_mit_zaehler(daten, ha):
    daten.execute("DELETE FROM ablesung WHERE zaehler_id=(SELECT id FROM zaehler WHERE art='garten')")
    daten.execute("DELETE FROM zaehler WHERE art='garten'")
    assert "garten" not in [f["art"] for f in monat.maske(daten, ha, APRIL)["felder"]]
    assert "garten" in [f["art"] for f in monat.maske(daten, ha, D("2027-02-01"))["felder"]]


def test_monat_ist_ohne_gartenstand_vollstaendig(daten, ha):
    assert monat.speichere(daten, ha, APRIL, ALLES, 0, "web")["maske"]["fertig"] is True


def test_gartenstand_laesst_sich_in_jedem_monat_speichern(daten, ha):
    e = monat.speichere(daten, ha, APRIL, dict(garten=ein(9)), 0, "web")
    f = feld(e["maske"], "garten")
    assert e["fehler"] == {} and (f["wert"], f["gespeichert"], f["verbrauch"]) == (9, True, 5)
    assert f["ablesung_id"] and e["maske"]["fertig"] is False


def test_spaete_ablesung_wird_als_geschaetzt_gespeichert(daten, ha):
    monat.speichere(daten, ha, APRIL, dict(wasser=ein("16,1", am="2026-04-11")), 0, "web")
    z = stand(daten, "wasser", APRIL)
    assert z["quelle"] == "geschaetzt" and z["abgelesen_stand"] == 16.1 and 6 < z["stand"] < 16.1


def test_korrektur_rechnet_auch_den_folgemonat_neu(daten, ha):
    monat.speichere(daten, ha, APRIL, ALLES, 0, "web")
    mai = {k: dict(v, abgelesen_am="2026-05-01") for k, v in dict(
        strom=ein(1250, quelle="ha"), einspeisung=ein(650, quelle="ha"), wasser=ein(20), waerme=ein(3)).items()}
    monat.speichere(daten, ha, MAI, mai, 0, "web")
    monat.speichere(daten, ha, APRIL, dict(wasser=ein(18)), 1, "web")
    k = dict(daten.execute("SELECT monat, gesamt FROM monatskosten WHERE art='wasser' AND monat>='2026-03-01'"
                           ).fetchall())
    assert k == pytest.approx({"2026-03-01": 34, "2026-04-01": 14})


@pytest.mark.parametrize("tag", ["2026-04-02", "2199-01-01"])
def test_unmoeglicher_stichtag_wird_abgelehnt(daten, ha, tag):
    with pytest.raises(EingabeFehler):
        monat.speichere(daten, ha, D(tag), {}, 0, "web")


def test_uebersicht_nennt_fehlenden_preis_und_traegt_ihn_nach(daten, ha):
    daten.execute("UPDATE preis SET bis='2026-02-28' WHERE art='strom'")
    monat.speichere(daten, ha, APRIL, ALLES, 0, "web")
    z = monat.uebersicht(daten)[0]
    assert (z["monat"], z["fertig"], z["preis_fehlt"], z["verbrauch"]["wasser"]) == ("2026-03-01", True, ["strom"], 10)
    assert z["kosten"]["gesamt"] is None
    kosten.preis_eintragen(daten, dict(art="strom", ab="2026-03-01", bis=None, arbeit=1, grund=0, grund_je="monat",
                                       mwst=0), [], "web")
    z = monat.uebersicht(daten)[0]
    assert (z["preis_fehlt"], z["kosten"]["strom"], z["kosten"]["gesamt"]) == ([], 50, 188)


def test_neu_laden_bietet_im_abgeschlossenen_quartal_keine_rohschaetzung_an(daten, ha):
    monat.speichere(daten, ha, APRIL, ALLES, 0, "web")
    monat.speichere(daten, ha, MAI, dict(pv=ein("1233,4", am="2026-05-01", quelle="ha")), 0, "web")
    monat.speichere(daten, ha, D("2026-07-01"), dict(pv=ein(2245, am="2026-07-01")), 0, "web")
    f = feld(monat.maske(daten, ha, MAI, neu_laden=True), "pv")
    assert f["wert"] == stand(daten, "pv", MAI)["stand"]


@pytest.fixture
def garten(daten):
    """Zwei Jahre mit je 40 m³, abgelesen jeweils zum 1. Februar."""
    daten.execute("DELETE FROM ablesung WHERE zaehler_id=(SELECT id FROM zaehler WHERE art='garten')")
    daten.execute("UPDATE zaehler SET eingebaut='2024-02-01' WHERE art='garten'")
    for tag, wert in (("2024-02-01", 0), ("2025-02-01", 40), ("2026-02-01", 80)):
        setze_stand(daten, "garten", D(tag), wert, "hand")
    return daten


def test_garten_zeigt_verbrauch_seit_letzter_ablesung(garten):
    f = feld(monat.speichere(garten, None, D("2026-02-01"), dict(garten=ein(85, am="2026-02-01")),
                             monat._version(garten, D("2026-01-01"))[0], "web")["maske"],
             "garten")
    assert (f["verbrauch"], f["letztes_datum"]) == (45, "2025-02-01")
    zeile = next(m for m in monat.uebersicht(garten) if m["stichtag"] == "2026-02-01")
    assert (zeile["verbrauch"]["garten"], zeile["garten_seit"]) == (45, "2025-02-01")


def test_garten_warnt_bei_ungewoehnlicher_menge(garten):
    from app.pruefung import pruefe
    assert pruefe(garten, "garten", D("2027-02-01"), 122) == []
    h = pruefe(garten, "garten", D("2027-02-01"), 1200)
    assert [x.code for x in h] == ["ungewoehnlich"] and "39,9 m³" in h[0].text


def test_garten_warnt_auch_nach_einer_ablesung_zwischendurch(garten):
    from app.pruefung import pruefe
    setze_stand(garten, "garten", D("2026-12-01"), 118, "hand")
    assert pruefe(garten, "garten", D("2027-02-01"), 121) == []
    assert [x.code for x in pruefe(garten, "garten", D("2027-02-01"), 1200)] == ["ungewoehnlich"]


def test_neu_laden_meldet_fehlgeschlagenen_abruf(daten):
    """Die gespeicherten Werte bleiben stehen, also muss der Fehler sichtbar sein."""
    kaputt = HAErsatz()
    kaputt.fehler = "Home Assistant lehnt den Zugangsschlüssel ab."
    m = monat.maske(daten, kaputt, D("2026-03-01"), neu_laden=True)
    assert feld(m, "strom")["wert"] == 1180 and m["ha_fehler"] == kaputt.fehler
    assert monat.maske(daten, None, D("2026-03-01"), neu_laden=True)["ha_fehler"]
    assert monat.maske(daten, None, D("2026-02-01"))["ha_fehler"] is None
