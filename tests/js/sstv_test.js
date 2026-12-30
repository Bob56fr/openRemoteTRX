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
  assert.ok(sx.stateText({ watch: false, channels: [{ source: "sdr", state: "en_attente" }] }).includes("SDR"));
  const both = sx.stateText({ watch: true, channels: [{ source: "rig", state: "actif", freq_hz: null },
                                                      { source: "sdr", state: "actif", freq_hz: 14230000 }] });
  assert.ok(both.includes("Réception active : poste, sur sa fréquence, SDR sur 14,230 MHz."), both);   // étape 628
  assert.equal(sx.activeText({ source: "sdr", freq_hz: 3735000 }), "SDR sur 3,735 MHz");
  // lot SS6 : pourquoi un canal attend (texte commun avec l'application, Sstvs.waitText)
  assert.equal(sx.waitText({ source: "sdr", state: "suspendu", reason: "hors_plage", freq_hz: 14230000 }),
               "SDR : 14,230 MHz hors de la bande reçue par le SDR (déplacer le centre du SDR)");
  assert.equal(sx.waitText({ source: "sdr", state: "suspendu", reason: "source_absente" }), "SDR : récepteur arrêté ou injoignable");
  assert.equal(sx.waitText({ source: "sdr", state: "suspendu", reason: "charge" }), "SDR : suspendu, station trop chargée");
  assert.equal(sx.waitText({ source: "rig", state: "en_attente", reason: "" }), "poste : pas encore disponible sur la station");
});

test("motifs de fin = ceux de la station (sstv/service.py, decoder.py)", () => {
  const service = fs.readFileSync(path.join(__dirname, "../../trxstation/sstv/service.py"), "utf-8");
  const decoder = fs.readFileSync(path.join(__dirname, "../../trxstation/sstv/decoder.py"), "utf-8");
  for (const r of sx.REASONS) assert.ok(service.includes(`"${r}"`) || decoder.includes(`"${r}"`), r);
});

test("gabarits (lot SS3) : texte, nom proposé, contrôle avant l'envoi = limites de la station", () => {
  assert.equal(sx.templateText({ name: "Cadre", width: 320, height: 256, owner: "S25" }), "Cadre · 320 × 256 · S25");
  assert.equal(sx.nameFromFile("mon cadre\u0000 F4AAA.png"), "mon cadre F4AAA");
  assert.equal(sx.nameFromFile("x".repeat(60) + ".png").length, 40);
  const magic = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
  assert.equal(sx.precheck(new Uint8Array(magic.concat([1, 2]))), null);
  assert.equal(sx.precheck(new Uint8Array([0xff, 0xd8, 0xff])), "sstv.tpl_bad_png");
  assert.equal(sx.precheck(new Uint8Array(0)), "sstv.tpl_bad_png");
  assert.equal(sx.precheck(new Uint8Array(sx.TEMPLATE_MAX_BYTES + 1)), "sstv.tpl_too_big");
  const py = fs.readFileSync(path.join(__dirname, "../../trxstation/sstv/templates.py"), "utf-8");
  assert.ok(py.includes("MAX_BYTES = " + String(sx.TEMPLATE_MAX_BYTES).replace(/(\d)(?=(\d{3})+$)/g, "$1_")), "même limite que la station");
  for (const [w, h] of sx.TEMPLATE_SIZES) assert.ok(py.includes(`(${w}, ${h})`), `${w} × ${h}`);
});

test("gabarit vierge : centre libre pour la photo, dessin sur un canevas", () => {
  for (const [w, h] of sx.TEMPLATE_SIZES) {
    const z = sx.blankZones(w, h);
    assert.ok(z.free[2] > w / 2 && z.free[3] > h / 2, "la photo garde plus de la moitié de l'image");
    assert.ok(z.top[1] + z.top[3] <= z.free[1] && z.free[1] + z.free[3] <= z.bottom[1]);
    const calls = [];
    const ctx = new Proxy({}, { get: (t, k) => (k in t ? t[k] : (...a) => calls.push([k, a])), set: (t, k, v) => { t[k] = v; return true; } });
    sx.drawBlank(ctx, w, h);
    assert.equal(calls[0][0], "clearRect");                        // fond transparent
    assert.equal(calls.filter((c) => c[0] === "fillText").length, 2);
  }
});

