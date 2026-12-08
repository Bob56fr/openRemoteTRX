// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Traceur CAT de la page (cattrace.js, lot T2) : `node tests/js/cattrace_test.js`
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const I18N = require(path.join(__dirname, "../../trxstation/gateway/api/static/i18n.js"));
const ct = require(path.join(__dirname, "../../trxstation/gateway/api/static/cattrace.js"));

const FR = JSON.parse(fs.readFileSync(path.join(__dirname, "../../trxstation/i18n/page.fr.json"), "utf-8"));

let passed = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);

const E = (seq, cmd, extra) => Object.assign({ seq, t: 1765000000 + seq, ms: 4, layer: "A", origin: "relecture", cmd,
                                               name: "get_freq", op: "read", rx: "main", reply: ["get_freq:", "Frequency: 7074000", "RPRT 0"],
                                               rprt: 0, state: "ok", anomalies: [], changed: false }, extra || {});

test("lectures inchangées regroupées, changements et erreurs gardés", () => {
  const list = [E(1, "f", { changed: true }), E(2, "f"), E(3, "f"), E(4, "f", { changed: true }),
                E(5, "T 0", { name: "set_ptt", origin: "ptt", state: "error", rprt: -5, anomalies: ["rprt"], changed: true })];
  const v = ct.view(list, "all", true);
  assert.deepEqual(v.map((e) => [e.seq, e.repeat || 1]), [[1, 3], [4, 1], [5, 1]]);
  assert.equal(list[0].repeat, undefined);                        // la liste d'origine n'est pas modifiée
  assert.deepEqual(ct.view(list, "errors", false).map((e) => e.seq), [5]);
  assert.deepEqual(ct.view(list, "ptt", false).map((e) => e.seq), [5]);
  assert.deepEqual(ct.view(list, "anomalies", false).map((e) => e.seq), [1, 4, 5]);
  assert.deepEqual(ct.view(list, "sub", false), []);
});

test("échanges reçus : ajoutés, bornés, sautés comptés", () => {
  let m = ct.merge([], [E(1, "f"), E(2, "f")], 0);
  assert.equal(m.lastSeq, 2);
  m = ct.merge(m.list, [E(2, "f"), E(7, "f"), E(8, "f")], m.lastSeq);
  assert.deepEqual([m.list.length, m.missed, m.lastSeq], [4, 4, 8]);
  const many = Array.from({ length: ct.MAX_LOCAL + 50 }, (_, i) => E(i + 9, "f"));
  m = ct.merge(m.list, many, m.lastSeq);
  assert.equal(m.list.length, ct.MAX_LOCAL);
  assert.equal(m.list[m.list.length - 1].seq, ct.MAX_LOCAL + 58);
});

test("réponse en une ligne et erreurs", () => {
  assert.equal(ct.replySummary(E(1, "f")), "7074000");
  assert.equal(ct.replySummary(E(4, "w FT;", { reply: ["send_cmd: FT;", "Reply: FT0;", "RPRT 0"] })), "FT0;");
  assert.equal(ct.replySummary(E(2, "T 0", { reply: ["set_ptt: 0", "RPRT -5"], rprt: -5 })), "RPRT -5");
  assert.match(ct.replySummary(E(3, "f", { error: "timeout", reply: [] })), /délai/);
  assert.equal(ct.rxText("?"), "?");
  assert.equal(ct.rxText("both"), "MAIN+SUB");
  assert.equal(ct.msText(2500), "2.50 s");
});

test("détail : groupes, anomalies, trames CAT", () => {
  const e = E(9, "w FT;", { name: "send_cmd", op: "raw", role: "Commande CAT brute (texte)", state: "anomaly",
                            anomalies: ["reply_mismatch"], events: ["command"],
                            cat: { protocol: "yaesu_newcat", frames: [{ code: "FT", params: "", name: "FUNCTION TX", rx: "common", known: true, role: "Côté d'émission" }],
                                   reply: [{ code: "FA", params: "014250000", name: "FREQUENCY MAIN BAND", rx: "main", known: true, role: "Fréquence du MAIN" }] } });
  const groups = ct.detail(e);
  const titles = groups.map((g) => g.title);
  assert.ok(titles.includes(FR["cattrace.d_cat_title"]), titles);
  const anomalies = groups[groups.length - 1].rows;
  assert.deepEqual(anomalies.map((r) => r[2]), ["bad", ""]);      // anomalie en rouge, événement neutre
  const cat = groups.find((g) => g.title === FR["cattrace.d_cat_title"]).rows;
  assert.match(cat[0][0], /^→ FT/);
  assert.match(cat[1][1], /MAIN/);
});

test("trace figée relue : en-tête et échanges", () => {
  const lines = [JSON.stringify({ format: "openremotetrx-cattrace", version: 1, reason: "rprt" }), JSON.stringify(E(1, "f")), "pas du json", JSON.stringify(E(2, "t"))];
  const t = ct.parseTrace(lines);
  assert.equal(t.header.reason, "rprt");
  assert.deepEqual(t.entries.map((e) => e.seq), [1, 2]);
  assert.equal(ct.toJsonl(t.entries).split("\n").length, 3);
});

test("chaque état, origine et code a son texte", () => {
  for (const s of ct.STATES) assert.ok(FR["cattrace.state_" + s], s);
  for (const c of ct.CODES) assert.ok(FR["cattrace.anom_" + c], c);
  for (const s of ct.SHOWS) assert.ok(FR["cattrace.view_" + s], s);
  for (const o of ct.ORIGINS) assert.ok(FR["cattrace.origin_" + o], o);
  for (const s of ["off", "waiting", "active", "no_bytes", "ending"]) assert.ok(FR["cattrace.diag_" + s], s);
});

