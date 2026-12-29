"""Nachricht aufs Handy am Monatsersten und am Dritten, falls noch etwas fehlt."""
import datetime as dt
import logging
import re
import threading
import time
from pathlib import Path

from app import db as datenbank
from app import versorger, zaehler
from app.db import hole, setze
from app.ha import ZONE
from app.monat import HA_ZAEHLER, pflichtarten
from app.zaehler import EingabeFehler, datum_text

AB, BIS = 8, 21          # Uhrzeit: nach einem Ausfall am selben Tag nachholen, aber nicht nachts


def pruefe_einstellung(e: dict) -> dict:
    dienste = [d.strip().removeprefix("notify.") for d in e["dienste"].split(",") if d.strip()]
    if any(not re.fullmatch(r"[a-z0-9_]+", d) for d in dienste) or (e["aktiv"] and not dienste):
        raise EingabeFehler("Bitte den Namen des Geräts aus Home Assistant eintragen, zum Beispiel mobile_app_mein_handy.")
    adresse = e["adresse"].strip().rstrip("/")
    if adresse and not re.fullmatch(r"https?://[^\s/]+(/\S*)?", adresse):
        raise EingabeFehler("Die Adresse der App muss mit http:// oder https:// beginnen.")
    return dict(aktiv=bool(e["aktiv"]), dienste=dienste, adresse=adresse)


def faellig(db, jetzt: dt.datetime) -> dict | None:
    jetzt = jetzt.astimezone(ZONE) if jetzt.tzinfo else jetzt
    if jetzt.day not in (1, 3) or not AB <= jetzt.hour < BIS:
        return None
    stichtag = jetzt.date().replace(day=1)
    offen = [a for a in pflichtarten(stichtag) if zaehler.stand(db, a, stichtag) is None]
    if not offen:
        return None
    selbst = [a for a in offen if a not in HA_ZAEHLER]
    if jetzt.day == 3:
        text = f"Es fehlt noch: {_namen(offen)}."
    elif selbst:
        text = f"Bitte ablesen und fotografieren: {_namen(selbst)}."
    else:
        text = "Bitte die Werte aus Home Assistant prüfen und speichern."
    if versorger.arten(stichtag):
        text += " Danach entsteht der Mailentwurf an den Versorger."
    return dict(titel=f"Ablesung zum {datum_text(stichtag)}", text=text)


def _namen(arten: list[str]) -> str:
    return ", ".join(zaehler.ARTEN[a][0] for a in zaehler.ARTEN if a in arten)


def pruefe_und_sende(db, ha, jetzt: dt.datetime) -> bool:
    """Vermerkt je Gerät, was angekommen ist. Fehlgeschlagenes wird beim nächsten Mal wiederholt."""
    e = hole(db, "erinnerung", {})
    if ha is None or not e.get("aktiv"):
        return False
    nachricht = faellig(db, jetzt)
    if nachricht is None:
        return False
    tag = (jetzt.astimezone(ZONE) if jetzt.tzinfo else jetzt).date().isoformat()
    fertig = hole(db, "erinnert", {}).get(tag, [])
    neu = [d for d in e["dienste"] if d not in fertig
           and ha.melde(d, nachricht["titel"], nachricht["text"], e["adresse"])]
    if neu:
        setze(db, "erinnert", {tag: fertig + neu})
        db.commit()
    return bool(neu)


def starte(db_pfad: Path, neue_ha) -> None:
    def schleife():
        while True:
            try:
                db = datenbank.oeffne(db_pfad)
                try:
                    pruefe_und_sende(db, neue_ha(), dt.datetime.now(ZONE))
                finally:
                    db.close()
            except Exception:
                logging.exception("Die Erinnerung konnte nicht geprüft werden.")
            time.sleep(300)
    threading.Thread(target=schleife, daemon=True, name="erinnerung").start()
