// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Diffusion en direct de la page (diffusion.js) : `node tests/js/diffusion_test.js`
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const dfx = require(path.join(__dirname, "../../trxstation/gateway/api/static/diffusion.js"));
const MESSAGES = JSON.parse(fs.readFileSync(path.join(__dirname, "../protocol/messages.json"), "utf-8"));

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test("indicateur : absent hors diffusion, toujours là pendant (auditeurs, temps restant)", () => {
  assert.equal(dfx.indicator(null), null);
  assert.equal(dfx.indicator({ active: false }), null);
  const ind = dfx.indicator(MESSAGES.state_diffusion.diffusion);
  assert.equal(ind.text, "DIFFUSION · 🎧 2 · 42 min");
  assert.equal(ind.level, "live");
  assert.match(ind.title, /privée/);
  assert.equal(dfx.indicator({ active: true, phase: "nouvel_essai", remaining_s: null }).level, "retry");
  assert.equal(dfx.indicator({ active: true, phase: "en_direct", remaining_s: null }).text, "DIFFUSION · sans limite");
});

test("temps restant lisible", () => {
  assert.equal(dfx.remaining(null), "sans limite");
  assert.equal(dfx.remaining(59), "1 min");
  assert.equal(dfx.remaining(3600), "1 h 00");
  assert.equal(dfx.remaining(3600 * 23 + 300), "23 h 05");
});

test("état de la rubrique : cause du dernier arrêt, voix émise dite clairement", () => {
  assert.match(dfx.status({ enabled: true, active: false, last_stop: { cause: "overload" } }), /surchargée/);
  assert.match(dfx.status({ enabled: false }), /hors service/);
  assert.match(dfx.status(MESSAGES.state_diffusion.diffusion), /voix émise NON diffusée/);
  assert.match(dfx.status(null), /indisponible/);
});

test("formulaire : privée, 1 h, tout diffusé et voix coupée par défaut ; limites de la station", () => {
  assert.deepEqual(dfx.startArgs({}).args, { access: "prive", hours: 1, voice: false, meta: dfx.DEFAULT_META });
  assert.ok(dfx.DEFAULT_META.includes("s_metre") && dfx.DEFAULT_META.includes("voyants"));   // tout par défaut (étape 248)
  const a = dfx.startArgs({ access: "public", hours: "none", voice: true, meta: ["pseudo", "frequence_hz", "adresse_ip"],
                            pseudo: " BOB ", message: "" }).args;
  assert.deepEqual(a, { access: "public", hours: null, voice: true, meta: ["pseudo", "frequence_hz"], pseudo: "BOB" });
  assert.ok(dfx.startArgs({ hours: "25" }).error);
  assert.ok(dfx.startArgs({ hours: "0" }).error);
  assert.ok(dfx.startArgs({ pseudo: "x".repeat(33) }).error);
  assert.ok(dfx.startArgs({ message: "a\u0007b" }).error);
  assert.deepEqual(dfx.META.map(([k]) => k), ["pseudo", "indicatif", "frequence_hz", "mode", "bande", "tx", "s_metre", "filtre",
                                         "voyants", "message"]);
});

test("mot de passe des auditeurs : mêmes règles que la station", () => {
  assert.ok(dfx.passwordOk("Abcdef234567"));
  assert.ok(!dfx.passwordOk("court1"));
  assert.ok(!dfx.passwordOk("avec espace 12"));
  assert.ok(!JSON.stringify(MESSAGES.state_diffusion).includes("password"));   // jamais dans state
});

test("avertissement du cahier § 1.1", () => {
  assert.match(dfx.WARNING, /responsabilité/);
  assert.match(dfx.WARNING, /hors des bandes autorisées/);
  assert.match(dfx.status({ active: true, access: "public", phase: "en_direct", remaining_s: 60 }), /silence hors des bandes/);
  assert.match(dfx.status({ active: true, outside_bands: true, phase: "en_direct", remaining_s: 60 }), /hors bandes diffusé/);
});

test("raison du silence des auditeurs (étape 247)", () => {
  const d = { active: true, access: "public", phase: "en_direct", remaining_s: 60, silence: "hors_bandes" };
  assert.match(dfx.status(d), /SILENCE pour les auditeurs : réception hors des bandes autorisées/);
  assert.match(dfx.indicator(d).text, /🔇/);
  assert.match(dfx.indicator(d).title, /Silence pour les auditeurs/);
  assert.doesNotMatch(dfx.indicator({ ...d, silence: null }).text, /🔇/);
  assert.match(dfx.status({ ...d, silence: "emission" }), /voix non diffusée/);
});

