"""Ein gemeinsames Passwort, ein Zugangsschlüssel für Claude."""
import hashlib
import hmac
import os
import secrets
import threading
import time
from pathlib import Path

COOKIE = "ablesung"
DAUER = 180 * 24 * 3600
VERSUCHE, SPERRE = 5, 60


class Anmeldung:
    def __init__(self, passwort: str, claude_token: str, ordner: Path):
        self.passwort, self.claude_token = passwort.encode(), claude_token.encode()
        self.fehlversuche, self.gesperrt_bis = 0, 0.0
        self.sperre = threading.Lock()
        datei = Path(ordner) / "sitzung.key"
        if not datei.exists():
            with open(os.open(datei, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "w") as f:
                f.write(secrets.token_hex(32))
        # Ein neues Passwort macht alle alten Anmeldungen ungültig
        self.schluessel = hmac.digest(datei.read_text().strip().encode(), self.passwort, hashlib.sha256)

    def _siegel(self, ablauf: str) -> str:
        return hmac.new(self.schluessel, ablauf.encode(), hashlib.sha256).hexdigest()

    def pruefe_passwort(self, passwort: str) -> str | None:
        """'ok', 'falsch' oder 'gesperrt'."""
        with self.sperre:
            if time.monotonic() < self.gesperrt_bis:
                return "gesperrt"
            if hmac.compare_digest(passwort.encode(), self.passwort):
                self.fehlversuche = 0
                return "ok"
            self.fehlversuche += 1
            if self.fehlversuche >= VERSUCHE:
                self.fehlversuche, self.gesperrt_bis = 0, time.monotonic() + SPERRE
            return "falsch"

    def neuer_cookie(self) -> str:
        ablauf = str(int(time.time()) + DAUER)
        return f"{ablauf}.{self._siegel(ablauf)}"

    def wer(self, cookie: str | None, kopf: str | None) -> str | None:
        """'web', 'claude' oder None."""
        if kopf and kopf.startswith("Bearer ") and self.claude_token:
            if hmac.compare_digest(kopf[7:].strip().encode(), self.claude_token):
                return "claude"
        ablauf, _, siegel = (cookie or "").partition(".")
        if ablauf.isdigit() and hmac.compare_digest(siegel.encode(), self._siegel(ablauf).encode()):
            if int(ablauf) > time.time():
                return "web"
        return None
