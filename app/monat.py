"""Monatserfassung: Maske füllen, Eingaben prüfen und speichern, Übersicht."""
import datetime as dt
from dataclasses import asdict

from app import kosten, pv, zaehler
from app.db import hole, jetzt, protokolliere
from app.ha import gegenprobe
from app.pruefung import Hinweis, auf_monatsersten, lies_zahl, pruefe
from app.zaehler import ARTEN, EingabeFehler, zahl

HA_ZAEHLER = ("strom", "einspeisung")
MENGEN = {"wallbox": "Wallbox", "wp": "Klimaanlage"}


class Konflikt(Exception):
    """Der Monat wurde inzwischen an anderer Stelle geändert."""


def pflichtarten(stichtag: dt.date) -> list[str]:
    arten = [*HA_ZAEHLER, "wasser", "waerme"]
    if pv.ist_quartal(stichtag):
        arten.append("pv")
    if stichtag.month == 2:
        arten.append("garten")
    return arten


def _version(db, monat: dt.date):
    zeile = db.execute("SELECT version, fertig_am FROM monat WHERE monat=?", (monat.isoformat(),)).fetchone()
    return (zeile["version"], zeile["fertig_am"]) if zeile else (0, None)


def _menge(db, art: str, stichtag: dt.date, stand: float) -> float | None:
    von = kosten.voriger(stichtag)
    if art == "garten":         # nicht jeden Monat abgelesen: Verbrauch seit der letzten Ablesung
        letzter = zaehler.letzter_vor(db, art, stichtag)
        von = dt.date.fromisoformat(letzter["datum"]) if letzter else von
    vorher, nachher = (zaehler.fortlaufend(db, art, von),
                       zaehler.fortlaufend(db, art, stichtag, stand))
    return None if vorher is None or nachher is None else round(nachher - vorher, 3)


def _probe(ha, sensoren: dict, art: str, stichtag: dt.date) -> float | None:
    sensor = sensoren.get(f"{art}_probe")
    return ha.aenderung([sensor], kosten.voriger(stichtag), stichtag) if ha and sensor else None


def _zaehlerfeld(db, ha, sensoren, art, stichtag, pflicht, neu_laden) -> dict:
    name, einheit = ARTEN[art]
    geraet = zaehler._zustaendig(db, art, stichtag)
    letzter = zaehler.letzter_vor(db, art, stichtag)
    f = dict(art=art, typ="stand", name=name, einheit=einheit, nummer=geraet["nummer"] if geraet else None,
             wert=None, quelle=None, verbrauch=None, vorschlag=None, hinweise=[], pflicht=pflicht, ablesung_id=None,
             fotos=[], abgelesen_am=None, notiz=None, gespeichert=False,
             von_ha=art in HA_ZAEHLER or (art == "pv" and not pflicht),
             letzter_stand=letzter["stand"] if letzter else None, letztes_datum=letzter["datum"] if letzter else None)
    if geraet is None:
        return f
    zeile = zaehler.stand(db, art, stichtag)
    if zeile:
        f.update(wert=zeile["stand"], quelle=zeile["quelle"], abgelesen_am=zeile["abgelesen_am"], notiz=zeile["notiz"],
                 abgelesen_stand=zeile["abgelesen_stand"], ablesung_id=zeile["id"], gespeichert=True,
                 fotos=[z["id"] for z in db.execute("SELECT id FROM foto WHERE ablesung_id=? ORDER BY id",
                                                    (zeile["id"],))])
    if f["von_ha"] and ha and (zeile is None or neu_laden):
        if art == "pv":
            stand = None if zeile and pv.abgeschlossen(db, stichtag) else _pv_schaetzung(db, ha, sensoren, stichtag)
            if stand is not None and (zeile is None or zeile["quelle"] == "berechnet"):
                f.update(wert=stand, quelle="berechnet")
        elif sensoren.get(art):
            stand = ha.stand(sensoren[art], stichtag)
            if stand is not None:
                f.update(wert=stand, quelle="ha")
                hinweise, f["vorschlag"] = _pruefe_ha(db, art, stichtag, stand, _probe(ha, sensoren, art, stichtag))
                f["hinweise"] = [asdict(h) for h in hinweise]
    if f["wert"] is not None:
        f["verbrauch"] = _menge(db, art, stichtag, f["wert"])
    return f


