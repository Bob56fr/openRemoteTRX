// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Tests de l'émission SSTV dans la page (sstvtx.js, lot SS7) : `node tests/js/sstvtx_test.js`
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const fs = require("node:fs");
const tx = require(path.join(__dirname, "../../trxstation/gateway/api/static/sstvtx.js"));
const ex = JSON.parse(fs.readFileSync(path.join(__dirname, "../protocol/messages.json"), "utf-8"));

const tests = [];
function test(name, fn) { tests.push([name, fn]); }
const refusal = (r) => "refus " + (r && r.reason);
const flush = () => new Promise((ok) => setImmediate(ok));

test("morceaux, modes, cadrage au centre et à la souris, valeurs des zones (mêmes règles que l'application)", () => {
  assert.strictEqual(tx.chunks(""), null);
  assert.deepStrictEqual(tx.chunks("a".repeat(48001)).map((c) => c.length), [48000, 1]);
  assert.strictEqual(tx.chunks("a".repeat(48000 * 12 + 1)), null);                 // au-delà de 12 morceaux : refusé avant l'envoi
  assert.strictEqual(tx.PNG_MAX, 432000);
  assert.strictEqual(tx.modeOf({ name: "Bad Name", width: 320, height: 256 }), null);
  assert.strictEqual(tx.modeOf({ name: "x", width: 0, height: 256 }), null);
  const m = tx.modeOf(ex.sstv_tx_status.tx.modes[1]);
  assert.deepStrictEqual([m.name, m.width, m.height, m.totS, m.allowed, m.needsAck], ["martin1", 320, 256, 120, true, true]);
  assert.deepStrictEqual(tx.centerCrop(1000, 500, 320, 256), [187, 0, 625, 500]);  // photo plus large : bords coupés
  assert.deepStrictEqual(tx.centerCrop(500, 1000, 320, 256), [0, 300, 500, 400]);  // plus haute : haut et bas coupés
  assert.deepStrictEqual(tx.cropRect(1000, 500, 320, 256, { zoom: 1, cx: NaN, cy: NaN }), [187, 0, 625, 500]);
  assert.deepStrictEqual(tx.cropRect(1000, 500, 320, 256, { zoom: 2, cx: 0, cy: 0 }), [0, 0, 312, 250]);   // reste DANS la photo
  const moved = tx.cropMove(1000, 500, 320, 256, { zoom: 2, cx: 500, cy: 250 }, 100, 0, 1, 625 / 2);
  assert.ok(moved.cx < 500 && moved.zoom === 2);                                 // glisser à droite = voir plus à gauche
  const far = tx.cropMove(1000, 500, 320, 256, { zoom: 1, cx: 500, cy: 250 }, 0, 0, 100, 320);
  assert.strictEqual(far.zoom, tx.ZOOM_MAX);
  const v = tx.values("F4AAA", " ea1xyz ", "595", 14230000, "Martin M1", "IN88gs", Date.UTC(2026, 11, 30, 9, 5));
  assert.deepStrictEqual(v, { CALL: "F4AAA", TO: "EA1XYZ", RST: "595", DATE: "2026-12-30", TIME: "09:05Z", FREQ: "14.230",
                              MODE: "Martin M1", LOC: "IN88gs" });
  assert.strictEqual(tx.values("", "", "", null, "", "", 0).FREQ, "");
  assert.ok(tx.uses([{ text: "{TO} {RST}" }], "TO") && !tx.uses([{ text: "{CALL}" }], "TO"));
  assert.strictEqual(tx.callOf("f4 abc/p!"), "F4ABC/P");
  assert.strictEqual(tx.rstOf("5 9+"), "59+");
});

