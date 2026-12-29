import datetime as dt

import pytest

from app import erinnerung, zaehler
from app.db import setze
from tests.conftest import D

T = dt.datetime.fromisoformat


class HAErsatz:
    def __init__(self, geht=True):
        self.geht, self.gesendet = geht, []

    def melde(self, dienst, titel, text, url):
        if self.geht is True or dienst in (self.geht or ()):
            self.gesendet.append((dienst, titel, text, url))
            return True
        return False


@pytest.fixture
def daten(db):
    for art in zaehler.ARTEN:
        db.execute("INSERT INTO zaehler(art, nummer, eingebaut, start) VALUES(?,?,'2020-01-01',0)", (art, "TEST-" + art))
    setze(db, "erinnerung", dict(aktiv=True, dienste=["test_handy"], adresse="http://app.test:8086"))
    return db


def erfasse(db, stichtag, *arten):
    for art in arten:
        zaehler.setze_stand(db, art, D(stichtag), 5, "hand", "nutzer")


def test_am_ersten_ab_acht_uhr(daten):
    assert erinnerung.faellig(daten, T("2027-02-01T07:59")) is None
    n = erinnerung.faellig(daten, T("2027-02-01T08:00"))
    assert n["titel"] == "Ablesung zum 01.02.2027"
    assert "Wasser, Gartenwasser" in n["text"] and "Fernwärme" in n["text"] and "Versorger" in n["text"]
    assert "Strom" not in n["text"]          # kommt aus Home Assistant
    assert erinnerung.faellig(daten, T("2027-02-01T21:00")) is None
    assert erinnerung.faellig(daten, T("2027-02-02T09:00")) is None


def test_im_normalen_monat_ohne_mail_und_garten(daten):
    text = erinnerung.faellig(daten, T("2027-03-01T08:00"))["text"]
    assert "Versorger" not in text and "Garten" not in text and "PV" not in text


def test_am_dritten_nur_wenn_etwas_fehlt(daten):
    erfasse(daten, "2027-03-01", "strom", "einspeisung", "wasser")
    assert "Es fehlt noch: Fernwärme" in erinnerung.faellig(daten, T("2027-03-03T08:00"))["text"]
    erfasse(daten, "2027-03-01", "waerme")
    assert erinnerung.faellig(daten, T("2027-03-03T08:00")) is None


def test_fehlen_nur_ha_werte_steht_auch_das_da(daten):
    erfasse(daten, "2027-03-01", "wasser", "waerme")
    assert "Strombezug" in erinnerung.faellig(daten, T("2027-03-03T08:00"))["text"]


def test_nur_einmal_am_tag(daten):
    ha = HAErsatz()
    assert erinnerung.pruefe_und_sende(daten, ha, T("2027-03-01T08:00"))
    assert not erinnerung.pruefe_und_sende(daten, ha, T("2027-03-01T08:05"))
    assert erinnerung.pruefe_und_sende(daten, ha, T("2027-03-03T10:00"))
    assert [g[0] for g in ha.gesendet] == ["test_handy"] * 2 and ha.gesendet[0][3] == "http://app.test:8086"


def test_nach_ausfall_erneut_und_nur_an_fehlende_geraete(daten):
    setze(daten, "erinnerung", dict(aktiv=True, dienste=["handy_a", "handy_b"], adresse=""))
    ha = HAErsatz(geht=["handy_a"])
    erinnerung.pruefe_und_sende(daten, ha, T("2027-03-01T08:00"))
    ha.geht = True
    erinnerung.pruefe_und_sende(daten, ha, T("2027-03-01T08:05"))
    assert [g[0] for g in ha.gesendet] == ["handy_a", "handy_b"]


def test_ausgeschaltet_oder_ohne_ha(daten):
    assert not erinnerung.pruefe_und_sende(daten, None, T("2027-03-01T08:00"))
    setze(daten, "erinnerung", dict(aktiv=False, dienste=["test_handy"], adresse=""))
    ha = HAErsatz()
    assert not erinnerung.pruefe_und_sende(daten, ha, T("2027-03-01T08:00")) and not ha.gesendet


@pytest.mark.parametrize("winter,sommer", [("2027-01-01T07:00+00:00", "2027-07-01T06:00+00:00")])
def test_acht_uhr_ist_deutsche_zeit(daten, winter, sommer):
    for zeit in (winter, sommer):
        assert erinnerung.faellig(daten, T(zeit))
        assert erinnerung.faellig(daten, T(zeit) - dt.timedelta(minutes=1)) is None


@pytest.mark.parametrize("feld,wert", [("dienste", "handy; rm"), ("dienste", ""), ("adresse", "javascript:alert(1)")])
def test_unbrauchbare_einstellung_wird_abgelehnt(daten, feld, wert):
    e = dict(aktiv=True, dienste="notify.handy_a, handy_b", adresse="http://app.test:8086/")
    assert erinnerung.pruefe_einstellung(e) == dict(aktiv=True, dienste=["handy_a", "handy_b"],
                                                    adresse="http://app.test:8086")
    with pytest.raises(zaehler.EingabeFehler):
        erinnerung.pruefe_einstellung({**e, feld: wert})
