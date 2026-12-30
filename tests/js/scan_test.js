// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Tests du scan de fréquences dans la page (scan.js, lot SC5) : `node tests/js/scan_test.js`
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const scan = require(path.join(__dirname, "../../trxstation/gateway/api/static/scan.js"));
const ex = JSON.parse(fs.readFileSync(path.join(__dirname, "../protocol/messages.json"), "utf-8"));

const tests = [];
function test(name, fn) { tests.push([name, fn]); }
const ALL = { spectrum: true, zone: true, exclude: true, template: true };

test("règles de l'application : fréquence, S-mètre, lignes entendues, plages, modèles, sauts, zones", () => {
  assert.strictEqual(scan.freqText(7122000), "7.122.00");
  assert.strictEqual(scan.freqText(27430500), "27.430.50");
  assert.strictEqual(scan.sLabel(null), "");
  assert.strictEqual(scan.sLabel(-12), "S7");
  assert.strictEqual(scan.sLabel(-80), "S0");
  assert.strictEqual(scan.sLabel(10.4), "S9+10");
  const rows = ex.scan_watching.heard.map(scan.heardRow);
  assert.deepStrictEqual(rows.map((r) => [r.text, r.stars, r.fresh]), [["7.122.00  LSB  S7", "★★", true], ["7.160.50  LSB", "", false]]);
  assert.ok(scan.rangeOk(scan.defaults()));
  assert.ok(!scan.rangeOk(Object.assign(scan.defaults(), { lowKhz: 7000 })));
  assert.ok(!scan.rangeOk(Object.assign(scan.defaults(), { lowKhz: 7000, highKhz: 7004 })));
  assert.ok(scan.rangeOk(Object.assign(scan.defaults(), { lowKhz: 7000, highKhz: 7005 })));
  const tpl = ex.hello.scan_templates[0];
  const c = scan.fromTemplate(tpl, scan.defaults());
  assert.deepStrictEqual([c.source, c.lowKhz, c.highKhz, c.modes], ["range", 27500, 27700, ["USB", "LSB"]]);
  assert.deepStrictEqual(scan.toTemplate("  CB DX haut ", c), tpl);
  assert.ok(!("low_hz" in scan.toTemplate("x", Object.assign({}, c, { highKhz: null }))));   // plage incomplète : toute la bande
  assert.ok(scan.excluded(ex.hello.scan_excludes, 27430900, "LSB"));
  assert.ok(!scan.excluded(ex.hello.scan_excludes, 27431000, "LSB"));
  assert.ok(!scan.excluded(ex.hello.scan_excludes, 27430000, "USB"));
  assert.strictEqual(scan.excludeText(ex.hello.scan_excludes[0]), "27.430.00  LSB");
  assert.deepStrictEqual(scan.zones(ex.hello.scan_zones, 27555000).map((z) => z.id), ["dx"]);
  assert.deepStrictEqual(scan.zones(ex.hello.scan_zones, 7100000), []);
  assert.ok(scan.zoneText(ex.hello.scan_zones[0]).includes("27"));
  // choix gardés dans le navigateur : valeur inconnue = défaut
  const back = scan.cleanChoice({ source: "range", stepHz: 777, dwellMs: 2000, hangS: 99, modes: ["FM", "CW"], zone: "<x>", lowKhz: -3 });
  assert.deepStrictEqual([back.source, back.stepHz, back.dwellMs, back.hangS, back.modes, back.zone, back.lowKhz], ["range", 0, 2000, 5, ["FM"], "", null]);
});

