"""Kleiner IMAP-Server für Tests. Spricht nur, was die App braucht."""
import base64
import re
import socketserver
import threading


class ImapAttrappe:
    def __init__(self, ordner=((r"\HasNoChildren", "INBOX"), (r"\HasNoChildren \Drafts", "Drafts")), passwort="geheim",
                 voll=False, plain=False):
        self.ordner, self.passwort, self.voll, self.mails, self.befehle = ordner, passwort, voll, [], []
        self.plain, attrappe = plain, self

        class Sitzung(socketserver.StreamRequestHandler):
            def handle(self):
                attrappe.bediene(self.rfile, self.wfile)
        self.server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Sitzung)
        self.server.daemon_threads = True
        self.adresse = "127.0.0.1:%d" % self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def bediene(self, rein, raus):
        def sag(text):
            raus.write(text.encode() + b"\r\n")
        sag("* OK bereit")
        while zeile := rein.readline().decode().strip():
            marke, befehl, *rest = zeile.split(" ", 2)
            befehl, rest = befehl.upper(), rest[0] if rest else ""
            self.befehle.append(befehl)
            if befehl == "CAPABILITY":
                sag("* CAPABILITY IMAP4rev1" + (" AUTH=PLAIN" if self.plain else ""))
            elif befehl == "LOGIN" and self.passwort not in rest:
                sag(f"{marke} NO falsch")
                continue
            elif befehl == "AUTHENTICATE":
                sag("+ ")
                if base64.b64decode(rein.readline()).decode().split("\0")[2] != self.passwort:
                    sag(f"{marke} NO falsch")
                    continue
            elif befehl == "LIST":
                for kennzeichen, name in self.ordner:
                    sag(f'* LIST ({kennzeichen}) "." "{name}"')
            elif befehl == "APPEND":
                laenge = int(re.search(r"\{(\d+)\}$", rest)[1])
                sag("+ weiter")
                daten = rein.read(laenge)
                rein.readline()
                if self.voll:
                    sag(f"{marke} NO Postfach voll")
                    continue
                self.mails.append((rest, daten))
            elif befehl == "LOGOUT":
                sag("* BYE bis bald")
                sag(f"{marke} OK fertig")
                return
            sag(f"{marke} OK fertig")
