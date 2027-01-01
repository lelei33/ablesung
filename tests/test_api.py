import io

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import main
from tests import beispiel

WEGE = [("GET", "/api/monate"), ("GET", "/api/monat/2026-04-01"), ("POST", "/api/monat/2026-04-01"),
        ("POST", "/api/pruefen"), ("POST", "/api/foto/1"), ("GET", "/api/foto/1"), ("POST", "/api/zaehlertausch"),
        ("PUT", "/api/zaehlertausch/1"), ("DELETE", "/api/zaehlertausch/1"), ("POST", "/api/zaehlertausch/vorschau"),
        ("GET", "/api/zaehler"), ("PATCH", "/api/zaehler/1"), ("GET", "/api/preise"), ("POST", "/api/preise"),
        ("POST", "/api/preise/vorschau"), ("POST", "/api/import"), ("GET", "/api/export.xlsx"),
        ("GET", "/api/verlauf"), ("GET", "/api/status"), ("POST", "/api/abmelden"),
        ("GET", "/api/einstellungen"), ("PUT", "/api/einstellungen"), ("POST", "/api/einstellungen/test-nachricht"),
        ("POST", "/api/einstellungen/test-postfach"), ("GET", "/api/auswertung"), ("GET", "/api/mail/2026-04-01"), ("POST", "/api/mail/2026-04-01")]


@pytest.fixture
def app(tmp_path):
    return main.erstelle(dict(DATA_DIR=str(tmp_path), APP_PASSWORT="test-passwort", CLAUDE_TOKEN="test-claude"),
                         hintergrund=False)


@pytest.fixture
def gast(app):
    return TestClient(app)


@pytest.fixture
def ich(app):
    client = TestClient(app)
    assert client.post("/api/anmelden", json=dict(passwort="test-passwort")).status_code == 200
    return client


@pytest.fixture
def voll(ich):
    import json
    r = ich.post("/api/import", files=dict(excel=("a.xlsx", beispiel.excel()),
                                           startdaten=("s.json", json.dumps(beispiel.startdaten()))))
    assert r.status_code == 200, r.text
    return ich


def foto():
    puffer = io.BytesIO()
    Image.new("RGB", (30, 20), "green").save(puffer, "JPEG")
    return puffer.getvalue()


def test_gesund_ohne_anmeldung(gast):
    assert gast.get("/api/gesund").status_code == 200


@pytest.mark.parametrize("art,weg", WEGE)
def test_ohne_anmeldung_401(gast, art, weg):
    assert gast.request(art, weg).status_code == 401


def test_alle_wege_sind_geschuetzt(app):
    """Ein neuer Weg ohne Eintrag in WEGE fällt hier auf."""
    bekannt = {("GET", "/api/gesund"), ("POST", "/api/anmelden")}
    bekannt |= {(a, w.replace("2026-04-01", "{stichtag}")) for a, w in WEGE}
    bekannt = {(a, w.replace("/foto/1", "/foto/{}").replace("/zaehler/1", "/zaehler/{}").replace("tausch/1", "tausch/{}").replace("{stichtag}", "{}"))
               for a, w in bekannt}
    import re
    echt = {(m, re.sub(r"\{\w+\}", "{}", p)) for p, methoden in app.openapi_wege() for m in methoden}
    assert echt == bekannt


def test_sperre_nach_fuenf_fehlversuchen(gast):
    for _ in range(5):
        assert gast.post("/api/anmelden", json=dict(passwort="falsch")).status_code == 401
    assert gast.post("/api/anmelden", json=dict(passwort="test-passwort")).status_code == 429


def test_cookie_ist_geschuetzt_und_abmelden_wirkt(gast):
    r = gast.post("/api/anmelden", json=dict(passwort="test-passwort"))
    kopf = r.headers["set-cookie"].lower()
    assert "httponly" in kopf and "samesite=strict" in kopf
    gast.post("/api/abmelden")
    assert gast.get("/api/monate").status_code == 401


