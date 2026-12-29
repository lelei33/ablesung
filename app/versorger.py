"""Mailentwurf an den Versorger zum 1. Februar, 1. April und 1. Oktober."""
import datetime as dt
import io
import re
from email.message import EmailMessage
from email.utils import localtime
from pathlib import Path

from PIL import Image

from app import zaehler
from app.db import hole, jetzt, protokolliere, setze
from app.zaehler import ARTEN, EingabeFehler, datum_text

BILDSEITE = 1600
FRIST = dt.timedelta(days=60)       # für ältere Stichtage wird keine Mail mehr angeboten
ADRESSE = re.compile(r"[^\s@,;<>\"]+@[^\s@,;<>\"]+\.[^\s@,;<>\"]+")


def arten(stichtag: dt.date) -> list[str]:
    if stichtag.month == 2:
        return ["wasser", "garten", "waerme"]
    return ["wasser", "waerme"] if stichtag.month in (4, 10) else []


def pruefe_einstellung(e: dict) -> dict:
    an, von = e["an"].strip(), e["von"].strip()
    for name, adresse in (("Empfänger", an), ("Absender", von)):
        if not ADRESSE.fullmatch(adresse):
            raise EingabeFehler(f"{name}: Bitte eine einzelne Mailadresse eintragen.")
    konten = [k.strip() for k in e["konten"].split(",") if k.strip()]
    if any(not re.fullmatch(r"[\w ./-]+", k) or "\n" in k or "\r" in k for k in konten):
        raise EingabeFehler("Vertragskonten bitte mit Komma trennen.")
    return dict(an=an, von=von, konten=konten, signatur="\n".join(z.rstrip() for z in e["signatur"].splitlines()).strip())


def _zeilen(db, stichtag: dt.date) -> list[dict]:
    zeilen = []
    for art in arten(stichtag):
        z = db.execute("SELECT a.*, z.nummer FROM ablesung a JOIN zaehler z ON z.id=a.zaehler_id WHERE z.art=? AND"
                       " a.datum=? ORDER BY z.eingebaut DESC, z.id DESC", (art, stichtag.isoformat())).fetchone()
        foto = z and db.execute("SELECT id, pfad FROM foto WHERE ablesung_id=? ORDER BY id DESC", (z["id"],)).fetchone()
        zeilen.append(dict(art=art, name=ARTEN[art][0], einheit=ARTEN[art][1], ablesung=z, foto=foto))
    return zeilen


def _inhalt(zeilen) -> list:
    """Was in der Mail steht, um spätere Änderungen zu erkennen."""
    return [[z["art"], z["ablesung"]["nummer"], z["ablesung"]["stand"], z["ablesung"]["abgelesen_stand"],
             z["foto"]["id"] if z["foto"] else None] if z["ablesung"] else [z["art"]] for z in zeilen]


def stand(db, stichtag: dt.date, heute: dt.date) -> dict | None:
    if stichtag.day != 1 or not arten(stichtag) or not dt.timedelta(0) <= heute - stichtag <= FRIST:
        return None
    zeilen, entwurf = _zeilen(db, stichtag), hole(db, "entwuerfe", {}).get(stichtag.isoformat())
    return dict(stichtag=stichtag.isoformat(), arten=arten(stichtag), an=hole(db, "mail", {}).get("an"),
                fehlt_stand=[z["name"] for z in zeilen if not z["ablesung"]],
                fehlt_foto=[z["name"] for z in zeilen if z["ablesung"] and not z["foto"]],
                entwurf=entwurf["zeit"] if entwurf else None,
                veraltet=bool(entwurf) and entwurf["inhalt"] != _inhalt(zeilen))


def _zahl(wert: float) -> str:
    return zaehler.zahl(wert).replace(".", "")       # ohne Tausenderpunkt, damit niemand ein Komma darin sieht


def baue(db, fotoordner: Path, stichtag: dt.date) -> EmailMessage:
    e, zeilen, texte, mail = hole(db, "mail"), _zeilen(db, stichtag), [], EmailMessage()
    for z in zeilen:
        a, einheit = z["ablesung"], z["einheit"]
        text = f"{z['name']}, Zählernummer {a['nummer']}: {_zahl(a['stand'])} {einheit}"
        if a["quelle"] == "geschaetzt" and a["abgelesen_stand"] is not None:
            am = datum_text(dt.date.fromisoformat(a["abgelesen_am"]))
            text += f" (berechnet, am {am} abgelesen: {_zahl(a['abgelesen_stand'])} {einheit})"
        texte.append(text)
    fotos = [z["foto"] for z in zeilen if z["foto"]]
    konten = e["konten"]
    konto = "" if not konten else f", Vertragskonto {konten[0]}" if len(konten) == 1 \
        else f", Vertragskonten {', '.join(konten[:-1])} und {konten[-1]}"
    mail["From"], mail["To"], mail["Date"] = e["von"], e["an"], localtime()
    mail["Subject"] = f"Zählerstände zum {datum_text(stichtag)}{konto}"
    absaetze = ["Guten Tag,", f"hier meine Zählerstände zum Stichtag {datum_text(stichtag)}:", "\n".join(texte),
                "Fotos der Zähler sind angehängt." if fotos else "", e["signatur"]]
    mail.set_content("\n\n".join(a for a in absaetze if a) + "\n")
    for foto in fotos:
        datei, puffer = Path(fotoordner) / foto["pfad"], io.BytesIO()
        try:
            with Image.open(datei) as bild:
                bild.thumbnail((BILDSEITE, BILDSEITE))
                bild.save(puffer, "JPEG", quality=85)
        except OSError:
            raise EingabeFehler(f"Das Foto {datei.name} lässt sich nicht lesen. Bitte noch einmal aufnehmen.") from None
        mail.add_attachment(puffer.getvalue(), maintype="image", subtype="jpeg", filename=datei.name)
    return mail


def lege_an(db, fotoordner: Path, stichtag: dt.date, postfach, heute: dt.date, wer: str, *, neu: bool = False,
            ohne_foto: bool = False) -> dict:
    s = stand(db, stichtag, heute)
    if s is None:
        raise EingabeFehler("Zu diesem Stichtag ist keine Mail vorgesehen.")
    if not s["an"]:
        raise EingabeFehler("Bitte zuerst unter „Daten“ die Angaben für die Mail eintragen.")
    if s["fehlt_stand"]:
        raise EingabeFehler("Für die Mail fehlt noch der Stand: " + ", ".join(s["fehlt_stand"]) + ".")
    if s["fehlt_foto"] and not ohne_foto:
        raise EingabeFehler("Für die Mail fehlt noch das Foto: " + ", ".join(s["fehlt_foto"]) + ".")
    if s["entwurf"] and not neu:
        raise EingabeFehler("Der Entwurf liegt schon im Postfach.")
    inhalt = _inhalt(_zeilen(db, stichtag))
    postfach.lege_ab(baue(db, fotoordner, stichtag))
    entwuerfe = hole(db, "entwuerfe", {})
    entwuerfe[stichtag.isoformat()] = dict(zeit=jetzt(), inhalt=inhalt)
    setze(db, "entwuerfe", entwuerfe)
    protokolliere(db, wer, "mailentwurf", stichtag.isoformat(), None, "im Postfach abgelegt")
    db.commit()
    return stand(db, stichtag, heute)
