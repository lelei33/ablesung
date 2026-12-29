import datetime as dt
import imaplib

import pytest
from fastapi.testclient import TestClient

from app import versorger, main, postfach
from tests.imap_attrappe import ImapAttrappe
from tests.test_api import foto

E = dict(erinnerung=dict(aktiv=True, dienste="test_handy", adresse="http://app.test:8086"),
         mail=dict(an="amt@example.org", von="ich@example.org", konten="111, 222", signatur="Gruß"))


@pytest.fixture
def server(monkeypatch):
    monkeypatch.setattr(postfach, "verbinde", lambda host, port: imaplib.IMAP4(host, port, 5))
    return ImapAttrappe()


def client(tmp_path, **umgebung):
    c = TestClient(main.erstelle(dict(DATA_DIR=str(tmp_path), APP_PASSWORT="pw", CLAUDE_TOKEN="test-claude", **umgebung),
                                 hintergrund=False))
    c.post("/api/anmelden", json=dict(passwort="pw"))
    return c


@pytest.fixture
def ich(tmp_path, server):
    return client(tmp_path, MAIL_SERVER=server.adresse, MAIL_BENUTZER="ich", MAIL_PASSWORT="geheim")


def test_einstellungen_speichern_und_lesen(ich):
    leer = ich.get("/api/einstellungen").json()
    assert leer["postfach"] is True and leer["ha"] is False and leer["mail"]["an"] == ""
    assert ich.put("/api/einstellungen", json=E).status_code == 200
    neu = ich.get("/api/einstellungen").json()
    assert (neu["mail"], neu["erinnerung"]) == (E["mail"], E["erinnerung"])
    assert "geheim" not in ich.get("/api/einstellungen").text


def test_mail_darf_leer_bleiben_aber_nicht_halb(ich):
    leer = dict(an="", von="", konten="", signatur="")
    assert ich.put("/api/einstellungen", json={**E, "mail": leer}).status_code == 200
    r = ich.put("/api/einstellungen", json={**E, "mail": {**leer, "an": "amt@example.org"}})
    assert r.status_code == 422 and "Absender" in r.json()["fehler"]


def test_claude_darf_nichts_davon_aendern(ich):
    kopf = {"Authorization": "Bearer test-claude"}
    ich.cookies.clear()
    for art, weg in (("PUT", "einstellungen"), ("POST", "einstellungen/test-nachricht"),
                     ("POST", "einstellungen/test-postfach"), ("POST", "mail/2027-02-01")):
        assert ich.request(art, "/api/" + weg, headers=kopf, json={}).status_code == 403


def test_postfach_pruefen(ich, tmp_path):
    assert ich.post("/api/einstellungen/test-postfach").json() == {"ordner": "Drafts"}
    ohne = client(tmp_path / "b")
    assert ohne.post("/api/einstellungen/test-postfach").status_code == 422
    falsch = client(tmp_path / "c", MAIL_SERVER="127.0.0.1:1", MAIL_BENUTZER="ich", MAIL_PASSWORT="geheim")
    r = falsch.post("/api/einstellungen/test-postfach")
    assert r.status_code == 502 and "nicht erreichbar" in r.json()["fehler"]


def test_nachricht_ohne_home_assistant(ich):
    ich.put("/api/einstellungen", json=E)
    r = ich.post("/api/einstellungen/test-nachricht")
    assert r.status_code == 422 and "Home Assistant" in r.json()["fehler"]


def test_mail_ablauf(ich, server, tmp_path, monkeypatch):
    monkeypatch.setattr(versorger, "FRIST", dt.timedelta(days=36500))
    from app import db as datenbank, fotos, zaehler
    ich.put("/api/einstellungen", json=E)
    weg, tag = "/api/mail/2026-04-01", dt.date(2026, 4, 1)
    assert ich.get("/api/mail/2026-03-01").json()["mail"] is None
    assert ich.post(weg, json={}).status_code == 422
    db = datenbank.oeffne(tmp_path / "ablesung.db")
    with db:
        for art in ("wasser", "waerme"):
            db.execute("INSERT INTO zaehler(art, nummer, eingebaut, start) VALUES(?,?,'2020-01-01',0)", (art, "TEST"))
            nr = zaehler.setze_stand(db, art, tag, 5, "hand", "web") or zaehler.stand(db, art, tag)["id"]
            fotos.speichere(db, tmp_path / "fotos", zaehler.stand(db, art, tag)["id"], foto())
    r = ich.post(weg, json={})
    assert r.status_code == 200 and r.json()["mail"]["entwurf"], r.text
    assert ich.post(weg, json={}).status_code == 422 and len(server.mails) == 1
    assert ich.post(weg, json={"neu": True}).status_code == 200 and len(server.mails) == 2
