"""Webserver: JSON-API und Oberfläche."""
import datetime as dt
import json
import logging
import os
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.routing import APIRoute
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from starlette.exceptions import HTTPException

from app import db as datenbank
from app import auswertung, erinnerung, export, fotos, importer, kosten, monat, sicherung, tausch, versorger, zaehler
from app.auth import COOKIE, DAUER, Anmeldung
from app.ha import HA
from app.postfach import Postfach, PostfachFehler
from app.pruefung import auf_monatsersten, lies_zahl, pruefe
from app.zaehler import EingabeFehler

STATIC = Path(__file__).parent / "static"
MAX_ANFRAGE = 40 * 1024 * 1024
OFFEN = {"/api/gesund", "/api/anmelden"}
CLAUDE_SCHREIBT = {"/api/preise", "/api/preise/vorschau", "/api/pruefen"}


class Passwort(BaseModel):
    passwort: str


class Eingabe(BaseModel):
    wert: str
    abgelesen_am: str | None = None
    quelle: str = "hand"
    bestaetigt: list[str] = []


class MonatEingabe(BaseModel):
    version: int
    eingaben: dict[str, Eingabe]


class Pruefung(BaseModel):
    art: str
    stichtag: dt.date
    wert: str
    abgelesen_am: dt.date | None = None


class Tausch(BaseModel):
    art: str
    am: dt.date
    ende: str
    nummer: str
    start: str

    def werte(self) -> tuple:
        if not self.nummer.strip():
            raise EingabeFehler("Bitte die Nummer des neuen Zählers eintragen.")
        if self.am > dt.date.today():
            raise EingabeFehler("Der Tausch liegt in der Zukunft.")
        return self.am, lies_zahl(self.ende), self.nummer.strip(), lies_zahl(self.start)


class TauschVorschau(Tausch):
    zaehler_id: int | None = None


class ZaehlerNachtrag(BaseModel):
    nummer: str


class Preis(BaseModel):
    art: str
    ab: str
    bis: str | None = None
    arbeit: float | str
    grund: float | str
    grund_je: str
    mwst: float | str
    quelle: str | None = None

    def werte(self) -> dict:
        p = self.model_dump()
        for feld in ("arbeit", "grund", "mwst"):
            if isinstance(p[feld], str):
                p[feld] = lies_zahl(p[feld])
        return p


class PreisEingabe(BaseModel):
    preis: Preis
    monate_neu: list[dt.date] = []


class ErinnerungEingabe(BaseModel):
    aktiv: bool
    dienste: str
    adresse: str


class MailEingabe(BaseModel):
    an: str
    von: str
    konten: str
    signatur: str


class Einstellungen(BaseModel):
    erinnerung: ErinnerungEingabe
    mail: MailEingabe


class MailAuftrag(BaseModel):
    neu: bool = False
    ohne_foto: bool = False


