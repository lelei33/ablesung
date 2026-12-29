import datetime as dt
import io
import sqlite3

import openpyxl
import pytest

from app import export, sicherung
from app.importer import importiere
from tests import beispiel
from tests.conftest import D


@pytest.fixture
def daten(db):
    importiere(db, beispiel.excel(), beispiel.startdaten())
    db.commit()
    return db


def test_export_stimmt_mit_verbrauch_ueberein(daten):
    mappe = openpyxl.load_workbook(io.BytesIO(export.als_excel(daten)))
    assert mappe.sheetnames == ["Monate", "Ablesungen", "Zähler", "Preise", "Verlauf"]
    seite = mappe["Monate"]
    kopf = [z.value for z in seite[1]]
    zeile = dict(zip(kopf, [z.value for z in seite[2]]))
    assert zeile["Monat"] == dt.datetime(2026, 1, 1)
    assert (zeile["Wasser m³"], zeile["Strombezug kWh"], zeile["Kosten gesamt €"]) == (10, 100, 220)
    assert seite.freeze_panes == "B2"
    assert mappe["Ablesungen"].max_row == 1 + daten.execute("SELECT count(*) FROM ablesung").fetchone()[0]


def test_export_ohne_zugangsdaten_und_ohne_formeln(daten, monkeypatch):
    monkeypatch.setenv("HA_TOKEN", "geheim-ha")
    daten.execute("UPDATE ablesung SET notiz='=1+1' WHERE id=1")
    mappe = openpyxl.load_workbook(io.BytesIO(export.als_excel(daten)))
    zellen = [z for seite in mappe for reihe in seite.iter_rows() for z in reihe]
    assert not [z for z in zellen if "geheim-ha" in str(z.value)]
    assert not [z for z in zellen if z.data_type == "f"]


def test_sicherung_laesst_sich_oeffnen(daten, tmp_path):
    pfad = sicherung.sichere(daten, tmp_path / "backup", D("2027-01-05"))
    assert pfad.name == "ablesung-2027-01-05.db"
    kopie = sqlite3.connect(pfad)
    assert kopie.execute("SELECT count(*) FROM ablesung").fetchone() == tuple(
        daten.execute("SELECT count(*) FROM ablesung").fetchone())
    kopie.close()
    assert sicherung.letzte(tmp_path / "backup") == D("2027-01-05")


def test_nur_30_sicherungen_bleiben(daten, tmp_path):
    (tmp_path / "fremd.db").write_text("x")
    (tmp_path / "vor-import-2027.db").write_text("x")
    for i in range(33):
        sicherung.sichere(daten, tmp_path, D("2027-01-01") + dt.timedelta(days=i))
    tage = sorted(p.name for p in tmp_path.glob("ablesung-*.db"))
    assert len(tage) == 30 and tage[0] == "ablesung-2027-01-04.db"
    assert (tmp_path / "fremd.db").exists() and (tmp_path / "vor-import-2027.db").exists()


def test_taegliche_sicherung_nur_wenn_sie_fehlt(daten, tmp_path):
    db_pfad = daten.execute("PRAGMA database_list").fetchone()[2]
    assert sicherung.sichere_falls_noetig(db_pfad, tmp_path / "b", D("2027-01-01")) is True
    assert sicherung.sichere_falls_noetig(db_pfad, tmp_path / "b", D("2027-01-01")) is False
