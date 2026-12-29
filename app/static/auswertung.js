"use strict";
/* Auswertungen. Wird vor app.js geladen und nutzt dessen Helfer erst beim Aufruf. */
const MONATE = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"];
const MONATE_LANG = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober", "November", "Dezember"];
const MESSWERTE = { waerme: ["Fernwärme", "MWh", 2], pv: ["PV-Ertrag", "kWh", 0], gesamt: ["Stromverbrauch", "kWh", 0], strom: ["Netzbezug", "kWh", 0], einspeisung: ["Einspeisung", "kWh", 0],
  wasser: ["Wasser", "m³", 0], kosten: ["Gesamtkosten", "€", 0], wallbox: ["Wallbox", "kWh", 0], wp: ["Klimaanlage", "kWh", 0] };
const wahl = { messwert: "waerme", jahr: null, summe: false, stromjahr: null, verwendung: false, gleich: false, fotos: "" };
const genau = (w, stellen) => w === null || w === undefined ? "–" : Number(w).toLocaleString("de-DE", { minimumFractionDigits: stellen, maximumFractionDigits: stellen });
const mitEinheit = (w, art) => `${genau(w, MESSWERTE[art][2])} ${MESSWERTE[art][1]}`;
const lueckenlos = (m) => m.every((x, i) => !i || x === m[i - 1] + 1);
function spanne(m, namen = MONATE_LANG, bis = " bis ") {
  if (!m.length) return "";
  if (m.length === 1) return namen[m[0] - 1];
  return lueckenlos(m) ? namen[m[0] - 1] + bis + namen[m[m.length - 1] - 1] : m.map((x) => MONATE[x - 1]).join(", ");
}
function unterschied(neu, alt, jahr) {
  if (!alt) return "";
  const p = Math.round((neu / alt - 1) * 100);
  return p === 0 ? `wie ${jahr}` : `${p > 0 ? "+" : "−"}${Math.abs(p)} % zu ${jahr}`;
}

