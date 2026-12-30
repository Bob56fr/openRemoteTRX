// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Tests du mode FT8 de la page (ft8.js, lots W5a-W5b) : `node tests/js/ft8_test.js`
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


// ---- émission (lot W5b)

test("messages proposés : CQ, réponses de l'enchaînement, parités, texte libre (comme Ft8Msgs de l'application)", () => {
  assert.strictEqual(ft8.normalize("  cq   f4xyz in88 "), "CQ F4XYZ IN88");
  assert.strictEqual(ft8.cq("F4XYZ", "IN88"), "CQ F4XYZ IN88");
  assert.strictEqual(ft8.report(-5.4), "-05"); assert.strictEqual(ft8.report(3), "+03");
  assert.strictEqual(ft8.report(null), "-10"); assert.strictEqual(ft8.report(-60), "-30"); assert.strictEqual(ft8.report(99), "+49");
  const mk = (o) => Object.assign({ startMs: T0, db: -12, msg: "", from: "", toMe: false }, o);
  assert.strictEqual(ft8.reply(mk({ msg: "CQ K1ABC FN42", from: "K1ABC" }), "F4XYZ", "IN88"), "K1ABC F4XYZ IN88");
  assert.strictEqual(ft8.reply(mk({ msg: "F4XYZ K1ABC FN42", from: "K1ABC", toMe: true }), "F4XYZ", "IN88"), "K1ABC F4XYZ -12");
  assert.strictEqual(ft8.reply(mk({ msg: "F4XYZ K1ABC -08", from: "K1ABC", toMe: true }), "F4XYZ", "IN88"), "K1ABC F4XYZ R-12");
  assert.strictEqual(ft8.reply(mk({ msg: "F4XYZ K1ABC R-08", from: "K1ABC", toMe: true }), "F4XYZ", "IN88"), "K1ABC F4XYZ RR73");
  assert.strictEqual(ft8.reply(mk({ msg: "F4XYZ K1ABC RR73", from: "K1ABC", toMe: true }), "F4XYZ", "IN88"), "K1ABC F4XYZ 73");
  assert.strictEqual(ft8.reply(mk({ msg: "F4XYZ K1ABC 73", from: "K1ABC", toMe: true }), "F4XYZ", "IN88"), null);   // fini
  assert.strictEqual(ft8.reply(mk({ msg: "CQ F4XYZ IN88", from: "F4XYZ" }), "F4XYZ", "IN88"), null);                // le nôtre
  assert.strictEqual(ft8.reply(mk({ msg: "TNX 73", from: "" }), "F4XYZ", "IN88"), null);
  assert.strictEqual(ft8.reply(mk({ msg: "CQ K1ABC FN42", from: "K1ABC" }), "", "IN88"), null);                     // sans indicatif
  assert.strictEqual(ft8.qsoWith(mk({ msg: "CQ K1ABC FN42", from: "k1abc" }), "F4XYZ", "IN88"), "K1ABC");
  assert.strictEqual(ft8.qsoWith(mk({ msg: "F4XYZ K1ABC 73", from: "K1ABC", toMe: true }), "F4XYZ", "IN88"), null);
  assert.strictEqual(ft8.replyParity({ startMs: 0 }), 1); assert.strictEqual(ft8.replyParity({ startMs: 15000 }), 0);
  assert.strictEqual(ft8.nextParity(1000), 1); assert.strictEqual(ft8.nextParity(16000), 0);
  assert.ok(ft8.freeOk("TNX BOB 73")); assert.ok(!ft8.freeOk("TROP LONG POUR FT8")); assert.ok(!ft8.freeOk("É"));
  assert.ok(ft8.sendable("K1ABC F4XYZ RR73", "F4XYZ")); assert.ok(ft8.sendable("TNX 73", "F4XYZ"));
  assert.ok(!ft8.sendable("K1ABC EA3XYZ RR73 BLA", "F4XYZ")); assert.ok(!ft8.sendable("", "F4XYZ"));
  assert.strictEqual(ft8.parityText(0), ":00 / :30"); assert.strictEqual(ft8.parityText(1), ":15 / :45");
});