def test_anmeldung_ueberlebt_neustart(app, tmp_path):
    c = TestClient(app)
    c.post("/api/anmelden", json=dict(passwort="test-passwort"))
    neu = TestClient(main.erstelle(dict(DATA_DIR=str(tmp_path), APP_PASSWORT="test-passwort"), hintergrund=False),
                     cookies=dict(c.cookies))
    assert neu.get("/api/monate").status_code == 200
    anderes = TestClient(main.erstelle(dict(DATA_DIR=str(tmp_path), APP_PASSWORT="neues"), hintergrund=False),
                         cookies=dict(c.cookies))
    assert anderes.get("/api/monate").status_code == 401


@pytest.mark.parametrize("umgebung", [{}, {"APP_PASSWORT": "  "}])
def test_start_ohne_passwort_scheitert(tmp_path, umgebung):
    with pytest.raises(SystemExit):
        main.erstelle(dict(DATA_DIR=str(tmp_path), **umgebung), hintergrund=False)


PREIS = dict(art="strom", ab="2027-01-01", bis=None, arbeit=0.4, grund=10, grund_je="monat", mwst=0, quelle="Test")


def test_claude_darf_preise_aber_nicht_monat_speichern(app, voll):
    claude = TestClient(app, headers={"Authorization": "Bearer test-claude"})
    assert claude.get("/api/monate").status_code == 200
    assert claude.post("/api/preise", json=dict(preis=PREIS, monate_neu=[])).status_code == 200
    assert claude.post("/api/monat/2026-04-01", json=dict(version=0, eingaben={})).status_code == 403
    assert claude.post("/api/import").status_code == 403
    assert voll.get("/api/verlauf").json()[0]["wer"] == "claude"
    falsch = TestClient(app, headers={"Authorization": "Bearer "})
    assert falsch.get("/api/monate").status_code == 401


def test_monat_laden_speichern_foto_rundlauf(voll):
    m = voll.get("/api/monat/2026-04-01").json()
    e = voll.post("/api/monat/2026-04-01", json=dict(version=m["version"], eingaben=dict(
        wasser=dict(wert="16", abgelesen_am="2026-04-01", quelle="hand", bestaetigt=[])))).json()
    feld = next(f for f in e["maske"]["felder"] if f["art"] == "wasser")
    assert feld["verbrauch"] == 10
    r = voll.post(f"/api/foto/{feld['ablesung_id']}", files=dict(foto=("z.jpg", foto())))
    assert r.status_code == 200
    bild = voll.get(f"/api/foto/{r.json()['id']}")
    assert bild.headers["content-type"] == "image/jpeg" and bild.content[:2] == b"\xff\xd8"
    assert voll.get("/api/monate").json()[0]["fotos"] == [dict(id=r.json()["id"], art="wasser")]


def test_konflikt_409_und_eingabefehler_422(voll):
    def sende(wert, version):
        return voll.post("/api/monat/2026-04-01", json=dict(version=version, eingaben=dict(
            wasser=dict(wert=wert, abgelesen_am="2026-04-01", quelle="hand"))))
    assert sende("16", 0).status_code == 200
    assert sende("17", 0).status_code == 409
    r = voll.post("/api/monat/2026-04-02", json=dict(version=0, eingaben={}))
    assert r.status_code == 422 and "Monatserster" in r.json()["fehler"]
    assert "fehler" in voll.get("/api/monat/quatsch").json()


def test_pruefen_beim_tippen(voll):
    r = voll.post("/api/pruefen", json=dict(art="wasser", stichtag="2026-04-01", wert="16",
                                            abgelesen_am="2026-04-01")).json()
    assert (r["verbrauch"], r["hinweise"]) == (10, [])
    r = voll.post("/api/pruefen", json=dict(art="wasser", stichtag="2026-04-01", wert="2",
                                            abgelesen_am="2026-04-01")).json()
    assert r["hinweise"][0]["code"] == "zaehlertausch"


def test_zaehlertausch_und_nachtrag(voll):
    r = voll.post("/api/zaehlertausch", json=dict(art="wasser", am="2026-03-10", ende="8", nummer="TEST-W3",
                                                  start="0"))
    assert r.status_code == 200
    neu = next(z for z in voll.get("/api/zaehler").json() if z["nummer"] == "TEST-W3")
    assert voll.patch(f"/api/zaehler/{neu['id']}", json=dict(nummer="TEST-W4")).status_code == 200
    assert "TEST-W4" in [z["nummer"] for z in voll.get("/api/zaehler").json()]


