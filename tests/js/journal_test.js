// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Journal de trafic de la page (journal.js, lot J5) : `node tests/js/journal_test.js`
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const jx = require(path.join(__dirname, "../../trxstation/gateway/api/static/journal.js"));
const V = JSON.parse(fs.readFileSync(path.join(__dirname, "../protocol/journal_vectors.json"), "utf-8"));

let passed = 0;
const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test("locators, distance et azimut comme la station (vecteurs partagés)", () => {
  const from = V.locators.depuis;
  for (const c of V.locators.cas) {
    assert.equal(jx.normalizeLocator(c.locator), c.normalise, c.locator);
    assert.equal(jx.distanceKm(from, c.locator), c.distance_km, c.locator);
    assert.equal(jx.azimuthDeg(from, c.locator), c.azimut, c.locator);
  }
});

test("activité d'une fréquence comme la station", () => {
  for (const c of V.frequences) assert.equal(jx.activityOf(c.freq_hz), c.activite, String(c.freq_hz));
});

test("modes ADIF et reports par défaut comme la station", () => {
  for (const c of V.modes) {
    const got = jx.adifMode(c.mode_poste, c.decode);
    assert.deepEqual(got, c.adif, JSON.stringify(c));
    assert.equal(jx.defaultRst(got && got[0]), c.report, JSON.stringify(c));
  }
});

test("indicatifs RA et CB comme la station", () => {
  for (const c of V.indicatifs) {
    const got = jx.normalizeCall(c.saisie, c.activite);
    assert.equal(got, c.enregistre, c.saisie);
    if (got !== null) {
      assert.equal(jx.baseCall(got, c.activite), c.base, c.saisie);
      if (typeof c.forme_ra === "boolean") assert.equal(jx.raLooksValid(got), c.forme_ra, c.saisie);
    }
  }
});

test("reports − / +, fréquence en MHz (comme l'application)", () => {
  assert.equal(jx.rstStep("59", "SSB", -1), "58");
  assert.equal(jx.rstStep("59", "SSB", 1), "59");
  assert.equal(jx.rstStep("599", "CW", -2), "579");
  assert.equal(jx.rstStep("51", "FM", -1), "51");
  assert.equal(jx.rstStep("-12", "FT8", -1), "-13");
  assert.equal(jx.rstStep("0", "FT8", 1), "+1");
  assert.equal(jx.rstStep("", "AM", 0), "59");
  assert.equal(jx.mhz(14195000), "14.195");
  assert.equal(jx.mhz(14195500), "14.1955");
  assert.equal(jx.mhz(7100000), "7.100");
});

test("champs de la fiche : vides effacés, locator, puissance, champs propres", () => {
  const f = jx.formFields({ call: "EA8XYZ", name: " ", gridsquare: "il18", rx_pwr_w: "100,5", AMP_W: "500", ANTENNA: "" });
  assert.deepEqual(f, { call: "EA8XYZ", name: null, gridsquare: "IL18", rx_pwr_w: 100.5, app: { AMP_W: "500" } });
  assert.equal(jx.formFields({ rx_pwr_w: "beaucoup" }).rx_pwr_w, null);
  const v = jx.formValues(null, "PKTUSB");
  assert.deepEqual([v.call, v.rst_sent, v.rst_rcvd], ["", "59", "59"]);
  const q = jx.qso({ id: "a".repeat(32), call: "F4ABC", mode: "CW", time_on_ms: 1, freq_hz: 7020000, revision: 3, rst_sent: "579",
                     rx_pwr_w: 5, app: { ANTENNA: "Dipôle" } }, "ra");
  const w = jx.formValues(q, "USB");
  assert.deepEqual([w.call, w.rst_sent, w.rst_rcvd, w.rx_pwr_w, w.ANTENNA], ["F4ABC", "579", "599", "5", "Dipôle"]);
  assert.equal(jx.qso({ id: "court" }, "ra"), null);
});

