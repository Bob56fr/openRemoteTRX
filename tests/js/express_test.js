// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Installation express de la page (express.js, lot E3) : `node tests/js/express_test.js`
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const ex = require(path.join(__dirname, "../../trxstation/gateway/api/static/express.js"));
const EXAMPLE = JSON.parse(fs.readFileSync(path.join(__dirname, "../protocol/messages.json"), "utf-8")).express;

let passed = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test("message du contrat : panneau ou bandeau, défis et liste dans l'ordre de la station", () => {
  const v = ex.view(EXAMPLE, false);
  assert.equal(v.first, false); assert.equal(v.open, false);        // première émission faite : bandeau discret
  assert.equal(ex.remaining(EXAMPLE), 6);
  assert.equal(v.banner, "Installation express : encore 6 sur 7 à voir. Touche pour ouvrir.");
  assert.deepEqual(v.challenges.map((c) => [c.id, c.done]), [["stop", true], ["close", false], ["band", false]]);
  assert.ok(v.challenges[2].text.includes("10,000 MHz"));
  assert.deepEqual(v.items.map((i) => i.id), ["bands", "callsign", "rig_tot", "challenges", "alerts", "app", "remote"]);
  assert.equal(v.items.find((i) => i.id === "challenges").ackable, false);   // les défis ne se cochent jamais
  assert.equal(v.items.find((i) => i.id === "bands").ackable, false);        // déjà fait
  assert.ok(v.items[0].text.includes("(14 bandes)") && v.items[0].text.includes("menu 3.2"));
  assert.equal(ex.view(EXAMPLE, true).open, true);
});

test("première émission pas faite : panneau ouvert, fréquence proposée", () => {
  const v = ex.view(Object.assign({}, EXAMPLE, { first_tx: false }), false);
  assert.equal(v.open, true); assert.equal(v.title, "Ta première émission");
  assert.deepEqual([v.suggest.hz, v.suggest.mode, v.suggest.label], [28500000, "PKTUSB", "Aller sur 28,500 MHz PKTUSB"]);
  assert.equal(ex.view(Object.assign({}, EXAMPLE, { first_tx: false, suggest: null }), false).suggest, null);
});

test("rien pour un message absent, fini ou mal formé", () => {
  for (const m of [null, undefined, {}, { type: "express" }, Object.assign({}, EXAMPLE, { finished: true })]) {
    assert.equal(ex.view(m, true), null); assert.equal(ex.remaining(m), 0);
  }
});

test("puissance lue sur le poste : watts, pourcentage, ou à lire sur le poste", () => {
  assert.equal(ex.powerText({ RFPOWER: 0.1 }, 100), "Puissance réglée sur le poste : 10 W.");
  assert.equal(ex.powerText({ RFPOWER: 0.25 }, 0), "Puissance réglée sur le poste : 25 %.");
  assert.equal(ex.powerText({}, 100), "Puissance : regarde-la sur le poste.");
  assert.equal(ex.powerText(undefined, 100), "Puissance : regarde-la sur le poste.");
});

test("poste potentiellement compatible : son point avec le nom du poste", () => {
  const items = [{ id: "bands", done: false }, { id: "compatible", done: false }];
  const v = ex.view(Object.assign({}, EXAMPLE, { category: "compatible", name: "Icom IC-705", items: items }), false);
  assert.ok(v.items[1].text.includes("Icom IC-705") && v.items[1].text.includes("menu 6.3") && v.items[1].ackable);
});

(async () => {
  for (const [name, fn] of tests) {
    try { await fn(); passed += 1; console.log("OK    " + name); } catch (e) { console.log("ÉCHEC " + name + "\n" + (e.stack || e)); }
  }
  console.log(passed + "/" + tests.length + " tests de express.js réussis");
  process.exit(passed === tests.length ? 0 : 1);
})();