/* ---------- Zeichnen ---------- */
function s(tag, attribute, ...kinder) {
  const e = document.createElementNS("http://www.w3.org/2000/svg", tag);
  for (const [k, w] of Object.entries(attribute || {})) if (w !== null && w !== undefined) e.setAttribute(k === "klasse" ? "class" : k, w);
  e.append(...kinder.flat().filter((k) => k !== null && k !== undefined));
  return e;
}
/* Runde Achsenschritte: etwa vier Linien */
function achse(max) {
  if (!(max > 0)) return { ende: 1, schritte: [0, 1] };
  const roh = max / 4, zehner = 10 ** Math.floor(Math.log10(roh));
  const schritt = [1, 2, 2.5, 5, 10].map((f) => f * zehner).find((x) => x >= roh);
  const anzahl = Math.ceil(max / schritt - 1e-9);
  return { ende: anzahl * schritt, schritte: Array.from({ length: anzahl + 1 }, (_, i) => i * schritt) };
}
/* Rahmen mit Achsen. „male“ bekommt die Umrechnung und liefert die Marken, „tafel“ den Text zur Spalte i. */
function diagramm({ spalten, max, einheit, hoehe, text, male, tafel }) {
  const kasten = h("div", { klasse: "diagramm" }), hinweis = h("div", { klasse: "tafel", hidden: true });
  let breite = 0, aktiv = null;
  function zeichne() {
    const w = kasten.clientWidth;
    if (!w || w === breite) return;
    breite = w;
    const a = achse(max), links = 46, rechts = 8, oben = 18, unten = 22, hoch = hoehe - oben - unten;
    const feld = (w - links - rechts) / spalten.length;
    const x = (i) => links + feld * (i + 0.5), y = (v) => oben + hoch - (v / a.ende) * hoch;
    const stellen = [0, 1, 2, 3].find((n) => a.schritte.every((v) => Math.abs(v * 10 ** n - Math.round(v * 10 ** n)) < 1e-6)) ?? 3;
    const zeiger = s("g", { klasse: "zeiger" });
    const bild = s("svg", { width: w, height: hoehe, viewBox: `0 0 ${w} ${hoehe}`, role: "img", "aria-label": text, tabindex: 0 },
      s("text", { klasse: "achse", x: links - 6, y: 9, "text-anchor": "end" }, einheit),
      a.schritte.map((v) => [s("line", { klasse: v ? "gitter" : "grundlinie", x1: links, x2: w - rechts, y1: y(v), y2: y(v) }),
        s("text", { klasse: "achse", x: links - 6, y: y(v) + 4, "text-anchor": "end" }, genau(v, stellen))]).flat(),
      spalten.map((n, i) => s("text", { klasse: "achse", x: x(i), y: hoehe - 5, "text-anchor": "middle" }, n)),
      male({ x, y, feld }), zeiger);
    const zeige = (i) => {
      aktiv = i; hinweis.hidden = i === null; zeiger.replaceChildren();
      if (i === null) return;
      zeiger.append(s("rect", { klasse: "streifen", x: x(i) - feld / 2, y: oben, width: feld, height: hoch }));
      hinweis.replaceChildren(...tafel(i));
      hinweis.style.left = Math.max(0, Math.min(w - hinweis.offsetWidth, x(i) < w / 2 ? x(i) + feld / 2 + 6 : x(i) - feld / 2 - 6 - hinweis.offsetWidth)) + "px";
    };
    const stelle = (e) => zeige(Math.max(0, Math.min(spalten.length - 1, Math.floor((e.clientX - bild.getBoundingClientRect().left - links) / feld))));
    bild.addEventListener("pointermove", stelle); bild.addEventListener("pointerdown", stelle);
    bild.addEventListener("pointerleave", (e) => { if (e.pointerType === "mouse") zeige(null); });
    bild.addEventListener("blur", () => zeige(null));
    bild.addEventListener("keydown", (e) => {
      const weiter = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
      if (e.key === "Escape") zeige(null);
      if (!weiter) return;
      e.preventDefault(); zeige(Math.max(0, Math.min(spalten.length - 1, (aktiv === null ? (weiter > 0 ? -1 : spalten.length) : aktiv) + weiter)));
    });
    fuelle(kasten, bild, hinweis);
    if (aktiv !== null) zeige(aktiv);
  }
  new ResizeObserver(zeichne).observe(kasten);
  return kasten;
}
const schluessel = (farbe, linie) => h("span", { klasse: `schluessel ${linie ? "strich " : ""}${farbe}` });
const legende = (eintraege) => h("div", { klasse: "legende" }, eintraege.map(([farbe, name, linie]) => h("span", null, schluessel(farbe, linie), name)));
const tafelzeilen = (titel, zeilen) => [h("div", { klasse: "leise" }, titel), ...zeilen.map(([farbe, name, wert, linie]) => h("div", { klasse: "tafelzeile" }, farbe ? schluessel(farbe, linie) : h("span"), h("strong", null, wert), h("span", { klasse: "leise" }, name)))];
function tabelle(kopf, zeilen) {
  return h("details", { klasse: "tabelle" }, h("summary", null, "Zahlen anzeigen"), h("div", { klasse: "rollen", tabindex: 0, role: "region", "aria-label": "Zahlen als Tabelle" },
    h("table", null, h("thead", null, h("tr", null, kopf.map((k) => h("th", { scope: "col" }, k)))),
      h("tbody", null, zeilen.map(([name, ...werte]) => h("tr", null, h("th", { scope: "row" }, name), werte.map((w) => h("td", null, w))))))));
}
/* Gestapelte Säulen mit 2 Pixeln Abstand, nur oben gerundet. reihen: [Name, Farbe, Werte] */
function saeulen(reihen, { x, y, feld }) {
  const b = Math.min(24, feld * 0.7), marken = [];
  reihen[0][2].forEach((_, i) => {
    const teile = reihen.map(([, farbe, werte]) => [farbe, werte[i]]);
    if (teile.some(([, w]) => w === null)) return;
    let summe = 0; const sichtbar = teile.filter(([, w]) => w > 0);
    sichtbar.forEach(([farbe, w], nr) => {
      const unten = y(summe) - (nr ? 2 : 0), oben = y(summe += w), l = x(i) - b / 2, r = l + b;
      if (unten - oben < 0.5) return;
      const k = nr === sichtbar.length - 1 ? Math.min(4, unten - oben) : 0;
      marken.push(s("path", { klasse: "flaeche " + farbe, d: `M${l},${unten}V${oben + k}q0,${-k} ${k},${-k}H${r - k}q${k},0 ${k},${k}V${unten}Z` }));
    });
  });
  return marken;
}
function auswahl(name, werte, aktuell, wenn) {
  const feld = h("select", { "aria-label": name, onchange: () => wenn(feld.value) }, werte.map(([w, text]) => h("option", { value: w, selected: String(w) === String(aktuell) }, text)));
  return feld;
}
const umschalter = (namen, an, wenn) => h("div", { klasse: "umschalter", role: "group" }, namen.map((n, i) => h("button", { type: "button", "aria-pressed": String(Boolean(i) === an), onclick: () => wenn(Boolean(i)) }, n)));
/* Eine Karte, die sich nach einer Auswahl selbst neu zeichnet */
function karte(titel, inhaltVon) {
  const k = h("section", { klasse: "karte" }), male = () => fuelle(k, h("h2", { klasse: "ohne" }, titel), ...inhaltVon((aendern) => (w) => {
    const vorher = [...k.querySelectorAll("select, .umschalter button")].indexOf(document.activeElement);
    aendern(w); male();
    const neu = k.querySelectorAll("select, .umschalter button")[vorher]; if (neu) neu.focus();
  }));
  male();
  return k;
}