test("paramètres de scan_start : mêmes règles que l'application (RigSession.scanStart)", () => {
  const d = scan.defaults();
  assert.deepStrictEqual(scan.startParams(d, ALL, 7100000, []),
    { source: "memories", favorites_only: false, dwell_ms: 1000, hang_s: 5, resume: "resume", spectrum: false });
  // toute la bande sans waterfall du poste : mémoires seulement
  assert.strictEqual(scan.startParams(Object.assign({}, d, { source: "range" }), { spectrum: false }, 7100000, []).source, "memories");
  const g = scan.startParams(Object.assign({}, d, { source: "range", stepHz: 1000, acquireS: 30, presentS: 10, lowKhz: 7050, highKhz: 7100,
                                                    modes: ["LSB"], zone: "dx" }), ALL, 7100000, ex.hello.scan_zones);
  assert.deepStrictEqual(g, { source: "range", favorites_only: false, dwell_ms: 1000, hang_s: 5, resume: "resume", spectrum: true,
                              step_hz: 1000, acquire_s: 30, low_hz: 7050000, high_hz: 7100000, modes: ["LSB"] });
  // quatre modes = pas de filtre ; zone proposée seulement sur sa plage
  const z = scan.startParams(Object.assign({}, d, { source: "range", zone: "dx" }), ALL, 27555000, ex.hello.scan_zones);
  assert.ok(!("modes" in z) && z.zone === "dx");
  assert.ok(!("zone" in scan.startParams(Object.assign({}, d, { zone: "dx" }), ALL, 7100000, ex.hello.scan_zones)));
  assert.ok(!("zone" in scan.startParams(Object.assign({}, d, { zone: "dx" }), Object.assign({}, ALL, { zone: false }), 27555000, ex.hello.scan_zones)));
});

test("vue du message `scan` : bandeau, silence pendant la recherche, présentation, fin (exemples du contrat)", () => {
  assert.strictEqual(scan.view(null, "phone", true), null);
  let v = scan.view(ex.scan, "phone", true);
  assert.ok(v.active && v.mine && v.mute && v.banner.startsWith("SCAN 40m · 7.122.00 · recherche"));
  assert.ok(v.sideband.includes("LSB") && !v.canSkip && !v.presenting);
  assert.strictEqual(scan.view(ex.scan, "phone", false).mute, false);           // « Silence » décoché au lancement
  v = scan.view(ex.scan, "car", true);
  assert.ok(!v.mine && v.banner.startsWith("SCAN de phone"));
  v = scan.view(ex.scan_watching, "phone", true);
  assert.ok(!v.mute && v.banner.includes("veille") && v.banner.includes("0 station"));
  assert.strictEqual(v.heard.length, 2);
  v = scan.view(Object.assign({}, ex.scan_watching, { phase: "listening", hz: 7122000, signal_mode: "LSB", present_left: 7 }), "phone", true);
  assert.ok(v.presenting && v.canSkip && v.presentHz === 7122000 && v.presentMode === "LSB" && v.banner.endsWith("LSB · 7 s"));
  v = scan.view(Object.assign({}, ex.scan_watching, { phase: "acquiring", acquired_s: 4, acquire_s: 20, windows: 2, window_index: 0 }), "phone", true);
  assert.ok(v.mute && v.banner.includes("4/20") && v.banner.endsWith("(1/2)"));
  v = scan.view({ type: "scan", active: false, owner: "phone", phase: "stopped", reason: "ptt", differences: ["AGC"] }, "phone", true);
  assert.ok(!v.active && !v.mute && v.ended.includes("PTT") && v.ended.includes("AGC"));
  v = scan.view({ type: "scan", active: false, owner: "phone", phase: "stopped", reason: "scan_tuner", differences: [] }, "phone", true, (c) => "refus " + c);
  assert.ok(v.ended.includes("refus scan_tuner"));
});

// ---- faux document et faux client pour le montage
function fakeDoc() {
  const all = [];
  function make(tag) {
    const n = { tagName: tag, id: "", children: [], hidden: false, disabled: false, className: "", attrs: {}, listeners: {}, _text: "", value: "",
      get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); },
      set textContent(v) { this._text = String(v); this.children = []; },
      appendChild(c) { this.children.push(c); return c; },
      setAttribute(k, v) { this.attrs[k] = String(v); },
      addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
      fire(t, e) { for (const f of this.listeners[t] || []) f(e || {}); },
      click() { if (!this.disabled) this.fire("click"); } };
    all.push(n);
    return n;
  }
  // caché, ou détaché (ancien élément remplacé par un nouvel affichage)
  const hiddenUp = (n) => { let p = n; while (p) { if (p.hidden) return true; if (p.id) return false; p = all.find((x) => x.children.includes(p)); } return true; };
  const doc = { getElementById: (id) => all.find((n) => n.id === id) || null, createElement: make };
  make("div").id = "scan-banner";
  make("div").id = "scan-box";
  doc.button = (text) => all.find((n) => n.tagName === "button" && n._text === text && !hiddenUp(n))
    || all.find((n) => n.tagName === "button" && n._text.startsWith(text) && !hiddenUp(n));
  doc.shown = (text) => all.some((n) => n._text.includes(text) && !hiddenUp(n));
  doc.box = (id) => doc.getElementById(id);
  return doc;
}

