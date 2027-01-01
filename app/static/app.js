"use strict";
const $ = (id) => document.getElementById(id);
const inhalt = $("inhalt"), dialog = $("dialog");

/* ---------- Helfer ---------- */
function h(tag, attribute, ...kinder) {
  const e = document.createElement(tag);
  for (const [k, w] of Object.entries(attribute || {})) {
    if (w === null || w === undefined || w === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), w);
    else if (k === "wert") e.value = w;
    else e.setAttribute(k === "klasse" ? "class" : k, w === true ? "" : w);
  }
  e.append(...kinder.flat().filter((k) => k !== null && k !== undefined && k !== false));
  return e;
}
const fuelle = (ziel, ...kinder) => ziel.replaceChildren(...kinder.flat().filter((k) => k !== null && k !== undefined && k !== false));
const zahl = (w, stellen = 3) => w === null || w === undefined ? "–"
  : Number(w).toLocaleString("de-DE", { maximumFractionDigits: stellen });
const euro = (w) => w === null || w === undefined ? "–" : Number(w).toLocaleString("de-DE", { style: "currency", currency: "EUR" });
const prozent = (w) => w === null || w === undefined ? "–" : Number(w).toLocaleString("de-DE", { style: "percent", maximumFractionDigits: 1 });
const alsEingabe = (w) => w === null || w === undefined ? "" : String(w).replace(".", ",");
const tag = (iso) => new Date(iso + "T12:00:00");
const datum = (iso) => iso ? tag(iso).toLocaleDateString("de-DE", { day: "2-digit", month: "2-digit", year: "numeric" }) : "";
const monatsname = (iso) => tag(iso).toLocaleDateString("de-DE", { month: "long", year: "numeric" });
const isoTag = (d) => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}`;
const heute = () => isoTag(new Date());
const ersterDesMonats = (iso, versatz = 0) => { const d = tag(iso); return isoTag(new Date(d.getFullYear(), d.getMonth() + versatz, 1, 12)); };
const monatsende = (iso) => { const d = tag(iso); return isoTag(new Date(d.getFullYear(), d.getMonth() + 1, 0, 12)); };
const QUELLE = { ha: "Home Assistant", hand: "abgelesen", geschaetzt: "geschätzt", berechnet: "berechnet", excel: "aus Excel", rechnung: "laut Rechnung" };

let meldungszeit;
function melde(text) {
  $("meldung").textContent = text; $("meldung").hidden = false;
  clearTimeout(meldungszeit); meldungszeit = setTimeout(() => { $("meldung").hidden = true; }, 4500);
}

class ApiFehler extends Error { constructor(code, text) { super(text); this.code = code; } }
async function api(weg, methode = "GET", daten = null) {
  const o = { method: methode };
  if (daten instanceof FormData) o.body = daten;
  else if (daten) { o.body = JSON.stringify(daten); o.headers = { "Content-Type": "application/json" }; }
  let antwort;
  try { antwort = await fetch("/api/" + weg, o); }
  catch { throw new ApiFehler(0, "Keine Verbindung zur App. Deine Eingaben bleiben stehen."); }
  const json = await antwort.json().catch(() => ({}));
  if (antwort.status === 401 && weg !== "anmelden") zeigeAnmeldung();
  if (!antwort.ok) throw new ApiFehler(antwort.status, json.fehler || "Das hat nicht geklappt.");
  return json;
}
/* Führt eine Aktion aus und sperrt den Knopf so lange */
async function mitSperre(knopf, aktion) {
  if (knopf.disabled) return;
  knopf.disabled = true;
  try { await aktion(); } catch (f) { melde(f.message); if (!(f instanceof ApiFehler)) console.error(f); }
  finally { knopf.disabled = false; }
}
function oeffneDialog(titel, ...teile) {
  dialog.className = "";
  fuelle(dialog, h("div", { klasse: "zeile" }, h("h2", { klasse: "ohne" }, titel),
    h("button", { klasse: "link", type: "button", onclick: () => dialog.close() }, "Schließen")), ...teile);
  if (!dialog.open) dialog.showModal();
}
function zeigeFoto(id, titel) {
  oeffneDialog(titel, h("img", { src: "/api/foto/" + id, alt: titel }));
  dialog.className = "bild";
}
const fotoreihe = (ids, titel) => ids.length ? h("div", { klasse: "fotos" }, ids.map((id) =>
  h("button", { klasse: "link bildknopf", type: "button", "aria-label": "Foto ansehen: " + titel, onclick: () => zeigeFoto(id, titel) },
    h("img", { src: "/api/foto/" + id, alt: "", loading: "lazy" })))) : null;

/* ---------- Bereiche ---------- */
const BEREICHE = { erfassen: ["Erfassen", zeigeMonat], verlauf: ["Monate", zeigeVerlauf], auswertung: ["Auswertung", zeigeAuswertung], stamm: ["Zähler & Preise", zeigeStamm], daten: ["Daten", zeigeDaten] };
let bereich = "erfassen", aufruf = 0;
function wechsle(name) {
  if (bereich === "erfassen" && name !== "erfassen" && ungespeichert() && !confirm("Es gibt nicht gespeicherte Eingaben. Trotzdem wechseln?")) return;
  bereich = name;
  $("menue").hidden = false;
  $("menue").replaceChildren(...Object.entries(BEREICHE).map(([k, [text]]) =>
    h("button", { type: "button", "aria-current": k === name ? "page" : null, onclick: () => wechsle(k) }, text)));
  maske = null;
  lade(BEREICHE[name][1]);
}
async function lade(funktion) {
  const meiner = ++aufruf;
  fuelle(inhalt, h("p", { klasse: "leise" }, "Wird geladen …"));
  try { await funktion(() => meiner === aufruf); }
  catch (f) {
    if (meiner !== aufruf || f.code === 401) return;
    if (!(f instanceof ApiFehler)) console.error(f);
    fuelle(inhalt, h("div", { klasse: "hinweis fehler" }, f.message),
      h("div", { klasse: "knoepfe" }, h("button", { onclick: () => lade(funktion) }, "Noch einmal versuchen")));
  }
}
function zeigeAnmeldung() {
  aufruf++; $("menue").hidden = true; if (dialog.open) dialog.close();
  const feld = h("input", { type: "password", autocomplete: "current-password", required: true, id: "passwort" });
  const fehler = h("div", { klasse: "hinweis fehler", hidden: true });
  const knopf = h("button", { klasse: "haupt" }, "Anmelden");
  fuelle(inhalt, h("form", { klasse: "karte", onsubmit: (e) => {
    e.preventDefault(); fehler.hidden = true;
    mitSperre(knopf, async () => {
      try { await api("anmelden", "POST", { passwort: feld.value }); wechsle("erfassen"); }
      catch (f) { fehler.textContent = f.message; fehler.hidden = false; feld.select(); }
    });
  } }, h("h1", null, "Ablesung"), h("label", { for: "passwort" }, "Passwort"), feld, fehler, h("div", { klasse: "knoepfe" }, knopf)));
  feld.focus();
}

/* ---------- Monat erfassen ---------- */
let mailstand = null;
let stichtag = ersterDesMonats(heute()), maske = null, eingabe = {}, ladetag = heute();
const ungespeichert = () => maske !== null && Object.values(eingabe).some((e) => e.geaendert || e.fotos.neu.length || e.fotos.laden.length);

function neueEingabe(f) {
  const vonHand = f.abgelesen_stand !== null && f.abgelesen_stand !== undefined;
  const imMonat = ersterDesMonats(heute()) === stichtag;
  return { text: alsEingabe(vonHand ? f.abgelesen_stand : f.wert), quelle: f.von_ha && f.wert !== null && f.quelle !== "hand" && f.quelle !== "geschaetzt" ? "ha" : "hand",
    am: f.abgelesen_am || (imMonat ? heute() : stichtag), bestaetigt: [], fotos: { neu: [], laden: [] }, geaendert: false, offen: false, fehler: null, pruefung: null };
}
async function zeigeMonat(aktuell, neu = false) {
  const [m, mail] = await Promise.all([api(`monat/${stichtag}${neu ? "?neu=true" : ""}`), api("mail/" + stichtag)]);
  if (!aktuell()) return;
  mailstand = mail; maske = m; eingabe = {}; ladetag = heute();
  for (const f of m.felder) {
    eingabe[f.art] = neueEingabe(f);
    if (neu && f.von_ha && f.gespeichert) eingabe[f.art].geaendert = f.quelle === "ha" || f.quelle === "berechnet";
  }
  maleMonat();
}
function blaettere(versatz) {
  if (ungespeichert() && !confirm("Es gibt nicht gespeicherte Eingaben. Trotzdem wechseln?")) return;
  stichtag = ersterDesMonats(stichtag, versatz); lade(zeigeMonat);
}
function maleMonat() {
  const m = maske, letzter = stichtag >= ersterDesMonats(heute());
  const fehlt = m.felder.filter((f) => f.pflicht && !f.gespeichert).map((f) => f.name);
  const ha = m.felder.filter((f) => f.von_ha), selbst = m.felder.filter((f) => !f.von_ha);
  const knopf = h("button", { klasse: "haupt", type: "button", onclick: () => mitSperre(knopf, speichereMonat) }, "Speichern");
  fuelle(inhalt, 
    h("div", { klasse: "kopf" },
      h("button", { type: "button", "aria-label": "Monat zurück", onclick: () => blaettere(-1) }, "‹"),
      h("div", null, h("h1", null, "Stand vom " + datum(stichtag)), h("p", { klasse: "leise" }, "Verbrauch im " + monatsname(m.monat))),
      h("button", { type: "button", "aria-label": "Monat vor", disabled: letzter, onclick: () => blaettere(1) }, "›")),
    h("p", { klasse: "mitte " + (m.fertig ? "gut" : "leise") }, fehlt.length ? "Es fehlt noch: " + fehlt.join(", ") : "Dieser Monat ist vollständig."),
    h("h2", null, "Selbst ablesen"), ...selbst.map(maleHandfeld),
    h("div", { klasse: "zeile" }, h("h2", null, "Aus Home Assistant"),
      h("button", { klasse: "link", type: "button", onclick: () => {
        if (!ungespeichert() || confirm("Nicht gespeicherte Eingaben gehen dabei verloren. Trotzdem neu laden?")) lade((a) => zeigeMonat(a, true));
      } }, "Neu laden")),
    m.ha_fehler ? h("div", { klasse: "hinweis" }, m.ha_fehler + " Du kannst die Werte auch von Hand eintragen.") : null,
    h("div", { klasse: "karte" }, ha.map(maleHaFeld)),
    h("div", { id: "mail" }, maleMail()),
    h("div", { klasse: "speichern" }, knopf));
}
/* Eingaben, die in die Mail gehören, aber noch nicht gespeichert sind. Andere Felder halten die Mail nicht auf. */
const mailOffen = (s) => s.arten.some((a) => { const e = eingabe[a]; return e && (e.geaendert || e.fehler || e.fotos.neu.length || e.fotos.laden.length); });
/* Mailentwurf an den Versorger, nur an den Stichtagen mit Mail */
function maleMail() {
  const { mail: s, postfach } = mailstand || {};
  if (!s) return null;
  const teile = [], knopf = (text, auftrag) => {
    const k = h("button", { type: "button", onclick: () => mitSperre(k, async () => {
      if (mailOffen(s)) throw new ApiFehler(0, "Bitte zuerst speichern.");
      await legeMailAn(auftrag); melde("Der Entwurf liegt im Postfach.");
    }) }, text);
    return h("div", { klasse: "knoepfe" }, k);
  };
  if (!postfach || !s.an) teile.push(h("p", null, "Für den Mailentwurf fehlen noch Angaben. Du kannst sie unter „Daten“ ergänzen."));
  else if (s.fehlt_stand.length) teile.push(h("p", null, "Es fehlt noch der Stand: " + s.fehlt_stand.join(", ") + ". Danach entsteht der Entwurf beim Speichern."));
  else if (s.entwurf) {
    const wann = new Date(s.entwurf).toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" });
    teile.push(h("p", { klasse: "gut" }, `Entwurf vom ${wann} liegt im Postfach. Bitte dort prüfen und abschicken.`),
      s.veraltet ? h("div", { klasse: "hinweis" }, "Stände oder Fotos haben sich seitdem geändert. Der Entwurf enthält noch die alten. Lösche ihn im Postfach, wenn du ihn neu anlegst.") : null,
      knopf("Entwurf neu anlegen", { neu: true, ohne_foto: true }));
  } else if (s.fehlt_foto.length) teile.push(h("div", { klasse: "hinweis" }, "Es fehlt noch das Foto: " + s.fehlt_foto.join(", ") + "."), knopf("Ohne diese Fotos anlegen", { ohne_foto: true }));
  else teile.push(h("p", null, "Stände und Fotos sind vollständig."), knopf("Entwurf anlegen", {}));
  return [h("h2", null, "Mail an den Versorger"), h("div", { klasse: "karte" }, ...teile.filter(Boolean))];
}
function maleMailNeu() { if ($("mail")) fuelle($("mail"), maleMail()); }
async function legeMailAn(auftrag) {
  const fuer = stichtag, neu = await api("mail/" + fuer, "POST", auftrag);
  if (fuer === stichtag) { mailstand = neu; maleMailNeu(); }
}
/* Nach dem Speichern: Entwurf von selbst anlegen, wenn alles da ist und es noch keinen gibt */
async function mailNachSpeichern(fuer) {
  const neu = await api("mail/" + fuer);
  if (fuer !== stichtag) return "";
  mailstand = neu; maleMailNeu();
  const s = neu.mail;
  if (!neu.postfach || !s || !s.an || s.entwurf || s.fehlt_stand.length || s.fehlt_foto.length || mailOffen(s)) return "";
  await legeMailAn({});
  return " Der Mailentwurf liegt im Postfach.";
}
/* Zeichnet nur ein Feld neu, damit andere Eingaben nicht den Fokus verlieren */
function maleFeldNeu(f) {
  const alt = $("feld-" + f.art);
  if (alt) alt.replaceWith(f.von_ha ? maleHaFeld(f) : maleHandfeld(f));
}
const marke = (f) => f.quelle ? h("span", { klasse: "marke" }, QUELLE[f.quelle] || f.quelle) : null;
function verbrauchstext(f) {
  const e = eingabe[f.art], p = e.pruefung;
  const seit = f.art === "garten" && f.letztes_datum ? ` seit ${datum(f.letztes_datum)}` : "";
  if (p) return p.verbrauch === null ? "" : `Verbrauch ${zahl(p.verbrauch)} ${f.einheit}${seit}` + (p.geschaetzt ? `, zum Monatsersten geschätzt: ${zahl(p.stand)}` : "");
  return !e.geaendert && f.verbrauch !== null && f.verbrauch !== undefined ? `Verbrauch ${zahl(f.verbrauch)} ${f.einheit}${seit}` : "";
}
function maleHinweise(f) {
  const e = eingabe[f.art], kasten = h("div", { id: "hinweis-" + f.art });
  const liste = e.pruefung ? e.pruefung.hinweise : e.geaendert && e.quelle === "hand" ? [] : f.hinweise;
  if (e.fehler && !liste.some((hw) => hw.text === e.fehler)) kasten.append(h("div", { klasse: "hinweis fehler" }, e.fehler));
  for (const hw of liste) {
    if (e.bestaetigt.includes(hw.code)) continue;
    const knoepfe = [];
    if (hw.code === "zaehlertausch") knoepfe.push(h("button", { type: "button", onclick: () => zeigeTausch(f) }, "Zähler wurde getauscht"));
    if (hw.code === "gegenprobe") knoepfe.push(
      h("button", { type: "button", onclick: () => { Object.assign(e, { text: alsEingabe(f.vorschlag), quelle: "hand", am: stichtag, geaendert: true, offen: true, fehler: null }); maleFeldNeu(f); pruefeFeld(f); } }, `${zahl(f.vorschlag)} übernehmen`),
      h("button", { type: "button", onclick: () => { e.bestaetigt.push("gegenprobe"); e.fehler = null; maleFeldNeu(f); } }, "Wert stimmt"));
    kasten.append(h("div", { klasse: "hinweis" + (e.fehler === hw.text ? " fehler" : "") }, hw.text, knoepfe.length ? h("div", { klasse: "knoepfe" }, knoepfe) : null));
  }
  return kasten;
}
const wartet = {};
function pruefeFeld(f) {
  clearTimeout(wartet[f.art]);
  const e = eingabe[f.art];
  if (f.typ === "menge" || !e.text.trim()) { e.pruefung = null; zeigePruefung(f); return; }
  wartet[f.art] = setTimeout(async () => {
    const text = e.text, am = e.am;
    try { const p = await api("pruefen", "POST", { art: f.art, stichtag, wert: text, abgelesen_am: am || null });
      if (e.text === text && e.am === am) { e.pruefung = p; e.fehler = null; } }
    catch (x) { if (e.text === text && x.code === 422) { e.pruefung = null; e.fehler = x.message; } }
    if (eingabe[f.art] === e) zeigePruefung(f);
  }, 350);
}
function zeigePruefung(f) {
  const v = $("verbrauch-" + f.art), k = $("hinweis-" + f.art);
  if (v) v.textContent = verbrauchstext(f);
  if (k) k.replaceWith(maleHinweise(f));
}
function eingabefelder(f) {
  const e = eingabe[f.art];
  const zahlfeld = h("input", { id: "wert-" + f.art, inputmode: "decimal", autocomplete: "off", placeholder: f.einheit, wert: e.text,
    oninput: (x) => { Object.assign(e, { text: x.target.value, geaendert: true, quelle: "hand", fehler: null, pruefung: null, bestaetigt: [] }); zeigePruefung(f); pruefeFeld(f); } });
  if (f.typ === "menge") return h("div", { klasse: "abstand" }, h("label", { for: "wert-" + f.art }, `Menge in ${f.einheit}`), zahlfeld);
  return h("div", { klasse: "feldpaar" },
    h("div", null, h("label", { for: "wert-" + f.art }, `Stand in ${f.einheit}`), zahlfeld),
    h("div", null, h("label", { for: "am-" + f.art }, "Abgelesen am"),
      h("input", { id: "am-" + f.art, type: "date", min: stichtag, max: heute(), wert: e.am, onchange: (x) => { e.am = x.target.value; e.geaendert = true; pruefeFeld(f); } })));
}
/* Eigener Kasten, damit ein fertiges Foto nicht das Feld neu zeichnet, in dem gerade getippt wird */
function maleFotos(f) {
  const { neu, laden } = eingabe[f.art].fotos;
  const datei = h("input", { type: "file", accept: "image/*", hidden: true, onchange: (x) => { if (x.target.files[0]) { neu.push(x.target.files[0]); maleFotosNeu(f); } } });
  const text = laden.length ? "Foto wird übertragen …" : neu.length ? (neu.length === 1 ? "1 Foto bereit, wird mitgespeichert" : `${neu.length} Fotos bereit, werden mitgespeichert`) : null;
  return h("div", { id: "fotos-" + f.art }, fotoreihe(f.fotos, `${f.name}, ${datum(stichtag)}`),
    h("div", { klasse: "knoepfe" }, datei, h("button", { type: "button", onclick: () => datei.click() }, f.fotos.length || neu.length || laden.length ? "Weiteres Foto" : "Foto aufnehmen"),
      text ? h("span", { klasse: "leise" }, text) : null,
      neu.length ? h("button", { type: "button", klasse: "link", onclick: () => { neu.pop(); maleFotosNeu(f); } }, "Letztes verwerfen") : null));
}
function maleFotosNeu(f) { const alt = $("fotos-" + f.art); if (alt) alt.replaceWith(maleFotos(f)); }
function maleHandfeld(f) {
  return h("section", { klasse: "karte", id: "feld-" + f.art, "aria-label": f.name },
    h("div", { klasse: "zeile" }, h("div", null, h("h3", null, f.name), h("div", { klasse: "leise" }, f.nummer ? "Zähler " + f.nummer : "Kein Zähler angelegt")),
      f.gespeichert ? marke(f) : f.pflicht ? null : h("span", { klasse: "marke" }, "freiwillig")),
    eingabefelder(f),
    h("div", { klasse: "leise abstand" }, f.letzter_stand === null ? "Noch kein früherer Stand" : `Letzter Stand ${zahl(f.letzter_stand)} am ${datum(f.letztes_datum)}`),
    h("div", { id: "verbrauch-" + f.art, klasse: "zahl" }, verbrauchstext(f)),
    maleHinweise(f), maleFotos(f));
}
function maleHaFeld(f) {
  const e = eingabe[f.art], tippen = e.offen || f.wert === null;
  return h("div", { klasse: "hafeld", id: "feld-" + f.art },
    h("div", { klasse: "zeile" },
      h("div", null, h("h3", null, f.name), h("div", { id: "verbrauch-" + f.art, klasse: "leise zahl" }, verbrauchstext(f)), f.wert === null ? null : marke(f)),
      tippen ? null : h("div", { klasse: "rechts" }, h("div", { klasse: "stand zahl" }, `${zahl(f.wert)} ${f.einheit}`),
        h("button", { klasse: "link", type: "button", onclick: () => { e.offen = true; maleFeldNeu(f); $("wert-" + f.art).focus(); } }, "Ändern"))),
    tippen ? eingabefelder(f) : null, maleHinweise(f));
}
async function speichereMonat() {
  const eingaben = {};
  for (const f of maske.felder) {
    const e = eingabe[f.art];
    if (e.text.trim() && (e.geaendert || !f.gespeichert)) eingaben[f.art] = { wert: e.text, abgelesen_am: e.am || null, quelle: e.quelle, bestaetigt: e.bestaetigt };
    else if (e.geaendert && f.gespeichert) { melde(`${f.name}: Bitte einen Wert eintragen.`); return; }
    else if (e.fotos.neu.length && !f.gespeichert) { melde(`${f.name}: Bitte zum Foto auch den Stand eintragen.`); return; }
  }
  const fuer = stichtag;
  if (!Object.keys(eingaben).length && !Object.values(eingabe).some((e) => e.fotos.neu.length)) { melde("Es gibt nichts zu speichern."); return; }
  inhalt.inert = true;          // bis zur Antwort nichts tippen, sonst ginge es beim Neuzeichnen verloren
  let erg;
  try { erg = await api("monat/" + fuer, "POST", { version: maske.version, eingaben }); }
  finally { inhalt.inert = false; }
  if (fuer !== stichtag || !maske) return;
  const vorher = maske, alteEingabe = eingabe;
  maske = erg.maske; maske.ha_fehler = vorher.ha_fehler; eingabe = {};
  maske.felder = maske.felder.map((f) => {
    const alt = vorher.felder.find((x) => x.art === f.art), offen = erg.fehler[f.art] || !f.gespeichert;
    const zeige = offen && !f.gespeichert ? { ...alt } : f;
    eingabe[f.art] = offen ? { ...alteEingabe[f.art], fehler: erg.fehler[f.art] || null } : neueEingabe(f);
    eingabe[f.art].fotos = alteEingabe[f.art].fotos;
    return zeige;
  });
  maleMonat();                  // ab hier darf weiter getippt werden, während Fotos übertragen werden
  const fehler = Object.keys(erg.fehler);
  if (fehler.length) { melde("Nicht alles wurde gespeichert. Bitte die markierten Felder ansehen."); $("feld-" + fehler[0]).scrollIntoView({ block: "center" }); }
  const fotofehler = await uebertrageFotos();
  let mailtext = "";
  try { mailtext = await mailNachSpeichern(fuer); }
  catch (x) { mailtext = " Mailentwurf: " + x.message; }
  if (fehler.length && !fotofehler) { if (mailtext) melde("Nicht alles wurde gespeichert." + mailtext); return; }
  melde(fotofehler || (erg.pv_differenz !== null ? `Gespeichert. PV lag ${zahl(Math.abs(erg.pv_differenz), 1)} kWh ${erg.pv_differenz >= 0 ? "über" : "unter"} der Schätzung und wurde verteilt.` : "Gespeichert.") + mailtext);
}
async function uebertrageFotos() {
  const auftraege = maske.felder.filter((f) => f.ablesung_id && eingabe[f.art].fotos.neu.length).flatMap((f) => {
    const stapel = eingabe[f.art].fotos, dateien = stapel.neu.splice(0);
    stapel.laden.push(...dateien);
    maleFotosNeu(f);
    return dateien.map((datei) => ({ art: f.art, name: f.name, id: f.ablesung_id, stapel, datei }));
  });
  let fehler = null;
  for (const a of auftraege) {
    const daten = new FormData(); daten.append("foto", a.datei);
    let neu = null;
    try { neu = (await api("foto/" + a.id, "POST", daten)).id; }
    catch (x) { fehler = `Foto ${a.name}: ${x.message}`; a.stapel.neu.push(a.datei); }
    a.stapel.laden.splice(a.stapel.laden.indexOf(a.datei), 1);
    /* Inzwischen kann neu gespeichert oder gewechselt worden sein: nur das passende Feld ergänzen */
    const f = maske && maske.felder.find((x) => x.art === a.art && x.ablesung_id === a.id);
    if (f && neu && !f.fotos.includes(neu)) f.fotos = [...f.fotos, neu];
    if (f) maleFotosNeu(f);
  }
  return fehler;
}
/* Ohne „tausch“ ein neuer Tausch, sonst die Berichtigung des letzten */
function zeigeTausch(f, tausch = null) {
  const feld = (id, text, o) => [h("label", { for: id }, text), h("input", { id, required: true, autocomplete: "off", ...o })];
  const fehler = h("div", { klasse: "hinweis fehler", hidden: true }), ergebnis = h("div"), knopf = h("button", { klasse: "haupt" }, "Weiter");
  let geprueft = null;
  const versuche = async (aktion) => { fehler.hidden = true; try { await aktion(); return true; } catch (e) { fehler.textContent = e.message; fehler.hidden = false; return false; } };
  const fertig = (text) => { dialog.close(); melde(text); };
  const loeschen = tausch ? h("button", { type: "button", klasse: "link", onclick: () => mitSperre(loeschen, async () => {
    if (!confirm("Der Tausch wird gelöscht, und der alte Zähler läuft weiter. Fortfahren?")) return;
    if (await versuche(() => api("zaehlertausch/" + tausch.id, "DELETE"))) { fertig("Der Tausch ist gelöscht."); lade(zeigeStamm); }
  }) }, "Tausch löschen") : null;
  oeffneDialog(f.name + (tausch ? ": Tausch berichtigen" : ": Zähler getauscht"), h("form", {
    oninput: () => { geprueft = null; ergebnis.replaceChildren(); knopf.textContent = "Weiter"; },
    onsubmit: (x) => { x.preventDefault(); mitSperre(knopf, async () => {
      if (!geprueft) {
        const daten = { art: f.art, am: $("t-am").value, ende: $("t-ende").value, nummer: $("t-nummer").value, start: $("t-start").value };
        await versuche(async () => {
          const v = await api("zaehlertausch/vorschau", "POST", { ...daten, zaehler_id: tausch ? tausch.id : null });
          geprueft = daten; knopf.textContent = "Tausch speichern";
          ergebnis.replaceChildren(h("div", { klasse: "hinweis" }, `Der alte Zähler hätte seit dem ${datum(v.seit)} noch ${zahl(v.menge)} ${f.einheit} gezählt.`
            + (v.verschoben ? ` ${v.verschoben === 1 ? "Ein schon erfasster Stand wechselt" : v.verschoben + " schon erfasste Stände wechseln"} dabei den Zähler.` : "") + " Stimmt das?"));
        });
        return;
      }
      if (!await versuche(() => tausch ? api("zaehlertausch/" + tausch.id, "PUT", geprueft) : api("zaehlertausch", "POST", geprueft))) return;
      const nummer = geprueft.nummer.trim();
      fertig(tausch ? "Der Tausch ist berichtigt." : "Der neue Zähler ist angelegt.");
      if (bereich !== "erfassen") { lade(BEREICHE[bereich][1]); return; }
      if (!ungespeichert()) { lade(zeigeMonat); return; }
      f.nummer = nummer; f.hinweise = []; eingabe[f.art].fehler = null; eingabe[f.art].geaendert = true; maleFeldNeu(f); pruefeFeld(f);
    }); } },
    feld("t-am", "Tag des Tauschs", { type: "date", max: heute(), value: tausch ? tausch.am : null }),
    feld("t-ende", `Endstand des alten Zählers in ${f.einheit}`, { inputmode: "decimal", value: tausch ? alsEingabe(tausch.ende) : null }),
    feld("t-nummer", "Nummer des neuen Zählers", { value: tausch ? tausch.nummer : null }),
    feld("t-start", `Anfangsstand des neuen Zählers in ${f.einheit}`, { inputmode: "decimal", value: tausch ? alsEingabe(tausch.start) : "0" }),
    ergebnis, fehler, h("div", { klasse: "knoepfe" }, knopf, loeschen)));
}

/* ---------- Monate ---------- */
const WERTE = [["wasser", "Wasser", "m³"], ["garten", "Gartenwasser", "m³"], ["waerme", "Fernwärme", "MWh"], ["strom", "Strombezug", "kWh"], ["einspeisung", "Einspeisung", "kWh"],
  ["pv", "PV-Produktion", "kWh"], ["eigenverbrauch", "Eigenverbrauch", "kWh"], ["wallbox", "Wallbox", "kWh"], ["wp", "Klimaanlage", "kWh"]];
async function zeigeVerlauf(aktuell) {
  const liste = await api("monate");
  if (!aktuell()) return;
  const teile = [h("h1", null, "Monate")];
  if (!liste.length) teile.push(h("p", { klasse: "leise" }, "Noch keine Monate. Unter „Daten“ kannst du deine Excel übernehmen."));
  let jahr = null;
  for (const m of liste) {
    if (m.monat.slice(0, 4) !== jahr) { jahr = m.monat.slice(0, 4); teile.push(h("h2", null, jahr)); }
    const besonders = (art) => ["geschaetzt", "berechnet"].includes(m.quellen[art]) ? ` (${QUELLE[m.quellen[art]]})` : "";
    teile.push(h("details", { klasse: "karte" },
      h("summary", null, h("span", { klasse: "zeile" }, h("strong", null, monatsname(m.monat)),
        h("span", { klasse: "zahl" }, m.preis_fehlt.length ? "Preis fehlt" : m.kosten.gesamt === null ? "unvollständig" : euro(m.kosten.gesamt)))),
      h("div", null, h("dl", null,
        WERTE.filter(([a]) => m.verbrauch[a] !== null && m.verbrauch[a] !== undefined).flatMap(([a, name, e]) => [h("dt", null, name + (a === "garten" && m.garten_seit ? ` seit ${datum(m.garten_seit)}` : besonders(a))), h("dd", null, `${zahl(m.verbrauch[a])} ${e}`)]),
        m.autarkie === null ? null : [h("dt", null, "Autarkie"), h("dd", null, prozent(m.autarkie))],
        [["wasser", "Kosten Wasser"], ["strom", "Kosten Strom"], ["waerme", "Kosten Fernwärme"]].flatMap(([a, name]) => [h("dt", null, name), h("dd", null, m.preis_fehlt.includes(a) ? "Preis fehlt" : euro(m.kosten[a]))]),
        m.ersparnis === null ? null : [h("dt", null, "Gespart durch PV"), h("dd", null, euro(m.ersparnis))]),
        fotoreihe(m.fotos.map((f) => f.id), monatsname(m.monat)),
        h("div", { klasse: "knoepfe" }, h("button", { type: "button", onclick: () => { stichtag = m.stichtag; wechsle("erfassen"); } }, "Bearbeiten")))));
  }
  fuelle(inhalt, ...teile);
}

/* ---------- Zähler & Preise ---------- */
const FOLGE = ["wasser", "garten", "waerme", "strom", "einspeisung", "pv"];
async function zeigeStamm(aktuell) {
  const [zaehler, preise] = await Promise.all([api("zaehler"), api("preise")]);
  if (!aktuell()) return;
  const preistext = (p, arbeit, grund) => `${arbeit} € je ${p.einheit}, Grundpreis ${euro(grund)} je ${p.grund_je === "jahr" ? "Jahr" : "Monat"}`;
  fuelle(inhalt, h("h1", null, "Zähler & Preise"), h("h2", null, "Zähler"),
    ...zaehler.filter((z) => !z.ausgebaut).sort((a, b) => FOLGE.indexOf(a.art) - FOLGE.indexOf(b.art)).map((z) => {
      const alte = zaehler.filter((a) => a.art === z.art && a.ausgebaut), davor = alte.find((a) => a.ausgebaut === z.eingebaut);
      return h("div", { klasse: "karte" }, h("h3", null, z.name),
        h("p", { klasse: "eintrag" }, z.nummer, h("span", { klasse: "leise" }, ` seit ${z.ungenau ? "etwa " : ""}${datum(z.eingebaut)}`)),
        alte.map((a) => h("p", { klasse: "leise eintrag" }, `Früher: ${a.nummer}, bis ${datum(a.ausgebaut)}, Endstand ${zahl(a.ende)} ${a.einheit}`)),
        h("div", { klasse: "knoepfe" }, h("button", { type: "button", onclick: () => zeigeTausch(z) }, "Zähler getauscht"),
          h("button", { type: "button", klasse: "link", onclick: () => zeigeNummer(z) }, "Nummer ändern"),
          davor ? h("button", { type: "button", klasse: "link", onclick: () => zeigeTausch(z, { id: z.id, am: z.eingebaut, ende: davor.ende, nummer: z.nummer, start: z.start }) }, "Letzten Tausch berichtigen") : null));
    }),
    h("div", { klasse: "zeile" }, h("h2", null, "Preise"), h("button", { type: "button", onclick: zeigePreis }, "Neuer Preis")),
    ...["strom", "waerme", "wasser", "einspeisung"].map((art) => {
      const liste = preise.filter((p) => p.art === art);
      return liste.length ? h("details", { klasse: "karte", open: true }, h("summary", null, h("strong", null, liste[0].name)),
        h("div", null, liste.map((p, i) => h("div", { klasse: i ? "trenner" : null }, h("div", null, (p.mwst ? "Brutto: " : "") + preistext(p, zahl(p.arbeit_brutto, p.mwst ? 4 : 6), p.grund_brutto)),
          p.mwst ? h("div", null, "Netto: " + preistext(p, zahl(p.arbeit, 6), p.grund)) : null,
          h("div", { klasse: "leise" }, `${datum(p.ab)} bis ${p.bis ? datum(p.bis) : "auf Weiteres"}, ${p.mwst ? zahl(p.mwst) + " % MwSt." : "keine MwSt. aufgeschlagen"}${p.quelle ? ", " + p.quelle : ""}`))))) : null;
    }));
}
function zeigeNummer(z) {
  const feld = h("input", { id: "nummer", required: true, wert: z.nummer }), knopf = h("button", { klasse: "haupt" }, "Speichern");
  oeffneDialog(z.name, h("form", { onsubmit: (e) => { e.preventDefault(); mitSperre(knopf, async () => {
    await api("zaehler/" + z.id, "PATCH", { nummer: feld.value }); dialog.close(); lade(zeigeStamm); }); } },
    h("label", { for: "nummer" }, "Zählernummer"), feld, h("div", { klasse: "knoepfe" }, knopf)));
}
function zeigePreis() {
  const fehler = h("div", { klasse: "hinweis fehler", hidden: true }), ergebnis = h("div"), knopf = h("button", { klasse: "haupt" }, "Weiter");
  const wahl = (id, text, optionen) => [h("label", { for: id }, text), h("select", { id }, optionen.map(([w, t]) => h("option", { value: w }, t)))];
  const feld = (id, text, o) => [h("label", { for: id }, text), h("input", { id, autocomplete: "off", ...o })];
  let geprueft = null;
  const lies = () => ({ art: $("p-art").value, ab: $("p-ab").value, bis: $("p-bis").value || null, arbeit: $("p-arbeit").value, grund: $("p-grund").value,
    grund_je: $("p-je").value, mwst: $("p-mwst").value, quelle: $("p-quelle").value || null });
  const formular = h("form", { oninput: (e) => { if (e.target.type !== "checkbox") { geprueft = null; ergebnis.replaceChildren(); knopf.textContent = "Weiter"; } },
    onsubmit: (e) => { e.preventDefault(); fehler.hidden = true; mitSperre(knopf, async () => {
      try {
        if (!geprueft) {
          const preis = lies(), liste = await api("preise/vorschau", "POST", { preis });
          geprueft = preis; knopf.textContent = "Preis speichern";
          ergebnis.replaceChildren(h("div", { klasse: "hinweis" }, liste.length ? "Diese fertigen Monate hätten damit andere Kosten. Angehakte werden neu berechnet, die anderen bleiben, wie sie sind."
            : "Kein fertiger Monat ändert sich."), ...liste.map((m) => h("label", { klasse: "wahl" }, h("input", { type: "checkbox", value: m.monat }), `${monatsname(m.monat)}: ${euro(m.alt)} → ${euro(m.neu)}`)));
        } else {
          await api("preise", "POST", { preis: geprueft, monate_neu: [...ergebnis.querySelectorAll("input:checked")].map((x) => x.value) });
          dialog.close(); melde("Der Preis ist gespeichert."); lade(zeigeStamm);
        }
      } catch (x) { fehler.textContent = x.message; fehler.hidden = false; }
    }); } },
    wahl("p-art", "Wofür", [["strom", "Strom"], ["waerme", "Fernwärme"], ["wasser", "Wasser"], ["einspeisung", "Einspeisevergütung"]]),
    feld("p-ab", "Gültig ab (Monatserster)", { type: "date", required: true }), feld("p-bis", "Gültig bis (Monatsletzter, leer = auf Weiteres)", { type: "date" }),
    feld("p-arbeit", "Preis je Einheit netto in € (kWh, m³ oder MWh)", { inputmode: "decimal", required: true }),
    feld("p-grund", "Grundpreis netto in €", { inputmode: "decimal", required: true, value: "0" }), wahl("p-je", "Grundpreis gilt je", [["jahr", "Jahr"], ["monat", "Monat"]]),
    feld("p-mwst", "MwSt. in %", { inputmode: "decimal", required: true, value: "19" }), feld("p-quelle", "Quelle, zum Beispiel Preisblatt", {}), ergebnis, fehler, h("div", { klasse: "knoepfe" }, knopf));
  oeffneDialog("Neuer Preis", formular);
}

/* ---------- Daten ---------- */
const ART = { strom: "Strombezug", einspeisung: "Einspeisung", pv: "PV", wasser: "Wasser", garten: "Gartenwasser", waerme: "Fernwärme", wallbox: "Wallbox", wp: "Klimaanlage", eigenverbrauch: "Eigenverbrauch" };
const WAS = { stand: "Stand", menge: "Menge", kosten: "Kosten", preis: "Preis", zaehlertausch: "Zählertausch", zaehlernummer: "Zählernummer", import: "Import", mailentwurf: "Mailentwurf", einstellung: "Einstellung" };
const WER = { web: "in der App", claude: "durch Claude", import: "beim Import" };
async function zeigeDaten(aktuell) {
  const [status, verlauf, einstellungen] = await Promise.all([api("status"), api("verlauf"), api("einstellungen")]);
  if (!aktuell()) return;
  const alt = !status.letzte_sicherung || (tag(status.heute) - tag(status.letzte_sicherung)) / 864e5 > 1;
  const bericht = h("div"), knopf = h("button", { klasse: "haupt" }, "Übernehmen");
  const formular = h("form", { klasse: "karte", onsubmit: (e) => { e.preventDefault(); mitSperre(knopf, async () => {
    const ersetzen = $("i-ersetzen").checked;
    if (ersetzen && !confirm("Alle Werte in der App werden durch die Excel ersetzt. Vorher wird eine Sicherung angelegt. Fortfahren?")) return;
    const d = new FormData(); d.append("excel", $("i-excel").files[0]); d.append("startdaten", $("i-start").files[0]); d.append("ersetzen", ersetzen);
    bericht.replaceChildren();
    try { zeigeBericht(bericht, await api("import", "POST", d)); } catch (x) { bericht.replaceChildren(h("div", { klasse: "hinweis fehler" }, x.message)); }
  }); } },
    h("label", { for: "i-excel" }, "Excel-Datei"), h("input", { id: "i-excel", type: "file", accept: ".xlsx", required: true }),
    h("label", { for: "i-start" }, "Startdaten (JSON)"), h("input", { id: "i-start", type: "file", accept: ".json", required: true }),
    h("label", { klasse: "wahl" }, h("input", { id: "i-ersetzen", type: "checkbox" }), "Schon erfasste Werte ersetzen"),
    h("div", { klasse: "knoepfe" }, knopf), bericht);
  fuelle(inhalt, h("h1", null, "Daten"),
    h("div", { klasse: "karte" }, h("dl", null, h("dt", null, "Home Assistant"), h("dd", null, status.ha), h("dt", null, "Letzte Sicherung"), h("dd", null, status.letzte_sicherung ? datum(status.letzte_sicherung) : "noch keine")),
      alt ? h("div", { klasse: "hinweis" }, "Die letzte Sicherung ist älter als einen Tag. Bitte prüfen, ob der Datenordner beschreibbar ist.") : null,
      h("div", { klasse: "knoepfe" }, h("a", { klasse: "knopf", href: "/api/export.xlsx", download: true }, "Als Excel herunterladen"),
        h("button", { type: "button", onclick: async () => { await api("abmelden", "POST").catch(() => {}); zeigeAnmeldung(); } }, "Abmelden"))),
    ...maleEinstellungen(einstellungen),
    h("h2", null, "Bisherige Excel übernehmen"), formular, h("h2", null, "Letzte Änderungen"),
    verlauf.length ? h("div", { klasse: "karte" }, verlauf.map((v, i) => {
      const art = v.was === "einstellung" ? null : v.schluessel.split(" ")[0], wann = (v.schluessel.match(/\d{4}-\d{2}-\d{2}/) || [])[0];
      const wert = (w) => w === null ? "" : v.was.startsWith("zaehler") ? w : w.replace(/(\d)\.(\d)/g, "$1,$2");
      const zeit = !wann ? null : ["kosten", "menge"].includes(v.was) ? monatsname(wann) : datum(wann);
      return h("div", { klasse: "eintrag" + (i ? " trenner" : "") }, h("div", null, [WAS[v.was] || v.was, ART[art], zeit].filter(Boolean).join(", ") + ": " + (v.alt === null ? "" : wert(v.alt) + " → ") + wert(v.neu)),
        h("div", { klasse: "leise" }, `${new Date(v.zeit).toLocaleString("de-DE", { dateStyle: "medium", timeStyle: "short" })} ${WER[v.wer] || v.wer}`));
    })) : h("p", { klasse: "leise" }, "Noch keine Änderungen."));
}
function maleEinstellungen(e) {
  const text = (id, name, wert, mehr = {}) => [h("label", { for: id }, name), h("input", { id, wert, autocomplete: "off", ...mehr })];
  const w = (id) => $(id).value;
  const speichern = h("button", { klasse: "haupt" }, "Speichern");
  const sichere = () => api("einstellungen", "PUT", {
    erinnerung: { aktiv: $("e-aktiv").checked, dienste: w("e-dienste"), adresse: w("e-adresse") },
    mail: { an: w("e-an"), von: w("e-von"), konten: w("e-konten"), signatur: w("e-signatur") } });
  const test = (name, weg, meldung) => {
    const k = h("button", { type: "button", onclick: () => mitSperre(k, async () => { await sichere(); melde(meldung(await api("einstellungen/" + weg, "POST"))); }) }, name);
    return h("div", { klasse: "knoepfe" }, k);
  };
  const signatur = h("textarea", { id: "e-signatur", rows: 5 }); signatur.value = e.mail.signatur;
  return [h("h2", null, "Erinnerung und Mail"),
    h("form", { klasse: "karte", onsubmit: (x) => { x.preventDefault(); mitSperre(speichern, async () => { await sichere(); melde("Gespeichert."); }); } },
      h("label", { klasse: "wahl" }, h("input", { id: "e-aktiv", type: "checkbox", checked: e.erinnerung.aktiv }), "Am 1. und 3. ans Ablesen erinnern"),
      e.ha ? null : h("div", { klasse: "hinweis" }, "Dafür muss Home Assistant in den Container-Einstellungen eingetragen sein."),
      text("e-dienste", "Geräte aus Home Assistant, mit Komma getrennt", e.erinnerung.dienste, { placeholder: "mobile_app_mein_handy", autocapitalize: "none" }),
      text("e-adresse", "Adresse dieser App für den Link", e.erinnerung.adresse || location.origin, { type: "url" }),
      test("Speichern und Testnachricht schicken", "test-nachricht", () => "Testnachricht verschickt."),
      h("div", { klasse: "trenner" }),
      e.postfach ? null : h("div", { klasse: "hinweis" }, "Für Mailentwürfe fehlen Mailserver, Benutzer und Passwort in den Container-Einstellungen."),
      text("e-an", "Mail an", e.mail.an, { type: "email" }), text("e-von", "Absender", e.mail.von, { type: "email" }),
      text("e-konten", "Vertragskonten, mit Komma getrennt", e.mail.konten),
      h("label", { for: "e-signatur" }, "Schluss der Mail"), signatur,
      test("Speichern und Postfach prüfen", "test-postfach", (a) => `Das Postfach ist erreichbar. Entwürfe kommen in „${a.ordner}“.`),
      h("div", { klasse: "knoepfe" }, speichern))];
}
function zeigeBericht(ziel, b) {
  const liste = (titel, eintraege, format) => eintraege.length ? h("details", { klasse: "karte" }, h("summary", null, titel),
    h("div", null, eintraege.map((x) => h("p", null, `${monatsname(x.monat)}, ${ART[x.art]}: Excel ${format(x.excel)}, App ${format(x.app)}`)))) : null;
  fuelle(ziel, h("p", { klasse: "gut" }, `${b.monate} Monate übernommen.`), h("p", null, `Autarkie seit PV-Start: ${prozent(b.autarkie)}`),
    h("p", null, b.verbrauch.length ? `${b.verbrauch.length} abweichende Verbräuche` : "Alle Verbräuche stimmen mit der Excel überein."),
    ...[liste("Abweichende Verbräuche ansehen", b.verbrauch, zahl), h("p", null, b.kosten.length ? `${b.kosten.length} Kosten weichen um mehr als 10 Cent ab. Es gilt der Betrag aus der Excel.` : "Alle nachgerechneten Kosten stimmen."),
      liste("Abweichende Kosten ansehen", b.kosten, euro)]);
}

/* Die App bleibt am Handy oft wochenlang offen: am neuen Tag wieder den aktuellen Monat zeigen */
document.addEventListener("visibilitychange", () => {
  if (document.hidden || bereich !== "erfassen" || !maske || ladetag === heute() || ungespeichert()) return;
  if (stichtag === ersterDesMonats(ladetag)) stichtag = ersterDesMonats(heute());
  lade(zeigeMonat);
});
window.addEventListener("beforeunload", (e) => { if (ungespeichert()) e.preventDefault(); });
wechsle("erfassen");
