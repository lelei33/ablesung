import imaplib
from email import message_from_bytes, policy
from email.message import EmailMessage

import pytest

from app import postfach
from tests.imap_attrappe import ImapAttrappe


@pytest.fixture(autouse=True)
def ohne_tls(monkeypatch):
    monkeypatch.setattr(postfach, "verbinde", lambda host, port: imaplib.IMAP4(host, port, 5))


def mail():
    m = EmailMessage()
    m["Subject"], m["To"] = "Zählerstände", "amt@example.org"
    m.set_content("12,5 m³")
    return m


def test_entwurf_landet_im_entwurfsordner():
    server = ImapAttrappe()
    postfach.Postfach(server.adresse, "ich@example.org", "geheim").lege_ab(mail())
    ziel, daten = server.mails[0]
    assert ziel.startswith('"Drafts" (\\Draft)')
    gelesen = message_from_bytes(daten, policy=policy.default)
    assert gelesen["Subject"] == "Zählerstände" and "12,5 m³" in gelesen.get_content()


@pytest.mark.parametrize("ordner,ziel", [
    (((r"\Drafts", "INBOX.Entw&APw-rfe"),), "INBOX.Entw&APw-rfe"),      # Kennzeichen geht vor Name
    ((("", "INBOX"), ("", "Entw&APw-rfe")), "Entw&APw-rfe"),
    ((("", "INBOX.Drafts"),), "INBOX.Drafts"),
    (((r"\Drafts", "Meine Entwuerfe"),), "Meine Entwuerfe")])
def test_entwurfsordner_finden(ordner, ziel):
    server = ImapAttrappe(ordner)
    assert postfach.Postfach(server.adresse, "ich", "geheim").pruefe() == ziel
    postfach.Postfach(server.adresse, "ich", "geheim").lege_ab(mail())
    assert server.mails[0][0].startswith(f'"{ziel}"')


@pytest.mark.parametrize("optionen,passwort,text", [({}, "falsch-123", "Anmeldung"), (dict(voll=True), "geheim", "angenommen"),
                                                    (dict(ordner=(("", "INBOX"),)), "geheim", "Entwurfsordner")])
def test_fehler_sind_verstaendlich_und_verraten_nichts(optionen, passwort, text):
    server = ImapAttrappe(**optionen)
    with pytest.raises(postfach.PostfachFehler) as f:
        postfach.Postfach(server.adresse, "ich", passwort).lege_ab(mail())
    assert text in str(f.value) and passwort not in str(f.value) and not server.mails


@pytest.mark.parametrize("adresse", ["127.0.0.1:1", "unsinn:abc"])
def test_nicht_erreichbar(adresse):
    with pytest.raises(postfach.PostfachFehler, match="nicht erreichbar"):
        postfach.Postfach(adresse, "ich", "geheim").pruefe()


@pytest.mark.parametrize("plain", [True, False])
def test_umlaut_im_passwort(plain):
    server = ImapAttrappe(passwort="gehäim", plain=plain)
    assert postfach.Postfach(server.adresse, "ich", "gehäim").pruefe() == "Drafts"
    with pytest.raises(postfach.PostfachFehler, match="Anmeldung"):
        postfach.Postfach(server.adresse, "ich", "anders").pruefe()


def test_verbindung_ist_verschluesselt(monkeypatch):
    monkeypatch.undo()
    assert postfach.verbinde.__module__ == "app.postfach"
    server = ImapAttrappe()
    with pytest.raises(postfach.PostfachFehler):
        postfach.Postfach(server.adresse, "ich", "geheim").pruefe()
    assert "LOGIN" not in server.befehle