test("diffusion depuis le SDR (lot AN1b) : suivre le TRX, réglage libre, qui utilise le SDR", () => {
  const follow = dfx.startArgs({ source: "sdr" }).args;
  assert.equal(follow.source, "sdr");
  assert.deepEqual(follow.sdr, { follow: true });
  assert.equal("voice" in follow, false);                          // la voix ne vaut que pour la source TRX
  const free = dfx.startArgs({ source: "sdr", follow: false, sdrKHz: "7074,5", sdrMode: "LSB" }).args;
  assert.deepEqual(free.sdr, { follow: false, dfreq_hz: 7074500, center_hz: 7074500 + dfx.FOLLOW_OFFSET_HZ, mode: "LSB" });
  assert.equal(dfx.startArgs({ source: "sdr", follow: false, sdrKHz: "x" }).error, "Fréquence du SDR : de 1 à 2 000 000 kHz.");
  assert.equal(dfx.startArgs({ source: "sdr", follow: false, sdrKHz: "3000000" }).error, "Fréquence du SDR : de 1 à 2 000 000 kHz.");
  assert.equal(dfx.startArgs({ source: "sdr", follow: false, sdrKHz: "145500", sdrMode: "WFM" }).args.sdr.mode, "USB");
  assert.equal(dfx.startArgs({ source: "trx" }).args.source, undefined);
  const d = MESSAGES.state_diffusion_sdr.diffusion;
  assert.equal(dfx.sdrUse(d), "SDR pris par BOB pour la diffusion (suit le TRX).");
  assert.match(dfx.status(d), /source : SDR/);
  assert.doesNotMatch(dfx.status(d), /hors des bandes/);
  assert.equal(dfx.sdrUse({ sdr_use: { free: false, owner: null, users: [{ who: "ANNE", what: "listen" }, { who: "BOB", what: "view" }] } }),
               "SDR utilisé par : ANNE (écoute), BOB (rubrique SDR). Il doit être libre pour diffuser depuis le SDR.");
  assert.equal(dfx.sdrUse({ sdr_use: { free: true, owner: null, users: [] } }), "SDR libre.");
  assert.equal(dfx.sdrUse({}), "");
});