test("journal de l'émission : envoyé, sauté, refus, alerte, fin du QSO et sa fiche, désarmement dit une fois", () => {
  const log = new ft8.TxLog((c) => "coupure " + c, (c, d) => "refus " + c + (d ? " " + d : ""));
  assert.strictEqual(log.message({ type: "ft8_tx_sent", message: "CQ F4XYZ IN88", start_ms: T0 }), null);
  assert.ok(log.events[0].text.includes("142315") && !log.events[0].bad);
  log.message({ type: "ft8_tx_skipped", message: "CQ F4XYZ IN88", why: "late" });
  assert.ok(log.events[0].bad);
  const refused = log.message({ type: "ft8_tx_refused", reason: "out_of_band", detail: "x" });
  assert.strictEqual(refused[1], "warn"); assert.strictEqual(log.notice, "refus out_of_band x"); assert.ok(log.noticeBad);
  log.result({ ok: false, reason: "ft8_not_armed" }); assert.strictEqual(log.notice, "refus ft8_not_armed");
  log.result(null); assert.strictEqual(log.notice, "refus ft8_not_armed");     // rien envoyé : rien changé
  log.result({ ok: true }); assert.strictEqual(log.notice, "");
  const end = log.message({ type: "ft8_qso", state: "done", reason: "ft8_qso_done", qso: { call: "K1ABC" },
                           record: { call: "K1ABC", freq_hz: 14075500, rst_sent: "-12", rst_rcvd: "-08", time_on_ms: T0, time_off_ms: T0 + 60000 } });
  assert.ok(log.qsoEnd.includes("K1ABC") && !log.qsoEndBad);
  assert.ok(log.qsoRecord.includes("14,0755") && log.qsoRecord.includes("14:23–14:24"));
  assert.ok(end[0].includes(log.qsoRecord));
  log.message({ type: "ft8_tx_state", armed: false, reason: "ft8_qso_done" });
  assert.strictEqual(log.notice, "");                                         // fin déjà dite : pas répétée
  log.qsoSent(); assert.strictEqual(log.qsoEnd, "");
  log.message({ type: "ft8_qso", state: "stopped", reason: "ft8_stop", qso: {} });
  assert.ok(log.qsoEnd.includes("STOP") && !log.qsoEndBad);
  log.message({ type: "ft8_qso", state: "stopped", reason: "heartbeat", qso: {} });
  assert.ok(log.qsoEnd.includes("coupure heartbeat") && log.qsoEndBad);
  log.message({ type: "ft8_tx_state", armed: false, reason: "ft8_idle" });
  assert.strictEqual(log.notice, "coupure ft8_idle"); assert.ok(log.noticeBad);
  log.message({ type: "ft8_tx_state", armed: false, reason: "ft8_stop" });
  assert.ok(!log.noticeBad);
  assert.strictEqual(log.message({ type: "ft8_tx_state", armed: true }), null);
  assert.strictEqual(log.message({ type: "autre" }), null);
  for (let i = 0; i < 30; i++) log.message({ type: "ft8_tx_sent", message: "M" + i, start_ms: T0 });
  assert.strictEqual(log.events.length, 20);
});

