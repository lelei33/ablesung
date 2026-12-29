"""Übernahme der bisherigen Excel mit Prüfbericht."""
import datetime as dt
import io
from dataclasses import dataclass, field

import openpyxl

from app import kosten, zaehler
from app.db import jetzt, protokolliere, setze
from app.zaehler import EingabeFehler

BLATT = "Eintragen"
STAENDE = dict(wasser="B", garten="C", strom="D", einspeisung="E", pv="F", waerme="H")
MONATSWERTE = dict(wallbox="Q", wp="R")
VERBRAUCH = dict(wasser="K", strom="M", eigenverbrauch="N", pv="V", einspeisung="AM", waerme="Z")
KOSTEN = dict(wasser=(None, "AC", "AD"), strom=("AG", "AF", "AH"), waerme=(None, "AJ", "AK"))


@dataclass
class Bericht:
    monate: int = 0
    verbrauch: list[dict] = field(default_factory=list)
    kosten: list[dict] = field(default_factory=list)
    autarkie: float | None = None
    fehler: list[str] = field(default_factory=list)


def _lies_zeilen(excel: bytes) -> list[dict]:
    """Zeilen als {Spalte: Wert}. Formeln ohne gespeichertes Ergebnis führen zu einem Fehler."""
    try:
        werte, formeln = (openpyxl.load_workbook(io.BytesIO(excel), data_only=nur_werte) for nur_werte in (True, False))
    except Exception:
        raise EingabeFehler("Die Datei lässt sich nicht als Excel öffnen.") from None
    if BLATT not in werte.sheetnames:
        raise EingabeFehler(f"In der Excel fehlt das Blatt „{BLATT}“.")
    werte, formeln = werte[BLATT], formeln[BLATT]
    kostenspalten = [s for gruppe in KOSTEN.values() for s in gruppe if s]
    spalten = [*STAENDE.values(), *MONATSWERTE.values(), *VERBRAUCH.values(), *kostenspalten]
    zeilen, unberechnet = [], []
    for nr in range(3, werte.max_row + 1):
        datum = werte[f"A{nr}"].value
        if not isinstance(datum, dt.datetime):
            continue
        zeile = {}
        for spalte in spalten:
            wert, formel = werte[f"{spalte}{nr}"].value, formeln[f"{spalte}{nr}"].value
            if wert is None and isinstance(formel, str) and formel.startswith("="):
                unberechnet.append(f"{spalte}{nr}")
            if spalte in STAENDE.values() and wert is not None and not isinstance(wert, (int, float)):
                raise EingabeFehler(f"In Zelle {spalte}{nr} steht keine Zahl.")
            zeile[spalte] = wert if isinstance(wert, (int, float)) else None
        if unberechnet:
            raise EingabeFehler("Diese Zellen haben kein gespeichertes Ergebnis: " + ", ".join(unberechnet[:5])
                                + ". Bitte die Datei einmal in Excel öffnen und speichern.")
        if zeile["B"] is None and zeile["D"] is None:
            continue
        if datum.day != 1:
            raise EingabeFehler(f"In Zelle A{nr} steht kein Monatserster.")
        zeilen.append(dict(zeile, datum=datum.date(), nr=nr))
    if not zeilen:
        raise EingabeFehler("In der Excel wurden keine Stände gefunden.")
    return zeilen


def _lege_startdaten_an(db, start: dict) -> dict:
    try:
        for z in start["zaehler"]:
            eingebaut = dt.date.fromisoformat(z["eingebaut"])
            nummer = zaehler.neuer(db, z["art"], z["nummer"], eingebaut, float(z["start"]), bool(z.get("ungenau")))
            if z.get("ausgebaut"):
                ausgebaut = dt.date.fromisoformat(z["ausgebaut"])
                db.execute("UPDATE zaehler SET ausgebaut=?, ende=? WHERE id=?",
                           (ausgebaut.isoformat(), float(z["ende"]), nummer))
        for p in start.get("preise", []):
            kosten.preis_eintragen(db, p, [], "import")
        setze(db, "ha", start.get("ha", {}))
        setze(db, "pv_formel", start.get("pv_formel", {"faktor": 1, "abzug": 0}))
        return {(s["art"], dt.date.fromisoformat(s["datum"])): s for s in start.get("staende", [])}
    except EingabeFehler:
        raise
    except (KeyError, TypeError, ValueError, AttributeError) as fehler:
        raise EingabeFehler(f"Die Startdaten sind unvollständig oder falsch aufgebaut ({fehler}).") from None


