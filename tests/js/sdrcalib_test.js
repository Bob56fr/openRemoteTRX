// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Étalonnage du SDR dans la page (sdrcalib.js, lot AN2b) : `node tests/js/sdrcalib_test.js`
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const sc = require(path.join(__dirname, "../../trxstation/gateway/api/static/sdrcalib.js"));

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test("montages et crans : l'entrée B seulement si le SDR l'a", () => {
  assert.deepEqual(sc.MONTAGES.map((m) => m[0]), ["bascule_b", "derivation", "coupleur"]);
  assert.equal(sc.MONTAGES[0][1], "Bascule sur l'entrée B chargée (50 Ω)");
  assert.ok(sc.steps(["A", "B"]).some((s) => s[0] === "B"));
  assert.ok(sc.steps(["A"]).every((s) => s[0] === "A"));
  assert.ok(sc.steps([]).every((s) => s[0] === "A"));
  for (const [ant, lna, gr] of sc.steps(["A", "B"])) assert.ok(["A", "B"].includes(ant) && lna >= 0 && lna <= 9 && gr >= 20 && gr <= 59);
  assert.equal(sc.delaySteps().length, 2);
});

test("arguments des épreuves, vérifiés avant l'envoi", () => {
  const f = { montage: "bascule_b", carrierKHz: "29540", powerW: "5", antChoices: ["A", "B"] };
  assert.deepEqual(sc.args("frequency", f).args, { test: "frequency", carrier_hz: 29540000 });
  assert.equal(sc.args("levels", f).args.steps.length, sc.steps(["A", "B"]).length);
  assert.deepEqual(sc.args("delays", f).args.steps, sc.delaySteps());
  assert.deepEqual(sc.args("noise", f).args, { test: "noise", carrier_hz: 29540000, steps: sc.steps(["A", "B"]) });
  assert.deepEqual(sc.args("save", f).args, { test: "save", montage: "bascule_b", carrier_hz: 29540000, power_w: 5 });
  assert.deepEqual(sc.args("end", {}).args, { test: "end" });
  assert.deepEqual(sc.args("get", f).args, { test: "get", montage: "bascule_b" });
  assert.equal(sc.args("frequency", { ...f, carrierKHz: "7074,5" }).args.carrier_hz, 7074500);
  assert.equal(sc.args("frequency", { ...f, carrierKHz: "x" }).error, "Porteuse : de 100 à 1 999 000 kHz.");
  assert.equal(sc.args("levels", { ...f, montage: "autre" }).error, "Choisissez un montage.");
  assert.equal(sc.args("ptt", f).error, "Mesure inconnue.");
  assert.equal(sc.args("save", { ...f, powerW: "" }).args.power_w, undefined);
});

test("résultats et fiche lisibles", () => {
  const rows = sc.levelRows([{ ant: "A", lna: 4, gr: 40, carrier_dbfs: -22.4, noise_dbfs: -90, peak_dbfs: -19.1, overload: false },
                             { ant: "A", lna: 0, gr: 20, carrier_dbfs: -1, noise_dbfs: -60, peak_dbfs: 0, overload: true }]);
  assert.deepEqual(rows[0], ["A · LNA 4 · gR 40", "-22,4 dBFS", "-90,0 dBFS", "-19,1 dBFS", "correct"]);
  assert.equal(rows[1][4], "SATURATION");
  assert.equal(sc.levelRows([{ ant: "A", lna: 8, gr: 59, carrier_dbfs: -106, noise_dbfs: -106, peak_dbfs: -53, overload: false,
                               carrier_ok: false }])[0][4], "porteuse absente");
  assert.deepEqual(sc.noiseRows([{ ant: "B", lna: 4, gr: 40, noise_dbfs: -112.3 }])[0], ["B · LNA 4 · gR 40", "-112,3 dBFS"]);
  assert.deepEqual(sc.warnings({ tx_dropped: true, missing: 3 }),
                   ["ATTENTION : l'émission s'est arrêtée pendant la mesure ; recommencez en gardant la porteuse jusqu'à la fin.",
                    "Porteuse absente ou trop faible sur 3 cran(s) : ils sont ignorés."]);
  assert.deepEqual(sc.warnings({ missing: 0 }), []);
  assert.equal(sc.delayText([{ what: "gain", delay_ms: 24.1 }, { what: "ant", delay_ms: null }]),
               "gain : 24,1 ms · entrée : pas de saut mesurable (porteuse absente ?)");
  assert.equal(sc.frequencyText({ foff_hz: -15, ppm: -0.508 }),
               "Porteuse vue à -15,00 Hz de la fréquence annoncée : -0,508 ppm (SDR + poste).");
  assert.equal(sc.frequencyText({}), "Écart de fréquence non mesuré.");
  const lines = sc.sheetLines({ date: 1797000000, ppm: -0.508, delays_ms: { gain: 24.1, ant: 16.9 }, guard_ms: 100,
                                tx_gain: { ant: "A", lna: 4, gr: 40, carrier_dbfs: -22.4 }, isolation_db: 45, floor_db: 68 });
  assert.equal(lines.length, 8);
  assert.equal(lines[4][1], "A · LNA 4 · gR 40 (-22,4 dBFS)");
  assert.equal(lines[5][1], "45,0 dB");
  assert.equal(lines[6][1], "68,0 dB");
  assert.equal(sc.sheetLines({ floor_db: null, tx_noise_dbc: -33.5 })[6][1], "— (faire « 0. Bruit » sans émission)");
  assert.equal(sc.sheetLines({ tx_noise_dbc: -33.5 })[7][1], "-33,5 dBc");
  assert.equal(sc.sheetLines({ tx_gain: null })[4][1], "aucun (saturation partout : revoir le montage)");
  assert.deepEqual(sc.sheetLines(null), []);
});

let failed = 0;
for (const [name, fn] of tests) {
  try { fn(); console.log("ok   " + name); } catch (e) { failed++; console.log("ÉCHEC " + name + "\n" + e.stack); }
}
process.exit(failed ? 1 : 0);