def erstelle(umgebung: dict, hintergrund: bool = True) -> FastAPI:
    passwort = umgebung.get("APP_PASSWORT", "").strip()
    if not passwort:
        raise SystemExit("Bitte APP_PASSWORT in den Container-Einstellungen setzen.")
    ordner = Path(umgebung.get("DATA_DIR", "/data"))
    ordner.mkdir(parents=True, exist_ok=True)
    db_pfad, fotoordner, backup = ordner / "ablesung.db", ordner / "fotos", ordner / "backup"
    datenbank.oeffne(db_pfad).close()
    anmeldung = Anmeldung(passwort, umgebung.get("CLAUDE_TOKEN", "").strip(), ordner)
    ha_url, ha_token = umgebung.get("HA_URL", "").strip(), umgebung.get("HA_TOKEN", "").strip()
    mail_zugang = [umgebung.get("MAIL_SERVER", "").strip(), umgebung.get("MAIL_BENUTZER", "").strip(),
                   umgebung.get("MAIL_PASSWORT", "").strip()]
    postfach = Postfach(*mail_zugang) if all(mail_zugang) else None
    mail_sperre = threading.Lock()          # zwei Geräte gleichzeitig: trotzdem nur ein Entwurf

    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.openapi_wege = lambda: [(r.path, r.methods) for r in app.routes
                                if isinstance(r, APIRoute) and r.path.startswith("/api/")]

    @contextmanager
    def verbindung():
        """Eine Verbindung je Anfrage. Bei einem Fehler wird nichts gespeichert."""
        db = datenbank.oeffne(db_pfad)
        try:
            with db:
                yield db
        finally:
            db.close()

    def neue_ha() -> HA | None:
        return HA(ha_url, ha_token) if ha_url and ha_token else None

    if hintergrund:
        sicherung.starte_taeglich(db_pfad, backup)
        erinnerung.starte(db_pfad, neue_ha)

    def fehler(code: int, text: str) -> JSONResponse:
        return JSONResponse({"fehler": text}, status_code=code)

    @app.middleware("http")
    async def schutz(request: Request, weiter):
        weg = request.url.path
        if weg.startswith("/api/") and weg not in OFFEN:
            wer = anmeldung.wer(request.cookies.get(COOKIE), request.headers.get("authorization"))
            if wer is None:
                return fehler(401, "Bitte anmelden.")
            if wer == "claude" and request.method != "GET" and weg not in CLAUDE_SCHREIBT:
                return fehler(403, "Mit diesem Zugang nicht erlaubt.")
            request.state.wer = wer
        laenge = request.headers.get("content-length", "0")
        if not laenge.isdigit() or int(laenge) > MAX_ANFRAGE:
            return fehler(413, "Die Datei ist zu groß.")
        antwort = await weiter(request)
        antwort.headers["Content-Security-Policy"] = "default-src 'self'; img-src 'self' blob:; frame-ancestors 'none'"
        antwort.headers["X-Content-Type-Options"] = "nosniff"
        antwort.headers["Referrer-Policy"] = "no-referrer"
        antwort.headers.setdefault("Cache-Control", "no-cache")
        return antwort

    @app.exception_handler(EingabeFehler)
    async def bei_eingabefehler(_, ausnahme):
        return fehler(422, str(ausnahme))

    @app.exception_handler(RequestValidationError)
    async def bei_formfehler(_, ausnahme):
        return fehler(422, "Die Eingabe ist unvollständig oder hat das falsche Format.")

    @app.exception_handler(monat.Konflikt)
    async def bei_konflikt(_, ausnahme):
        return fehler(409, "Dieser Monat wurde inzwischen an anderer Stelle geändert. Bitte neu laden.")

    @app.exception_handler(PostfachFehler)
    async def bei_postfach(_, ausnahme):
        return fehler(502, str(ausnahme))

    @app.exception_handler(sqlite3.OperationalError)
    async def bei_sperre(_, ausnahme):
        logging.error("Datenbankfehler", exc_info=ausnahme)
        return fehler(503, "Die Datenbank ist gerade nicht verfügbar. Bitte gleich noch einmal versuchen.")

    @app.exception_handler(HTTPException)
    async def bei_http(_, ausnahme):
        return fehler(ausnahme.status_code, "Nicht gefunden." if ausnahme.status_code == 404 else "Nicht möglich.")

    @app.exception_handler(Exception)
    async def bei_absturz(_, ausnahme):
        return fehler(500, "Da ist etwas schiefgegangen. Es wurde nichts gespeichert.")

    @app.get("/api/gesund")
    def gesund():
        with verbindung() as db:
            db.execute("SELECT 1 FROM ablesung LIMIT 1").fetchone()
        return {"ok": True}

    @app.post("/api/anmelden")
    def anmelden(daten: Passwort):
        ergebnis = anmeldung.pruefe_passwort(daten.passwort)
        if ergebnis == "gesperrt":
            return fehler(429, "Zu viele Versuche. Bitte eine Minute warten.")
        if ergebnis == "falsch":
            return fehler(401, "Das Passwort stimmt nicht.")
        antwort = JSONResponse({"ok": True})
        antwort.set_cookie(COOKIE, anmeldung.neuer_cookie(), max_age=DAUER, httponly=True, samesite="strict")
        return antwort

    @app.post("/api/abmelden")
    def abmelden():
        antwort = JSONResponse({"ok": True})
        antwort.delete_cookie(COOKIE, httponly=True, samesite="strict")
        return antwort

    @app.get("/api/monate")
    def monate():
        with verbindung() as db:
            return monat.uebersicht(db)

    @app.get("/api/auswertung")
    def auswerten():
        with verbindung() as db:
            return auswertung.rechne(monat.uebersicht(db))

    @app.get("/api/monat/{stichtag}")
    def monat_laden(stichtag: dt.date, neu: bool = False):
        with verbindung() as db:
            return monat.maske(db, neue_ha(), stichtag, neu)

    @app.post("/api/monat/{stichtag}")
    def monat_speichern(stichtag: dt.date, daten: MonatEingabe, request: Request):
        with verbindung() as db:
            return monat.speichere(db, neue_ha(), stichtag, {a: e.model_dump() for a, e in daten.eingaben.items()},
                                   daten.version, request.state.wer)

    @app.post("/api/pruefen")
    def pruefen(daten: Pruefung):
        if daten.art not in zaehler.ARTEN:
            raise EingabeFehler("Unbekannte Zählerart.")
        with verbindung() as db:
            _, stand, geschaetzt = auf_monatsersten(db, daten.art, daten.abgelesen_am or daten.stichtag,
                                                    lies_zahl(daten.wert), daten.stichtag)
            hinweise = pruefe(db, daten.art, daten.stichtag, stand)
            getauscht = any(h.stufe == "frage" for h in hinweise)
            return dict(verbrauch=None if getauscht else monat._menge(db, daten.art, daten.stichtag, stand),
                        stand=stand, geschaetzt=geschaetzt, hinweise=[asdict(h) for h in hinweise])

    @app.post("/api/foto/{ablesung_id}")
    def foto_ablegen(ablesung_id: int, foto: UploadFile = File()):
        with verbindung() as db:
            pfad = fotos.speichere(db, fotoordner, ablesung_id, foto.file.read(fotos.MAX_BYTES + 1))
            return {"id": db.execute("SELECT id FROM foto WHERE pfad=?", (pfad,)).fetchone()[0]}

    @app.get("/api/foto/{foto_id}")
    def foto_zeigen(foto_id: int):
        with verbindung() as db:
            zeile = db.execute("SELECT pfad FROM foto WHERE id=?", (foto_id,)).fetchone()
        if zeile is None or not (fotoordner / zeile["pfad"]).is_file():
            return fehler(404, "Dieses Foto gibt es nicht.")
        return FileResponse(fotoordner / zeile["pfad"], media_type="image/jpeg",
                            headers={"Cache-Control": "private, max-age=86400"})

    @app.post("/api/zaehlertausch")
    def zaehlertausch(daten: Tausch, request: Request):
        with verbindung() as db:
            return {"id": tausch.tausche(db, daten.art, *daten.werte(), wer=request.state.wer)}

    @app.post("/api/zaehlertausch/vorschau")
    def tausch_vorschau(daten: TauschVorschau):
        with verbindung() as db:
            return tausch.vorschau(db, daten.art, *daten.werte(), zaehler_id=daten.zaehler_id)

    @app.put("/api/zaehlertausch/{zaehler_id}")
    def tausch_berichtigen(zaehler_id: int, daten: Tausch, request: Request):
        with verbindung() as db:
            tausch.berichtige(db, zaehler_id, *daten.werte(), wer=request.state.wer)
        return {"ok": True}

    @app.delete("/api/zaehlertausch/{zaehler_id}")
    def tausch_zuruecknehmen(zaehler_id: int, request: Request):
        with verbindung() as db:
            tausch.nimm_zurueck(db, zaehler_id, request.state.wer)
        return {"ok": True}

    @app.get("/api/zaehler")
    def zaehlerliste():
        with verbindung() as db:
            return [dict(z, name=zaehler.ARTEN[z["art"]][0], einheit=zaehler.ARTEN[z["art"]][1])
                    for z in db.execute("SELECT * FROM zaehler ORDER BY art, eingebaut DESC")]

    @app.patch("/api/zaehler/{zaehler_id}")
    def zaehler_nachtragen(zaehler_id: int, daten: ZaehlerNachtrag, request: Request):
        if not daten.nummer.strip():
            raise EingabeFehler("Bitte eine Nummer eintragen.")
        with verbindung() as db:
            alt = db.execute("SELECT * FROM zaehler WHERE id=?", (zaehler_id,)).fetchone()
            if alt is None:
                return fehler(404, "Diesen Zähler gibt es nicht.")
            db.execute("UPDATE zaehler SET nummer=? WHERE id=?", (daten.nummer.strip(), zaehler_id))
            datenbank.protokolliere(db, request.state.wer, "zaehlernummer", alt["art"], alt["nummer"],
                                    daten.nummer.strip())
        return {"ok": True}

    @app.get("/api/preise")
    def preisliste():
        with verbindung() as db:
            return [dict(p, name=zaehler.ARTEN[p["art"]][0], einheit=zaehler.ARTEN[p["art"]][1],
                         **{f"{k}_brutto": round(p[k] * (1 + p["mwst"] / 100), 6) for k in ("arbeit", "grund")})
                    for p in db.execute("SELECT * FROM preis ORDER BY art, ab DESC")]

    @app.post("/api/preise")
    def preis_eintragen(daten: PreisEingabe, request: Request):
        with verbindung() as db:
            return {"id": kosten.preis_eintragen(db, daten.preis.werte(), daten.monate_neu, request.state.wer)}

    @app.post("/api/preise/vorschau")
    def preis_vorschau(daten: PreisEingabe):
        with verbindung() as db:
            return kosten.preis_vorschau(db, daten.preis.werte())

    @app.post("/api/import")
    def importieren(request: Request, excel: UploadFile = File(), startdaten: UploadFile = File(),
                    ersetzen: bool = Form(False)):
        try:
            start = json.loads(startdaten.file.read())
        except ValueError:
            raise EingabeFehler("Die Startdaten sind keine gültige JSON-Datei.") from None
        if not isinstance(start, dict):
            raise EingabeFehler("Die Startdaten sind falsch aufgebaut.")
        with verbindung() as db:
            if db.execute("SELECT 1 FROM ablesung").fetchone():
                sicherung.kopiere(db, backup / f"vor-import-{dt.datetime.now():%Y-%m-%d-%H%M%S}.db")
            return asdict(importer.importiere(db, excel.file.read(), start, request.state.wer, ersetzen))

    @app.get("/api/export.xlsx")
    def exportieren():
        with verbindung() as db:
            daten = export.als_excel(db)
        return Response(daten, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                        headers={"Content-Disposition":
                                 f'attachment; filename="Ablesung-{dt.date.today().isoformat()}.xlsx"'})

    @app.get("/api/einstellungen")
    def einstellungen():
        with verbindung() as db:
            e, m = datenbank.hole(db, "erinnerung", {}), datenbank.hole(db, "mail", {})
        return dict(ha=bool(ha_url and ha_token), postfach=postfach is not None,
                    erinnerung=dict(aktiv=e.get("aktiv", False), dienste=", ".join(e.get("dienste", [])),
                                    adresse=e.get("adresse", "")),
                    mail=dict(an=m.get("an", ""), von=m.get("von", ""), konten=", ".join(m.get("konten", [])),
                              signatur=m.get("signatur", "")))

    @app.put("/api/einstellungen")
    def einstellungen_speichern(daten: Einstellungen, request: Request):
        m = daten.mail.model_dump()
        neu = dict(erinnerung=erinnerung.pruefe_einstellung(daten.erinnerung.model_dump()),
                   mail=versorger.pruefe_einstellung(m) if any(w.strip() for w in m.values()) else {})
        with verbindung() as db:
            for name, wert in neu.items():
                if datenbank.hole(db, name, {}) != wert:
                    datenbank.setze(db, name, wert)
                    datenbank.protokolliere(db, request.state.wer, "einstellung", name, None, "geändert")
        return {"ok": True}

    @app.post("/api/einstellungen/test-nachricht")
    def nachricht_testen():
        ha = neue_ha()
        if ha is None:
            raise EingabeFehler("Home Assistant ist nicht eingerichtet.")
        with verbindung() as db:
            e = datenbank.hole(db, "erinnerung", {})
        if not e.get("dienste"):
            raise EingabeFehler("Bitte zuerst ein Gerät eintragen und speichern.")
        for dienst in e["dienste"]:
            if not ha.melde(dienst, "Ablesung", "Testnachricht. Tippen öffnet die App.", e["adresse"]):
                return fehler(502, f"{dienst}: {ha.fehler}")
        return {"ok": True}

    @app.post("/api/einstellungen/test-postfach")
    def postfach_testen():
        if postfach is None:
            raise EingabeFehler("Die Zugangsdaten für das Postfach fehlen in den Container-Einstellungen.")
        return {"ordner": postfach.pruefe()}

    @app.get("/api/mail/{stichtag}")
    def mail_stand(stichtag: dt.date):
        with verbindung() as db:
            return dict(postfach=postfach is not None, mail=versorger.stand(db, stichtag, dt.date.today()))

    @app.post("/api/mail/{stichtag}")
    def mail_anlegen(stichtag: dt.date, daten: MailAuftrag, request: Request):
        if postfach is None:
            raise EingabeFehler("Die Zugangsdaten für das Postfach fehlen in den Container-Einstellungen.")
        with mail_sperre, verbindung() as db:
            return dict(postfach=True, mail=versorger.lege_an(
                db, fotoordner, stichtag, postfach, dt.date.today(), request.state.wer, neu=daten.neu,
                ohne_foto=daten.ohne_foto))

    @app.get("/api/verlauf")
    def verlauf():
        with verbindung() as db:
            return [dict(z) for z in db.execute("SELECT * FROM verlauf ORDER BY id DESC LIMIT 200")]

    @app.get("/api/status")
    def status():
        ha, letzte = neue_ha(), sicherung.letzte(backup)
        return dict(ha=ha.pruefe_zugang() if ha else "nicht eingerichtet",
                    letzte_sicherung=letzte.isoformat() if letzte else None, heute=dt.date.today().isoformat())

    @app.get("/")
    def startseite():
        return FileResponse(STATIC / "index.html")

    app.mount("/static", StaticFiles(directory=STATIC), name="static")
    return app


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(erstelle(dict(os.environ)), host="0.0.0.0", port=int(os.environ.get("PORT", "8080")))
