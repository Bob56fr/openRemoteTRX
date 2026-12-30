// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Tests de l'étalonnage de l'émission numérique dans la page (digitalcal.js, lot N4a) : `node tests/js/digitalcal_test.js`
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const dc = require(path.join(__dirname, "../../trxstation/gateway/api/static/digitalcal.js"));
const ex = JSON.parse(fs.readFileSync(path.join(__dirname, "../protocol/messages.json"), "utf-8"));

const tests = [];
function test(name, fn) { tests.push([name, fn]); }
const refusal = (c, d) => "refus " + c + (d ? " : " + d : "");

test("exemples du contrat : état, progression, contrôle accepté et refusé, niveau du poste écrit", () => {
  const cal = dc.calState(ex.hello_digital_calibration.digital.calibration);
  assert.strictEqual(cal.state, "ok"); assert.strictEqual(cal.levelDbfs, -16);
  assert.ok(dc.statusText(cal).includes("2026-12-29 10:15") && dc.statusText(cal).includes("-16"));
  const ramp = dc.progress(ex.digital_calibration[0]);
  assert.ok(dc.running(ramp)); assert.strictEqual(ramp.steps.length, 2); assert.strictEqual(ramp.maxPowerW, 100);
  assert.ok(dc.stateText(ramp, refusal).includes("-29"));
  const done = dc.progress(ex.digital_calibration[1]);
  assert.ok(dc.finished(done) && done.ok);
  assert.ok(dc.stateText(done, refusal).includes("-16") && dc.stateText(done, refusal).includes("-13"));
  const ok = dc.check(ex.digital_check_result, Date.UTC(2026, 11, 30, 10, 0, 0));
  assert.ok(ok.ok); assert.strictEqual(ok.warnings.length, 1);
  assert.ok(dc.checkText(ok, refusal).includes("-14"));
  assert.ok(dc.checkedAtText(ok).length > 0);
  const bad = dc.check(ex.digital_check_refused, 1);
  assert.strictEqual(bad.changed[0].role, "mod_level");
  assert.strictEqual(dc.changedText(bad.changed[0]), "USB MOD Level : 60 % au lieu de 50 %");
  assert.ok(dc.checkText(bad, refusal).includes("remets"));
  const set = dc.modLevelSet(ex.digital_mod_level_set_result);
  assert.ok(set.ok && set.changed && set.recalibrate);
  assert.ok(dc.modLevelSetText(set, "USB MOD Level", refusal).includes("45"));
  const no = dc.modLevelSet(ex.digital_mod_level_set_refused);
  assert.strictEqual(dc.modLevelSetText(no, "USB MOD Level", refusal), "refus digital_mod_level_manual : MENU > SET > Connectors > USB MOD Level");
});

test("raisons, avis, puissance, barres ; bouton « Mettre … à 50 % » seulement si le niveau est en cause", () => {
  assert.ok(dc.stateText(dc.progress({ state: "cut", reason: "cut" }), refusal).includes("rien n'est enregistré"));
  assert.ok(dc.stateText(dc.progress({ state: "failed", reason: "cal_settings_unknown", detail: "COMP" }), refusal).includes("COMP"));
  assert.strictEqual(dc.stateText(dc.progress({ state: "failed", reason: "out_of_band", detail: "x" }), refusal), "refus out_of_band : x");
  const high = dc.progress({ state: "done", result: { ok: true, advice: "mod_level_high" }, mod_level: { label: "USB MOD Level", pct: 83 },
                             mod_level_path: "MENU > SET", mod_level_advised: 50 });
  assert.ok(dc.adviceText(high).includes("MENU > SET") && dc.adviceText(high).includes("50 %"));
  assert.strictEqual(dc.modLevelText(high), "USB MOD Level relevé : 83 %.");
  assert.ok(dc.powerText(50, 100).includes("50 W")); assert.ok(!dc.powerText(50, 0).includes("W)"));
  const b = dc.bars({ steps: [{ dbfs: -30, po: 0.5, alc: 0 }, { dbfs: -1, po: 2, alc: 0.4 }] });
  assert.deepStrictEqual(b, [{ index: 0, po: 50, alc: null }, { index: 29, po: 100, alc: 40 }]);
  const info = { label: "USB MOD Level", advised_pct: 50, writable: true };
  assert.strictEqual(dc.offerModLevel(info, true, dc.calState({ state: "ok" }), null, null), false);
  assert.strictEqual(dc.offerModLevel(info, true, null, high, null), true);
  assert.strictEqual(dc.offerModLevel(info, true, null, null, dc.check(ex.digital_check_refused)), true);
  assert.strictEqual(dc.offerModLevel(Object.assign({}, info, { writable: false }), true, null, high, null), false);
  assert.strictEqual(dc.offerModLevel(info, false, null, high, null), false);
  assert.strictEqual(dc.modLevelButton(info), "Mettre USB MOD Level à 50 %");
  assert.ok(dc.reportWanted(dc.check({ ok: false, reason: "digital_settings_unknown", detail: "DATA MOD" })));
  assert.ok(dc.reportDescription({ reason: "digital_settings_unknown", detail: "DATA MOD" }).includes("DATA MOD"));
});

