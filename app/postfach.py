"""Legt Mailentwürfe per IMAP ab. Verschickt nichts."""
import imaplib
import re
import ssl
import time
from contextlib import contextmanager
from email import policy
from email.message import EmailMessage

UEBLICH = {"drafts", "draft", "entw&apw-rfe", "entwuerfe"}       # &APw- ist das ü in IMAP-Ordnernamen


class PostfachFehler(Exception):
    """Fehler, dessen Text dem Nutzer angezeigt wird. Enthält nie Zugangsdaten."""


def verbinde(host: str, port: int):
    return imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=15)


class Postfach:
    def __init__(self, server: str, benutzer: str, passwort: str):
        self.server, self.benutzer, self.passwort = server, benutzer, passwort

    @contextmanager
    def _angemeldet(self):
        host, _, port = self.server.partition(":")
        try:
            imap = verbinde(host, int(port or 993))
        except (OSError, ValueError, imaplib.IMAP4.error):
            raise PostfachFehler("Das Postfach ist nicht erreichbar. Bitte den Mailserver prüfen.") from None
        try:
            try:
                if "AUTH=PLAIN" in imap.capabilities:
                    imap.authenticate("PLAIN", lambda _: f"\0{self.benutzer}\0{self.passwort}".encode())
                else:
                    imap._encoding = "utf-8"        # sonst scheitern Umlaute im Passwort
                    imap.login(self.benutzer, self.passwort)
            except imaplib.IMAP4.abort:
                raise
            except imaplib.IMAP4.error:
                raise PostfachFehler("Die Anmeldung am Postfach wurde abgelehnt."
                                     " Bitte Benutzer und Passwort prüfen.") from None
            yield imap
        except (OSError, imaplib.IMAP4.error):
            raise PostfachFehler("Die Verbindung zum Postfach ist abgebrochen.") from None
        finally:
            try:
                imap.logout()
            except (OSError, imaplib.IMAP4.error):
                pass

    @staticmethod
    def _entwurfsordner(imap) -> str:
        ordner = []
        for zeile in imap.list()[1]:
            text = (b" ".join(zeile) if isinstance(zeile, tuple) else zeile or b"").decode("ascii", "replace")
            treffer = re.fullmatch(r'\((.*?)\) (?:"(.*?)"|NIL) (?:\{\d+\} )?"?(.*?)"?', text)
            if treffer:
                ordner.append((treffer[1].lower().split(), treffer[2], treffer[3]))
        for kennzeichen, _, name in ordner:
            if r"\drafts" in kennzeichen:
                return name
        for _, trenner, name in ordner:
            if (name.rsplit(trenner, 1)[-1] if trenner else name).lower() in UEBLICH:
                return name
        raise PostfachFehler("Im Postfach wurde kein Entwurfsordner gefunden.")

    def pruefe(self) -> str:
        """Meldet sich an und nennt den Entwurfsordner."""
        with self._angemeldet() as imap:
            return self._entwurfsordner(imap)

    def lege_ab(self, mail: EmailMessage) -> None:
        with self._angemeldet() as imap:
            antwort, _ = imap.append(f'"{self._entwurfsordner(imap)}"', r"(\Draft)",
                                     imaplib.Time2Internaldate(time.time()), mail.as_bytes(policy=policy.SMTP))
            if antwort != "OK":
                raise PostfachFehler("Das Postfach hat den Entwurf nicht angenommen.")