test("capture de l'analyse (AN4a) : enregistrement, traitement, fichier prêt, coupure, mémoire seule", () => {
  assert.deepEqual(dfx.captureView(null), { text: "", recording: false, processing: false, ready: false });
  const rec = dfx.captureView({ state: "recording", elapsed_s: 12.7, max_s: 60 });
  assert.equal(rec.recording, true);
  assert.equal(rec.text, "Capture en cours : 12 s sur 60 s.");
  const pro = dfx.captureView({ state: "processing", progress: 140, end: "emission" });
  assert.equal(pro.processing, true);
  assert.equal(pro.text, "Traitement de la capture : 100 %. (arrêtée par une émission de la station)");
  const last = { name: "capture.orxa", size: 12 * 1048576, duration_s: 60, freq_hz: 7095000, mode: "LSB" };
  const ok = dfx.captureView({ state: "ready", end: "duree", last: last });
  assert.equal(ok.ready, true);
  assert.equal(ok.text, "Dernière capture : 60 s sur 7095 kHz LSB, 12.0 Mo.");
  assert.match(dfx.captureView({ state: "ready", last: Object.assign({}, last, { freq_hz: 7095500 }) }).text, /7095\.5 kHz/);
  const pi = dfx.captureView({ state: "idle", short: true, end: "emission", memory_only: true, last: last });
  assert.match(pi.text, /^Capture trop courte/);
  assert.match(pi.text, /redémarrage de la station/);
  assert.doesNotMatch(pi.text, /arrêtée/);                     // la coupure concerne la capture abandonnée, pas le fichier
  assert.equal(dfx.captureView({ state: "error" }).text, "Le traitement de la capture a échoué.");
  assert.match(dfx.analysisText({ state: "ok", capture: { state: "envoi", pct: 40 } }), /envoi à la page d'analyse : 40 %/);
  assert.match(dfx.analysisText({ state: "ok", capture: { state: "envoyee", pct: 100 } }), /Capture disponible sur la page d'analyse/);
  assert.match(dfx.analysisText({ state: "ok", capture: { state: "refusee" } }), /refusée par le serveur/);
  assert.match(dfx.analysisText({ state: "ok", kept: { state: "ok", n: 2, total: 3 } }), /Captures sauvegardées sur la page d'analyse : 2 \/ 3/);
  assert.match(dfx.analysisText({ state: "ok", kept: { state: "envoi", pct: 55 } }), /envoi au serveur, 55 %/);
  assert.match(dfx.analysisText({ state: "ok", kept: { state: "refusee", n: 1, total: 2 } }), /place pleine/);
  assert.match(dfx.analysisText({ state: "ok", kept: { state: "indisponible" } }), /ne garde pas encore/);
  assert.doesNotMatch(dfx.analysisText({ state: "ok", kept: { state: "ok", n: 0, total: 0 } }), /sauvegardées/);
  // mode A « Mon émission » (lot AN5a) : choix par montage étalonné, arguments du lancement, états
  assert.deepStrictEqual(dfx.analysisChoices({}).map((c) => c.value), ["B"]);
  const ch = dfx.analysisChoices({ calibrated: ["bascule_b", "inconnu", "coupleur"] });
  assert.deepStrictEqual(ch.map((c) => c.value), ["B", "A:bascule_b", "A:coupleur"]);
  assert.match(ch[1].label, /^Mon émission \(mode A\) : Bascule sur l'entrée B/);
  assert.deepStrictEqual(dfx.analysisArg("A:coupleur"), { mode: "A", montage: "coupleur" });
  assert.equal(dfx.analysisArg("A:../x"), null);
  assert.equal(dfx.analysisArg(true), true);
  const sa = dfx.startArgs({ source: "sdr", voice: true, analysis: "A:bascule_b" }).args;
  assert.deepStrictEqual([sa.analysis, sa.voice], [{ mode: "A", montage: "bascule_b" }, true]);   // voix : mode A
  const sb = dfx.startArgs({ source: "sdr", voice: true, analysis: "B" }).args;
  assert.deepStrictEqual([sb.analysis, "voice" in sb], [true, false]);
  assert.equal("analysis" in dfx.startArgs({ source: "sdr", analysis: false }).args, false);
  assert.match(dfx.analysisText({ mode: "A", state: "transition" }), /réglage du SDR pour l'émission/);
  assert.match(dfx.analysisText({ mode: "B", state: "transition" }), /en pause pendant l'émission/);
  assert.match(dfx.analysisText({ mode: "A", state: "trop_courte" }), /trop courte/);
  assert.match(dfx.analysisText({ mode: "A", state: "attente_tx" }), /prochaine émission/);
  assert.match(dfx.captureView({ state: "ready", end: "fin_emission", last: last }).text, /\(fin de l'émission\)$/);
  // analyse refaite (lot AN4e)
  const cr = { state: "idle", last: { name: "a.orxa", size: 1048576, duration_s: 12, freq_hz: 7100000, mode: "USB" },
               saved: [{ id: "capture-20261215-190801-7185kHz-LSB", t: 1797966481, freq_hz: 7185000, mode: "LSB", duration_s: 12, size: 1 }] };
  assert.deepStrictEqual(dfx.redoChoices(cr).map((x) => x[0]), ["last", "saved:capture-20261215-190801-7185kHz-LSB", "file"]);
  assert.deepStrictEqual(dfx.redoChoices({ state: "idle" }).map((x) => x[0]), ["file"]);
  assert.deepStrictEqual(dfx.redoArgs("saved:capture-x", "station"), { source: "saved", id: "capture-x", masks: "station" });
  assert.deepStrictEqual(dfx.redoArgs("last", "file"), { source: "last", masks: "file" });
  assert.strictEqual(dfx.redoArgs("file", "file"), null);
  assert.match(dfx.captureView({ state: "processing", progress: 40, redo: true }).text, /Analyse refaite en cours : 40 %/);
  assert.match(dfx.captureView({ state: "ready", last: Object.assign({ redo_from: "x.orxa" }, cr.last) }).text, /Analyse refaite à partir de x\.orxa/);
});

test("captures sauvegardées (AN4c) : durées proposées, lignes de la liste, plafond, mémoire seule", () => {
  assert.deepEqual(dfx.keepChoices().map((x) => x[0]), ["1d", "7d", "30d", "always"]);
  assert.equal(dfx.keepChoices()[3][1], "sans limite");
  assert.deepEqual(dfx.savedView(null), { items: [], title: "", memory: false });
  const c = { memory_only: true, saved_mb: 13.4, saved_max_mb: 100, saved: [
    { id: "capture-20261215-190801-7185kHz-LSB", size: 2673378, duration_s: 12.4, freq_hz: 7185000, mode: "LSB",
      t: 1797966481, until: null },
    { id: "capture-20261215-191500-7074kHz-USB", size: 11534336, duration_s: 60, freq_hz: 7074500, mode: "USB",
      t: 1797966900, until: 1798571700 },
    { nope: true }] };
  const v = dfx.savedView(c);
  assert.equal(v.items.length, 2);
  assert.match(v.items[0].text, /7185 kHz LSB · 12 s · 2,5 Mo$/);
  assert.equal(v.items[0].until, "gardée sans limite");
  assert.match(v.items[1].text, /7074,5 kHz USB · 60 s · 11,0 Mo/);
  assert.match(v.items[1].until, /^gardée jusqu'au /);
  assert.equal(v.title, "Captures sauvegardées : 2 (13,4 Mo sur 100 Mo permis).");
  assert.equal(v.memory, true);
});

let failed = 0;
for (const [name, fn] of tests) {
  try { fn(); console.log("ok   " + name); } catch (e) { failed++; console.log("ÉCHEC " + name + "\n" + e.stack); }
}
process.exit(failed ? 1 : 0);