test("zones de texte : champs remplis, taille réduite pour tenir, zones types dans les règles de la station", () => {
  const v = { CALL: "F4ABC", TO: "EA1XYZ", RST: "595", DATE: "2026-12-29" };
  assert.equal(sx.fillZone("de {CALL} pour {TO} {RST}", v), "de F4ABC pour EA1XYZ 595");
  assert.equal(sx.fillZone("{CALL}  {LOC} {NOM}", v), "F4ABC {NOM}");              // champ vide retiré, inconnu gardé
  assert.equal(sx.fillZone("{TO}", { TO: "A\u0007" + "B".repeat(40) }).length, 20);
  const z = { x: 8, y: 8, w: 104, h: 30, size: 24 };
  const measure = (t, s) => t.length * s * 0.6;                                   // même règle que SstvZonesTest
  assert.equal(sx.fitSize(z, "F4ABC", measure), 24);
  assert.equal(sx.fitSize(z, "F4ABC/P EA1XYZ", measure), 11);
  assert.equal(sx.fitSize(z, "x".repeat(60), measure), 8);
  assert.equal(sx.fitSize({ x: 0, y: 0, w: 300, h: 12, size: 40 }, "A", measure), 12);
  assert.deepEqual(sx.zoneAnchor({ x: 10, y: 20, w: 100, h: 30, align: "right" }), { x: 108, y: 35 });
  assert.deepEqual(sx.zoneAnchor({ x: 10, y: 20, w: 100, h: 30, align: "left" }), { x: 12, y: 35 });
  assert.deepEqual(sx.zoneAnchor({ x: 10, y: 20, w: 100, h: 30 }), { x: 60, y: 35 });
  for (const [w, h] of sx.TEMPLATE_SIZES) {
    for (const q of sx.standardZones(w, h)) {                                     // = clean_zones de la station
      assert.ok(q.x >= 0 && q.y >= 0 && q.w >= 8 && q.h >= 8 && q.x + q.w <= w && q.y + q.h <= h);
      assert.ok(q.size >= 8 && q.size <= 64 && /^#[0-9a-f]{6}$/.test(q.color) && q.text.length <= 60);
    }
  }
  const py = fs.readFileSync(path.join(__dirname, "../../trxstation/sstv/templates.py"), "utf-8");
  assert.ok(py.includes('FIELDS = ("' + sx.ZONE_FIELDS.join('", "') + '")'), "mêmes champs que la station");
  assert.ok(py.includes("MAX_ZONES = " + sx.MAX_ZONES));
  const calls = [];
  const ctx = new Proxy({}, { get: (t, k) => (k in t ? t[k] : k === "measureText" ? (s) => ({ width: s.length * 5 }) : (...a) => calls.push([k, a])),
                              set: (t, k, val) => { t[k] = val; return true; } });
  sx.drawZones(ctx, sx.standardZones(320, 256), v);
  assert.deepEqual(calls.filter((c) => c[0] === "fillText").map((c) => c[1][0]), ["F4ABC", "EA1XYZ 595 2026-12-29"]);
  assert.equal(calls.filter((c) => c[0] === "strokeText").length, 2);            // contour : lisible sur toute photo
  const blank = [];
  const bctx = new Proxy({}, { get: (t, k) => (k in t ? t[k] : (...a) => blank.push(k)), set: (t, k, val) => { t[k] = val; return true; } });
  sx.drawBlank(bctx, 320, 256, false);
  assert.ok(!blank.includes("fillText"));                                         // vierge téléchargé : sans texte d'exemple
});

for (const [name, fn] of tests) {
  try { fn(); passed += 1; } catch (e) { console.error("ÉCHEC :", name); throw e; }
}
console.log(`${passed} essais réussis`);
