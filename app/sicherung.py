"""Tägliche Kopie der Datenbank. Fotos liegen als normale Dateien daneben und brauchen keine Kopie im selben Ordner."""
import datetime as dt
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path

from app import db as datenbank

BEHALTEN = 30
MUSTER = re.compile(r"ablesung-(\d{4}-\d{2}-\d{2})\.db")


def kopiere(db, ziel: Path) -> Path:
    ziel.parent.mkdir(parents=True, exist_ok=True)
    vorlaeufig = ziel.with_suffix(".teil")
    vorlaeufig.unlink(missing_ok=True)
    kopie = sqlite3.connect(vorlaeufig)
    try:
        db.backup(kopie)
        kopie.execute("PRAGMA journal_mode=DELETE")     # eine einzelne, vollständige Datei
    finally:
        kopie.close()
    vorlaeufig.replace(ziel)
    return ziel


def _tageskopien(ordner: Path) -> list[Path]:
    return sorted(p for p in Path(ordner).glob("ablesung-*.db") if MUSTER.fullmatch(p.name))


def sichere(db, ordner: Path, heute: dt.date) -> Path:
    pfad = kopiere(db, Path(ordner) / f"ablesung-{heute.isoformat()}.db")
    for alt in _tageskopien(ordner)[:-BEHALTEN]:
        alt.unlink()
    return pfad


def letzte(ordner: Path) -> dt.date | None:
    kopien = _tageskopien(ordner)
    return dt.date.fromisoformat(MUSTER.fullmatch(kopien[-1].name)[1]) if kopien else None


def sichere_falls_noetig(db_pfad: Path, ordner: Path, heute: dt.date) -> bool:
    if (Path(ordner) / f"ablesung-{heute.isoformat()}.db").exists():
        return False
    db = datenbank.oeffne(db_pfad)
    try:
        sichere(db, ordner, heute)
    finally:
        db.close()
    return True


def starte_taeglich(db_pfad: Path, ordner: Path) -> None:
    def schleife():
        while True:
            try:
                sichere_falls_noetig(db_pfad, ordner, dt.date.today())
            except Exception:
                logging.exception("Die tägliche Sicherung ist fehlgeschlagen.")
            time.sleep(3600)
    threading.Thread(target=schleife, daemon=True, name="sicherung").start()
