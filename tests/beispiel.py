"""Erfundene Excel und Startdaten für Tests und Probebetrieb."""
import copy
import datetime as dt
import io

import openpyxl

SPALTEN = dict(datum="A", wasser="B", garten="C", strom="D", einspeisung="E", pv="F", waerme="H", k_wasser="K",
               k_strom="M", k_eigen="N", wallbox="Q", wp="R", k_pv="V", k_waerme="Z", w_grund="AC", w_gesamt="AD",
               s_grund="AF", s_arbeit="AG", s_gesamt="AH", f_grund="AJ", f_gesamt="AK", k_einspeisung="AM")

# Wasserzähler: am 10.02.2026 bei 23 ausgebaut, neuer Zähler ab 0. Die Excel zeigt am 01.03. den alten Endstand.
ZEILEN = [
    dict(datum="2026-01-01", wasser=0, garten=0, strom=1000, einspeisung=0, pv=0, waerme=0),
    dict(datum="2026-02-01", wasser=10, strom=1100, einspeisung=50, pv=150, waerme=1, k_wasser=10, k_strom=100,
         k_eigen=100, k_pv=150, k_einspeisung=50, k_waerme=1, wallbox=20, wp=5,
         w_grund=10, w_gesamt=30, s_grund=20, s_arbeit=30, s_gesamt=50, f_grund=60, f_gesamt=140),
    dict(datum="2026-03-01", wasser=23, garten=4, strom=1180, einspeisung=150, pv=350, waerme=1.8, k_wasser=19,
         k_strom=80, k_eigen=100, k_pv=200, k_einspeisung=100, k_waerme=0.8, wallbox=10,
         w_grund=10, w_gesamt=48, s_grund=20, s_arbeit=24, s_gesamt=44, f_grund=60, f_gesamt=124),
    dict(datum="2026-04-01"),
]

START = {
    "zaehler": [
        {"art": "wasser", "nummer": "TEST-W1", "eingebaut": "2026-01-01", "start": 0, "ausgebaut": "2026-02-10",
         "ende": 23},
        {"art": "wasser", "nummer": "TEST-W2", "eingebaut": "2026-02-10", "start": 0},
        {"art": "garten", "nummer": "TEST-G1", "eingebaut": "2026-01-01", "start": 0},
        {"art": "strom", "nummer": "TEST-S1", "eingebaut": "2026-01-01", "start": 1000},
        {"art": "einspeisung", "nummer": "TEST-S1", "eingebaut": "2026-01-01", "start": 0},
        {"art": "pv", "nummer": "TEST-P1", "eingebaut": "2026-01-01", "start": 0},
        {"art": "waerme", "nummer": "TEST-F1", "eingebaut": "2026-01-01", "start": 0},
    ],
    "staende": [{"art": "wasser", "datum": "2026-03-01", "stand": 6, "notiz": "neuer Zähler"}],
    "preise": [
        {"art": "strom", "ab": "2026-01-01", "bis": "2026-12-31", "arbeit": 0.30, "grund": 20, "grund_je": "monat",
         "mwst": 0, "quelle": "Vertrag"},
        {"art": "wasser", "ab": "2026-01-01", "bis": None, "arbeit": 2, "grund": 10, "grund_je": "monat", "mwst": 0,
         "quelle": "Liste"},
        {"art": "waerme", "ab": "2026-01-01", "bis": "2026-12-31", "arbeit": 80, "grund": 60, "grund_je": "monat",
         "mwst": 0, "quelle": "Liste"},
    ],
    "ha": {"strom": "sensor.test_bezug", "strom_probe": "sensor.test_bezug_probe",
           "einspeisung": "sensor.test_einspeisung", "einspeisung_probe": "sensor.test_einspeisung_probe",
           "pv": "sensor.test_pv", "wallbox": "sensor.test_wallbox", "wp": ["sensor.test_wp1", "sensor.test_wp2"]},
    "pv_formel": {"faktor": 0.984, "abzug": 3.6},
}


def startdaten():
    return copy.deepcopy(START)


def excel(zeilen=None, blatt="Eintragen") -> bytes:
    mappe = openpyxl.Workbook()
    seite = mappe.active
    seite.title = blatt
    seite["B2"] = "Wasser"
    for nr, zeile in enumerate(zeilen or ZEILEN, start=3):
        for name, wert in zeile.items():
            seite[f"{SPALTEN[name]}{nr}"] = dt.datetime.fromisoformat(wert) if name == "datum" else wert
    puffer = io.BytesIO()
    mappe.save(puffer)
    return puffer.getvalue()


def zeilen():
    return copy.deepcopy(ZEILEN)