test("état : fenêtre du TOT une fois, envoi par morceaux, émission, fin et coupure (exemples du contrat)", () => {
  const s = new tx.TxState();
  assert.strictEqual(s.view(), null);                                             // pas offerte
  s.reset(true);
  s.onStatus(ex.sstv_tx_status.tx, "phone");
  let v = s.view();
  assert.deepStrictEqual(v.modes.map((m) => m.name), ["robot36"]);               // Martin M1 demande l'autorisation
  assert.deepStrictEqual(v.longModes.map((m) => m.name), ["martin1"]);
  assert.ok(v.askAck && v.ackText.includes("Martin M1") && v.ackText.includes("120"));
  s.declineAck();
  assert.strictEqual(s.view().askAck, false);
  s.askAgain();
  assert.strictEqual(s.view().askAck, true);
  s.ackSent();
  s.onResult("sstv_tot_ack", 0, { ok: true, tx: Object.assign({}, ex.sstv_tx_status.tx, { ack: true }) }, "phone", refusal);
  v = s.view();
  assert.deepStrictEqual(v.modes.map((m) => m.name), ["robot36", "martin1"]);
  assert.strictEqual(v.askAck, false);
  // envoi : trop lourd refusé avant la station ; sinon morceaux, pourcentage, prête
  assert.strictEqual(s.prepare("robot36", new Uint8Array(500000), "a".repeat(48000 * 13)), null);
  assert.ok(s.view().noticeBad && /trop lourde/.test(s.view().notice));
  const parts = s.prepare("robot36", new Uint8Array(3), "a".repeat(60000));
  assert.strictEqual(parts.length, 2);
  assert.strictEqual(s.view().uploadPct, 0);
  s.onResult("sstv_upload", 0, { ok: true, ready: false, tx: ex.sstv_tx_status.tx }, "phone", refusal);
  assert.strictEqual(s.view().uploadPct, 50);
  s.onResult("sstv_upload", 1, ex.sstv_upload_result, "phone", refusal);
  v = s.view();
  assert.strictEqual(v.uploadPct, null); assert.strictEqual(v.ready, "robot36"); assert.ok(/prête/.test(v.notice));
  // émission
  s.sendSent();
  assert.ok(s.wantsBeats && s.isSending);
  s.onResult("sstv_send", 0, { ok: true, tx: Object.assign({}, ex.sstv_tx_status.tx,
    { sending: { owner: "phone", mode: "robot36", label: "Robot 36", seconds: 36.9 } }) }, "phone", refusal);
  assert.ok(s.isSending && s.view().otherOwner === "");
  s.onMessage(ex.sstv_tx_start);
  s.onMessage(ex.sstv_tx_progress);
  v = s.view();
  assert.ok(v.sending && v.leftS === 74.7 && v.elapsedS === 40.2);
  s.onMessage(ex.sstv_tx_alert);
  assert.ok(s.view().noticeBad && /ALC/.test(s.view().notice));
  s.onMessage(ex.sstv_tx_end, (c) => "coupure " + c);
  v = s.view();
  assert.ok(!s.isSending && !s.wantsBeats && /émise/.test(v.endText) && !v.endBad);
  s.sendSent();
  s.onMessage({ type: "sstv_tx", event: "end", status: "cut", reason: "heartbeat" }, (c) => "coupure " + c);
  assert.ok(s.view().endBad && s.view().endText.includes("coupure heartbeat"));
  // refus du mode du poste : bouton « Passer en … » proposé
  s.sendSent();
  s.onResult("sstv_send", 0, { ok: false, reason: "sstv_mode", detail: "USB" }, "phone", refusal);
  assert.ok(!s.isSending && s.view().modeRefused && s.view().notice === "refus sstv_mode");
  // sans réponse : débloqué, avis
  s.sendSent(); s.onTimeout("sstv_send");
  assert.ok(!s.isSending && /pas répondu/.test(s.view().notice));
  // image d'un autre opérateur ; sortie du mode : tout oublié
  s.onStatus(Object.assign({}, ex.sstv_tx_status.tx, { sending: { owner: "car", mode: "robot36" } }), "phone");
  assert.strictEqual(s.view().otherOwner, "car");
  s.left();
  assert.strictEqual(s.view(), null);
  s.onStatus({ enabled: false }, "phone");
  assert.strictEqual(s.offered, false);
});

// ---- faux document pour le montage du panneau
function fakeDoc() {
  const all = [];
  function make(tag) {
    const n = { tagName: tag, id: "", children: [], hidden: false, disabled: false, className: "", style: {}, attrs: {}, listeners: {}, _text: "",
      value: "", width: 300, height: 150,
      get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); },
      set textContent(v) { this._text = String(v); this.children = []; },
      appendChild(c) { this.children.push(c); return c; },
      append(...cs) { for (const c of cs) this.children.push(c); },
      setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
      addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
      fire(t, e) { for (const f of this.listeners[t] || []) f(e || {}); },
      click() { if (!this.disabled) this.fire("click"); },
      getContext() { return { fillRect() {}, drawImage() {}, clearRect() {}, measureText: () => ({ width: 10 }), fillText() {}, strokeText() {} }; },
      toBlob(cb) { cb({ arrayBuffer: async () => new Uint8Array([137, 80, 78, 71]).buffer }); },
      getBoundingClientRect() { return { width: 640 }; } };
    all.push(n);
    return n;
  }
  const hiddenUp = (n) => { let p = n; while (p) { if (p.hidden) return true; p = all.find((x) => x.children.includes(p)); } return false; };
  const doc = { getElementById: (id) => all.find((n) => n.id === id) || null, createElement: make };
  make("div").id = "sstv-tx";
  doc.button = (text) => all.find((n) => n.tagName === "button" && n._text.startsWith(text) && !hiddenUp(n));
  doc.shown = (text) => all.some((n) => n._text.includes(text) && !hiddenUp(n));
  doc.input = (type) => all.find((n) => n.tagName === "input" && n.type === type);
  return doc;
}

