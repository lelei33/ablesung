import datetime as dt
import json

import httpx
import pytest

from app.ha import HA, gegenprobe
from tests.conftest import D

GEHEIM = "geheimer-zugang"


def attrappe(zeilen, anfragen=None):
    """HA-Ersatz. zeilen: {sensor: [(start, feld, wert)]}, gefiltert wie beim echten Dienst."""
    def antwort(request):
        body = json.loads(request.content)
        if anfragen is not None:
            anfragen.append((request, body))
        von, bis = (dt.datetime.fromisoformat(body[k]) for k in ("start_time", "end_time"))
        treffer = {}
        for sensor in body["statistic_ids"]:
            liste = [{"start": s, "end": s, f: w} for s, f, w in zeilen.get(sensor, [])
                     if f in body["types"] and von <= dt.datetime.fromisoformat(s) < bis]
            if liste:
                treffer[sensor] = liste
        return httpx.Response(200, json={"changed_states": [], "service_response": {"statistics": treffer}})
    return HA("http://ha.test:8123/", GEHEIM, httpx.Client(transport=httpx.MockTransport(antwort)))


def test_stand_nimmt_stunde_vor_mitternacht():
    anfragen = []
    ha = attrappe({"sensor.a": [("2026-05-31T22:00:00+02:00", "state", 1302.0),
                                ("2026-05-31T23:00:00+02:00", "state", 1303.0263),
                                ("2026-06-01T00:00:00+02:00", "state", 1303.04)]}, anfragen)
    assert ha.stand("sensor.a", D("2026-06-01")) == 1303.026
    request, body = anfragen[0]
    assert str(request.url) == "http://ha.test:8123/api/services/recorder/get_statistics?return_response"
    assert request.headers["authorization"] == f"Bearer {GEHEIM}"
    assert body["period"] == "hour"


@pytest.mark.parametrize("tag,start", [("2026-04-01", "2026-03-31T23:00:00+02:00"),
                                       ("2026-11-01", "2026-10-31T23:00:00+01:00")])
def test_stand_nach_zeitumstellung(tag, start):
    assert attrappe({"sensor.a": [(start, "state", 7)]}).stand("sensor.a", D(tag)) == 7


def test_unix_zeit_wird_auch_gelesen():
    def antwort(request):
        start = dt.datetime.fromisoformat("2026-05-31T23:00:00+02:00").timestamp() * 1000
        return httpx.Response(200, json={"service_response": {"statistics": {"sensor.a": [{"start": start, "state": 5}]}}})
    ha = HA("http://ha.test", GEHEIM, httpx.Client(transport=httpx.MockTransport(antwort)))
    assert ha.stand("sensor.a", D("2026-06-01")) == 5


def test_mitternachtswert_fehlt_noch():
    ha = attrappe({"sensor.a": [("2026-05-31T22:00:00+02:00", "state", 1302.0)]})
    assert ha.stand("sensor.a", D("2026-06-01")) is None
    assert "sensor.a" in ha.fehler


@pytest.mark.parametrize("fall", ["weg", "401", "kein-json"])
def test_ha_nicht_erreichbar(fall):
    def antwort(request):
        if fall == "weg":
            raise httpx.ConnectError(f"kein Weg, {GEHEIM}")
        return httpx.Response(401 if fall == "401" else 200, text="nein")
    ha = HA("http://ha.test", GEHEIM, httpx.Client(transport=httpx.MockTransport(antwort)))
    assert ha.stand("sensor.a", D("2026-06-01")) is None
    assert ha.fehler and GEHEIM not in ha.fehler


def test_aenderung_summiert_mehrere_sensoren():
    ha = attrappe({"sensor.a": [("2026-05-01T00:00:00+02:00", "change", 1.5), ("2026-05-31T23:00:00+02:00", "change", 2),
                                ("2026-06-01T00:00:00+02:00", "change", 99)],
                   "sensor.b": [("2026-05-10T00:00:00+02:00", "change", 4)]})
    assert ha.aenderung(["sensor.a", "sensor.b"], D("2026-05-01"), D("2026-06-01")) == 7.5
    assert ha.aenderung(["sensor.a", "sensor.fehlt"], D("2026-05-01"), D("2026-06-01")) is None


def test_gegenprobe():
    assert gegenprobe(449.5, 454.6).code == "gegenprobe"
    assert gegenprobe(449.5, 454.6).stufe == "warnung"
    assert gegenprobe(90.9, 91.1) is None


@pytest.mark.parametrize("code,text", [(200, "verbunden"), (401, "Zugangsschlüssel abgelehnt"), (502, "nicht erreichbar")])
def test_zugang_pruefen(code, text):
    ha = HA("http://ha.test", GEHEIM, httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(code))))
    assert ha.pruefe_zugang() == text


def test_nach_ausfall_wird_nicht_jeder_sensor_einzeln_abgewartet():
    anfragen = []

    def antwort(request):
        anfragen.append(request)
        raise httpx.ConnectTimeout("zu langsam")
    ha = HA("http://ha.test", GEHEIM, httpx.Client(transport=httpx.MockTransport(antwort)))
    ha.stand("sensor.a", D("2026-06-01")), ha.stand("sensor.b", D("2026-06-01"))
    assert len(anfragen) == 1
