import io

import pytest
from PIL import Image

from app import versorger, fotos, zaehler
from app.db import hole, setze
from app.zaehler import EingabeFehler
from tests.conftest import D

FEB, APRIL, HEUTE = D("2027-02-01"), D("2027-04-01"), D("2027-02-02")
MAIL = dict(an="amt@example.org", von="ich@example.org", konten=["111", "222"],
            signatur="Mit freundlichen Grüßen\n\nTest Person")


class PostfachErsatz:
    def __init__(self, fehler=None):
        self.fehler, self.mails = fehler, []

    def lege_ab(self, mail):
        if self.fehler:
            raise self.fehler
        self.mails.append(mail)


def bild(farbe="green"):
    puffer = io.BytesIO()
    Image.new("RGB", (2400, 1800), farbe).save(puffer, "JPEG")
    return puffer.getvalue()


@pytest.fixture
def daten(db, tmp_path):
    for art, nummer in (("wasser", "TEST-W"), ("garten", "TEST-G"), ("waerme", "TEST-F")):
        db.execute("INSERT INTO zaehler(art, nummer, eingebaut, start) VALUES(?,?,'2020-01-01',0)", (art, nummer))
    setze(db, "mail", MAIL)
    db.commit()
    return db


def erfasse(db, ordner, stichtag=FEB, arten=("wasser", "garten", "waerme"), mit_foto=True, **mehr):
    for nr, art in enumerate(arten):
        zaehler.setze_stand(db, art, stichtag, 1234.5 + nr, "hand", "nutzer", **mehr)
        if mit_foto:
            fotos.speichere(db, ordner, zaehler.stand(db, art, stichtag)["id"], bild())
    db.commit()


@pytest.mark.parametrize("tag,arten", [("2027-02-01", ["wasser", "garten", "waerme"]), ("2027-04-01", ["wasser", "waerme"]),
                                       ("2027-10-01", ["wasser", "waerme"]), ("2027-01-01", []), ("2027-07-01", [])])
def test_welche_zaehler_in_die_mail_gehoeren(tag, arten):
    assert versorger.arten(D(tag)) == arten


def test_mail_zum_ersten_februar(daten, tmp_path):
    erfasse(daten, tmp_path)
    mail = versorger.baue(daten, tmp_path, FEB)
    assert (mail["To"], mail["From"]) == ("amt@example.org", "ich@example.org")
    assert mail["Subject"] == "Zählerstände zum 01.02.2027, Vertragskonten 111 und 222"
    assert mail.get_body().get_content().strip() == """Guten Tag,

hier meine Zählerstände zum Stichtag 01.02.2027:

Wasser, Zählernummer TEST-W: 1234,5 m³
Gartenwasser, Zählernummer TEST-G: 1235,5 m³
Fernwärme, Zählernummer TEST-F: 1236,5 MWh

Fotos der Zähler sind angehängt.

Mit freundlichen Grüßen

Test Person"""
    anhaenge = list(mail.iter_attachments())
    assert [a.get_filename() for a in anhaenge] == ["2027-02-01_wasser.jpg", "2027-02-01_garten.jpg", "2027-02-01_waerme.jpg"]
    assert max(Image.open(io.BytesIO(anhaenge[0].get_content())).size) == 1600


def test_ein_konto_und_ohne_fotos(daten, tmp_path):
    setze(daten, "mail", {**MAIL, "konten": ["111"]})
    erfasse(daten, tmp_path, APRIL, ("wasser", "waerme"), mit_foto=False)
    mail = versorger.baue(daten, tmp_path, APRIL)
    assert mail["Subject"].endswith("Vertragskonto 111")
    text = mail.get_body().get_content()
    assert "Garten" not in text and "angehängt" not in text and not list(mail.iter_attachments())


def test_spaete_ablesung_steht_dabei(daten, tmp_path):
    erfasse(daten, tmp_path, abgelesen_am=D("2027-02-07"), abgelesen_stand=1300)
    daten.execute("UPDATE ablesung SET quelle='geschaetzt'")
    text = versorger.baue(daten, tmp_path, FEB).get_body().get_content()
    assert "TEST-W: 1234,5 m³ (berechnet, am 07.02.2027 abgelesen: 1300 m³)" in text


