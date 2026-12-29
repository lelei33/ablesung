"""SQLite-Datenbank: Schema, Verbindung und Änderungsverlauf."""
import datetime as dt
import json
import sqlite3
from pathlib import Path

SCHEMA = 1

TABELLEN = """
CREATE TABLE IF NOT EXISTS zaehler(
    id INTEGER PRIMARY KEY, art TEXT NOT NULL, nummer TEXT NOT NULL, eingebaut TEXT NOT NULL, ausgebaut TEXT,
    start REAL NOT NULL, ende REAL, ungenau INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS ablesung(
    id INTEGER PRIMARY KEY, zaehler_id INTEGER NOT NULL REFERENCES zaehler(id), datum TEXT NOT NULL,
    stand REAL NOT NULL, quelle TEXT NOT NULL, abgelesen_am TEXT, abgelesen_stand REAL, notiz TEXT,
    geaendert TEXT NOT NULL, UNIQUE(zaehler_id, datum));
CREATE TABLE IF NOT EXISTS verbrauchswert(
    monat TEXT NOT NULL, art TEXT NOT NULL, wert REAL NOT NULL, quelle TEXT NOT NULL, PRIMARY KEY(monat, art));
CREATE TABLE IF NOT EXISTS preis(
    id INTEGER PRIMARY KEY, art TEXT NOT NULL, ab TEXT NOT NULL, bis TEXT, arbeit REAL NOT NULL, grund REAL NOT NULL,
    grund_je TEXT NOT NULL CHECK(grund_je IN ('jahr','monat')), mwst REAL NOT NULL, quelle TEXT, UNIQUE(art, ab));
CREATE TABLE IF NOT EXISTS monatskosten(
    monat TEXT NOT NULL, art TEXT NOT NULL, arbeit REAL, grund REAL, gesamt REAL NOT NULL, quelle TEXT NOT NULL,
    PRIMARY KEY(monat, art));
CREATE TABLE IF NOT EXISTS monat(monat TEXT PRIMARY KEY, fertig_am TEXT, version INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS foto(
    id INTEGER PRIMARY KEY, ablesung_id INTEGER NOT NULL REFERENCES ablesung(id), pfad TEXT NOT NULL UNIQUE,
    erstellt TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS verlauf(
    id INTEGER PRIMARY KEY, zeit TEXT NOT NULL, wer TEXT NOT NULL, was TEXT NOT NULL, schluessel TEXT NOT NULL,
    alt TEXT, neu TEXT);
CREATE TABLE IF NOT EXISTS einstellung(name TEXT PRIMARY KEY, wert TEXT NOT NULL);
"""


def oeffne(pfad: Path) -> sqlite3.Connection:
    db = sqlite3.connect(pfad, check_same_thread=False, timeout=15)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA foreign_keys=ON")
    stand = db.execute("PRAGMA user_version").fetchone()[0]
    if stand > SCHEMA:
        db.close()
        raise RuntimeError("Die Datenbank stammt von einer neueren Version der App. Bitte das Image aktualisieren.")
    if stand < SCHEMA:
        db.executescript(TABELLEN)
        db.execute(f"PRAGMA user_version={SCHEMA}")
        db.commit()
    return db


def jetzt() -> str:
    return dt.datetime.now().isoformat(timespec="seconds")


def protokolliere(db, wer: str, was: str, schluessel: str, alt, neu) -> None:
    def text(wert):
        return None if wert is None else str(wert)
    db.execute("INSERT INTO verlauf(zeit, wer, was, schluessel, alt, neu) VALUES(?,?,?,?,?,?)",
               (jetzt(), wer, was, schluessel, text(alt), text(neu)))


def hole(db, name: str, standard=None):
    zeile = db.execute("SELECT wert FROM einstellung WHERE name=?", (name,)).fetchone()
    return json.loads(zeile[0]) if zeile else standard


def setze(db, name: str, wert) -> None:
    db.execute("INSERT INTO einstellung(name, wert) VALUES(?,?) ON CONFLICT(name) DO UPDATE SET wert=excluded.wert",
               (name, json.dumps(wert, ensure_ascii=False)))
