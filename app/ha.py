"""Liest Langzeitstatistik aus Home Assistant. Schreibt dort nichts."""
import datetime as dt
from zoneinfo import ZoneInfo

import httpx

from app.pruefung import Hinweis
from app.zaehler import zahl

ZONE = ZoneInfo("Europe/Berlin")
GEGENPROBE_KWH = 2


def _zeitpunkt(wert) -> dt.datetime:
    if isinstance(wert, (int, float)):
        return dt.datetime.fromtimestamp(wert / 1000 if wert > 1e11 else wert, ZONE)
    zeit = dt.datetime.fromisoformat(wert)
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=ZONE)


def _mitternacht(datum: dt.date) -> dt.datetime:
    return dt.datetime.combine(datum, dt.time(), ZONE)


class HA:
    def __init__(self, url: str, token: str, client: httpx.Client | None = None):
        self.wurzel = url.rstrip("/") + "/api/"
        self.url = url.rstrip("/") + "/api/services/recorder/get_statistics?return_response"
        self.kopf = {"Authorization": f"Bearer {token}"}
        self.client = client or httpx.Client(timeout=10)
        self.fehler: str | None = None
        self.ausgefallen = False        # nach dem ersten Ausfall nicht für jeden Sensor erneut warten

    def pruefe_zugang(self) -> str:
        """Kurzer Zustand für die Statusanzeige."""
        try:
            code = self.client.get(self.wurzel, headers=self.kopf).status_code
        except (httpx.HTTPError, httpx.InvalidURL):
            return "nicht erreichbar"
        return "verbunden" if code == 200 else "Zugangsschlüssel abgelehnt" if code in (401, 403) else "nicht erreichbar"

    def _statistik(self, sensoren: list[str], von: dt.datetime, bis: dt.datetime, feld: str) -> dict | None:
        """{Sensor: [(Beginn, Wert)]} oder None, wenn HA nicht antwortet."""
        if self.ausgefallen:
            return None
        try:
            antwort = self.client.post(self.url, headers=self.kopf, json={
                "start_time": von.isoformat(), "end_time": bis.isoformat(), "statistic_ids": sensoren,
                "period": "hour", "types": [feld]})
            if antwort.status_code in (401, 403):
                self.fehler = "Home Assistant lehnt den Zugangsschlüssel ab."
                self.ausgefallen = True
                return None
            antwort.raise_for_status()
            roh = antwort.json()["service_response"]["statistics"]
            return {s: [(_zeitpunkt(z["start"]), z[feld]) for z in zeilen if z.get(feld) is not None]
                    for s, zeilen in roh.items()}
        except (httpx.HTTPError, httpx.InvalidURL):
            self.fehler = "Home Assistant ist nicht erreichbar."
        except (KeyError, TypeError, ValueError, AttributeError):
            self.fehler = "Home Assistant hat unverständlich geantwortet."
        self.ausgefallen = True
        return None

    def stand(self, sensor: str, datum: dt.date) -> float | None:
        """Zählerstand um 00:00 Uhr dieses Tages."""
        bis = _mitternacht(datum)
        von = (bis.astimezone(dt.UTC) - dt.timedelta(hours=1)).astimezone(ZONE)
        daten = self._statistik([sensor], von, bis, "state")
        if daten is None:
            return None
        for beginn, wert in daten.get(sensor, []):
            if beginn == von:
                return round(float(wert), 3)
        self.fehler = f"Für {sensor} gibt es zu diesem Stichtag noch keinen Wert."
        return None

    def aenderung(self, sensoren: list[str], von: dt.date, bis: dt.date) -> float | None:
        """Summe der Änderungen aller Sensoren. None, sobald einer keine Daten hat."""
        a, b = _mitternacht(von), _mitternacht(bis)
        daten = self._statistik(sensoren, a, b, "change")
        if daten is None:
            return None
        summe = 0.0
        for sensor in sensoren:
            werte = [wert for beginn, wert in daten.get(sensor, []) if a <= beginn < b]
            if not werte:
                self.fehler = f"Für {sensor} gibt es in diesem Monat keine Werte."
                return None
            summe += sum(werte)
        return round(summe, 3)


def gegenprobe(verbrauch: float, probe: float) -> Hinweis | None:
    if abs(verbrauch - probe) < GEGENPROBE_KWH:
        return None
    return Hinweis("warnung", "gegenprobe",
                   f"Der zweite Zähler hat {zahl(round(probe, 1))} kWh gemessen, dieser {zahl(round(verbrauch, 1))} kWh. "
                   "Vielleicht kam der Wert verspätet an.")
