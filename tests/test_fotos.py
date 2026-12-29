import io

import pillow_heif
import pytest
from PIL import Image

from app import fotos
from app.zaehler import EingabeFehler, neuer, setze_stand
from tests.conftest import D


@pytest.fixture
def ablesung(db):
    neuer(db, "wasser", "TEST-W1", D("2027-01-01"), 0)
    return setze_stand(db, "wasser", D("2027-04-01"), 5, "hand")


def bild(breite=40, hoehe=20, art="JPEG", mit_exif=False):
    b = Image.new("RGB", (breite, hoehe), "red")
    puffer = io.BytesIO()
    if mit_exif:
        exif = b.getexif()
        exif[0x0112] = 6                                   # um 90 Grad gedreht
        exif.get_ifd(0x8825)[1] = "N"                      # Standort
        b.save(puffer, art, exif=exif)
    else:
        b.save(puffer, art)
    return puffer.getvalue()


def test_name_und_ordner(db, tmp_path, ablesung):
    assert fotos.speichere(db, tmp_path, ablesung, bild()) == "2027/2027-04-01_wasser.jpg"
    assert (tmp_path / "2027/2027-04-01_wasser.jpg").exists()


def test_zweites_foto_bekommt_nummer_auch_wenn_die_datei_schon_da_war(db, tmp_path, ablesung):
    (tmp_path / "2027").mkdir()
    (tmp_path / "2027/2027-04-01_wasser.jpg").write_bytes(b"alt")
    assert fotos.speichere(db, tmp_path, ablesung, bild()) == "2027/2027-04-01_wasser_2.jpg"
    assert fotos.speichere(db, tmp_path, ablesung, bild()) == "2027/2027-04-01_wasser_3.jpg"
    assert (tmp_path / "2027/2027-04-01_wasser.jpg").read_bytes() == b"alt"


def test_quer_wird_aufgerichtet_und_exif_entfernt(db, tmp_path, ablesung):
    pfad = fotos.speichere(db, tmp_path, ablesung, bild(mit_exif=True))
    fertig = Image.open(tmp_path / pfad)
    assert fertig.size == (20, 40)
    assert len(fertig.getexif()) == 0


def test_grosses_foto_wird_verkleinert(db, tmp_path, ablesung):
    pfad = fotos.speichere(db, tmp_path, ablesung, bild(4000, 2000))
    assert Image.open(tmp_path / pfad).size == (3000, 1500)


def test_heic_wird_jpg(db, tmp_path, ablesung):
    puffer = io.BytesIO()
    pillow_heif.from_pillow(Image.new("RGB", (64, 64), "blue")).save(puffer)
    pfad = fotos.speichere(db, tmp_path, ablesung, puffer.getvalue())
    assert Image.open(tmp_path / pfad).format == "JPEG"


@pytest.mark.parametrize("daten", [b"kein bild", b"", b"<svg xmlns='http://www.w3.org/2000/svg'/>"])
def test_kein_bild_wird_abgelehnt(db, tmp_path, ablesung, daten):
    with pytest.raises(EingabeFehler):
        fotos.speichere(db, tmp_path, ablesung, daten)
    assert db.execute("SELECT count(*) FROM foto").fetchone()[0] == 0
    assert not [p for p in tmp_path.rglob("*") if p.suffix == ".jpg"]


def test_unbekannte_ablesung_wird_abgelehnt(db, tmp_path):
    with pytest.raises(EingabeFehler):
        fotos.speichere(db, tmp_path, 99, bild())
