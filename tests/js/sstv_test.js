// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Réception SSTV de la page (sstv.js, lot SS1b) : `node tests/js/sstv_test.js`
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const sx = require(path.join(__dirname, "../../trxstation/gateway/api/static/sstv.js"));
const MESSAGES = JSON.parse(fs.readFileSync(path.join(__dirname, "../protocol/messages.json"), "utf-8"));

let passed = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test("lignes RGB -> RGBA, message incohérent refusé", () => {
  const rgb = Buffer.from([1, 2, 3, 4, 5, 6]).toString("base64");
  assert.deepEqual(Array.from(sx.rowsRgba({ width: 2, count: 1, rgb: rgb })), [1, 2, 3, 255, 4, 5, 6, 255]);
  assert.equal(sx.rowsRgba({ width: 3, count: 1, rgb: rgb }), null);          // taille fausse
  assert.equal(sx.rowsRgba({ width: 2, count: 0, rgb: rgb }), null);
  assert.equal(sx.rowsRgba({ width: 2000, count: 1, rgb: rgb }), null);
  assert.equal(sx.rowsRgba(null), null);
});

test("nom de fichier du cahier § 5.4 (UTC, kHz, mode, SDR)", () => {
  const e = MESSAGES.sstv_gallery_result.images[0];
  const d = new Date(e.utc_ms);
  const p = (n) => String(n).padStart(2, "0");
  const want = `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())}_${p(d.getUTCHours())}${p(d.getUTCMinutes())}${p(d.getUTCSeconds())}_14230kHz_martin1.png`;
  assert.equal(sx.fileName(e), want);
  assert.ok(sx.fileName(Object.assign({}, e, { source: "sdr" })).endsWith("_martin1_SDR.png"));
  assert.ok(!sx.fileName(Object.assign({}, e, { freq_hz: null })).includes("kHz"));
  assert.ok(!sx.fileName(Object.assign({}, e, { mode: "../x" })).includes("/"));
});

test("textes : galerie, fin d'image, état", () => {
  const e = MESSAGES.sstv_gallery_result.images[0];
  const line = sx.entryText(e);
  assert.ok(line.includes("UTC") && line.includes("14,230 MHz") && line.includes("Martin M1"), line);
  assert.ok(sx.entryText(Object.assign({}, e, { status: "incomplete", lines: 128 })).includes("50 %"));
  const [, , complete, discarded] = MESSAGES.sstv_rx;
  assert.equal(sx.endText(complete), "Martin M1 : image complète, rangée dans la galerie.");
  assert.equal(sx.endText(discarded), "Robot 36 : image jetée (le poste a émis pendant l'image).");
  assert.ok(sx.stateText(MESSAGES.sstv_set_result.sstv).includes("tant que cette rubrique est ouverte"));
  assert.ok(sx.stateText({ watch: false, channels: [{ source: "sdr", state: "en_attente" }] }).includes("sdr"));
});

test("motifs de fin = ceux de la station (sstv/service.py, decoder.py)", () => {
  const service = fs.readFileSync(path.join(__dirname, "../../trxstation/sstv/service.py"), "utf-8");
  const decoder = fs.readFileSync(path.join(__dirname, "../../trxstation/sstv/decoder.py"), "utf-8");
  for (const r of sx.REASONS) assert.ok(service.includes(`"${r}"`) || decoder.includes(`"${r}"`), r);
});

for (const [name, fn] of tests) {
  try { fn(); passed += 1; } catch (e) { console.error("ÉCHEC :", name); throw e; }
}
console.log(`${passed} essais réussis`);