/* Couche B (lot T4) : bloc du journal de rigctld, trames décodées par la station. */
const B = (seq, extra) => Object.assign({ seq, t: 1765000000 + seq, ms: 0.4, layer: "B", origin: "relecture",
  cmd: "FE FE 88 E0 07 00 FD", name: "get_level", op: "read", rx: "main", state: "ok", anomalies: [], changed: true,
  reply: [], a_seq: 4, swap: true, frames: [
    { dir: "tx", ms: 0, hex: "fe fe 88 e0 07 00 fd", dec: [{ cmd: "07", name: "SELECT VFO", value: "VFO A", vfo_switch: true, known: true, role: "Choix du VFO", rx: "common" }] },
    { dir: "rx", ms: 0.1, hex: "fe fe 88 e0 07 00 fd", echo: true, dec: [] },
    { dir: "rx", ms: 0.2, hex: "fe fe e0 88 fb fd", dec: [{ cmd: "FB", name: "OK", known: true, role: "Accepté", rx: "common" }] },
    { dir: "tx", ms: 0.3, hex: "fe fe 88 e0 15 02 fd", dec: [{ cmd: "15", sub: "02", name: "S METER", known: true, role: "S-mètre", rx: "common" }] },
    { dir: "rx", ms: 0.4, hex: "fe fe e0 88 15 02 01 20 fd", dec: [{ cmd: "15", sub: "02", name: "S METER", value: "120", known: true, role: "S-mètre", rx: "common" }] },
  ] }, extra || {});

test("couche B : vues, regroupement par fonction, réponse et octets", () => {
  const list = [E(1, "f"), B(2), B(3, { changed: false }), B(4, { name: "get_freq", changed: false })];
  assert.deepEqual(ct.view(list, "layer_b", false).map((e) => e.seq), [2, 3, 4]);
  assert.deepEqual(ct.view(list, "layer_a", false).map((e) => e.seq), [1]);
  assert.deepEqual(ct.view(list, "all", true).map((e) => e.seq), [1, 2, 4]);      // même fonction et même trame : regroupés
  assert.equal(ct.replySummary(B(5)), "OK · 120");                                 // sans l'écho du bus CI-V
  assert.equal(ct.replySummary(B(6, { frames: [], cache: true, swap: false })), FR["cattrace.b_cache"]);
  assert.equal(ct.replySummary(B(9, { frames: [], rprt: -11 })), "RPRT -11");
  const groups = ct.detail(B(7));
  const bytes = groups.find((g) => g.title === FR["cattrace.d_bytes_title"]);
  assert.ok(bytes.rows[0][0].startsWith("→") && bytes.rows[0][1] === "FE FE 88 E0 07 00 FD");
  assert.ok(bytes.rows[1][1].includes("VFO A") && bytes.rows[1][1].endsWith("⇄"));
  assert.ok(bytes.rows[2][1].includes(FR["cattrace.b_echo"]));
  const cmd = groups.find((g) => g.title === FR["cattrace.d_command_title"]);
  assert.ok(cmd.rows.some(([k, v]) => k === FR["cattrace.d_a_seq"] && v === "n° 4"));
  assert.ok(cmd.rows.some(([k, v, c]) => k === FR["cattrace.d_swap"] && c === "warn"));
  const none = ct.detail(B(8, { frames: [], cache: true })).find((g) => g.title === FR["cattrace.d_bytes_title"]);
  assert.equal(none.rows[0][1], FR["cattrace.b_none"]);
});

test("état du mode diagnostic", () => {
  assert.equal(ct.diagState(null), "off");
  assert.equal(ct.diagState({ requested: false, applied: false }), "off");
  assert.equal(ct.diagState({ requested: true, active: false }), "waiting");
  assert.equal(ct.diagState({ requested: true, active: true }), "active");
  assert.equal(ct.diagState({ requested: true, active: true, no_bytes: true }), "no_bytes");
  assert.equal(ct.diagState({ requested: false, applied: true }), "ending");
});

test("compteurs cliquables et relance prévue (étape 498)", () => {
  assert.equal(ct.countsLink(null), null);
  assert.equal(ct.countsLink({ anomalies: 0, errors: 0 }), null);
  assert.deepEqual(ct.countsLink({ anomalies: 2, errors: 2 }), { text: "2 anomalies · 2 erreurs", show: "errors" });
  assert.equal(ct.countsLink({ anomalies: 3, errors: 0 }).show, "anomalies");
  assert.ok(!ct.summaryText({ entries: 5, capacity: 9, rate: 1, anomalies: 2, errors: 2 }).includes("erreurs"));
  const planned = E(9, "l STRENGTH", { state: "planned", error: "link", rprt: undefined, events: ["diag_restart"] });
  assert.equal(ct.stateText("planned"), "Relance prévue");
  const rows = ct.detail(planned).flatMap((g) => g.rows);
  assert.ok(rows.some((r) => r[1] === FR["cattrace.anom_link"] && r[2] === ""));       // pas en rouge
  assert.ok(rows.some((r) => r[1] === FR["cattrace.anom_diag_restart"]));
  assert.deepEqual(ct.view([planned], "errors", false), []);
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); passed += 1; } catch (e) { failed += 1; console.error("ÉCHEC : " + name + "\n" + (e && e.stack || e)); }
  }
  console.log(passed + " essais réussis, " + failed + " en échec");
  process.exit(failed ? 1 : 0);
})();