/* ---------- Karten ---------- */
function kennzahlen(d) {
  const NAMEN = { kosten: "Kosten", pv: "PV-Ertrag", autarkie: "Autarkie", waerme: "Fernwärme" };
  return h("div", { klasse: "kacheln" }, d.kennzahlen.filter((k) => k.wert !== null).map((k) => h("div", { klasse: "karte kachel" },
    h("div", { klasse: "leise" }, `${NAMEN[k.art]}, ${spanne(k.monate, MONATE, "–")} ${d.jahr}`),
    h("strong", null, k.art === "autarkie" ? prozent(k.wert) : mitEinheit(k.wert, k.art)),
    h("div", { klasse: "leise" }, k.vorjahr === null ? "kein Vorjahr zum Vergleichen" : k.art === "autarkie" ? `${d.jahr - 1}: ${prozent(k.vorjahr)}` : unterschied(k.wert, k.vorjahr, d.jahr - 1)))));
}
function jahresvergleich(d) {
  return karte("Jahresvergleich", (neu) => {
    const art = wahl.messwert, [name, einheit, stellen] = MESSWERTE[art], werte = d.werte[art], vergleich = d.vergleich[art];
    const jahre = Object.keys(vergleich).reverse();
    if (!jahre.includes(String(wahl.jahr))) wahl.jahr = jahre[0] || null;
    const arten = Object.keys(MESSWERTE).filter((a) => Object.values(d.werte[a]).some((w) => w.some((x) => x !== null)));
    const summiere = (w) => { let summe = 0, offen = false; return w.map((v) => v === null || offen ? (offen = true, null) : (summe += v)); };
    const alle = Object.entries(werte).filter(([, w]) => w.some((x) => x !== null));
    const spaet = wahl.summe ? alle.filter(([, w]) => w[0] === null).map(([j]) => j) : [];
    const reihen = alle.filter(([j]) => !spaet.includes(j)).map(([j, w]) => [j, wahl.summe ? summiere(w) : w]);
    const rang = (j) => j === String(d.jahr) ? 2 : j === String(wahl.jahr) ? 1 : 0, farbe = (j) => ["blass", "r2 gestrichelt", "r1"][rang(j)];
    const sortiert = [...reihen].sort((a, b) => rang(a[0]) - rang(b[0]));
    const v = wahl.jahr && vergleich[wahl.jahr];
    const satz = v ? `${spanne(v.monate)}: ${d.jahr} ${mitEinheit(v.aktuell, art)}, ${wahl.jahr} ${mitEinheit(v.damals, art)}. ${unterschied(v.aktuell, v.damals, wahl.jahr)}` : "Es gibt noch kein Jahr zum Vergleichen.";
    return [h("div", { klasse: "filter" }, auswahl("Messwert", arten.map((a) => [a, MESSWERTE[a][0]]), art, neu((w) => { wahl.messwert = w; })),
      jahre.length ? auswahl("Vergleichsjahr", jahre.map((j) => [j, "mit " + j]), wahl.jahr, neu((w) => { wahl.jahr = w; })) : null,
      umschalter(["Pro Monat", "Aufsummiert"], wahl.summe, neu((w) => { wahl.summe = w; }))),
    legende([["r1", String(d.jahr), true], sortiert.some(([j]) => rang(j) === 1) ? ["r2 gestrichelt", wahl.jahr, true] : null, sortiert.some(([j]) => !rang(j)) ? ["blass", "übrige Jahre", true] : null].filter(Boolean)),
    diagramm({ spalten: MONATE, max: Math.max(0, ...reihen.flatMap(([, w]) => w)), einheit, hoehe: 260, text: `${name} ${wahl.summe ? "aufsummiert" : "pro Monat"}. ${satz}`,
      male: ({ x, y }) => sortiert.flatMap(([j, w]) => {
        const punkte = w.map((wert, i) => wert === null ? null : [x(i), y(wert)]);
        const weg = punkte.map((p, i) => p ? `${i && punkte[i - 1] ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}` : "").join("");
        const einzeln = punkte.filter((p, i) => p && (rang(j) === 2 || (!punkte[i - 1] && !punkte[i + 1])));
        return [s("path", { klasse: "linie " + farbe(j), d: weg }), ...einzeln.map((p) => s("circle", { klasse: "punkt " + farbe(j), cx: p[0], cy: p[1], r: 4 }))];
      }),
      tafel: (i) => tafelzeilen((wahl.summe && i ? "Januar bis " : "") + MONATE_LANG[i], [...sortiert].sort((a, b) => rang(b[0]) - rang(a[0]) || b[0] - a[0]).filter(([, w]) => w[i] !== null).map(([j, w]) => [farbe(j), j, mitEinheit(w[i], art), true])) }),
    h("p", null, satz),
    spaet.length ? h("p", { klasse: "leise" }, `${spaet.join(", ")}: beginnt erst im Lauf des Jahres und fehlt darum aufsummiert.`) : null,
    tabelle(["", ...reihen.map(([j]) => j)], MONATE.map((m, i) => [m, ...reihen.map(([, w]) => genau(w[i], stellen))]))];
  });
}
function stromherkunft(d) {
  const jahre = d.jahre.filter((j) => d.werte.eigen[j].some((x) => x !== null)).reverse();
  if (!jahre.length) return null;
  if (!jahre.includes(Number(wahl.stromjahr))) wahl.stromjahr = jahre[0];
  return karte("Strom: Herkunft und Verwendung", (neu) => {
    const j = wahl.stromjahr, w = (art) => d.werte[art][j], null0 = (art) => w("haus").map((x, i) => x === null ? null : w(art)[i] || 0);
    const reihen = wahl.verwendung ? [["Übriges Haus", "r6", w("haus")], ["Klimaanlage", "r5", null0("wp")], ["Wallbox", "r4", null0("wallbox")]]
      : [["Eigener PV-Strom", "r3", w("eigen").map((x, i) => w("gesamt")[i] === null ? null : x || 0)], ["Netzbezug", "r1", w("gesamt").map((x, i) => x === null ? null : w("strom")[i])]];
    const summe = (werte) => werte.reduce((a, b) => a + (b || 0), 0), gesamt = MONATE.map((_, i) => reihen.some((r) => r[2][i] === null) ? null : summe(reihen.map((r) => r[2][i])));
    const jahressumme = summe(gesamt), teile = reihen.map(([n, , x]) => `${n} ${genau(summe(x), 0)} kWh (${prozent(jahressumme ? summe(x) / jahressumme : null)})`);
    return [h("div", { klasse: "filter" }, auswahl("Jahr", jahre.map((x) => [x, x]), j, neu((x) => { wahl.stromjahr = Number(x); })),
      umschalter(["Woher", "Wofür"], wahl.verwendung, neu((x) => { wahl.verwendung = x; }))),
    legende(reihen.map(([n, f], i) => [f, teile[i]])),
    diagramm({ spalten: MONATE, max: Math.max(0, ...gesamt), einheit: "kWh", hoehe: 240, text: `Stromverbrauch ${j}: ${teile.join(", ")}`, male: (m) => saeulen(reihen, m),
      tafel: (i) => tafelzeilen(`${MONATE_LANG[i]} ${j}`, gesamt[i] === null ? [[null, "", "keine Werte"]] : [...[...reihen].reverse().map(([n, f, x]) => [f, n, genau(x[i], 0) + " kWh"]), [null, "zusammen", genau(gesamt[i], 0) + " kWh"]]) }),
    tabelle(["", ...reihen.map((r) => r[0]), "Zusammen"], MONATE.map((m, i) => [m, ...reihen.map((r) => genau(r[2][i], 0)), genau(gesamt[i], 0)]))];
  });
}
function pvKalender(d) {
  const jahre = d.jahre.filter((j) => d.werte.pv[j].some((x) => x !== null));
  if (!jahre.length) return null;
  const max = Math.max(...jahre.flatMap((j) => d.werte.pv[j]));
  const zelle = (j, i) => { const w = d.werte.pv[j][i]; return h("td", { klasse: w === null ? "leer" : "stufe" + Math.min(4, Math.floor(w / max * 5)), title: w === null ? null : `${MONATE_LANG[i]} ${j}: ${genau(w, 0)} kWh` }, genau(w, 0)); };
  const kopf = (texte) => h("thead", null, h("tr", null, h("td"), texte.map((t) => h("th", { scope: "col" }, t))));
  /* Am Handy stehen die Monate untereinander, sonst wären die Zahlen zu klein */
  return h("section", { klasse: "karte" }, h("h2", { klasse: "ohne" }, "PV-Kalender in kWh"),
    h("table", { klasse: "kalender breit" }, kopf(MONATE), h("tbody", null, jahre.map((j) => h("tr", null, h("th", { scope: "row" }, j), MONATE.map((_, i) => zelle(j, i)))))),
    h("table", { klasse: "kalender schmal" }, kopf(jahre), h("tbody", null, MONATE.map((m, i) => h("tr", null, h("th", { scope: "row" }, m), jahre.map((j) => zelle(j, i)))))));
}
function kostenProJahr(d) {
  const k = d.kosten;
  if (!k.ganz.length) return null;
  const teiljahr = k.monate.length < 12;
  return karte("Kosten pro Jahr", (neu) => {
    const gleich = teiljahr && wahl.gleich, zeilen = gleich ? k.gleich : k.ganz;
    const reihen = [["Strom", "r1", "strom"], ["Fernwärme", "r2", "waerme"], ["Wasser", "r3", "wasser"]].map(([n, f, a]) => [n, f, zeilen.map((z) => z[a])]);
    const hinweise = [gleich ? `Alle Jahre nur ${spanne(k.monate)}.` : teiljahr ? `${d.jahr} bisher nur ${spanne(k.monate)}.` : null, !gleich && k.unvollstaendig.length ? `Nicht vollständig erfasst und darum nicht dabei: ${k.unvollstaendig.join(", ")}.` : null];
    return [teiljahr ? h("div", { klasse: "filter" }, umschalter(["Ganze Jahre", "Gleicher Zeitraum"], wahl.gleich, neu((w) => { wahl.gleich = w; }))) : null,
      legende(reihen.map(([n, f]) => [f, n])),
      diagramm({ spalten: zeilen.map((z) => String(z.jahr)), max: Math.max(...zeilen.map((z) => z.gesamt)) * 1.05, einheit: "€", hoehe: 250, text: "Kosten pro Jahr: " + zeilen.map((z) => `${z.jahr} ${genau(z.gesamt, 0)} €`).join(", "),
        male: (m) => [...saeulen(reihen, m), ...zeilen.map((z, i) => s("text", { klasse: "wert", x: m.x(i), y: m.y(z.gesamt) - 5, "text-anchor": "middle" }, genau(z.gesamt, 0)))],
        tafel: (i) => tafelzeilen(String(zeilen[i].jahr), [...[...reihen].reverse().map(([n, f, w]) => [f, n, euro(w[i])]), [null, "zusammen", euro(zeilen[i].gesamt)]]) }),
      ...hinweise.filter(Boolean).map((t) => h("p", { klasse: "leise" }, t)),
      tabelle(["", "Strom", "Fernwärme", "Wasser", "Zusammen"], zeilen.map((z) => [z.jahr, ...["strom", "waerme", "wasser", "gesamt"].map((a) => euro(z[a]))]))];
  });
}
function fotoarchiv(d) {
  return karte("Fotoarchiv", (neu) => {
    if (!d.fotos.length) return [h("p", { klasse: "leise" }, "Noch keine Fotos. Sie erscheinen hier, sobald du beim Erfassen welche aufnimmst.")];
    const arten = [...new Set(d.fotos.map((f) => f.art))];
    if (!arten.includes(wahl.fotos)) wahl.fotos = "";
    const jahre = new Map();
    for (const f of d.fotos) if (!wahl.fotos || f.art === wahl.fotos) { const j = f.datum.slice(0, 4); jahre.set(j, [...(jahre.get(j) || []), f]); }
    return [h("div", { klasse: "filter" }, auswahl("Zähler", [["", "Alle Zähler"], ...arten.map((a) => [a, ART[a]])], wahl.fotos, neu((w) => { wahl.fotos = w; }))),
      ...[...jahre].map(([j, fotos], i) => h("details", { klasse: "tabelle", open: i === 0 }, h("summary", null, `${j} (${fotos.length})`),
        h("div", { klasse: "fotos" }, fotos.map((f) => h("figure", null, fotoreihe([f.id], `${ART[f.art]} ${datum(f.datum)}`), h("figcaption", { klasse: "leise" }, ART[f.art], h("br"), datum(f.datum)))))))];
  });
}
async function zeigeAuswertung(aktuell) {
  const d = await api("auswertung");
  if (!aktuell()) return;
  if (d.jahr === null) { fuelle(inhalt, h("h1", null, "Auswertung"), h("p", { klasse: "leise" }, "Noch keine Monate. Unter „Daten“ kannst du deine Excel übernehmen.")); return; }
  fuelle(inhalt, h("h1", null, "Auswertung"), kennzahlen(d), jahresvergleich(d), stromherkunft(d), pvKalender(d), kostenProJahr(d), fotoarchiv(d));
}
