// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Tests du modèle B de la page (modelb.js, lot F2) : `node tests/js/modelb_test.js`
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const STATIC = path.join(__dirname, "../../trxstation/gateway/api/static");
const mb = require(path.join(STATIC, "modelb.js"));
const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf-8");

const tests = [];
function test(name, fn) { tests.push([name, fn]); }

test("choix : automatique = B sur un ordinateur d'au moins 1400 × 860, sinon A", () => {
  const big = { width: 1920, height: 1080, coarse: false };
  assert.equal(mb.chooseModel("auto", big), "b");
  assert.equal(mb.chooseModel("auto", { width: 1440, height: 900 }), "b");
  assert.equal(mb.chooseModel("auto", { width: 1399, height: 900 }), "a");
  assert.equal(mb.chooseModel("auto", { width: 1920, height: 859 }), "a");
  assert.equal(mb.chooseModel("auto", { width: 2560, height: 1600, coarse: true }), "a");          // tablette tactile : A
  assert.equal(mb.chooseModel("n'importe quoi", big), "b");                                       // valeur inconnue = automatique
});

test("choix : celui de l'opérateur l'emporte, le designer l'emporte sur tout", () => {
  assert.equal(mb.chooseModel("b", { width: 800, height: 600, coarse: true }), "b");
  assert.equal(mb.chooseModel("a", { width: 2560, height: 1600 }), "a");
  assert.equal(mb.chooseModel("b", { width: 2560, height: 1600, custom: true }), "a");
  assert.equal(mb.chooseModel("auto", { width: 2560, height: 1600, custom: true }), "a");
});

test("choix : un changement automatique attend la fin de l'émission ; un choix de l'opérateur s'applique", () => {
  assert.equal(mb.chooseModel("auto", { width: 1000, height: 700, current: "b", transmitting: true }), "b");
  assert.equal(mb.chooseModel("auto", { width: 1000, height: 700, current: "b", transmitting: false }), "a");
  assert.equal(mb.chooseModel("auto", { width: 1920, height: 1080, current: "a", transmitting: true }), "a");
  assert.equal(mb.chooseModel("a", { width: 1920, height: 1080, current: "b", transmitting: true }), "a");
});