def _vergleiche(db, zeilen: list[dict], bericht: Bericht) -> None:
    for z in zeilen[1:]:
        monat = kosten.voriger(z["datum"])
        for art, spalte in VERBRAUCH.items():
            soll = z[spalte]
            ist = (zaehler.eigenverbrauch(db, monat, z["datum"]) if art == "eigenverbrauch"
                   else zaehler.verbrauch(db, art, monat, z["datum"]))
            if soll is not None and (ist is None or abs(ist - soll) > 0.001):
                bericht.verbrauch.append(dict(monat=monat.isoformat(), art=art, excel=soll, app=ist))
        for art, (_, _, gesamt) in KOSTEN.items():
            ist = kosten.berechne(db, art, monat)
            if ist and z[gesamt] is not None and abs(ist.gesamt - z[gesamt]) > 0.10:
                bericht.kosten.append(dict(monat=monat.isoformat(), art=art, excel=z[gesamt], app=ist.gesamt))


def importiere(db, excel: bytes, startdaten: dict, wer: str = "import", ersetzen: bool = False) -> Bericht:
    zeilen = _lies_zeilen(excel)
    if not ersetzen and db.execute("SELECT 1 FROM ablesung WHERE quelle<>'excel' UNION SELECT 1 FROM foto UNION"
                                   " SELECT 1 FROM verlauf WHERE was IN ('preis','zaehlertausch')").fetchone():
        raise EingabeFehler("In der App wurde schon etwas erfasst. Ein neuer Import würde das überschreiben.")
    db.execute("SAVEPOINT import")
    try:
        bericht = _uebernehme(db, zeilen, startdaten, wer)
    except BaseException:
        db.execute("ROLLBACK TO import")
        db.execute("RELEASE import")
        raise
    db.execute("RELEASE import")
    return bericht


def _uebernehme(db, zeilen: list[dict], startdaten: dict, wer: str) -> Bericht:
    for tabelle in ("foto", "ablesung", "zaehler", "verbrauchswert", "preis", "monatskosten", "monat", "verlauf"):
        db.execute(f"DELETE FROM {tabelle}")
    ersatz = _lege_startdaten_an(db, startdaten)
    bericht = Bericht(monate=len(zeilen) - 1)
    for i, z in enumerate(zeilen):
        for art, spalte in STAENDE.items():
            besonders = ersatz.get((art, z["datum"]))
            wert = besonders["stand"] if besonders else z[spalte]
            if wert is not None:
                zaehler.setze_stand(db, art, z["datum"], wert, "excel", wer="import",
                                    notiz=besonders.get("notiz") if besonders else None)
        if i == 0:
            continue
        monat = kosten.voriger(z["datum"]).isoformat()
        for art, spalte in MONATSWERTE.items():
            if z[spalte] is not None:
                db.execute("INSERT INTO verbrauchswert VALUES(?,?,?,'excel')", (monat, art, z[spalte]))
        for art, (s_arbeit, s_grund, s_gesamt) in KOSTEN.items():
            if z[s_gesamt] is None:
                continue
            grund = z[s_grund]
            arbeit = z[s_arbeit] if s_arbeit else None
            if arbeit is None and grund is not None:
                arbeit = z[s_gesamt] - grund
            db.execute("INSERT INTO monatskosten VALUES(?,?,?,?,?,'excel')", (monat, art, arbeit, grund, z[s_gesamt]))
        db.execute("INSERT INTO monat(monat, fertig_am, version) VALUES(?,?,1)", (monat, jetzt()))
    _vergleiche(db, zeilen, bericht)
    mit_pv = [z["datum"] for z in zeilen if z["F"] is not None]
    if mit_pv:
        bericht.autarkie = zaehler.autarkie(db, mit_pv[0], mit_pv[-1])
    protokolliere(db, wer, "import", "excel", None, f"{bericht.monate} Monate")
    return bericht
