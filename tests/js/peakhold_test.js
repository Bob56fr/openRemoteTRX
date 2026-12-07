// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Tests de la barre de pic des bargraphs (peakhold.js) : `node tests/js/peakhold_test.js`
// Mêmes cas que PeakHoldTest.kt (android/logic) : le calcul doit rester identique des deux côtés.
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const ph = require(path.join(__dirname, "../../trxstation/gateway/api/static/peakhold.js"));

const tests = [];
const test = (name, fn) => tests.push([name, fn]);
const FRAME = 1 / 60;

function run(p, value, seconds) {                      // images à 60 Hz ; rend les positions successives
  const out = [];
  for (let i = 0; i < Math.round(seconds / FRAME); i++) out.push(p.step(value, FRAME));
  return out;
}

test("montée immédiate sur une crête", () => {
  const p = new ph.PeakHold();
  assert.equal(p.step(0.6, FRAME), 0.6);
  assert.equal(p.step(0.9, FRAME), 0.9);
  assert.ok(p.visible() && !p.moving());                  // posée sur la mesure : l'animation peut s'arrêter
  p.step(0.3, 0);                                          // mesure plus basse : maintien complet depuis la crête
  assert.ok(p.moving());
  assert.ok(run(p, 0.3, 1.45).every((x) => x === 0.9));
});

test("maintien de 1,5 s sans bouger", () => {
  const p = new ph.PeakHold();
  p.step(0.8, FRAME);
  const held = run(p, 0.1, 1.45);
  assert.ok(held.every((x) => x === 0.8));
});

test("chute amortie : départ doux, aucun saut, aucun rebond sous la mesure, posée en ~1 s", () => {
  const p = new ph.PeakHold();
  p.step(1, FRAME);
  run(p, 0, ph.HOLD_S);
  const fall = run(p, 0, 1.5);
  assert.ok(1 - fall[0] < 0.02, "premier pas après le maintien presque nul : " + fall[0]);
  for (let i = 1; i < fall.length; i++) {
    assert.ok(fall[i] <= fall[i - 1], "jamais de remontée");
    assert.ok(fall[i - 1] - fall[i] < 0.06, "pas de saut d'une image à l'autre");
    assert.ok(fall[i] >= 0);
  }
  const t50 = fall.findIndex((x) => x < 0.5) * FRAME;
  assert.ok(t50 > 0.15 && t50 < 0.5, "mi-course entre 0,15 et 0,5 s : " + t50);
  assert.equal(fall.at(-1), 0);
  assert.ok(!p.moving() && !p.visible());
});

test("la barre ne descend jamais sous la mesure courante", () => {
  const p = new ph.PeakHold();
  p.step(0.9, FRAME);
  run(p, 0.4, ph.HOLD_S);
  const fall = run(p, 0.4, 2);
  assert.ok(fall.every((x) => x >= 0.4));
  assert.equal(fall.at(-1), 0.4);
  assert.ok(!p.moving());
});

test("une nouvelle crête pendant la chute relance le maintien", () => {
  const p = new ph.PeakHold();
  p.step(1, FRAME);
  run(p, 0, ph.HOLD_S + 0.4);
  const mid = p.pos;
  assert.ok(mid < 1 && mid > 0);
  assert.equal(p.step(mid + 0.05, FRAME), mid + 0.05);
  assert.ok(run(p, 0, 1.4).every((x) => x === mid + 0.05));
});

test("même résultat quel que soit le rythme des images (intégration par sous-pas)", () => {
  const a = new ph.PeakHold(), b = new ph.PeakHold();
  a.step(1, 0); b.step(1, 0);
  for (let i = 0; i < 120; i++) a.step(0, FRAME);         // 2 s à 60 Hz
  for (let i = 0; i < 40; i++) b.step(0, 0.05);            // 2 s à 20 Hz
  assert.ok(Math.abs(a.pos - b.pos) < 0.01, a.pos + " / " + b.pos);
});

test("valeurs invalides et pause longue bornées", () => {
  const p = new ph.PeakHold();
  assert.equal(p.step(NaN, FRAME), 0);
  assert.equal(p.step(3, FRAME), 1);
  assert.equal(p.step(-1, 60), 1);                          // onglet caché 60 s : compte pour 0,1 s (encore en maintien)
  p.reset();
  assert.equal(p.pos, 0);
  assert.ok(!p.visible());
});

let failed = 0;
for (const [name, fn] of tests) {
  try { fn(); console.log("ok  " + name); } catch (e) { failed++; console.log("ÉCHEC " + name + "\n  " + e.message); }
}
if (failed) { console.log(failed + " échec(s)"); process.exit(1); }
console.log(tests.length + " tests réussis");