function fakeClient(role) {
  const calls = [];
  const ok = (name) => (...a) => { calls.push([name].concat(a)); return Promise.resolve({ ok: true }); };
  return { calls, connected: true, clientId: "phone", scanOffered: role !== "listener", scanMsg: null, scanNotice: "", scanSilence: true,
    scanZones: ex.hello.scan_zones, scanExcludes: ex.hello.scan_excludes.slice(), scanTemplates: ex.hello.scan_templates, scanHeard: [], scanHeardSince: null,
    state: { ptt: { state: "RX" }, rig: { frequency_hz: 27555000 } },
    isListener: () => role === "listener", scanFeatures: () => (role === "listener" ? {} : ALL), refusalText: (c) => "refus " + c,
    scanStart: ok("scanStart"), scanStop: ok("scanStop"), scanSkip: ok("scanSkip"), scanReturn: ok("scanReturn"),
    scanExclude: ok("scanExclude"), scanUnexclude: ok("scanUnexclude"), scanTemplateSave: ok("scanTemplateSave"),
    scanTemplateDelete: ok("scanTemplateDelete"), qsy: ok("qsy") };
}

function fakeStore() { const m = {}; return { m, get: (k, d) => (k in m ? m[k] : d), set: (k, v) => { m[k] = v; } }; }

test("montage : SCAN, fenêtre des choix, modèle, zone, lancement, choix gardés", () => {
  const doc = fakeDoc(), c = fakeClient("operator"), store = fakeStore();
  const ui = scan.mount(doc, c, store);
  ui.render();
  assert.ok(!doc.box("scan-box").hidden && doc.box("scan-banner").hidden);
  assert.ok(doc.shown("Sautées (1)") && doc.shown("Aucune station présentée"));
  doc.button("SCAN").click();
  assert.ok(doc.shown("Que balayer ?") && doc.shown("Zone DX"));
  doc.button("CB DX haut").click();                                               // modèle chargé : guidé, plage, modes
  assert.ok(doc.button("Mettre à jour") && doc.button("Enregistrer sous"));
  doc.button("Lancer le scan").click();
  const [name, params, silence] = c.calls.at(-1);
  assert.strictEqual(name, "scanStart");
  assert.deepStrictEqual([params.source, params.low_hz, params.high_hz, params.modes, silence], ["range", 27500000, 27700000, ["USB", "LSB"], true]);
  assert.ok(!("zone" in params));                                                 // plage du modèle : pas de zone
  assert.strictEqual(JSON.parse(store.m["trx.scan.choice"]).lowKhz, 27500);
  assert.ok(!doc.shown("Que balayer ?"));                                         // fenêtre refermée
  // pendant l'émission : SCAN grisé
  c.state.ptt = { state: "TX" }; ui.render();
  assert.ok(doc.box("scan-box").children[0].children.find((n) => n._text === "SCAN").disabled);
});

test("montage : modèles « Enregistrer sous » et « Supprimer » avec confirmation", () => {
  const doc = fakeDoc(), c = fakeClient("operator");
  const ui = scan.mount(doc, c, fakeStore());
  ui.render();
  doc.button("SCAN").click();
  doc.button("CB DX haut").click();
  doc.button("Enregistrer sous").click();
  const input = (() => { const all = []; (function walk(n) { all.push(n); n.children.forEach(walk); })(doc.box("scan-box")); return all.find((n) => n.tagName === "input" && n.type === "text"); })();
  input.value = "Mon modèle";
  doc.button("Enregistrer").click();
  assert.deepStrictEqual([c.calls.at(-1)[0], c.calls.at(-1)[1].name, c.calls.at(-1)[2]], ["scanTemplateSave", "Mon modèle", false]);
  doc.button("Mettre à jour").click();
  assert.deepStrictEqual([c.calls.at(-1)[1].name, c.calls.at(-1)[2]], ["Mon modèle", true]);
  doc.button("Supprimer").click();
  assert.ok(doc.shown("Il disparaît pour tous"));
  const n = c.calls.length;
  doc.button("Annuler").click();
  assert.strictEqual(c.calls.length, n);
  doc.button("Supprimer").click();
  const dels = []; (function walk(x) { if (x.tagName === "button" && x._text === "Supprimer" && x.className === "danger") dels.push(x); x.children.forEach(walk); })(doc.box("scan-box"));
  dels[0].click();
  assert.deepStrictEqual(c.calls.at(-1), ["scanTemplateDelete", "Mon modèle"]);
});

