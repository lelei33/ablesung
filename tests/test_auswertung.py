import pytest

from app import auswertung, monat
from app.importer import importiere
from tests import beispiel


def m(tag, kosten=(10, 20, 30), fotos=(), **verbrauch):
    v = dict.fromkeys(["strom", "einspeisung", "pv", "wasser", "waerme", "wallbox", "wp", "eigenverbrauch"])
    v.update(verbrauch)
    if v["pv"] is not None and v["einspeisung"] is not None:
        v["eigenverbrauch"] = v["pv"] - v["einspeisung"]
    k = dict(zip(("strom", "wasser", "waerme"), kosten))
    k["gesamt"] = None if None in kosten else sum(kosten)
    return dict(monat=tag + "-01", stichtag=tag + "-28", verbrauch=v, kosten=k, fotos=list(fotos))


def jahr(j, monate, **werte):
    return [m(f"{j}-{n:02}", **werte) for n in monate]


def test_werte_stehen_im_richtigen_monat():
    e = auswertung.rechne([m("2026-02", wasser=7), m("2025-12", wasser=5)])
    assert e["jahr"] == 2026 and e["jahre"] == [2025, 2026]
    assert e["werte"]["wasser"]["2026"] == [None, 7] + [None] * 10
    assert e["werte"]["wasser"]["2025"][11] == 5


def test_strom_vor_und_nach_dem_pv_start():
    e = auswertung.rechne([m("2026-01", strom=400), m("2026-02", strom=50, pv=300, einspeisung=100),
                           m("2026-03", strom=60)])["werte"]
    assert e["gesamt"]["2026"][:3] == [400, 250, None]      # im März fehlt PV, also keine falsche Summe
    assert e["eigen"]["2026"][:3] == [None, 200, None]


def test_uebriges_haus():
    e = auswertung.rechne([m("2026-01", strom=400), m("2026-02", strom=400, wallbox=100),
                           m("2026-03", strom=400, wallbox=100, wp=20), m("2026-04", strom=400, wp=20)])["werte"]
    assert e["haus"]["2026"][:4] == [400, 300, 280, None]   # vor dem ersten Wert gab es das Gerät noch nicht


def test_kennzahlen_nur_gleicher_zeitraum():
    e = auswertung.rechne(jahr(2025, range(1, 13), waerme=1.0, strom=100, pv=150, einspeisung=50)
                          + jahr(2026, (1, 2, 3), waerme=1.5, strom=50, pv=250, einspeisung=100))
    k = {z["art"]: z for z in e["kennzahlen"]}
    assert list(k) == ["kosten", "pv", "autarkie", "waerme"]
    assert (k["waerme"]["wert"], k["waerme"]["vorjahr"], k["waerme"]["monate"]) == (4.5, 3.0, [1, 2, 3])
    assert k["kosten"]["vorjahr"] == 180
    assert k["autarkie"]["wert"] == pytest.approx(0.75) and k["autarkie"]["vorjahr"] == pytest.approx(0.5)


def test_luecke_im_vorjahr_wird_auf_beiden_seiten_ausgelassen():
    e = auswertung.rechne(jahr(2025, (2, 3), wasser=10) + jahr(2026, (1, 2, 3), wasser=5))
    assert e["vergleich"]["wasser"]["2025"] == dict(monate=[2, 3], aktuell=10, damals=20)


def test_ohne_vorjahr_gibt_es_nur_den_wert():
    k = auswertung.rechne(jahr(2026, (1, 2), waerme=1.0))["kennzahlen"]
    waerme = next(z for z in k if z["art"] == "waerme")
    assert (waerme["wert"], waerme["vorjahr"], waerme["monate"]) == (2.0, None, [1, 2])
    assert next(z for z in k if z["art"] == "pv")["wert"] is None


def test_kosten_pro_jahr():
    e = auswertung.rechne(jahr(2024, (11, 12)) + jahr(2025, range(1, 13)) + jahr(2026, (1, 2, 3)))["kosten"]
    assert [z["jahr"] for z in e["ganz"]] == [2025, 2026] and e["unvollstaendig"] == [2024]
    assert e["ganz"][0] == dict(jahr=2025, strom=120, waerme=360, wasser=240, gesamt=720)
    assert e["monate"] == [1, 2, 3]
    assert [(z["jahr"], z["gesamt"]) for z in e["gleich"]] == [(2025, 180), (2026, 180)]


def test_monat_ohne_preis_zaehlt_nicht_als_null():
    e = auswertung.rechne(jahr(2025, range(1, 13)) + jahr(2026, (1, 2)) + [m("2026-03", kosten=(10, 20, None))])
    assert e["werte"]["kosten"]["2026"][2] is None and e["kosten"]["monate"] == [1, 2]


def test_fotoarchiv_neueste_zuerst():
    e = auswertung.rechne([m("2026-02", fotos=[dict(id=5, art="wasser")]),
                           m("2026-01", fotos=[dict(id=1, art="wasser"), dict(id=2, art="waerme")])])
    assert [(f["id"], f["art"], f["datum"]) for f in e["fotos"]] == [
        (5, "wasser", "2026-02-28"), (1, "wasser", "2026-01-28"), (2, "waerme", "2026-01-28")]


def test_leere_app():
    e = auswertung.rechne([])
    assert e["jahr"] is None and e["kennzahlen"] == [] and e["kosten"]["ganz"] == [] and e["fotos"] == []


def test_mit_importierten_daten(db):
    importiere(db, beispiel.excel(), beispiel.startdaten())
    liste = monat.uebersicht(db)
    e = auswertung.rechne(liste)
    for z in liste:
        j, n = z["monat"][:4], int(z["monat"][5:7]) - 1
        assert e["werte"]["strom"][j][n] == z["verbrauch"]["strom"]
        assert e["werte"]["kosten"][j][n] == z["kosten"]["gesamt"]