test("panneau : autorisation du TOT, mode, photo cadrée, envoi, Émettre, STOP, « Passer en … »", async () => {
  globalThis.createImageBitmap = async (src) => (src && src.photo ? { width: 1000, height: 500 } : { width: 320, height: 240 });
  globalThis.Blob = globalThis.Blob || function Blob() {};
  const doc = fakeDoc();
  const sent = [];
  const state = new tx.TxState();
  state.reset(true);
  state.onStatus(ex.sstv_tx_status.tx, "phone");
  const c = { connected: true, sstvTxOffered: true, state: { rig: { frequency_hz: 14230000, mode: "USB" } }, ui: { log() {} },
    sstvTxView: () => state.view(), digitalRigMode: () => "PKTUSB",
    sstv: async (a) => { sent.push("sstv " + a); return { ok: true, templates: [] }; },
    sstvTemplate: async () => null,
    sstvTxAck: async () => { sent.push("ack"); state.ackSent(); return {}; },
    sstvTxDecline: () => { sent.push("decline"); state.declineAck(); },
    sstvTxAskAgain: () => { sent.push("again"); state.askAgain(); },
    sstvTxPrepare: async (mode, bytes) => { sent.push("prepare " + mode + " " + bytes.length); return {}; },
    sstvTxSend: async (mode) => { sent.push("send " + mode); return {}; },
    sstvTxStop: async () => { sent.push("stop"); return {}; },
    sstvTxClearReason: () => { sent.push("clear"); state.reason = ""; },
    setMode: async (mode, pb) => { sent.push("mode " + mode + " " + pb); return { ok: true }; } };
  const ui = tx.mount(doc, c);
  ui.render();
  assert.strictEqual(doc.getElementById("sstv-tx").hidden, false);
  assert.ok(doc.shown("TOT des images SSTV"));                                     // fenêtre une fois au passage en mode SSTV
  doc.button("Non, modes courts").click();
  assert.strictEqual(sent.pop(), "decline");
  ui.render();
  assert.ok(!doc.shown("TOT des images SSTV"));
  doc.button("Autoriser les modes longs").click();
  ui.render();
  doc.button("Autoriser").click();
  assert.strictEqual(sent.pop(), "ack");
  assert.ok(doc.button("Robot 36 · 37 s"));
  assert.ok(!doc.button("Martin M1"));                                             // pas encore autorisé par la station
  // photo du PC : éditeur, puis « Utiliser cette image » = envoi à la station (n'émet rien)
  const file = doc.input("file");
  file.files = [{ photo: true }];
  file.fire("change");
  await flush(); await flush();
  assert.ok(doc.shown("Glisse la photo"));
  assert.ok(doc.shown("Sans gabarit"));
  doc.button("Utiliser cette image").click();
  await flush(); await flush();
  assert.strictEqual(sent.pop(), "prepare robot36 4");
  // image prête : aperçu, « Émettre l'image »
  state.prepare("robot36", new Uint8Array([1, 2]), "AAAA");
  state.onResult("sstv_upload", 0, ex.sstv_upload_result, "phone", refusal);
  ui.render(); await flush(); await flush();
  doc.button("Émettre l'image").click();
  assert.strictEqual(sent.pop(), "send robot36");
  // pendant l'image : bandeau et STOP seulement
  state.sendSent(); state.onMessage(ex.sstv_tx_start); ui.render();
  assert.ok(doc.shown("ÉMISSION SSTV"));
  assert.ok(!doc.button("Émettre l'image") && !doc.button("Utiliser cette image"));
  doc.button("STOP").click();
  assert.strictEqual(sent.pop(), "stop");
  state.onMessage({ type: "sstv_tx", event: "end", status: "cut", reason: "sstv_stop" }, () => "STOP"); ui.render();
  assert.ok(!doc.button("STOP"));
  // refus du mode du poste : « Passer en PKTUSB » = commande de mode ordinaire
  state.onResult("sstv_send", 0, { ok: false, reason: "sstv_mode" }, "phone", refusal); ui.render();
  doc.button("Passer en PKTUSB").click();
  await flush();
  assert.deepStrictEqual(sent.slice(-2), ["mode PKTUSB 0", "clear"]);
  // image d'un autre opérateur : Émettre grisé ; fonction absente : panneau caché
  state.onStatus(Object.assign({}, ex.sstv_upload_result.tx, { sending: { owner: "car" } }), "phone"); ui.render();
  assert.ok(doc.shown("car"));
  c.sstvTxOffered = false; ui.render();
  assert.strictEqual(doc.getElementById("sstv-tx").hidden, true);
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); console.log("OK    " + name); } catch (e) { failed++; console.log("ÉCHEC " + name + "\n" + (e && e.stack)); }
  }
  console.log((tests.length - failed) + "/" + tests.length + " tests de l'émission SSTV (page) réussis");
  process.exit(failed ? 1 : 0);
})();
