"""Zählerfotos umwandeln und als normale JPG-Dateien ablegen."""
import io
from pathlib import Path

import pillow_heif
from PIL import Image, ImageOps

from app.db import jetzt
from app.zaehler import EingabeFehler

MAX_BYTES = 25 * 1024 * 1024
MAX_SEITE = 3000

pillow_heif.register_heif_opener()


def speichere(db, ordner: Path, ablesung_id: int, daten: bytes) -> str:
    ablesung = db.execute("SELECT a.datum, z.art FROM ablesung a JOIN zaehler z ON z.id=a.zaehler_id WHERE a.id=?",
                          (ablesung_id,)).fetchone()
    if ablesung is None:
        raise EingabeFehler("Zu diesem Foto gibt es keine Ablesung.")
    if len(daten) > MAX_BYTES:
        raise EingabeFehler("Das Foto ist größer als 25 MB.")
    try:
        bild = Image.open(io.BytesIO(daten), formats=("JPEG", "PNG", "HEIF", "WEBP"))
        bild = ImageOps.exif_transpose(bild).convert("RGB")
    except Exception:
        raise EingabeFehler("Die Datei ist kein lesbares Foto.") from None
    bild.thumbnail((MAX_SEITE, MAX_SEITE))
    sauber = Image.new("RGB", bild.size)        # nur die Bildpunkte, keine Metadaten wie Standort
    sauber.paste(bild)
    ziel = Path(ordner) / ablesung["datum"][:4]
    ziel.mkdir(parents=True, exist_ok=True)
    stamm, nr = f"{ablesung['datum']}_{ablesung['art']}", 1
    while True:
        datei = ziel / (f"{stamm}.jpg" if nr == 1 else f"{stamm}_{nr}.jpg")
        try:
            with open(datei, "xb") as f:
                sauber.save(f, "JPEG", quality=90)
            break
        except FileExistsError:
            nr += 1
    pfad = f"{ziel.name}/{datei.name}"
    db.execute("INSERT INTO foto(ablesung_id, pfad, erstellt) VALUES(?,?,?)", (ablesung_id, pfad, jetzt()))
    return pfad