// ---- faux document pour le montage du panneau
function fakeDoc() {
  const all = [];
  function make(tag) {
    const n = { tagName: tag, id: "", children: [], hidden: false, disabled: false, open: false, value: "", className: "", style: {},
      attrs: {}, listeners: {}, _text: "",
      get textContent() { return this._text + this.children.map((c) => c.textContent).join(""); },
      set textContent(v) { this._text = String(v); this.children = []; },
      appendChild(c) { this.children.push(c); return c; },
      setAttribute(k, v) { this.attrs[k] = String(v); }, getAttribute(k) { return k in this.attrs ? this.attrs[k] : null; },
      removeAttribute(k) { delete this.attrs[k]; },
      addEventListener(t, f) { (this.listeners[t] = this.listeners[t] || []).push(f); },
      fire(t, ev) { for (const f of this.listeners[t] || []) f(ev || { key: "", preventDefault() {} }); },
      click() { if (!this.disabled) this.fire("click"); } };
    all.push(n);
    return n;
  }
  const doc = { getElementById: (id) => all.find((n) => n.id === id) || null, createElement: make };
  for (const id of ["digital-buttons", "ft8-notice", "sec-ft8", "ft8-head", "ft8-clock", "ft8-system", "ft8-slot-bar", "ft8-slot",
                    "ft8-notes", "ft8-filters", "ft8-new-hint", "ft8-list", "ft8-tx"]) make("div").id = id;
  doc.find = (pred) => all.filter(pred);
  doc.button = (text) => all.find((n) => n.tagName === "button" && n._text === text && !hiddenUp(n));
  function hiddenUp(n) { let p = n; while (p) { if (p.hidden) return true; p = all.find((x) => x.children.includes(p)); } return false; }
  doc.visible = (n) => !hiddenUp(n);
  return doc;
}

function fakeClient() {
  const c = { connected: true, ft8Offered: true, ft8TxOffered: true, ft8QsoOffered: true, clientId: "web1",
    ft8Hello: { callsign: "F4XYZ", locator: "IN88", tx: true }, ft8Arming: false, sent: [], logs: [],
    state: { ft8: { on: true, mode: "PKTUSB", tx: { armed: false } }, rig: { frequency_hz: 14074000, mode: "PKTUSB" } },
    ui: { log(t, l) { c.logs.push([t, l]); } }, view: () => ({}),
    ft8Set: (on) => { c.sent.push(["set", on]); return Promise.resolve({ ok: true }); },
    ft8Arm: (hz) => { c.sent.push(["arm", hz]); return Promise.resolve({ ok: false, reason: "ft8_clock" }); },
    ft8Send: (m, p) => { c.sent.push(["send", m, p]); return Promise.resolve({ ok: true }); },
    ft8QsoCq: (p) => { c.sent.push(["qso_cq", p]); return Promise.resolve({ ok: true }); },
    ft8QsoReply: (r) => { c.sent.push(["qso_reply", r.startMs, r.msg]); return Promise.resolve({ ok: true }); },
    ft8StopAfter: () => { c.sent.push(["stop_after"]); return Promise.resolve({ ok: true }); },
    ft8Stop: () => { c.sent.push(["stop"]); return Promise.resolve({ ok: true }); },
    ft8TxActive: () => !!(c.state.ft8.tx.armed && c.state.ft8.tx.owner === "web1"),
    cutText: (x) => "coupure " + x, refusalText: (x) => "refus " + x };
  return c;
}

const flush = () => new Promise((r) => setImmediate(r));