def _pruefe_ha(db, art, stichtag, stand, probe) -> tuple[list[Hinweis], float | None]:
    fragen = [h for h in pruefe(db, art, stichtag, stand) if h.stufe == "frage"]
    menge = _menge(db, art, stichtag, stand)
    if fragen or probe is None or menge is None:
        return fragen, None
    hinweis = gegenprobe(menge, probe)
    if hinweis is None:
        return [], None
    vorher = zaehler.fortlaufend(db, art, kosten.voriger(stichtag))
    return [hinweis], round(zaehler.stand_aus_fortlaufend(db, art, stichtag, vorher + probe), 3)


def _pv_monat(db, ha, sensoren, stichtag) -> float | None:
    formel = hole(db, "pv_formel", {"faktor": 1, "abzug": 0})
    menge = ha.aenderung([sensoren["pv"]], kosten.voriger(stichtag), stichtag) if ha and sensoren.get("pv") else None
    return None if menge is None else pv.schaetze(menge, formel["faktor"], formel["abzug"])


def _pv_schaetzung(db, ha, sensoren, stichtag) -> float | None:
    vorher, menge = zaehler.fortlaufend(db, "pv", kosten.voriger(stichtag)), _pv_monat(db, ha, sensoren, stichtag)
    if vorher is None or menge is None:
        return None
    return round(zaehler.stand_aus_fortlaufend(db, "pv", stichtag, vorher + menge), 2)


def _mengenfeld(db, ha, sensoren, art, stichtag, neu_laden) -> dict:
    monat = kosten.voriger(stichtag)
    zeile = db.execute("SELECT * FROM verbrauchswert WHERE monat=? AND art=?", (monat.isoformat(), art)).fetchone()
    f = dict(art=art, typ="menge", name=MENGEN[art], einheit="kWh", wert=zeile["wert"] if zeile else None,
             quelle=zeile["quelle"] if zeile else None, pflicht=False, hinweise=[], von_ha=True, gespeichert=bool(zeile))
    liste = sensoren.get(art) or []
    if ha and liste and (zeile is None or neu_laden):
        wert = ha.aenderung([liste] if isinstance(liste, str) else liste, monat, stichtag)
        if wert is not None:
            f.update(wert=round(wert, 2), quelle="ha")
    return f


def _pruefe_stichtag(stichtag: dt.date) -> None:
    if stichtag.day != 1:
        raise EingabeFehler("Der Stichtag ist immer ein Monatserster.")


def maske(db, ha, stichtag: dt.date, neu_laden: bool = False) -> dict:
    _pruefe_stichtag(stichtag)
    monat, sensoren, pflicht = kosten.voriger(stichtag), hole(db, "ha", {}), pflichtarten(stichtag)
    version, fertig = _version(db, monat)
    arten = [*HA_ZAEHLER, "pv", "wasser", "waerme"]
    if "garten" in pflicht or zaehler._zustaendig(db, "garten", stichtag):      # sonst freiwillig
        arten.append("garten")
    felder = [_zaehlerfeld(db, ha, sensoren, a, stichtag, a in pflicht, neu_laden) for a in arten]
    felder += [_mengenfeld(db, ha, sensoren, a, stichtag, neu_laden) for a in MENGEN]
    offen = any(f["von_ha"] and f["wert"] is None for f in felder)
    fehler = None
    if offen or (neu_laden and (ha is None or ha.fehler)):
        fehler = (ha.fehler if ha else None) or ("Home Assistant liefert zu diesem Stichtag keine Werte."
                                                if ha else "Home Assistant ist nicht eingerichtet.")
    return dict(stichtag=stichtag.isoformat(), monat=monat.isoformat(), version=version, fertig=bool(fertig),
                ha_fehler=fehler, felder=felder)


def _unveraendert(db, stichtag: dt.date, eingaben: dict) -> bool:
    monat = kosten.voriger(stichtag).isoformat()
    for art, e in eingaben.items():
        try:
            wert = lies_zahl(e["wert"])
        except EingabeFehler:
            return False
        if art in MENGEN:
            zeile = db.execute("SELECT wert FROM verbrauchswert WHERE monat=? AND art=?", (monat, art)).fetchone()
            alt = zeile["wert"] if zeile else None
        else:
            zeile = zaehler.stand(db, art, stichtag)
            alt = None if zeile is None else (zeile["stand"] if zeile["abgelesen_stand"] is None
                                              else zeile["abgelesen_stand"])
        if alt is None or abs(alt - wert) > 1e-9:
            return False
    return True


