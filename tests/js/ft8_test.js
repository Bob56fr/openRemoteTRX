// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Tests du mode FT8 de la page (ft8.js, lot W5a) : `node tests/js/ft8_test.js`
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const ft8 = require(path.join(__dirname, "../../trxstation/gateway/api/static/ft8.js"));

const tests = [];
function test(name, fn) { tests.push([name, fn]); }

const T0 = Date.UTC(2026, 11, 30, 14, 23, 15);

test("heure du créneau, seconde du créneau, ligne d'un message comme WSJT-X", () => {
  assert.strictEqual(ft8.utc(T0), "142315");
  assert.strictEqual(ft8.utcColon(T0), "14:23:15");
  assert.strictEqual(ft8.slotSecond(T0 + 7400), 7);
  const r = ft8.row({ db: -10.4, dt: 0.12, hz: 1200.4, msg: "CQ K1ABC FN42", from: "K1ABC", to: "", grid: "FN42", cq: "",
                      to_me: false, country: "États-Unis", km: 5612.7, new: "country" }, T0, 1);
  assert.strictEqual(ft8.rowText(r), "142315  -10   0,1  1200  CQ K1ABC FN42");
  assert.strictEqual(r.cq, true); assert.strictEqual(r.km, 5613); assert.strictEqual(r.new, "country");
  assert.ok(ft8.whereText(r).startsWith("Nouveau pays · États-Unis · 5613 km"));
  assert.strictEqual(ft8.row({ msg: "", hz: 1 }, T0, 1), null);
  assert.strictEqual(ft8.row({ msg: "X", hz: "a" }, T0, 1), null);
  const plus = ft8.row({ db: 3, hz: 900, msg: "F4XYZ K1ABC R-12", to_me: true, cq: null, new: false }, T0, 1);
  assert.strictEqual(ft8.rowText(plus).split("  ")[1], " +3");
  assert.strictEqual(plus.cq, false); assert.strictEqual(plus.toMe, true); assert.strictEqual(plus.new, "");
});

test("créneaux : passe 1 remplace, passe 2 ajoute et met à jour les SNR, le plus récent en tête", () => {
  const book = new ft8.Book();
  assert.strictEqual(book.add({}), false);
  book.add({ cycle: { start_ms: T0 }, pass: 1, items: [{ db: -20, hz: 500, msg: "CQ A1AA JN00", cq: "" }, { db: -5, hz: 800, msg: "CQ B2BB JN11", cq: "" }] });
  assert.deepStrictEqual(book.rows.map((r) => r.msg), ["CQ B2BB JN11", "CQ A1AA JN00"]);   // meilleur SNR d'abord
  book.add({ cycle: { start_ms: T0 }, pass: 2, items: [{ db: -24, hz: 1500, msg: "CQ C3CC JN22", cq: "" }, { db: -5, hz: 800, msg: "CQ B2BB JN11" }],
             updates: [{ msg: "CQ A1AA JN00", db: -2 }] });
  assert.deepStrictEqual(book.rows.map((r) => r.msg), ["CQ A1AA JN00", "CQ B2BB JN11", "CQ C3CC JN22"]);
  book.add({ cycle: { start_ms: T0 + 15000 }, pass: 1, items: [{ db: 0, hz: 1000, msg: "F4XYZ B2BB -10", to_me: true }] });
  assert.strictEqual(book.rows[0].msg, "F4XYZ B2BB -10");
  book.add({ cycle: { start_ms: T0 }, pass: 1, items: [{ db: -1, hz: 600, msg: "CQ D4DD JN33", cq: "" }] });   // renvoi : remplacé
  assert.deepStrictEqual(book.rows.map((r) => r.msg), ["F4XYZ B2BB -10", "CQ D4DD JN33"]);
  assert.deepStrictEqual(ft8.filter(book.rows, "cq").map((r) => r.msg), ["CQ D4DD JN33"]);
  assert.deepStrictEqual(ft8.filter(book.rows, "me").map((r) => r.msg), ["F4XYZ B2BB -10"]);
  assert.strictEqual(ft8.newKnown(book.rows), false);
  for (let i = 0; i < 500; i++) book.add({ cycle: { start_ms: T0 + 30000 + i * 15000 }, items: [{ hz: 1, msg: "M" + i }] });
  assert.strictEqual(book.rows.length, ft8.MAX_ROWS);
});

test("horloge, heure de l'ordinateur de la station, moteur, seconde passe", () => {
  assert.strictEqual(ft8.level({ level: "green" }), "ok");
  assert.strictEqual(ft8.level({ level: "red" }), "bad");
  assert.strictEqual(ft8.level(null), "unknown");
  assert.strictEqual(ft8.clockText({ offset_s: 0.1, level: "green" }), "Horloge +0,1 s");
  assert.ok(ft8.clockText({ offset_s: -2.5, level: "red" }).includes("trop d'écart"));
  assert.ok(ft8.clockText({ offset_s: null }).includes("en attente"));
  assert.ok(ft8.systemText({ synced: false }).includes("NON synchronisée"));
  assert.strictEqual(ft8.systemText({ synced: null }), "");
  assert.ok(ft8.engineText("absent").includes("menu 5.8"));
  assert.strictEqual(ft8.engineText("ok"), "");
  assert.ok(ft8.secondPassText("on").includes("jt9"));
  assert.strictEqual(ft8.buttonShown({ ft8Offered: true }), true);
  assert.strictEqual(ft8.buttonShown({ ft8Offered: false }), false);
});

let failed = 0;
for (const [name, fn] of tests) {
  try { fn(); console.log("OK    " + name); } catch (e) { failed++; console.log("ÉCHEC " + name + "\n" + (e && e.stack)); }
}
console.log((tests.length - failed) + "/" + tests.length + " tests du mode FT8 (page) réussis");
process.exit(failed ? 1 : 0);
