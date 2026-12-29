"""Liest Langzeitstatistik aus Home Assistant und schickt Nachrichten ans Handy. Ändert dort nichts."""
import datetime as dt
import json
import logging
import re
from contextlib import contextmanager
from zoneinfo import ZoneInfo

from websockets.exceptions import WebSocketException
from websockets.sync.client import connect

from app.pruefung import Hinweis
from app.zaehler import zahl

ZONE = ZoneInfo("Europe/Berlin")
GEGENPROBE_KWH = 2
LUECKE = dt.timedelta(days=1)     # so viel darf am Anfang und Ende eines Monats fehlen


def _zeitpunkt(wert) -> dt.datetime:
    if isinstance(wert, (int, float)):
        return dt.datetime.fromtimestamp(wert / 1000 if wert > 1e11 else wert, ZONE)
    zeit = dt.datetime.fromisoformat(wert)
    return zeit if zeit.tzinfo else zeit.replace(tzinfo=ZONE)


def _mitternacht(datum: dt.date) -> dt.datetime:
    return dt.datetime.combine(datum, dt.time(), ZONE)


class _Abgelehnt(Exception):
    """Home Assistant nimmt den Zugangsschlüssel nicht an."""


class _Abfragefehler(Exception):
    """Angemeldet, aber die Abfrage wurde abgewiesen."""


class HA:
    """Nutzt die WebSocket-Schnittstelle: Die gleiche Abfrage über REST verlangt Adminrechte."""

    def __init__(self, url: str, token: str):
        self.url = re.sub(r"^http", "ws", url.strip().rstrip("/")) + "/api/websocket"
        self.token = token
        self.fehler: str | None = None
        self.ausgefallen = False        # nach dem ersten Ausfall nicht für jeden Sensor erneut warten

    @contextmanager
    def _verbunden(self):
        with connect(self.url, open_timeout=5, close_timeout=2, max_size=2**24, proxy=None) as ws:
            json.loads(ws.recv(timeout=10))
            ws.send(json.dumps({"type": "auth", "access_token": self.token}))
            if json.loads(ws.recv(timeout=10))["type"] != "auth_ok":
                raise _Abgelehnt
            yield ws

    def pruefe_zugang(self) -> str:
        """Kurzer Zustand für die Statusanzeige."""
        try:
            with self._verbunden():
                return "verbunden"
        except _Abgelehnt:
            return "Zugangsschlüssel abgelehnt"
        except (OSError, WebSocketException, ValueError, KeyError, TypeError):
            return "nicht erreichbar"

    def _frage(self, anfrage: dict):
        """Ergebnis einer Anfrage oder None, dann steht der Grund in „fehler“."""
        if self.ausgefallen:
            return None
        try:
            with self._verbunden() as ws:
                ws.send(json.dumps({"id": 1, **anfrage}))
                antwort = json.loads(ws.recv(timeout=10))
            if not antwort["success"]:
                raise _Abfragefehler
            return antwort["result"]
        except _Abgelehnt:
            self.fehler = "Home Assistant lehnt den Zugangsschlüssel ab."
        except _Abfragefehler:
            self.fehler = "Home Assistant hat die Abfrage abgewiesen."
        except (json.JSONDecodeError, KeyError, TypeError, AttributeError):
            self.fehler = "Home Assistant hat unverständlich geantwortet."
        except (OSError, WebSocketException, ValueError):
            self.fehler = "Home Assistant ist nicht erreichbar."
        logging.warning(self.fehler)
        self.ausgefallen = True
        return None

    def _statistik(self, sensoren: list[str], von: dt.datetime, bis: dt.datetime, feld: str) -> dict | None:
        """{Sensor: [(Beginn, Wert)]} oder None, wenn HA nicht antwortet."""
        ergebnis = self._frage({"type": "recorder/statistics_during_period", "start_time": von.isoformat(),
                                "end_time": bis.isoformat(), "statistic_ids": sensoren, "period": "hour",
                                "types": [feld]})
        if ergebnis is None:
            return None
        try:
            return {s: [(_zeitpunkt(z["start"]), z[feld]) for z in zeilen if z.get(feld) is not None]
                    for s, zeilen in ergebnis.items()}
        except (KeyError, TypeError, ValueError, AttributeError):
            self.fehler = "Home Assistant hat unverständlich geantwortet."
            return None

    def melde(self, dienst: str, titel: str, text: str, url: str) -> bool:
        """Schickt eine Nachricht an ein Handy mit der Home-Assistant-App."""
        self.ausgefallen = False        # ein unbekanntes Gerät darf die übrigen nicht verhindern
        ziel = {"url": url, "clickAction": url} if url else {}
        return self._frage({"type": "call_service", "domain": "notify", "service": dienst, "service_data": {
            "title": titel, "message": text, "data": {**ziel, "tag": "ablesung"}}}) is not None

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
            zeilen = [(beginn, wert) for beginn, wert in daten.get(sensor, []) if a <= beginn < b]
            werte = [wert for _, wert in zeilen]
            if not werte:
                self.fehler = f"Für {sensor} gibt es in diesem Monat keine Werte."
                return None
            if zeilen[0][0] - a > LUECKE or b - zeilen[-1][0] > LUECKE:
                self.fehler = f"Für {sensor} ist nicht der ganze Monat aufgezeichnet."
                return None
            summe += sum(werte)
        return round(summe, 3)


def gegenprobe(verbrauch: float, probe: float) -> Hinweis | None:
    if abs(verbrauch - probe) < GEGENPROBE_KWH:
        return None
    return Hinweis("warnung", "gegenprobe",
                   f"Der zweite Zähler hat {zahl(round(probe, 1))} kWh gemessen, dieser {zahl(round(verbrauch, 1))} kWh. "
                   "Vielleicht kam der Wert verspätet an.")