// ---- faux document pour le montage du panneau
function fakeDoc() {
  const all = [];
  function make(tag) {
    const n = { tagName: tag, id: "", children: [], hidden: false, disabled: false, className: "", style: {}, attrs: {}, listeners: {}, _text: "",
      get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); },
      set textContent(v) { this._text = String(v); this.children = []; },
      appendChild(c) { this.children.push(c); return c; },
      setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
      addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
      click() { if (!this.disabled) for (const f of this.listeners.click || []) f(); } };
    all.push(n);
    return n;
  }
  const hiddenUp = (n) => { let p = n; while (p) { if (p.hidden) return true; p = all.find((x) => x.children.includes(p)); } return false; };
  const doc = { getElementById: (id) => all.find((n) => n.id === id) || null, createElement: make };
  make("div").id = "digitalcal";
  doc.button = (text) => all.find((n) => n.tagName === "button" && n._text === text && !hiddenUp(n));
  doc.shown = (text) => all.some((n) => n._text.includes(text) && !hiddenUp(n));
  return doc;
}

test("panneau : autorisation puis Émettre, STOP pendant l'essai, contrôle automatique une fois, rapport, niveau du poste", () => {
  const doc = fakeDoc();
  const sent = [];
  const reports = [];
  const c = { connected: true, armed: false, digitalCalOffered: true, digitalCheckOffered: true, modLevelOffered: true,
    digitalCalState: dc.calState({ state: "ok", date: "2026-12-29T10:15", level_dbfs: -16 }), digitalCal: null, digitalCheckResult: null,
    digitalModLevel: { label: "USB MOD Level", advised_pct: 50, writable: true }, modLevelSetResult: null,
    hello: { max_power_w: 100 }, state: { ptt: { state: "RX" }, rig: { frequency_hz: 14074000, mode: "PKTUSB" } },
    refusalText: refusal,
    digitalCalibrate: () => sent.push("calibrate"), digitalCheck: () => sent.push("check"), digitalModLevelSet: () => sent.push("mod"),
    digitalCalDismiss: () => { sent.push("dismiss"); c.digitalCal = null; }, stop: () => { sent.push("stop"); return Promise.resolve({ ok: true }); } };
  let visible = false;
  const ui = dc.mount(doc, c, { visible: () => visible, report: (t) => reports.push(t) });
  ui.render();
  assert.strictEqual(doc.getElementById("digitalcal").hidden, false);
  assert.deepStrictEqual(sent, []);                                     // rubrique pas affichée : pas de contrôle
  visible = true; ui.render(); ui.render();
  assert.deepStrictEqual(sent, ["check"]);                              // une fois par étalonnage et par mode
  assert.ok(doc.button("Étalonner").disabled);                          // « Émission autorisée » pas cochée
  assert.ok(doc.shown("Coche d'abord"));
  c.armed = true; ui.render();
  doc.button("Étalonner").click();
  assert.ok(doc.shown("charge fictive"));
  assert.ok(doc.shown("14,0740 MHz") && doc.shown("50 W"));
  doc.button("Annuler").click();
  assert.ok(!doc.shown("charge fictive"));
  doc.button("Étalonner").click(); doc.button("Émettre").click();
  assert.strictEqual(sent.pop(), "calibrate");
  c.digitalCal = dc.progress(ex.digital_calibration[0]); ui.render();
  assert.ok(!doc.button("Étalonner"));                                   // pendant l'essai : seulement STOP
  doc.button("STOP").click();
  assert.strictEqual(sent.pop(), "stop");
  c.digitalCal = dc.progress({ state: "done", result: { ok: true, level_dbfs: -16, knee_dbfs: -13, advice: "mod_level_high" },
                               mod_level: { label: "USB MOD Level", pct: 83 }, mod_level_path: "MENU > SET", mod_level_advised: 50 });
  ui.render();
  assert.ok(!doc.button("STOP"));
  assert.ok(doc.shown("Étalonnage enregistré"));
  doc.button("Mettre USB MOD Level à 50 %").click();
  assert.ok(doc.shown("aucune émission"));
  doc.button("Écrire").click();
  assert.strictEqual(sent.pop(), "mod");
  doc.button("Fermer").click();
  assert.strictEqual(sent.pop(), "dismiss");
  // réglage illisible : rapport au développeur proposé, rien ne part sans l'opérateur
  c.digitalCheckResult = dc.check({ ok: false, reason: "digital_settings_unknown", detail: "DATA MOD" }, 1);
  ui.render();
  doc.button("Envoyer un rapport au développeur").click();
  assert.ok(reports[0].includes("DATA MOD"));
  // poste en émission (autre client) : rien n'est lancé
  c.state.ptt.state = "TX"; ui.render();
  assert.ok(doc.button("Étalonner").disabled);
  // visiteur ou station sans la fonction : panneau caché
  c.digitalCalOffered = false; ui.render();
  assert.strictEqual(doc.getElementById("digitalcal").hidden, true);
});

let failed = 0;
for (const [name, fn] of tests) {
  try { fn(); console.log("OK    " + name); } catch (e) { failed++; console.log("ÉCHEC " + name + "\n" + (e && e.stack)); }
}
console.log((tests.length - failed) + "/" + tests.length + " tests de l'étalonnage numérique (page) réussis");
process.exit(failed ? 1 : 0);
