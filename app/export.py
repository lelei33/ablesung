"""Alle Daten als Excel-Datei."""
import datetime as dt
import io

import openpyxl
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from app import monat
from app.zaehler import ARTEN

SPALTEN = [("wasser", "Wasser m³"), ("garten", "Gartenwasser m³ seit letzter Ablesung"), ("strom", "Strombezug kWh"),
           ("einspeisung", "Einspeisung kWh"), ("pv", "PV-Produktion kWh"), ("eigenverbrauch", "Eigenverbrauch kWh"),
           ("waerme", "Fernwärme MWh"), ("wallbox", "Wallbox kWh"), ("wp", "Klimaanlage kWh")]
KOSTEN = [("wasser", "Kosten Wasser €"), ("strom", "Kosten Strom €"), ("waerme", "Kosten Fernwärme €"),
          ("gesamt", "Kosten gesamt €")]


def _tag(text: str | None):
    return dt.date.fromisoformat(text) if text else None


def _blatt(mappe, titel: str, kopf: list[str], zeilen: list[list]) -> None:
    seite = mappe.create_sheet(titel)
    seite.append(kopf)
    for zeile in zeilen:
        seite.append(zeile)
    for reihe in seite.iter_rows():
        for zelle in reihe:
            if zelle.data_type == "f":          # Notizen mit "=" am Anfang sind Text, keine Formel
                zelle.data_type = "s"
            elif isinstance(zelle.value, dt.date):
                zelle.number_format = "DD.MM.YYYY"
            elif isinstance(zelle.value, float):
                zelle.number_format = "0.0%" if kopf[zelle.column - 1] == "Autarkie" else "#,##0.00##"
    for i, name in enumerate(kopf, start=1):
        seite.cell(1, i).font = Font(bold=True)
        seite.column_dimensions[get_column_letter(i)].width = max(12, len(name) + 2)
    seite.freeze_panes = "B2"


def als_excel(db) -> bytes:
    mappe = openpyxl.Workbook()
    mappe.remove(mappe.active)
    _blatt(mappe, "Monate", ["Monat", *(n for _, n in SPALTEN), "Autarkie", *(n for _, n in KOSTEN), "Ersparnis €",
                             "Fertig"],
           [[_tag(m["monat"]), *(m["verbrauch"].get(a) for a, _ in SPALTEN), m["autarkie"],
             *(m["kosten"][a] for a, _ in KOSTEN), m["ersparnis"], "ja" if m["fertig"] else "nein"]
            for m in reversed(monat.uebersicht(db))])
    _blatt(mappe, "Ablesungen", ["Datum", "Art", "Zähler", "Stand", "Quelle", "Abgelesen am", "Abgelesener Stand",
                                 "Notiz", "Fotos"],
           [[_tag(z["datum"]), ARTEN[z["art"]][0], z["nummer"], z["stand"], z["quelle"], _tag(z["abgelesen_am"]),
             z["abgelesen_stand"], z["notiz"], z["fotos"]] for z in db.execute(
               "SELECT a.*, z.art, z.nummer, (SELECT group_concat(pfad, ', ') FROM foto WHERE ablesung_id=a.id) fotos"
               " FROM ablesung a JOIN zaehler z ON z.id=a.zaehler_id ORDER BY a.datum, z.art")])
    _blatt(mappe, "Zähler", ["Nummer", "Art", "Eingebaut", "Anfangsstand", "Ausgebaut", "Endstand", "Datum ungenau"],
           [[z["nummer"], ARTEN[z["art"]][0], _tag(z["eingebaut"]), z["start"], _tag(z["ausgebaut"]), z["ende"],
             "ja" if z["ungenau"] else "nein"] for z in db.execute("SELECT * FROM zaehler ORDER BY art, eingebaut")])
    _blatt(mappe, "Preise", ["Gültig ab", "Gültig bis", "Art", "Arbeitspreis netto", "Grundpreis netto",
                             "Grundpreis je", "MwSt. %", "Quelle"],
           [[_tag(p["ab"]), _tag(p["bis"]), ARTEN[p["art"]][0], p["arbeit"], p["grund"], p["grund_je"], p["mwst"],
             p["quelle"]] for p in db.execute("SELECT * FROM preis ORDER BY art, ab")])
    _blatt(mappe, "Verlauf", ["Zeit", "Wer", "Was", "Betrifft", "Alt", "Neu"],
           [[v["zeit"], v["wer"], v["was"], v["schluessel"], v["alt"], v["neu"]]
            for v in db.execute("SELECT * FROM verlauf ORDER BY id")])
    puffer = io.BytesIO()
    mappe.save(puffer)
    return puffer.getvalue()