test("fiche annuaire, heure locale, sources et problèmes", () => {
  const c = jx.card({ call: "EA8XYZ/P", call_key: "EA8XYZ", found: true, pending: false,
                      fields: { name: "Juan", qth: "Las Palmas", country: "Canary Islands", lotw: "Y", utc_offset: "0", address: "rue" },
                      sources: { name: "qrz", qth: "hamqth" }, problems: [{ source: "hamqth", kind: "network" }, { kind: "x" }] });
  assert.equal(c.callKey, "EA8XYZ");
  assert.equal(c.fields.address, undefined);                       // jamais d'adresse
  assert.deepEqual(c.problems, [{ source: "hamqth", kind: "network" }]);
  const lines = jx.cardLines(c, Date.UTC(2026, 11, 5, 15, 30));
  assert.deepEqual(lines.map((l) => l[0]), ["Annuaire (QRZ.com, HamQTH)", "Juan · Las Palmas · Canary Islands", "QSL : LoTW",
                                            "Heure locale : 15:30", "HamQTH injoignable pour l'instant."]);
  assert.equal(jx.localTime("-5", Date.UTC(2026, 11, 5, 3, 0)), "22:00");
  assert.equal(jx.localTime("5.5", Date.UTC(2026, 11, 5, 23, 0)), "04:30");
  assert.equal(jx.localTime("", 0), null);
  assert.equal(jx.localTime("20", 0), null);
  const none = jx.card({ call: "F0ZZZ", found: false, pending: true });
  assert.deepEqual(jx.cardLines(none, 0).map((l) => l[0]), ["Annuaire (—)", "Recherche dans l'annuaire…"]);
});

test("historique, rappels, suggestions, dates et export", () => {
  assert.equal(jx.historyText({ count: 0 }), "Nouveau correspondant");
  assert.match(jx.historyText({ count: 3, last: { id: "b".repeat(32), time_on_ms: Date.UTC(2026, 8, 12), mode: "SSB", submode: "USB" } }),
               /^3 QSO · dernier le 12\/09\/2026 en USB$/);
  assert.equal(jx.hint("ra", "F4ABC", false), null);
  assert.match(jx.hint("ra", "TM2026XYZ/P/X/Y", false), /inhabituelle/);
  assert.equal(jx.hint("ra", "TM2026XYZ/P/X/Y", true), null);
  assert.match(jx.hint("cb", "F4ABC", false), /CB/);
  const spots = [{ dx: "EA8XYZ", hz: 14196000 }, { dx: "K1ABC", hz: 14250000 }, { dx: "EA8AAA", hz: 14194000 }];
  assert.deepEqual(jx.suggestions("EA8", 14195000, spots, ["EA8XYZ", "EA8BBB"]), ["EA8XYZ", "EA8AAA", "EA8BBB"]);
  assert.deepEqual(jx.suggestions("", null, spots, ["F4ABC"]), ["F4ABC"]);
  assert.equal(jx.dayMs("2026-12-05", false), Date.UTC(2026, 11, 5));
  assert.equal(jx.dayMs("2026-12-05", true), Date.UTC(2026, 11, 6));
  assert.equal(jx.dayMs("", false), null);
  const text = "<EOH>\n<CALL:6>EA8XYZ é";
  const b64 = Buffer.from(text, "utf-8").toString("base64");
  const bytes = jx.joinParts([b64.slice(0, 8), b64.slice(8)]);
  assert.equal(Buffer.from(bytes).toString("utf-8"), text);
  const row = jx.qsoRow(jx.qso({ id: "c".repeat(32), call: null, time_on_ms: Date.UTC(2026, 11, 5, 9, 7), freq_hz: 7100000, mode: "SSB",
                                 submode: "LSB" }, "ra"), true);
  assert.deepEqual(row, { call: "—", what: "7.100 LSB", when: "09:07 UTC" });
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); passed += 1; } catch (e) { failed += 1; console.error("ÉCHEC : " + name + "\n" + (e && e.stack || e)); }
  }
  console.log(passed + " essais réussis, " + failed + " en échec");
  process.exit(failed ? 1 : 0);
})();