def test_neuestes_foto_zaehlt(daten, tmp_path):
    erfasse(daten, tmp_path)
    fotos.speichere(daten, tmp_path, zaehler.stand(daten, "wasser", FEB)["id"], bild("red"))
    anhang = next(versorger.baue(daten, tmp_path, FEB).iter_attachments())
    assert anhang.get_filename() == "2027-02-01_wasser_2.jpg"
    assert Image.open(io.BytesIO(anhang.get_content())).getpixel((5, 5))[0] > 200


def test_luecken_werden_genannt(daten, tmp_path):
    assert versorger.stand(daten, D("2027-03-01"), HEUTE) is None
    s = versorger.stand(daten, FEB, HEUTE)
    assert s["fehlt_stand"] == ["Wasser", "Gartenwasser", "Fernwärme"] and s["arten"] == ["wasser", "garten", "waerme"]
    erfasse(daten, tmp_path, arten=("wasser",), mit_foto=False)
    s = versorger.stand(daten, FEB, HEUTE)
    assert (s["fehlt_stand"], s["fehlt_foto"]) == (["Gartenwasser", "Fernwärme"], ["Wasser"])


def test_kein_entwurf_mit_luecken(daten, tmp_path):
    p = PostfachErsatz()
    with pytest.raises(EingabeFehler, match="Wasser"):
        versorger.lege_an(daten, tmp_path, FEB, p, HEUTE, "web")
    erfasse(daten, tmp_path, mit_foto=False)
    with pytest.raises(EingabeFehler, match="Foto"):
        versorger.lege_an(daten, tmp_path, FEB, p, HEUTE, "web")
    assert not p.mails
    versorger.lege_an(daten, tmp_path, FEB, p, HEUTE, "web", ohne_foto=True)
    assert len(p.mails) == 1


def test_nur_ein_entwurf_und_hinweis_bei_aenderung(daten, tmp_path):
    erfasse(daten, tmp_path)
    p = PostfachErsatz()
    s = versorger.lege_an(daten, tmp_path, FEB, p, HEUTE, "web")
    assert s["entwurf"] and not s["veraltet"]
    with pytest.raises(EingabeFehler, match="schon"):
        versorger.lege_an(daten, tmp_path, FEB, p, HEUTE, "web")
    zaehler.setze_stand(daten, "wasser", FEB, 1240, "hand", "nutzer")
    assert versorger.stand(daten, FEB, HEUTE)["veraltet"]
    assert not versorger.lege_an(daten, tmp_path, FEB, p, HEUTE, "web", neu=True)["veraltet"]
    assert len(p.mails) == 2


def test_fehler_im_postfach_vermerkt_keinen_entwurf(daten, tmp_path):
    erfasse(daten, tmp_path)
    with pytest.raises(RuntimeError):
        versorger.lege_an(daten, tmp_path, FEB, PostfachErsatz(RuntimeError()), HEUTE, "web")
    assert versorger.stand(daten, FEB, HEUTE)["entwurf"] is None and hole(daten, "entwuerfe") is None


def test_alte_stichtage_bekommen_keine_mail(daten, tmp_path):
    erfasse(daten, tmp_path)
    assert versorger.stand(daten, FEB, D("2027-06-01")) is None
    with pytest.raises(EingabeFehler):
        versorger.lege_an(daten, tmp_path, FEB, PostfachErsatz(), D("2027-06-01"), "web")


def test_einstellung_pruefen():
    e = dict(an=" amt@example.org ", von="ich@example.org", konten="111, 222", signatur="Gruß\r\nIch  ")
    assert versorger.pruefe_einstellung(e) == dict(an="amt@example.org", von="ich@example.org", konten=["111", "222"],
                                              signatur="Gruß\nIch")
    for falsch in (dict(an="kein"), dict(an="a@example.org\nBcc: b@example.org"), dict(von=""),
                   dict(konten="1\nBcc: x"), dict(an="a@example.org, b@example.org")):
        with pytest.raises(EingabeFehler):
            versorger.pruefe_einstellung({**e, **falsch})