test("placement : jamais un élément de l'émission ; chaque élément et chaque zone existent dans la page", () => {
  const ids = new Set([...html.matchAll(/\sid="([^"]+)"/g)].map((m) => m[1]));
  const moved = mb.MOVES.map(([id]) => id);
  assert.equal(new Set(moved).size, moved.length, "un élément déplacé deux fois");
  for (const id of mb.LOCKED) assert.ok(!moved.includes(id), id + " ne doit jamais être déplacé");
  for (const [id, zone] of mb.MOVES) { assert.ok(ids.has(id), id); assert.ok(ids.has(zone), zone); }
  for (const id of moved) {                                                        // rien de la colonne de gauche,
    if (id === "rc-dock") continue;                // sauf le lien « Ouvrir la console », dans la barre du haut (étape 535)
    const at = html.indexOf(`id="${id}"`);
    assert.ok(!(at > html.indexOf('<header id="top">') && at < html.indexOf("</header>")), id + " est dans #top");
  }
});

// petit DOM : parentNode, nextSibling, appendChild, insertBefore (comme un navigateur)
class Node_ {
  constructor(id) { this.id = id; this.children = []; this.parentNode = null; }
  get nextSibling() { const p = this.parentNode; if (!p) return null; const i = p.children.indexOf(this); return p.children[i + 1] || null; }
  _detach() { if (this.parentNode) this.parentNode.children.splice(this.parentNode.children.indexOf(this), 1); this.parentNode = null; }
  appendChild(n) { n._detach(); n.parentNode = this; this.children.push(n); return n; }
  insertBefore(n, ref) { if (!ref) return this.appendChild(n); n._detach(); n.parentNode = this; this.children.splice(this.children.indexOf(ref), 0, n); return n; }
}

test("placement : aller au modèle B puis revenir remet chaque élément exactement à sa place", () => {
  const nodes = new Map(), make = (id, parent) => { const n = new Node_(id); nodes.set(id, n); if (parent) parent.appendChild(n); return n; };
  const app = make("app"), bottom = make("bottom", app), zones = make("zones", app);
  for (const [, zone] of mb.MOVES) if (!nodes.has(zone)) make(zone, zones);
  make("sec-tune", bottom);
  for (const [id] of mb.MOVES) if (!nodes.has(id)) make(id, bottom);               // tous côte à côte : le cas difficile
  make("sec-swr", bottom);
  const before = bottom.children.map((n) => n.id);
  const doc = { getElementById: (id) => nodes.get(id) || null };
  const placement = new mb.Placement(doc);
  assert.equal(placement.apply(true), true);
  assert.deepEqual(bottom.children.map((n) => n.id), ["sec-tune", "sec-swr"]);
  assert.deepEqual(nodes.get("mb-right-lists").children.map((n) => n.id), ["sec-memories", "sec-friends", "sec-monitoring"]);
  assert.equal(nodes.get("hf-dock").parentNode.id, "mb-scope");
  assert.equal(placement.apply(true), false);                                      // déjà en place : rien ne bouge
  assert.equal(placement.apply(false), true);
  assert.deepEqual(bottom.children.map((n) => n.id), before);
  assert.equal(placement.apply(false), false);
});

test("placement : une fonction absente de la page n'empêche rien", () => {
  const app = new Node_("app"), zone = new Node_("mb-right-lists"); app.appendChild(zone);
  const mem = new Node_("sec-memories"); app.appendChild(mem);
  const placement = new mb.Placement({ getElementById: (id) => ({ "mb-right-lists": zone, "sec-memories": mem })[id] || null });
  placement.apply(true); assert.equal(mem.parentNode, zone);
  placement.apply(false); assert.equal(mem.parentNode, app);
});

test("onglets : ordre validé, rubriques existantes, outils qui émettent marqués", () => {
  assert.deepEqual(mb.TABS.map((t) => t.key), ["sdr", "swr", "journal", "cluster", "voice", "replay", "diffusion", "freedv", "selcall", "sstv", "ft8"]);
  assert.deepEqual(mb.TABS.filter((t) => t.emits).map((t) => t.key), ["swr", "replay", "selcall", "sstv", "ft8"]);
  for (const t of mb.TABS) assert.ok(html.includes(`<details id="${t.section}"`), t.section);
  const moved = new Set(mb.MOVES.map(([id]) => id));
  for (const t of mb.TABS) assert.ok(!moved.has(t.section), t.section + " reste au centre bas");
});

test("onglet affiché : demandé s'il existe, sinon le premier, sinon aucun", () => {
  assert.equal(mb.pickTab("journal", ["sdr", "journal"]), "journal");
  assert.equal(mb.pickTab("ft8", ["sdr", "journal"]), "sdr");
  assert.equal(mb.pickTab("sdr", []), null);
});

test("fonctions masquables : jamais l'émission, les alertes ni les réglages ; liste mémorisée nettoyée", () => {
  for (const id of ["sec-connect", "sec-display", "sec-bug", "sec-diag", "top", "ptt", "stop", "blk-armed", "sec-audio"]) {
    assert.ok(!mb.MASKABLE.includes(id), id);
  }
  for (const id of mb.MASKABLE) assert.ok(html.includes(`<details id="${id}"`), id);
  assert.deepEqual(mb.cleanMasked('["sec-swr","sec-connect","sec-swr","n importe quoi"]'), ["sec-swr"]);
  assert.deepEqual(mb.cleanMasked("pas du json"), []);
  assert.deepEqual(mb.cleanMasked('{"a":1}'), []);
  assert.deepEqual(mb.cleanMasked(null), []);
});

test("très grand écran : deux onglets côte à côte au-delà de 2200 px, jamais deux fois le même", () => {
  assert.equal(mb.tabCount(1920), 1);
  assert.equal(mb.tabCount(mb.WIDE_WIDTH), 2);
  assert.equal(mb.tabCount(undefined), 1);
  const all = ["sdr", "swr", "journal"];
  assert.deepEqual(mb.pickTabs("journal", "sdr", all, 1), ["journal"]);
  assert.deepEqual(mb.pickTabs("journal", "sdr", all, 2), ["journal", "sdr"]);
  assert.deepEqual(mb.pickTabs("journal", "journal", all, 2), ["journal", "sdr"]);      // précédent = le même : le suivant
  assert.deepEqual(mb.pickTabs("journal", "ft8", all, 2), ["journal", "sdr"]);          // précédent absent
  assert.deepEqual(mb.pickTabs("sdr", "", ["sdr"], 2), ["sdr"]);                        // un seul disponible
  assert.deepEqual(mb.pickTabs("sdr", "", [], 2), []);
  // clic : déjà affiché = rien ne bouge ; sinon il remplace le plus ancien
  assert.deepEqual(mb.chooseTab("swr", ["journal", "sdr"]), ["swr", "journal"]);
  assert.deepEqual(mb.chooseTab("sdr", ["journal", "sdr"]), ["journal", "sdr"]);
  assert.deepEqual(mb.chooseTab("swr", ["sdr"]), ["swr", "sdr"]);
  assert.deepEqual(mb.chooseTab("swr", []), ["swr", null]);
});

test("waterfall du SDR : une ligne par pixel affiché, entre 200 (modèle A) et 800", () => {
  assert.equal(mb.sdrRows(192), 200);
  assert.equal(mb.sdrRows(488.4), 488);
  assert.equal(mb.sdrRows(3000), 800);
  assert.equal(mb.sdrRows(0), 200);
  assert.equal(mb.sdrRows(NaN), 200);
});

test("groupes titrés de la colonne de gauche : Réception puis Émission, PTT et STOP dans le groupe Émission, rien déplacé", () => {
  const css = fs.readFileSync(path.join(STATIC, "client.css"), "utf-8");
  const top = html.slice(html.indexOf('<header id="top">'), html.indexOf("</header>"));
  for (const id of ["mb-group-rx", "mb-group-tx"]) assert.ok(top.includes(`id="${id}"`), id);
  assert.ok(/#app:not\(\[data-model="b"\]\) \.mb-group \{ display: none; \}/.test(css));   // modèle A inchangé
  const order = (sel) => {
    const m = css.match(new RegExp(sel.replace(/[.#*]/g, (c) => "\\" + c) + " \\{ order: (\\d+);"));
    assert.ok(m, sel); return Number(m[1]);
  };
  const rx = order("#top > #mb-group-rx"), tx = order("#top > #mb-group-tx");
  assert.ok(rx < order("#top > #blk-smeter") && order("#top > #blk-smeter") < tx);
  for (const sel of ["#top > #txzone", "#top > .pttrow", "#top > .statusline"]) assert.ok(order(sel) > tx, sel);
  assert.ok(order("#top > .statusline") < order("#top > *"));                       // le reste (alertes) après
  for (const id of ["mb-group-rx", "mb-group-tx"]) assert.ok(!mb.MOVES.some(([el]) => el === id), id);
  // clarifieur : XIT (ΔTX) dans le groupe Émission, RIT (sans repère tx) reste en Réception
  assert.ok(/> #blk-clar\[data-clar="tx"\] \{ order: 24; \}/.test(css));
  assert.ok(!/#blk-clar\[data-clar="rx"\]/.test(css));
});

test("étape 535 : Déconnecter n'est plus dans la barre (appui long sur STOP), console en haut, signal d'essai sous la diffusion", () => {
  const where = new Map(mb.MOVES);
  assert.ok(!where.has("disconnect"));
  assert.equal(where.get("rc-dock"), "mb-bar-actions");
  assert.equal(where.get("sec-testsig"), "dif-extra");
  assert.ok(html.indexOf('id="dif-extra"') > html.indexOf('<details id="sec-diffusion"') && html.indexOf('id="dif-extra"') < html.indexOf('<details id="sec-audio"'));
  for (const id of ["dif-form", "dif-stop-row"]) assert.equal(where.get(id), "dif-col-a", id);
  for (const id of ["dif-page-row", "dif-capture-row", "dif-user-row", "dif-intro"]) assert.equal(where.get(id), "dif-col-b", id);
});

test("étape 535 : colonne de droite en onglets, SDR choisi de lui-même quand on vient d'afficher son onglet", () => {
  assert.deepEqual(mb.RIGHT_TABS.map((r) => r.key), ["memories", "friends", "monitoring", "sdr"]);
  for (const r of mb.RIGHT_TABS) if (r.section) assert.ok(html.includes(`<details id="${r.section}"`), r.section);
  assert.equal(mb.pickRightTab("friends", ["memories", "friends", "sdr"], false), "friends");
  assert.equal(mb.pickRightTab("friends", ["memories", "friends", "sdr"], true), "sdr");
  assert.equal(mb.pickRightTab("friends", ["memories", "friends"], true), "friends");   // SDR non offert
  assert.equal(mb.pickRightTab("sdr", ["memories"], false), "memories");
  assert.equal(mb.pickRightTab("memories", [], false), null);
});

test("étape 535 : zoom de la page (valeurs fermées) et séparateur spectre / onglets", () => {
  assert.equal(mb.cleanZoom("150"), 150); assert.equal(mb.cleanZoom(100), 100);
  assert.equal(mb.cleanZoom("33"), 100); assert.equal(mb.cleanZoom("abc"), 100); assert.equal(mb.cleanZoom(null), 100);
  assert.ok(mb.ZOOMS.includes(100) && Math.min(...mb.ZOOMS) >= 50 && Math.max(...mb.ZOOMS) <= 200);
  assert.equal(mb.splitPx(0.5, 1000), 500);
  assert.equal(mb.splitPx(0.05, 1000), mb.SPLIT_MIN);                               // chaque zone garde sa hauteur minimale
  assert.equal(mb.splitPx(0.98, 1000), 1000 - mb.SPLIT_MIN);
  assert.equal(mb.splitPx("", 1000), null); assert.equal(mb.splitPx(0.5, NaN), null); assert.equal(mb.splitPx(0.5, 200), null);
  assert.equal(mb.splitPx(1, 1000), null);
});

test("étape 535 : fréquence sur une ligne, cadenas de l'émission, roger bip et fenêtre du STOP maintenu (client.css)", () => {
  const css = fs.readFileSync(path.join(STATIC, "client.css"), "utf-8");
  assert.ok(/#app\[data-model="b"\] #freqrow \{ container-type: inline-size;/.test(css));
  assert.ok(/#app\[data-model="b"\] #freqrow \.freq \{ white-space: nowrap;/.test(css));
  assert.ok(/#armed:checked \+ \.lock \{ color: var\(--succes\); \}/.test(css));
  assert.ok(/#app:not\(\[data-model="b"\]\) #blk-armed \.lock \{ display: none; \}/.test(css));   // modèle A : la case habituelle
  assert.ok(/#app:not\(\[data-model="b"\]\) #roger-direct \{ display: none; \}/.test(css));
  assert.ok(/#stophold-dialog \{ align-items: center; \}/.test(css));
  // la case reste la commande : elle est toujours dans le libellé, avant le cadenas
  assert.ok(/<label id="blk-armed"[^>]*><input id="armed" type="checkbox" disabled> <span class="lock"/.test(html));
  // le bouton roger bip suit EQ (même groupe Émission)
  assert.ok(html.indexOf('id="roger-direct"') > html.indexOf('id="voice-direct"') && html.indexOf('id="roger-direct"') < html.indexOf('id="st-direct"'));
});

test("étape 536 : fenêtres détachées, rien de ce qui émet ne part dans une autre fenêtre", () => {
  const tabs = new Map(mb.TABS.map((t) => [t.key, t]));
  assert.ok(mb.DETACHABLE.length >= 1);
  for (const d of mb.DETACHABLE) {
    if (d.set) assert.ok(mb.settingsSections().includes(d.items[0]) && d.items.length === 1, d.key);   // étape 539 : panneau Réglages
    else { assert.ok(tabs.has(d.tab), d.key); assert.ok(!tabs.get(d.tab).emits, d.key + " : un outil qui émet ne se détache pas"); }
    for (const id of d.items) {
      assert.ok(!mb.LOCKED.includes(id), id);
      assert.ok(new RegExp(`\\sid="${id}"`).test(html), id + " existe dans la page");
      const at = html.indexOf(`id="${id}"`);
      assert.ok(!(at > html.indexOf('<header id="top">') && at < html.indexOf("</header>")), id + " est dans #top");
    }
  }
  assert.deepEqual(mb.DETACHABLE.find((d) => d.key === "sdr").items, ["sec-sdr", "sdr-controls"]);
  assert.deepEqual(mb.DETACHABLE.find((d) => d.key === "cluster").items, ["sec-cluster"]);           // étape 537
  assert.deepEqual(mb.DETACHABLE.map((d) => d.key), ["sdr", "cluster", "journal", "net", "cattrace"]);   // étape 539
});

test("étape 537 : la fenêtre détachée se ferme d'elle-même quand la page s'en va (detach-guard.js, servi par la station)", () => {
  const guard = fs.readFileSync(path.join(STATIC, "detach-guard.js"), "utf-8");
  assert.ok(guard.includes("window.opener.__orxDetachToken === token") && guard.includes("window.close()"));
  const ui = fs.readFileSync(path.join(STATIC, "ui.js"), "utf-8");
  assert.ok(ui.includes("data-orx-token") && fs.readFileSync(path.join(STATIC, "detache.html"), "utf-8").includes('src="detach-guard.js"'));   // étape 539 : chargé par detache.html
  const server = fs.readFileSync(path.join(STATIC, "..", "server.py"), "utf-8");
  assert.ok(server.includes('"/detach-guard.js": ("detach-guard.js", "text/javascript")'));
});

test("étape 536 : taille et position retenues de la fenêtre détachée", () => {
  assert.deepEqual(mb.cleanGeom(""), { w: 1200, h: 800 });
  assert.deepEqual(mb.cleanGeom("{abîmé"), { w: 1200, h: 800 });
  assert.deepEqual(mb.cleanGeom('{"w":1600,"h":900,"x":1920,"y":0}'), { w: 1600, h: 900, x: 1920, y: 0 });
  assert.deepEqual(mb.cleanGeom({ w: 50, h: 99999, x: 10 }), { w: 1200, h: 800 });        // hors bornes, position incomplète
  assert.equal(mb.detachFeatures(""), "popup=yes,width=1200,height=800");
  assert.equal(mb.detachFeatures('{"w":1600,"h":900,"x":-1600,"y":40}'), "popup=yes,width=1600,height=900,left=-1600,top=40");
});

test("étape 538 : boutons à appuis successifs (FIL, largeur, antenne, lignes/s du SDR)", () => {
  assert.equal(mb.cycleNext([1800, 2400, 2700, 3000], 2400), "2700");
  assert.equal(mb.cycleNext([1800, 2400, 2700, 3000], 3000), "1800");          // après la dernière : la première
  assert.equal(mb.cycleNext(["A", "B"], "A"), "B");
  assert.equal(mb.cycleNext(["A", "B"], "Z"), "A");                            // valeur inconnue : la première
  assert.equal(mb.cycleNext([], "A"), null);
  assert.equal(mb.cycleNext(undefined, 8), null);
});

test("étape 538 : SDR comme le TRX, Audio TX encadré, filets plus lumineux (modèle B seulement)", () => {
  for (const id of ["sdrb-freq", "sdrb-modes", "sdrb-fil", "sdrb-center", "sdrb-zoom", "sdrb-fs", "sdrb-ant", "sdrb-rate", "kp-target"]) {
    assert.ok(new RegExp(`\\sid="${id}"`).test(html), id + " existe dans la page");
  }
  // les commandes du modèle B sont dans les réglages du SDR (qui se détachent avec lui), jamais dans #top
  const controls = html.indexOf('id="sdr-controls"'), end = html.indexOf('id="sdr-range"');
  for (const id of ["sdrb-freq", "sdrb-center", "sdrb-rate"]) {
    const at = html.indexOf(`id="${id}"`);
    assert.ok(at > controls && at < end, id + " est dans #sdr-controls");
  }
  for (const cls of ["voice-cuts", "voice-fx voice-fx-chorus", "voice-fx voice-fx-reverb", "voice-fx voice-fx-monitor"]) {
    assert.ok(html.includes(`class="${cls}"`), cls);
  }
  const css = fs.readFileSync(path.join(STATIC, "client.css"), "utf-8");
  assert.ok(css.includes('#app:not([data-model="b"]) .sdrb { display: none; }'));
  assert.ok(/#app\[data-model="b"\] \{ --ligne: color-mix\(/.test(css));
  assert.ok(!/^\.sdr-line \{ display: inline-flex/m.test(css), "la règle du bouton #sdr-line ne touche plus les lignes de réglages");
  const ui = fs.readFileSync(path.join(STATIC, "ui.js"), "utf-8");
  assert.ok(ui.includes('sdrbEntry("sdrb-freq"') && ui.includes('sdrbEntry("sdrb-center"'));
});

test("étape 539 : Réglages en onglets, grandes fenêtres, adresse de la station dans la fenêtre détachée", () => {
  assert.deepEqual(mb.settingsSections("mb-set-help"), ["sec-net", "sec-diag", "sec-cattrace", "sec-bug"]);
  for (const g of mb.SETTINGS_GROUPS) assert.ok(new RegExp(`\\sid="${g.zone}"`).test(html), g.zone);
  assert.equal(mb.settingsSections().length, mb.SETTINGS_GROUPS.reduce((n, g) => n + mb.settingsSections(g.zone).length, 0));
  assert.ok(html.includes('id="mb-set-tabs"'));
  assert.deepEqual(mb.cleanGeom("", { w: 1500, h: 950 }), { w: 1500, h: 950 });
  assert.equal(mb.detachFeatures("", mb.DETACHABLE.find((d) => d.key === "cattrace").size), "popup=yes,width=1600,height=1000");
  const page = fs.readFileSync(path.join(STATIC, "detache.html"), "utf-8");
  assert.ok(page.includes('<script src="detach-guard.js"></script>') && !/<script>/.test(page), "aucun script en ligne (CSP)");
  const server = fs.readFileSync(path.join(STATIC, "..", "server.py"), "utf-8");
  assert.ok(server.includes('"/detache.html": ("detache.html", "text/html")'));
  const ui = fs.readFileSync(path.join(STATIC, "ui.js"), "utf-8");
  assert.ok(ui.includes('new URL("detache.html", window.location.href)') && !ui.includes("d.open(); d.write"));
});

test("étape 540 : filtres 3,5 et 4 kHz du SDR en BLU, pas de fréquence à la taille des boutons du spectre HF", () => {
  const sdr = require(path.join(STATIC, "sdr.js"));
  for (const m of ["USB", "LSB"]) assert.deepEqual(sdr.WIDTHS[m], [1800, 2400, 2700, 3000, 3500, 4000], m);
  assert.equal(mb.cycleNext(sdr.ZOOMS, 16), "32");                                // vue : cran suivant (vrai zoom, étape 542)
  assert.equal(mb.cycleNext(sdr.ZOOMS, 64), "1");                                 // puis retour à toute la largeur
  const css = fs.readFileSync(path.join(STATIC, "client.css"), "utf-8");
  assert.ok(css.includes('.freq-steps select { height: 1.95rem; min-height: 1.95rem;'));
});

test("étape 541 : un toucher (pas un double clic) ouvre le pavé des fréquences du SDR (tablette)", () => {
  const ui = fs.readFileSync(path.join(STATIC, "ui.js"), "utf-8");
  assert.ok(ui.includes('$(id).addEventListener("click", open);') && !ui.includes('addEventListener("dblclick", open)'));
});

test("étape 543 : filet jaune de 1 px (sans ombre intérieure) sur les boutons allumés et l'onglet actif", () => {
  const css = fs.readFileSync(path.join(STATIC, "client.css"), "utf-8");
  assert.ok(!css.includes("inset 0 0 0 1px var(--favori)") && !css.includes("inset 0 2px 0 var(--favori)"));
});

test("étape 545 : volume général à gauche du SQL (modèle B seulement), fréquences du waterfall du SDR au kHz", () => {
  const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf-8");
  const css = fs.readFileSync(path.join(STATIC, "client.css"), "utf-8");
  const ui = fs.readFileSync(path.join(STATIC, "ui.js"), "utf-8");
  assert.ok(html.indexOf('id="blk-mvol"') > 0 && html.indexOf('id="blk-mvol"') < html.indexOf('id="blk-sql"'));
  assert.ok(css.includes('#app:not([data-model="b"]) #blk-mvol, #app:not([data-model="b"]) .mb-break { display: none; }'));
  assert.ok(ui.includes("masterLevel()") && ui.includes('getAttribute("data-model") !== "b") return 1'));
  assert.equal((ui.match(/sdrx\.snapKHz\(sdrx\.freqAt\(/g) || []).length, 2);
});

test("étape 546 : Volume et SQL sur une ligne sans valeur, NB après FIL, « Écouter le SDR », onglets, pavé au centre", () => {
  const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf-8");
  const css = fs.readFileSync(path.join(STATIC, "client.css"), "utf-8");
  const ui = fs.readFileSync(path.join(STATIC, "ui.js"), "utf-8");
  assert.ok(css.includes('#app[data-model="b"] :is(#mvol-text, #squelch-text) { display: none; }'));
  assert.ok(html.indexOf('id="sdrb-nb"') > html.indexOf('id="sdrb-fil"') && html.indexOf('id="sdrb-nb"') < html.indexOf('id="sdr-listen"'));
  assert.ok(ui.includes('for (const id of ["sdr-nb", "sdrb-nb"])') && ui.includes('classList.toggle("listening", listening)'));
  assert.ok(css.includes('#app[data-model="b"] .mb-tab, .mbd-bar .mb-tab { font-size: .8rem;'));
  assert.ok(css.includes('body:has(#app[data-model="b"]) #keypad, body:has(.mbd-body) #keypad { align-items: center; }'));
  const fr = JSON.parse(fs.readFileSync(path.join(STATIC, "..", "..", "..", "i18n", "page.fr.json"), "utf-8"));
  assert.equal(fr["modelb.alt.ui.sdr_listen"], "🔈 Écouter le SDR");
});

test("étape 547 : bouton plein écran à droite du zoom, masqué sans plein écran", () => {
  const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf-8");
  const ui = fs.readFileSync(path.join(STATIC, "ui.js"), "utf-8");
  assert.ok(html.indexOf('id="mb-fullscreen"') > html.indexOf('id="mb-zoom"') && /id="mb-fullscreen"[^>]* hidden/.test(html));
  assert.ok(ui.includes('$("mb-fullscreen").hidden = !enabled;') && ui.includes('        d.addEventListener("fullscreenchange", show);'));
});

test("heure UTC de la barre du haut", () => {
  assert.equal(mb.utcClock(new Date(Date.UTC(2026, 11, 15, 7, 5))), "07:05 UTC");
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); console.log("OK    " + name); } catch (err) { failed++; console.log("ECHEC " + name + "\n      " + err.stack); }
  }
  console.log(`${tests.length - failed}/${tests.length} tests du modèle B réussis`);
  process.exit(failed ? 1 : 0);
})();