def test_fehlgeschlagener_import_sichert_trotzdem_nichts_kaputt(voll):
    vorher = len(voll.get("/api/monate").json())
    r = voll.post("/api/import", files=dict(excel=("a.xlsx", b"x"), startdaten=("s.json", "{}")))
    assert r.status_code == 422 and len(voll.get("/api/monate").json()) == vorher


def test_import_mit_ersetzen_sichert_vorher(voll, tmp_path):
    import json
    voll.post("/api/import", data=dict(ersetzen="true"),
              files=dict(excel=("a.xlsx", beispiel.excel()), startdaten=("s.json", json.dumps(beispiel.startdaten()))))
    assert list((tmp_path / "backup").glob("vor-import-*.db"))


@pytest.mark.parametrize("weg", ["/api/foto/..%2f..%2fablesung.db", "/api/foto/999", "/../ablesung.db",
                                 "/static/../../pyproject.toml"])
def test_fotopfad_nur_ueber_id(voll, weg):
    assert voll.get(weg).status_code in (404, 422)


def test_export_und_status(voll):
    r = voll.get("/api/export.xlsx")
    assert r.content[:2] == b"PK" and "attachment" in r.headers["content-disposition"]
    s = voll.get("/api/status").json()
    assert s["ha"] == "nicht eingerichtet" and "passwort" not in str(s).lower()


def test_unerwarteter_fehler_verraet_nichts(app, voll, monkeypatch):
    def kaputt(*_):
        raise RuntimeError("geheimer Pfad")
    monkeypatch.setattr(main.monat, "uebersicht", kaputt)
    c = TestClient(app, raise_server_exceptions=False, cookies=dict(voll.cookies))
    r = c.get("/api/monate")
    assert r.status_code == 500 and "geheim" not in r.text and "fehler" in r.json()


def test_tausch_vorschau_berichtigen_und_zuruecknehmen(voll):
    tausch = dict(art="wasser", am="2026-03-10", ende="80", nummer="TEST-W3", start="0")
    assert voll.post("/api/zaehlertausch/vorschau", json=tausch).json() == dict(menge=74, seit="2026-03-01", verschoben=0)
    vorher = len(voll.get("/api/zaehler").json())
    nummer = voll.post("/api/zaehlertausch", json=tausch).json()["id"]
    assert voll.post("/api/zaehlertausch", json=tausch).json()["id"] == nummer
    richtig = {**tausch, "ende": "8"}
    assert voll.post("/api/zaehlertausch/vorschau", json=dict(richtig, zaehler_id=nummer)).json()["menge"] == 2
    assert voll.put(f"/api/zaehlertausch/{nummer}", json=richtig).status_code == 200
    assert next(z for z in voll.get("/api/zaehler").json() if z["nummer"] == "TEST-W2")["ende"] == 8
    assert voll.delete(f"/api/zaehlertausch/{nummer}").status_code == 200
    assert len(voll.get("/api/zaehler").json()) == vorher


def test_auswertung(voll, ich):
    e = voll.get("/api/auswertung").json()
    assert e["jahr"] and e["werte"]["strom"] and e["kosten"]["ganz"] is not None


def test_auswertung_ohne_daten(ich):
    assert ich.get("/api/auswertung").json()["jahr"] is None


def test_preisliste_nennt_auch_den_bruttopreis(ich):
    preis = dict(art="strom", ab="2027-01-01", bis=None, arbeit=0.2, grund=100, grund_je="jahr", mwst=19, quelle=None)
    assert ich.post("/api/preise", json=dict(preis=preis, monate_neu=[])).status_code == 200
    p = next(p for p in ich.get("/api/preise").json() if p["ab"] == "2027-01-01")
    assert (p["arbeit"], p["grund"]) == (0.2, 100)
    assert (p["arbeit_brutto"], p["grund_brutto"]) == (0.238, 119)