def speichere(db, ha, stichtag: dt.date, eingaben: dict, version: int, wer: str) -> dict:
    """Speichert jedes gültige Feld für sich. Fehler stehen je Feld im Ergebnis."""
    _pruefe_stichtag(stichtag)
    if stichtag > dt.date.today():
        raise EingabeFehler("Dieser Stichtag liegt in der Zukunft.")
    erlaubt = {*pflichtarten(stichtag), "pv", "garten", *MENGEN}
    if set(eingaben) - erlaubt:
        raise EingabeFehler("Für diesen Monat wurden unbekannte Werte geschickt.")
    # Alles aus HA holen, bevor die Datenbank gesperrt wird
    sensoren = hole(db, "ha", {})
    proben = {a: _probe(ha, sensoren, a, stichtag) for a in HA_ZAEHLER
              if a in eingaben and eingaben[a].get("quelle") == "ha"}
    pv_monat = _pv_monat(db, ha, sensoren, stichtag) if "pv" in eingaben else None
    if not db.in_transaction:
        db.execute("BEGIN IMMEDIATE")
    monat = kosten.voriger(stichtag)
    stand_version, _ = _version(db, monat)
    ergebnis = dict(fehler={}, pv_differenz=None)
    if version != stand_version:
        if not _unveraendert(db, stichtag, eingaben):
            raise Konflikt()
        eingaben = {}
    gespeichert = False
    for art, eingabe in eingaben.items():
        db.execute("SAVEPOINT feld")
        try:
            if art in MENGEN:
                _speichere_menge(db, art, monat, eingabe, wer)
            else:
                differenz = _speichere_stand(db, art, stichtag, eingabe, proben.get(art), pv_monat, wer)
                if art == "pv":
                    ergebnis["pv_differenz"] = differenz
            gespeichert = True
        except EingabeFehler as fehler:
            db.execute("ROLLBACK TO feld")
            ergebnis["fehler"][art] = str(fehler)
        db.execute("RELEASE feld")
    if gespeichert:
        _schliesse_ab(db, stichtag, wer)
    ergebnis["maske"] = maske(db, None, stichtag)
    return ergebnis


def _speichere_menge(db, art, monat, eingabe, wer) -> None:
    wert, quelle = lies_zahl(eingabe["wert"]), "ha" if eingabe.get("quelle") == "ha" else "hand"
    alt = db.execute("SELECT * FROM verbrauchswert WHERE monat=? AND art=?", (monat.isoformat(), art)).fetchone()
    if alt and (alt["wert"], alt["quelle"]) == (wert, quelle):
        return
    db.execute("INSERT INTO verbrauchswert VALUES(?,?,?,?) ON CONFLICT(monat, art) DO UPDATE SET wert=excluded.wert,"
               " quelle=excluded.quelle", (monat.isoformat(), art, wert, quelle))
    protokolliere(db, wer, "menge", f"{art} {monat.isoformat()}", alt["wert"] if alt else None, wert)


def _speichere_stand(db, art, stichtag, eingabe, probe, pv_monat, wer) -> float | None:
    wert = lies_zahl(eingabe["wert"])
    von_ha = eingabe.get("quelle") == "ha"
    if art == "pv" and von_ha:
        if pv.ist_quartal(stichtag):
            raise EingabeFehler("Zum Quartal bitte den PV-Zähler im Schrank ablesen.")
        vorher, alt = zaehler.fortlaufend(db, "pv", kosten.voriger(stichtag)), zaehler.stand(db, "pv", stichtag)
        if alt and alt["quelle"] == "berechnet" and abs(alt["stand"] - wert) < 0.005:
            return None
        if vorher is None:
            raise EingabeFehler("Für den Vormonat fehlt der PV-Stand.")
        pv.setze_berechnet(db, stichtag, zaehler.fortlaufend(db, "pv", stichtag, wert) - vorher, wer)
        return None
    ablesung, quelle, stand = {}, "ha", wert
    if not von_ha:
        try:
            am = dt.date.fromisoformat(eingabe.get("abgelesen_am") or stichtag.isoformat())
        except ValueError:
            raise EingabeFehler("Das Ablesedatum ist ungültig.") from None
        if am > dt.date.today():
            raise EingabeFehler("Das Ablesedatum liegt in der Zukunft.")
        _, stand, geschaetzt = auf_monatsersten(db, art, am, wert, stichtag)
        quelle = "geschaetzt" if geschaetzt else "hand"
        ablesung = dict(abgelesen_am=am, abgelesen_stand=wert if geschaetzt else None)
    hinweise = _pruefe_ha(db, art, stichtag, stand, probe)[0] if von_ha else pruefe(db, art, stichtag, stand)
    for h in hinweise:
        if h.stufe == "frage" or (h.code == "gegenprobe" and h.code not in eingabe.get("bestaetigt", [])):
            raise EingabeFehler(h.text)
    hoechstens = zaehler.obergrenze(db, art, stichtag)
    if hoechstens is not None and stand > hoechstens:
        raise EingabeFehler(f"Der Stand liegt über einem späteren Stand ({zahl(hoechstens)}).")
    if art == "pv":
        return pv.gleiche_aus(db, stichtag, stand, pv_monat, wer, quelle, **ablesung)
    zaehler.setze_stand(db, art, stichtag, stand, quelle, wer, **ablesung)
    return None