test("panneau d'émission : armer, répondre au message cliqué, QSO auto, STOP ; rubrique fermée = désarmé", async () => {
  const realSet = globalThis.setInterval, realClear = globalThis.clearInterval;
  globalThis.setInterval = () => 1; globalThis.clearInterval = () => {};
  try {
    const doc = fakeDoc(), c = fakeClient();
    const store = new Map();
    const ui = ft8.mount(doc, c, { get: (k, f) => (store.has(k) ? store.get(k) : f), set: (k, v) => store.set(k, v) });
    ui.state();
    const tx = doc.getElementById("ft8-tx");
    assert.strictEqual(tx.hidden, false);
    assert.ok(doc.button("Armer FT8"));
    doc.button("+").click();
    assert.strictEqual(store.get("trx.ft8.txhz"), "1550");
    doc.button("Armer FT8").click();
    await flush();
    assert.deepStrictEqual(c.sent.pop(), ["arm", 1550]);
    assert.ok(tx.textContent.includes("refus ft8_clock"));                 // refus montré dans le panneau
    // armé par cette page : messages cliquables, réponse proposée, QSO auto
    c.state.ft8.tx = { armed: true, owner: "web1", tx_hz: 1550, sent: 0, skipped: 0, level_dbfs: -14 };
    ui.decodes({ cycle: { start_ms: T0 }, pass: 1, items: [{ db: -9, hz: 1200, msg: "CQ K1ABC FN42", from: "K1ABC", cq: "" }] });
    assert.ok(!doc.button("Armer FT8"));
    assert.ok(doc.button("STOP"));
    const li = doc.find((n) => n.tagName === "li" && String(n.className).includes("pick"))[0];
    assert.ok(li);
    li.fire("click");
    assert.ok(doc.button("Répondre : K1ABC F4XYZ IN88"));
    assert.ok(doc.button("QSO auto avec K1ABC"));
    doc.button("Répondre : K1ABC F4XYZ IN88").click();
    assert.deepStrictEqual(c.sent.pop(), ["send", "K1ABC F4XYZ IN88", 0]);   // parité opposée au créneau T0 (impair)
    assert.ok(!doc.find((n) => n._text.startsWith("Répondre")).some(doc.visible));   // choix effacé après l'envoi
    li.fire("click");
    doc.find((n) => n.tagName === "li" && String(n.className).includes("pick"))[0].fire("click");
    // texte saisi : refusé tant qu'il n'est pas transmissible, Entrée envoie
    const input = doc.find((n) => n.tagName === "input")[0];
    input.value = "ceci est beaucoup trop long"; input.fire("input");
    assert.ok(doc.button("Envoyer").disabled);
    input.value = "tnx 73"; input.fire("input");
    assert.strictEqual(input.value, "TNX 73");
    input.fire("keydown", { key: "Enter", preventDefault() {} });
    assert.strictEqual(c.sent.pop()[1], "TNX 73");
    assert.strictEqual(input.value, "");
    doc.button("QSO auto : appeler CQ").click();
    assert.strictEqual(c.sent.pop()[0], "qso_cq");
    // QSO en cours : commandes manuelles cachées, STOP et « Arrêter après ce créneau » restent
    c.state.ft8.tx.qso = { kind: "cq", call: "", cq_count: 1, done: false, next: "CQ F4XYZ IN88", tx_count: 1, repeats: 0,
                           others: [], limits: { cq_max: 4, retries: 4, max_tx: 12 } };
    ui.state();
    assert.ok(!doc.button("Appeler CQ"));
    assert.ok(tx.textContent.includes("1 sur 4"));
    doc.button("Arrêter après ce créneau").click();
    assert.deepStrictEqual(c.sent.pop(), ["stop_after"]);
    c.state.ft8.tx.stop_after = true; ui.state();
    assert.ok(!doc.button("Arrêter après ce créneau"));
    doc.button("STOP").click();
    assert.deepStrictEqual(c.sent.pop(), ["stop"]);
    ui.tx({ type: "ft8_qso", state: "stopped", reason: "ft8_stop", qso: {} });
    assert.ok(c.logs.some(([t]) => t.includes("STOP")));
    // rubrique fermée (ou autre onglet du modèle B) pendant l'armement : désarmé
    const sec = doc.getElementById("sec-ft8");
    sec.open = false; sec.fire("toggle");
    assert.deepStrictEqual(c.sent.pop(), ["stop"]);
    // armé par un autre opérateur : montré, aucun bouton d'armement utilisable
    c.state.ft8.tx = { armed: true, owner: "phone" };
    ui.state();
    assert.ok(tx.textContent.includes("phone"));
    assert.ok(doc.button("Armer FT8").disabled);
    sec.open = false; sec.fire("toggle");
    assert.strictEqual(c.sent.length, 0);                                     // rien à désarmer pour cette page
    // émission non offerte (station sans ft8_tx) : panneau caché, avis « réception seule »
    c.ft8TxOffered = false; c.state.ft8.tx = null;
    ui.state();
    assert.strictEqual(tx.hidden, true);
    assert.ok(doc.getElementById("ft8-notes").textContent.includes("Réception seule"));
  } finally { globalThis.setInterval = realSet; globalThis.clearInterval = realClear; }
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); console.log("OK    " + name); } catch (e) { failed++; console.log("ÉCHEC " + name + "\n" + (e && e.stack)); }
  }
  console.log((tests.length - failed) + "/" + tests.length + " tests du mode FT8 (page) réussis");
  process.exit(failed ? 1 : 0);
})();
