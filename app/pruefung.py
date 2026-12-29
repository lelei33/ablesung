"""Eingaben lesen, auf Plausibilität prüfen und auf den Monatsersten umrechnen."""
import datetime as dt
import re
from dataclasses import dataclass

from app import zaehler
from app.kosten import naechster, voriger
from app.zaehler import EingabeFehler, zahl

GRENZE = 0.5       # Abweichung vom Mittel der Vorjahre, ab der gewarnt wird
KULANZTAG = 3      # bis zu diesem Tag gilt eine Ablesung als Stand vom Monatsersten


@dataclass
class Hinweis:
    stufe: str     # "frage" oder "warnung"
    code: str
    text: str


def lies_zahl(text: str) -> float:
    roh = re.sub(r"\s", "", str(text))
    if re.fullmatch(r"\d+([.,]\d+)?", roh):
        return float(roh.replace(",", "."))
    for tausend, komma in ((".", ","), (",", ".")):
        if re.fullmatch(rf"\d{{1,3}}(\{tausend}\d{{3}})+\{komma}\d+", roh):
            return float(roh.replace(tausend, "").replace(komma, "."))
    raise EingabeFehler("Bitte eine Zahl eingeben, zum Beispiel 194 oder 3,112.")


def pruefe(db, art: str, datum: dt.date, stand: float) -> list[Hinweis]:
    mindestens = zaehler.untergrenze(db, art, datum)
    if mindestens is None:
        return []
    if stand < mindestens:
        return [Hinweis("frage", "zaehlertausch",
                        f"Der Stand liegt unter dem letzten ({zahl(mindestens)}). Wurde der Zähler getauscht?")]
    monat = voriger(datum)
    vorher, nachher = zaehler.fortlaufend(db, art, monat), zaehler.fortlaufend(db, art, datum, stand)
    if vorher is None or nachher is None:
        return []
    werte = []
    for jahr in range(monat.year - 1, 2000, -1):
        m = monat.replace(year=jahr)
        wert = zaehler.verbrauch(db, art, m, naechster(m))
        if wert is not None:
            werte.append(wert)
    if not werte:
        return []
    menge, mittel = nachher - vorher, sum(werte) / len(werte)
    if abs(menge - mittel) <= GRENZE * mittel:
        return []
    richtung = "viel mehr" if menge > mittel else "viel weniger"
    return [Hinweis("warnung", "ungewoehnlich",
                    f"Das ist {richtung} als sonst in diesem Monat: {zahl(round(menge, 3))} statt etwa "
                    f"{zahl(round(mittel, 3))} {zaehler.ARTEN[art][1]}. Bitte noch einmal vergleichen.")]


def auf_monatsersten(db, art: str, abgelesen_am: dt.date, stand: float,
                     stichtag: dt.date | None = None) -> tuple[dt.date, float, bool]:
    """Rechnet eine verspätete Ablesung nach Tagen auf den Stichtag zurück."""
    stichtag = stichtag or abgelesen_am.replace(day=1)
    tage = (abgelesen_am - stichtag).days
    if tage < 0:
        raise EingabeFehler("Die Ablesung liegt vor dem Stichtag.")
    if tage < KULANZTAG:
        return stichtag, stand, False
    letzter = zaehler.letzter_vor(db, art, stichtag)
    if letzter is None:
        raise EingabeFehler("Ohne früheren Stand lässt sich eine späte Ablesung nicht auf den Monatsersten umrechnen.")
    von = dt.date.fromisoformat(letzter["datum"])
    a, b = zaehler.fortlaufend(db, art, von), zaehler.fortlaufend(db, art, abgelesen_am, stand)
    wert = a + (b - a) * (stichtag - von).days / (abgelesen_am - von).days
    return stichtag, round(zaehler.stand_aus_fortlaufend(db, art, stichtag, wert), 3), True