def _schliesse_ab(db, stichtag: dt.date, wer: str) -> None:
    monat = kosten.voriger(stichtag)
    fertig = all(zaehler.stand(db, a, stichtag) for a in pflichtarten(stichtag))
    db.execute("INSERT INTO monat(monat, fertig_am, version) VALUES(?,?,1) ON CONFLICT(monat) DO UPDATE SET"
               " version=version+1, fertig_am=coalesce(fertig_am, excluded.fertig_am)",
               (monat.isoformat(), jetzt() if fertig else None))
    for m in (monat, stichtag):         # ein geänderter Stand betrifft auch den Folgemonat
        if _version(db, m)[1]:
            kosten.halte_fest(db, m, wer)


def uebersicht(db) -> list[dict]:
    """Alle Monate mit Ständen, der neueste zuerst."""
    tage = [dt.date.fromisoformat(z[0]) for z in db.execute(
        "SELECT DISTINCT a.datum FROM ablesung a JOIN zaehler z ON z.id=a.zaehler_id ORDER BY a.datum DESC")]
    liste = []
    for tag in tage[:-1]:
        monat = kosten.voriger(tag)
        verbrauch = {a: zaehler.verbrauch(db, a, monat, tag) for a in ARTEN}
        gartenstand, garten_seit = zaehler.stand(db, "garten", tag), None
        if verbrauch["garten"] is None and gartenstand:
            letzter = zaehler.letzter_vor(db, "garten", tag)
            verbrauch["garten"] = _menge(db, "garten", tag, gartenstand["stand"])
            garten_seit = letzter["datum"] if letzter else None
        verbrauch["eigenverbrauch"] = zaehler.eigenverbrauch(db, monat, tag)
        verbrauch.update({z["art"]: z["wert"] for z in db.execute(
            "SELECT art, wert FROM verbrauchswert WHERE monat=? AND art IN ('wallbox','wp')", (monat.isoformat(),))})
        fest = {z["art"]: z["gesamt"] for z in db.execute("SELECT art, gesamt FROM monatskosten WHERE monat=?",
                                                         (monat.isoformat(),))}
        betraege, fehlt = {}, []
        for art in kosten.KOSTENARTEN:
            neu = None if art in fest else kosten.berechne(db, art, monat)
            betraege[art] = fest.get(art, neu.gesamt if neu else None)
            if betraege[art] is None and verbrauch[art] is not None and not kosten.gueltiger_preis(db, art, monat):
                fehlt.append(art)
        betraege["gesamt"] = None if None in betraege.values() else sum(betraege.values())
        version, fertig = _version(db, monat)
        liste.append(dict(
            monat=monat.isoformat(), stichtag=tag.isoformat(), fertig=bool(fertig), verbrauch=verbrauch,
            kosten=betraege, preis_fehlt=fehlt, ersparnis=kosten.ersparnis(db, monat),
            garten_seit=garten_seit, autarkie=zaehler.autarkie(db, monat, tag),
            quellen={z["art"]: z["quelle"] for z in db.execute(
                "SELECT z.art, a.quelle FROM ablesung a JOIN zaehler z ON z.id=a.zaehler_id WHERE a.datum=?",
                (tag.isoformat(),))},
            fotos=[dict(id=z["id"], art=z["art"]) for z in db.execute(
                "SELECT f.id, z.art FROM foto f JOIN ablesung a ON a.id=f.ablesung_id JOIN zaehler z ON"
                " z.id=a.zaehler_id WHERE a.datum=? ORDER BY f.id", (tag.isoformat(),))]))
    return liste
