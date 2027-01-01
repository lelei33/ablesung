# Ablesung

WebApp für einen Haushalt: Zählerstände monatlich erfassen, Fotos ablegen, Verbrauch und Kosten berechnen. Strom, Einspeisung und PV kommen auf Wunsch aus Home Assistant.

Die App ist für das Heimnetz gedacht. Sie gehört nicht offen ins Internet, von unterwegs bitte per VPN.

## Einrichten auf Unraid

1. `unraid/ablesung.xml` auf dem Server nach `/boot/config/plugins/dockerMan/templates-user/my-ablesung.xml` kopieren.
2. Unter **Docker > Add Container** die Vorlage `ablesung` wählen.
3. Passwort eintragen, dazu bei Bedarf Adresse und Zugangsschlüssel von Home Assistant. **Apply** startet die App auf Port 8086.

| Variable | Bedeutung |
|---|---|
| `APP_PASSWORT` | Pflicht. Gemeinsames Passwort |
| `HA_URL`, `HA_TOKEN` | Optional. Adresse und langlebiger Zugangsschlüssel von Home Assistant |
| `CLAUDE_TOKEN` | Optional. Zugang, der alles lesen und nur Preise eintragen darf |
| `MAIL_SERVER`, `MAIL_BENUTZER`, `MAIL_PASSWORT` | Optional. IMAP-Zugang (TLS, Port 993), über den die App Mailentwürfe ablegt. Am besten ein eigenes App-Passwort |

## Erinnerung und Mail an den Versorger

Beides wird in der App unter **Daten** eingerichtet und lässt sich dort testen.

- **Erinnerung:** Am 1. ab 8 Uhr kommt eine Nachricht über die Home-Assistant-App aufs Handy, am 3. noch einmal, falls etwas fehlt. Das Gerät heißt wie die Aktion in Home Assistant ohne `notify.`, zum Beispiel `mobile_app_mein_handy`.
- **Mail:** Zum 1. Februar, 1. April und 1. Oktober legt die App nach dem Speichern einen Entwurf mit Zählerständen und Fotos in den Entwurfsordner. Sie verschickt nie selbst eine Mail.

Der Stand des Gartenwasserzählers ist nur zum 1. Februar nötig. In allen anderen Monaten ist er freiwillig.

## Auswertung

Die Seite **Auswertung** zeigt Kennzahlen des laufenden Jahres, einen Jahresvergleich je Messwert, Herkunft und Verwendung des Stroms, den PV-Ertrag aller Monate, die Kosten pro Jahr und alle Fotos. Verglichen werden immer nur Monate, für die es in beiden Jahren Werte gibt.

## Daten übernehmen

Zähler, Preise und Sensornamen stehen in einer Startdatei, die zusammen mit der bisherigen Excel unter **Daten** hochgeladen wird. Den Aufbau der Excel zeigt `tests/beispiel.py`. Die Startdatei enthält private Angaben und gehört nicht in dieses Repository.

```json
{
  "zaehler": [
    {"art": "wasser", "nummer": "ALT-1", "eingebaut": "2024-01-01", "start": 0, "ausgebaut": "2025-06-10", "ende": 500},
    {"art": "wasser", "nummer": "NEU-1", "eingebaut": "2025-06-10", "start": 0, "ungenau": false}
  ],
  "staende": [{"art": "wasser", "datum": "2025-07-01", "stand": 8, "notiz": "ersetzt den Wert aus der Excel"}],
  "preise": [
    {"art": "wasser", "ab": "2024-01-01", "bis": null, "arbeit": 1.5, "grund": 120, "grund_je": "jahr", "mwst": 7, "quelle": "Preisblatt"}
  ],
  "ha": {
    "strom": "sensor.bezug", "strom_probe": "sensor.bezug_zweitzaehler",
    "einspeisung": "sensor.einspeisung", "einspeisung_probe": "sensor.einspeisung_zweitzaehler",
    "pv": "sensor.pv", "wallbox": "sensor.wallbox", "wp": ["sensor.klima_1", "sensor.klima_2"]
  },
  "pv_formel": {"faktor": 1, "abzug": 0}
}
```

- Arten: `wasser`, `garten`, `waerme`, `strom`, `einspeisung`, `pv`
- Preise sind netto, `mwst` steht in Prozent. Ein Preis gilt von einem Monatsersten bis zu einem Monatsletzten. Fernwärme braucht immer ein `bis`.
- PV je Monat: Wert aus Home Assistant × `faktor` − `abzug`

## Sicherung

Die App legt täglich eine Kopie der Datenbank unter `backup/` im Datenordner ab und behält die letzten 30. Diese Kopien liegen auf demselben Server, und Fotos sind nicht darin. Darum den ganzen Datenordner zusätzlich an einen anderen Ort sichern.

Zurückspielen, mit dem gewünschten Datum in der vorletzten Zeile:

```bash
docker stop ablesung
cd /mnt/user/appdata/ablesung
mkdir -p ersetzt && mv ablesung.db* ersetzt/
cp backup/ablesung-2027-01-31.db ablesung.db && chown 99:100 ablesung.db
docker start ablesung
```

## Ältere Version

Jede Version bleibt unter ihrem kurzen Commit-Namen abrufbar. Dazu im Container bei **Repository** `:latest` durch zum Beispiel `:1a2b3c4` ersetzen. Vorher den Datenordner sichern.

## Entwickeln

```bash
uv run pytest
APP_PASSWORT=test DATA_DIR=data uv run python -m app.main
```

Danach läuft die App unter http://localhost:8080. Jede Änderung auf `main` wird getestet, als Image gebaut und nach `ghcr.io` veröffentlicht. Beispieldaten in den Tests sind erfunden.
