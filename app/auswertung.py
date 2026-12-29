"""Auswertungen über alle Monate. Rechnet nur auf der Monatsübersicht und schreibt nichts."""

ARTEN = ("kosten", "pv", "strom", "eigen", "gesamt", "einspeisung", "waerme", "wasser", "wallbox", "wp", "haus")
KOSTEN = ("strom", "waerme", "wasser")
KENNZAHLEN = ("kosten", "pv", "autarkie", "waerme")


def _monatswerte(uebersicht: list[dict]) -> dict:
    """{(Jahr, Monat): {Art: Wert}}. Fehlt etwas, bleibt der Wert leer statt null."""
    werte, da = {}, set()       # „da“: ab dem ersten Wert gibt es Anlage oder Gerät
    for z in sorted(uebersicht, key=lambda z: z["monat"]):
        v = z["verbrauch"]
        da |= {a for a in ("pv", "wallbox", "wp") if v.get(a) is not None}
        w = {a: v.get(a) for a in ("pv", "strom", "einspeisung", "waerme", "wasser", "wallbox", "wp")}
        w["eigen"] = v.get("eigenverbrauch")
        w["gesamt"] = _summe([w["strom"], w["eigen"] if "pv" in da else 0])
        geraete = [w[a] if a in da else 0 for a in ("wallbox", "wp")]
        w["haus"] = None if None in (w["gesamt"], *geraete) else w["gesamt"] - sum(geraete)
        w["kosten"] = z["kosten"]["gesamt"]
        w.update({f"kosten_{a}": z["kosten"][a] for a in KOSTEN})
        werte[int(z["monat"][:4]), int(z["monat"][5:7])] = w
    return werte


def _summe(teile: list) -> float | None:
    return None if None in teile else sum(teile)


def _gemeinsam(werte: dict, jahr: int, anderes: int, *arten: str) -> list[int]:
    """Monate, für die es in beiden Jahren alle Werte gibt."""
    return [m for m in range(1, 13) if all(werte.get((j, m), {}).get(a) is not None
                                           for j in (jahr, anderes) for a in arten)]


def _ueber(werte: dict, jahr: int, monate: list[int], art: str) -> float:
    return round(sum(werte[jahr, m][art] for m in monate), 6)


def _kennzahl(werte: dict, jahr: int, art: str) -> dict:
    arten = ("strom", "eigen", "gesamt") if art == "autarkie" else (art,)

    def wert(j, monate):
        if art != "autarkie":
            return _ueber(werte, j, monate, art)
        gesamt = _ueber(werte, j, monate, "gesamt")
        return 1 - _ueber(werte, j, monate, "strom") / gesamt if gesamt else None
    monate = _gemeinsam(werte, jahr, jahr - 1, *arten)
    vorjahr = wert(jahr - 1, monate) if monate else None
    monate = monate or _gemeinsam(werte, jahr, jahr, *arten)
    return dict(art=art, monate=monate, wert=wert(jahr, monate) if monate else None, vorjahr=vorjahr)


def _kosten(werte: dict, jahre: list[int], jahr: int) -> dict:
    felder = [f"kosten_{a}" for a in KOSTEN]

    def zeile(j, monate):
        teile = {a: _ueber(werte, j, monate, f"kosten_{a}") for a in KOSTEN}
        return dict(jahr=j, **teile, gesamt=round(sum(teile.values()), 6))
    vorhanden = {j: _gemeinsam(werte, j, j, *felder) for j in jahre}
    laufend = vorhanden[jahr]
    voll = [j for j in jahre if len(vorhanden[j]) == 12 or (j == jahr and laufend)]
    return dict(monate=laufend, ganz=[zeile(j, vorhanden[j]) for j in voll],
                gleich=[zeile(j, laufend) for j in jahre if laufend and set(laufend) <= set(vorhanden[j])],
                unvollstaendig=[j for j in jahre if j not in voll])


def rechne(uebersicht: list[dict]) -> dict:
    werte = _monatswerte(uebersicht)
    jahre = sorted({j for j, _ in werte})
    if not jahre:
        return dict(jahr=None, jahre=[], werte={}, vergleich={}, kennzahlen=[], fotos=[],
                    kosten=dict(monate=[], ganz=[], gleich=[], unvollstaendig=[]))
    jahr, vergleich = jahre[-1], {}
    for art in ARTEN:
        vergleich[art] = {}
        for j in jahre[:-1]:
            monate = _gemeinsam(werte, jahr, j, art)
            if monate:
                vergleich[art][str(j)] = dict(monate=monate, aktuell=_ueber(werte, jahr, monate, art),
                                              damals=_ueber(werte, j, monate, art))
    return dict(
        jahr=jahr, jahre=jahre, vergleich=vergleich, kosten=_kosten(werte, jahre, jahr),
        werte={a: {str(j): [werte.get((j, m), {}).get(a) for m in range(1, 13)] for j in jahre} for a in ARTEN},
        kennzahlen=[_kennzahl(werte, jahr, a) for a in KENNZAHLEN],
        fotos=[dict(f, datum=z["stichtag"]) for z in sorted(uebersicht, key=lambda z: z["monat"], reverse=True)
               for f in z["fotos"]])
