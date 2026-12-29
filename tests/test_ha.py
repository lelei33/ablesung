import datetime as dt
import json
import threading

import pytest
from websockets.sync.server import serve

from app.ha import HA, gegenprobe
from tests.conftest import D

GEHEIM = "geheimer-zugang"


class Attrappe:
    """HA-Ersatz mit echter WebSocket-Verbindung. zeilen: {sensor: [(start, feld, wert)]}."""

    def __init__(self, zeilen=None, fall=None):
        self.zeilen, self.fall, self.anfragen, self.verbindungen = zeilen or {}, fall, [], 0
        self.server = serve(self.bediene, "127.0.0.1", 0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.ha = HA(f"http://127.0.0.1:{self.server.socket.getsockname()[1]}/", GEHEIM)

    def bediene(self, ws):
        self.verbindungen += 1
        assert ws.request.path == "/api/websocket"
        ws.send(json.dumps({"type": "auth_required"}))
        zugang = json.loads(ws.recv())
        if self.fall == "abgelehnt" or zugang != {"type": "auth", "access_token": GEHEIM}:
            ws.send(json.dumps({"type": "auth_invalid", "message": "nein"}))
            return
        ws.send(json.dumps({"type": "auth_ok"}))
        for text in ws:
            body = json.loads(text)
            self.anfragen.append(body)
            if self.fall == "unsinn":
                ws.send("kein json")
                continue
            if self.fall == "fehler":
                ws.send(json.dumps({"id": body["id"], "type": "result", "success": False,
                                    "error": {"code": "unauthorized", "message": "nein"}}))
                continue
            if body["type"] == "call_service":
                ws.send(json.dumps({"id": body["id"], "type": "result", "success": True, "result": {}}))
                continue
            assert body["type"] == "recorder/statistics_during_period"
            von, bis = (dt.datetime.fromisoformat(body[k]) for k in ("start_time", "end_time"))
            treffer = {}
            for sensor in body["statistic_ids"]:
                liste = [{"start": int(dt.datetime.fromisoformat(s).timestamp() * 1000), f: w}
                         for s, f, w in self.zeilen.get(sensor, [])
                         if f in body["types"] and von <= dt.datetime.fromisoformat(s) < bis]
                if liste:
                    treffer[sensor] = liste
            ws.send(json.dumps({"id": body["id"], "type": "result", "success": True, "result": treffer}))


@pytest.fixture
def attrappe():
    offene = []

    def neu(zeilen=None, fall=None):
        offene.append(Attrappe(zeilen, fall))
        return offene[-1]
    yield neu
    for a in offene:
        a.server.shutdown()


def test_stand_nimmt_stunde_vor_mitternacht(attrappe):
    a = attrappe({"sensor.a": [("2026-05-31T22:00:00+02:00", "state", 1302.0),
                               ("2026-05-31T23:00:00+02:00", "state", 1303.0263),
                               ("2026-06-01T00:00:00+02:00", "state", 1303.04)]})
    assert a.ha.stand("sensor.a", D("2026-06-01")) == 1303.026
    assert a.anfragen[0]["period"] == "hour" and a.ha.fehler is None


@pytest.mark.parametrize("tag,start", [("2026-04-01", "2026-03-31T23:00:00+02:00"),
                                       ("2026-11-01", "2026-10-31T23:00:00+01:00")])
def test_stand_nach_zeitumstellung(attrappe, tag, start):
    assert attrappe({"sensor.a": [(start, "state", 7)]}).ha.stand("sensor.a", D(tag)) == 7


def test_mitternachtswert_fehlt_noch(attrappe):
    ha = attrappe({"sensor.a": [("2026-05-31T22:00:00+02:00", "state", 1302.0)]}).ha
    assert ha.stand("sensor.a", D("2026-06-01")) is None
    assert "sensor.a" in ha.fehler


@pytest.mark.parametrize("fall,text", [("abgelehnt", "Zugangsschlüssel"), ("fehler", "Abfrage"),
                                       ("unsinn", "unverständlich")])
def test_ha_antwortet_mit_fehler(attrappe, fall, text):
    a = attrappe(fall=fall)
    assert a.ha.stand("sensor.a", D("2026-06-01")) is None
    assert text in a.ha.fehler and GEHEIM not in a.ha.fehler
    a.ha.stand("sensor.b", D("2026-06-01"))
    assert a.verbindungen == 1          # nach einem Ausfall nicht jeden Sensor einzeln abwarten


@pytest.mark.parametrize("url", ["http://127.0.0.1:1", "ha.test:8123", "http://", "unsinn"])
def test_ha_nicht_erreichbar(url):
    ha = HA(url, GEHEIM)
    assert ha.stand("sensor.a", D("2026-06-01")) is None
    assert "nicht erreichbar" in ha.fehler and HA(url, GEHEIM).pruefe_zugang() == "nicht erreichbar"


def ganzer_mai(wert):
    return [("2026-05-01T00:00:00+02:00", "change", wert), ("2026-05-31T23:00:00+02:00", "change", wert)]


def test_aenderung_summiert_mehrere_sensoren(attrappe):
    ha = attrappe({"sensor.a": ganzer_mai(1.5) + [("2026-06-01T00:00:00+02:00", "change", 99)],
                   "sensor.b": ganzer_mai(2)}).ha
    assert ha.aenderung(["sensor.a", "sensor.b"], D("2026-05-01"), D("2026-06-01")) == 7
    assert ha.aenderung(["sensor.a", "sensor.fehlt"], D("2026-05-01"), D("2026-06-01")) is None


@pytest.mark.parametrize("tage", [("12", "31"), ("01", "20")])
def test_unvollstaendiger_monat_wird_nicht_als_verbrauch_ausgegeben(attrappe, tage):
    """Ein Sensor, der erst mitten im Monat aufzeichnet, ergäbe sonst unbemerkt zu wenig."""
    ha = attrappe({"sensor.a": [(f"2026-05-{t}T05:00:00+02:00", "change", 4) for t in tage]}).ha
    assert ha.aenderung(["sensor.a"], D("2026-05-01"), D("2026-06-01")) is None
    assert "sensor.a" in ha.fehler and "nicht der ganze Monat" in ha.fehler


def test_gegenprobe():
    assert gegenprobe(449.5, 454.6).code == "gegenprobe"
    assert gegenprobe(449.5, 454.6).stufe == "warnung"
    assert gegenprobe(90.9, 91.1) is None


@pytest.mark.parametrize("fall,text", [(None, "verbunden"), ("abgelehnt", "Zugangsschlüssel abgelehnt")])
def test_zugang_pruefen(attrappe, fall, text):
    assert attrappe(fall=fall).ha.pruefe_zugang() == text


def test_nachricht_ans_handy(attrappe):
    a = attrappe()
    assert a.ha.melde("test_handy", "Titel", "Text", "http://app.test")
    n = a.anfragen[0]
    assert (n["type"], n["domain"], n["service"]) == ("call_service", "notify", "test_handy")
    assert n["service_data"] == {"title": "Titel", "message": "Text", "data": {"url": "http://app.test",
                                 "clickAction": "http://app.test", "tag": "ablesung"}}


def test_nachricht_fehlgeschlagen(attrappe):
    ha = attrappe(fall="fehler").ha
    assert ha.melde("test_handy", "Titel", "Text", "") is False and ha.fehler