test("bandeau : présentation (Exclure, Passer, Rester), fin avec « Retour », refus, sauts et stations entendues", () => {
  const doc = fakeDoc(), c = fakeClient("operator");
  const ui = scan.mount(doc, c, fakeStore());
  c.scanMsg = Object.assign({}, ex.scan_watching, { phase: "listening", hz: 7122000, signal_mode: "LSB", present_left: 7 });
  ui.render();
  assert.ok(!doc.box("scan-banner").hidden && doc.shown("SCAN 40m"));
  doc.button("Exclure").click();
  assert.deepStrictEqual(c.calls.at(-1), ["scanExclude", 7122000, "LSB", true]);
  doc.button("Passer").click();
  assert.deepStrictEqual(c.calls.at(-1), ["scanSkip"]);
  doc.button("Rester").click();
  assert.deepStrictEqual(c.calls.at(-1), ["scanStop"]);
  // fin du scan : texte, « Retour », croix
  c.scanMsg = { type: "scan", active: false, owner: "phone", phase: "stopped", reason: "user", differences: [] };
  ui.render();
  assert.ok(doc.shown("Scan arrêté : arrêt demandé"));
  doc.button("Retour").click();
  assert.deepStrictEqual(c.calls.at(-1), ["scanReturn"]);
  assert.ok(doc.box("scan-banner").hidden);
  // refus du lancement : avis
  c.scanNotice = "Scan refusé : refus scan_tuner"; ui.render();
  assert.ok(doc.shown("Scan refusé"));
  c.scanNotice = "";
  // stations entendues : clic = QSY, Exclure = saut ; une station sautée n'apparaît plus
  c.scanHeard = ex.scan_watching.heard; c.scanHeardSince = Date.now() - 3 * 60000; ui.render();
  assert.ok(doc.shown("Liste commencée il y a 3 min"));
  doc.button("7.122.00  LSB  S7").click();
  assert.deepStrictEqual(c.calls.at(-1), ["qsy", 7122000, "LSB"]);
  c.scanExcludes.push({ hz: 7122000, mode: "LSB" }); ui.render();
  assert.ok(!doc.shown("7.122.00  LSB  S7") && doc.shown("7.160.50  LSB"));
  // liste des sauts : ✕ = retirer
  doc.button("Sautées (2)").click();
  assert.ok(doc.shown("27.430.00  LSB"));
  doc.button("✕").click();
  assert.deepStrictEqual(c.calls.at(-1), ["scanUnexclude", 27430000, "LSB"]);
});

test("visiteur : bandeau sans aucun bouton, pas de partie Scan", () => {
  const doc = fakeDoc(), c = fakeClient("listener");
  const ui = scan.mount(doc, c, fakeStore());
  c.scanMsg = Object.assign({}, ex.scan_watching, { phase: "listening", hz: 7122000, signal_mode: "LSB" });
  ui.render();
  assert.ok(doc.shown("SCAN 40m"));
  for (const b of ["Exclure", "Passer", "Rester", "Arrêter", "SCAN"]) assert.strictEqual(doc.button(b), undefined, b);
  assert.ok(doc.box("scan-box").hidden);
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); console.log("ok  " + name); }
    catch (e) { failed++; console.log("ÉCHEC  " + name + "\n" + (e && e.stack)); }
  }
  if (failed) { console.log(failed + " échec(s)"); process.exit(1); }
})();
