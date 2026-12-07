// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Façade reconstituée du traceur CAT (cattrace-panel.js, lot T3) : `node tests/js/cattrace_panel_test.js`
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

require(path.join(__dirname, "../../trxstation/gateway/api/static/i18n.js"));
const P = require(path.join(__dirname, "../../trxstation/gateway/api/static/cattrace-panel.js"));

const FR = JSON.parse(fs.readFileSync(path.join(__dirname, "../../trxstation/i18n/page.fr.json"), "utf-8"));

let passed = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);

const PANEL = {
  receivers: 2, seq: 40, t: 1765000040,
  columns: {
    main: [{ id: "display", controls: [{ id: "FREQ", label: "VFO A", key: "freq", fmt: "hz", state: "val", display: "7 074 000", n: 12, via: "vfo", cmd: "f VFOA", src: "read" }] },
           { id: "rx", controls: [{ id: "NB", label: "NB", key: "func NB", fmt: "onoff", state: "on", display: "ON", n: 3, local: true, local_t: 1765000030, src: "read", uncertain: { n: 1, display: "OFF", last_t: 1765000001 } },
                                  { id: "NR", label: "NR", key: "func NR", fmt: "onoff", state: "never", display: "—" }] }],
    common: [{ id: "tx", controls: [{ id: "PTT", label: "PTT", key: "ptt", fmt: "ptt", state: "off", display: "RX", n: 50 }] },
             { id: "raw", controls: [{ id: "cat FT", label: "FT", key: "cat FT", fmt: "text", state: "val", display: "0", name: "FUNCTION TX" }] }],
    sub: [{ id: "rx", controls: [{ id: "NB", label: "NB", key: "func NB", fmt: "onoff", state: "uncertain", display: "OFF", n: 1, via: "unknown" }] }],
  },
  unknown: [{ id: "l FOO", n: 2, value: "3", last_t: 1765000010, last_seq: 10, cmd: "l FOO" }],
};

test("clé d'un échange identique à celle de la station (panel.py, entry_key)", () => {
  assert.equal(P.entryKey({ name: "get_level", arg: "AF" }), "level AF");
  assert.equal(P.entryKey({ name: "set_func", arg: "NB" }), "func NB");
  assert.equal(P.entryKey({ name: "get_freq" }), "freq");
  assert.equal(P.entryKey({ name: "get_powerstat" }), "powerstat");
  assert.equal(P.entryKey({ name: "get_level", arg: "AF", key: "level AF" }), "level AF");
});

test("filtre de la capture sur une commande de la façade", () => {
  const nb = { name: "get_func", arg: "NB", cmd: "u NB" };
  const ft = { name: "send_cmd", cmd: "w FT;", cat: { frames: [{ code: "FT" }], reply: [{ code: "FT" }] } };
  assert.ok(P.matchesKey(nb, "func NB") && !P.matchesKey(nb, "func NR"));
  assert.ok(P.matchesKey(ft, "cat FT") && !P.matchesKey(ft, "cat FA") && !P.matchesKey(ft, "freq"));
  assert.ok(P.matchesKey({ cmd: "l FOO", name: "l" }, "l FOO"));                  // inconnue : la commande elle-même
  assert.ok(P.matchesKey(nb, null));
});

test("commande choisie retrouvée par colonne, inconnue comprise", () => {
  assert.equal(P.findControl(PANEL, "main|NB").state, "on");
  assert.equal(P.findControl(PANEL, "sub|NB").state, "uncertain");
  assert.equal(P.findControl(PANEL, "unknown|l FOO").state, "unknown");
  assert.equal(P.findControl(PANEL, "common|XX"), null);
  assert.equal(P.findControl(null, "main|NB"), null);
});

test("détail : jamais vu n'est pas arrêt, changé sur le poste, vu sans récepteur", () => {
  const never = P.detailOf(P.findControl(PANEL, "main|NR"), 2);
  assert.equal(never.state, "never");
  assert.ok(never.rows.some(([k, v]) => v === FR["cattrace.never_note"]));
  const nb = P.detailOf(P.findControl(PANEL, "main|NB"), 2);
  assert.equal(nb.title, "MAIN · NB");
  const keys = nb.rows.map(([k]) => k);
  assert.ok(keys.includes(FR["cattrace.f_origin"]) && keys.includes(FR["cattrace.f_uncertain"]));
  assert.ok(nb.rows.find(([k]) => k === FR["cattrace.f_origin"])[1].startsWith(FR["cattrace.src_local"]));
  assert.equal(P.marks(P.findControl(PANEL, "main|NB")), " ◆ ?");
  const cached = P.detailOf(Object.assign({}, P.findControl(PANEL, "main|NB"), { cache: true, cache_t: 1765000031, swap: true }), 2);
  assert.ok(cached.rows.some(([k, v]) => k === FR["cattrace.f_cache"] && v.startsWith(FR["cattrace.cache_note"])));
  assert.ok(cached.rows.some(([k, v]) => k === FR["cattrace.f_swap"] && v === FR["cattrace.swap_note"]));
  assert.equal(P.marks({ local: true, cache: true, swap: true, uncertain: {} }), " ◆ ≈ ⇄ ?");
  const sub = P.detailOf(P.findControl(PANEL, "sub|NB"), 2);
  assert.ok(sub.rows.some(([k, v]) => v === FR["cattrace.via_unknown"]));
  assert.equal(P.detailOf(null, 2), null);
});

test("afficheur d'un récepteur et colonnes", () => {
  const d = P.displayOf(PANEL, "main");
  assert.equal(d.freq.display, "7 074 000");
  assert.equal(d.ptt, "RX");
  assert.equal(P.displayOf(PANEL, "sub").freq, null);
  assert.equal(P.columnText("main", 2), "MAIN");
  assert.equal(P.columnText("main", 1), "");
  assert.equal(P.columnText("common", 1), FR["cattrace.col_common"]);
});

test("chaque état, groupe et attribution a son texte", () => {
  for (const s of P.STATES) assert.ok(FR["cattrace.st_" + s], s);
  for (const g of P.GROUPS) assert.ok(FR["cattrace.grp_" + g], g);
  for (const v of ["vfo", "active", "unknown", "cat"]) assert.ok(FR["cattrace.via_" + v], v);
  const panelToml = fs.readFileSync(path.join(__dirname, "../../trxstation/cattrace/tables/panel.toml"), "utf-8");
  for (const m of panelToml.matchAll(/^id = "([a-z]+)"/gm)) assert.ok(P.GROUPS.includes(m[1]), m[1]);
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); passed += 1; } catch (e) { failed += 1; console.error("ÉCHEC : " + name + "\n" + (e && e.stack || e)); }
  }
  console.log(passed + " essais réussis, " + failed + " en échec");
  process.exit(failed ? 1 : 0);
})();
