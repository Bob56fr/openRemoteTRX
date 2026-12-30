// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Mode FT8 dans la page, lots W5a (réception) et W5b (émission ; docs/ft8-cahier-des-charges.md § 4, § 6, § 7, § 12,
// § 26, décision 21 ; docs/protocole.md § 31, § 33). La STATION décode ; la page lit `state.ft8`, garde les messages des derniers créneaux (`ft8_decodes`) et
// envoie `ft8_set`. Bouton « FT8 » à côté des modes (opérateurs, fonction `ft8`), allumé d'après `state.ft8.on`
// (jamais d'après une supposition) ; rubrique « FT8 » (onglet F6 du modèle B) : horloge, créneau, filtres, liste.
// Les visiteurs voient la liste quand la station est en FT8, sans bouton. ÉMISSION (W5b) : panneau des opérateurs,
// mêmes commandes que l'application (`ft8_arm`, `ft8_send`, `ft8_qso`, `ft8_stop_after`, `ft8_stop`, envoyées par
// client.js) ; la page PROPOSE les messages, la station revérifie tout et chaque créneau reste une prise d'émission
// normale ; « Émission autorisée » exigée ; rubrique fermée, case décochée ou page masquée = désarmé (`ft8_stop`).
// Même logique que l'application (android/logic/.../Ft8.kt) ; calculs purs testés sous Node (tests/js/ft8_test.js).
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);
  const SLOT_MS = 15000;
  const MAX_ROWS = 400;
  const SHOWN_MAX = 150;
  const FILTERS = ["all", "cq", "me", "new"];

  function two(n) { return String(n).padStart(2, "0"); }

  /* « 142315 » : début UTC du créneau, comme WSJT-X. */
  function utc(ms) {
    const d = new Date(Number.isFinite(ms) ? ms : 0);
    return two(d.getUTCHours()) + two(d.getUTCMinutes()) + two(d.getUTCSeconds());
  }
  function utcColon(ms) { const u = utc(ms); return u.slice(0, 2) + ":" + u.slice(2, 4) + ":" + u.slice(4); }   // i18n-ok

  function slotSecond(nowMs) { return Math.floor((nowMs % SLOT_MS) / 1000); }

  function level(clock) {
    const l = clock && clock.level;
    return l === "green" ? "ok" : l === "orange" ? "warn" : l === "red" ? "bad" : "unknown";   // i18n-ok
  }

  function seconds(v) { return (v > 0 ? "+" : v < 0 ? "−" : "") + I18N.decimal(Math.abs(v), 1) + " s"; }   // i18n-ok

  function clockText(clock) {
    const off = clock && Number.isFinite(clock.offset_s) ? clock.offset_s : null;
    if (off === null) return I18N.t("ft8.clock_unknown");
    return I18N.t(level(clock) === "bad" ? "ft8.clock_bad" : "ft8.clock", { offset: seconds(off) });
  }

  function systemText(sys) {
    if (!sys || typeof sys.synced !== "boolean") return "";
    return I18N.t(sys.synced ? "ft8.system_synced" : "ft8.system_unsynced");
  }

  function engineText(engine) {
    return engine === "absent" ? I18N.t("ft8.engine_absent") : engine === "panne" ? I18N.t("ft8.engine_fault") : "";
  }

  function secondPassText(state) {
    return state === "on" ? I18N.t("ft8.pass2_on") : state === "panne" ? I18N.t("ft8.pass2_fault") : "";
  }

  function newOf(v) {
    if (typeof v === "string") return v === "country" || v === "call" ? v : null;
    return v === false ? "" : null;
  }

  /* Une entrée de `items` ; null si illisible (le reste du créneau est gardé). */
  function row(o, startMs, pass) {
    if (!o || typeof o !== "object") return null;
    const s = (k) => (typeof o[k] === "string" ? o[k] : "");
    const msg = s("msg").trim().slice(0, 40);
    if (!msg || !Number.isFinite(o.hz)) return null;
    return { startMs: startMs, db: Number.isFinite(o.db) ? Math.round(o.db) : null, dt: Number.isFinite(o.dt) ? o.dt : 0,
             hz: Math.round(o.hz), msg: msg, from: s("from").slice(0, 16), to: s("to").slice(0, 16), grid: s("grid").slice(0, 6),
             cq: typeof o.cq === "string", toMe: o.to_me === true, country: s("country").slice(0, 40),
             km: Number.isFinite(o.km) ? Math.round(o.km) : null, pass: Number.isInteger(o.pass) ? o.pass : pass, new: newOf(o.new) };
  }

  /* Ligne d'un message : « 142315  -10   0,1  1200  CQ K1ABC FN42 ». */
  function rowText(r) {
    const db = r.db === null ? "  ?" : String((r.db > 0 ? "+" : "") + r.db).padStart(3);
    return utc(r.startMs) + "  " + db + "  " + I18N.decimal(r.dt, 1).padStart(4) + "  " + String(r.hz).padStart(4) + "  " + r.msg;   // i18n-ok
  }

  function newText(r) { return r.new === "country" ? I18N.t("ft8.new_country") : r.new === "call" ? I18N.t("ft8.new_call") : ""; }
  function isNew(r) { return r.new === "country" || r.new === "call"; }
  function newKnown(rows) { return rows.some((r) => r.new !== null); }

  /* Seconde ligne : nouveau, pays et distance ; vide si inconnus. */
  function whereText(r) {
    return [newText(r), r.country, r.km !== null ? I18N.t("ft8.km", { km: r.km }) : ""].filter((x) => x).join(" · ");   // i18n-ok
  }

  function filter(rows, f) {
    if (f === "cq") return rows.filter((r) => r.cq);
    if (f === "me") return rows.filter((r) => r.toMe);
    if (f === "new") return rows.filter(isNew);
    return rows;
  }

  /* Messages des derniers créneaux, le plus récent en tête. Passe 1 = liste du créneau (remplace celle déjà reçue pour
     ce créneau : renvoi à la reconnexion) ; passe 2 = AJOUTS de jt9 et nouveaux SNR (`updates`). */
  function Book() { this.rows = []; }
  Book.prototype.clear = function () { this.rows = []; };
  Book.prototype.add = function (msg) {
    const start = msg && msg.cycle && Number.isFinite(msg.cycle.start_ms) ? msg.cycle.start_ms : null;
    if (start === null) return false;
    const pass = Number.isInteger(msg.pass) ? msg.pass : 1;
    const items = (Array.isArray(msg.items) ? msg.items : []).map((o) => row(o, start, pass)).filter((r) => r);
    const others = this.rows.filter((r) => r.startMs !== start);
    let slot = this.rows.filter((r) => r.startMs === start);
    if (pass <= 1) {
      slot = items;
    } else {
      const known = new Set(slot.map((r) => r.msg));
      slot = slot.concat(items.filter((r) => { if (known.has(r.msg)) return false; known.add(r.msg); return true; }));
      const updates = new Map();
      for (const u of Array.isArray(msg.updates) ? msg.updates : []) {
        if (u && typeof u.msg === "string" && Number.isFinite(u.db)) updates.set(u.msg, Math.round(u.db));
      }
      if (updates.size) slot = slot.map((r) => (updates.has(r.msg) ? Object.assign({}, r, { db: updates.get(r.msg) }) : r));
    }
    slot.sort((a, b) => (b.db === null ? -99 : b.db) - (a.db === null ? -99 : a.db));
    this.rows = slot.concat(others).sort((a, b) => b.startMs - a.startMs).slice(0, MAX_ROWS);
    return true;
  };

  // ---- émission (lot W5b) : messages PROPOSÉS, comme Ft8Msgs de l'application ; la station a le dernier mot
  const FREE_MAX = 13;
  const REPORT = /^[+-][0-9]{2}$/;
  const R_REPORT = /^R[+-][0-9]{2}$/;
  const FREE = /^[0-9A-Z +\-./?]*$/;

  function normalize(text) { return String(text || "").toUpperCase().trim().split(/\s+/).filter((w) => w).join(" "); }

  /* Report d'après le SNR reçu : « -05 », « +03 » (borné à -30 … +49, comme l'encodeur de la station). */
  function report(db) {
    const v = Math.max(-30, Math.min(49, Number.isFinite(db) ? Math.round(db) : -10));
    return (v < 0 ? "-" : "+") + two(Math.abs(v));
  }

  function cq(call, grid) { return normalize("CQ " + call + " " + grid); }   // i18n-ok

  /* Parité de la RÉPONSE à un message reçu : l'autre moitié des créneaux. */
  function replyParity(r) { return (Math.floor(r.startMs / SLOT_MS) % 2 + 1) % 2; }

  /* Parité du créneau qui suit l'instant `nowMs`. */
  function nextParity(nowMs) { return (Math.floor(nowMs / SLOT_MS) + 1) % 2; }

  /* Réponse proposée à `r` (CQ -> locator -> report -> R-report -> RR73 -> 73) ; null s'il n'y a rien à répondre
     (73 reçu, message sans émetteur, ou notre propre message). */
  function reply(r, call, grid) {
    if (!r || !call) return null;
    const their = String(r.from || "").toUpperCase();
    if (!their || their === call) return null;
    if (!r.toMe) return normalize(their + " " + call + " " + grid);
    const words = normalize(r.msg).split(" ");
    const last = words[words.length - 1] || "";
    if (last === "73") return null;
    if (last === "RR73" || last === "RRR") return their + " " + call + " 73";   // i18n-ok
    if (R_REPORT.test(last)) return their + " " + call + " RR73";               // i18n-ok
    if (REPORT.test(last)) return their + " " + call + " R" + report(r.db);
    return their + " " + call + " " + report(r.db);
  }

  /* QSO enchaîné possible avec `r` (même règle que la réponse manuelle) : indicatif du correspondant, ou null. */
  function qsoWith(r, call, grid) { return reply(r, call, grid) !== null ? String(r.from).toUpperCase() : null; }

  /* Texte libre transmissible (13 caractères au plus, « 0-9 A-Z espace + - . / ? »). */
  function freeOk(text) { const m = normalize(text); return m.length > 0 && m.length <= FREE_MAX && FREE.test(m); }

  /* Message saisi acceptable à l'envoi : standard de la station (contient son indicatif) ou texte libre. */
  function sendable(text, call) {
    const m = normalize(text);
    if (!m || m.length > 40) return false;
    const words = m.split(" ");
    return (!!call && words.length >= 2 && words.length <= 4 && words.includes(call)) || freeOk(m);
  }

  function parityText(p) { return I18N.t(p === 1 ? "ft8.tx_parity_1" : "ft8.tx_parity_0"); }

  /* Fiche envoyée au journal par la station : « EA3XYZ, 14.0755 MHz, envoyé -12, reçu -08, 10:35–10:36 UTC ». */
  function recordText(r) {
    if (!r || typeof r !== "object" || typeof r.call !== "string" || !r.call) return "";
    const hm = (ms) => (Number.isFinite(ms) ? utc(ms).slice(0, 2) + ":" + utc(ms).slice(2, 4) : "?");   // i18n-ok
    const s = (k) => (typeof r[k] === "string" ? r[k].slice(0, 4) : "");
    return I18N.t("ft8.qso_record", { call: r.call.slice(0, 20), freq: Number.isFinite(r.freq_hz) ? I18N.decimal(r.freq_hz / 1e6, 4) : "?",
                                       sent: s("rst_sent"), rcvd: s("rst_rcvd"), on: hm(r.time_on_ms), off: hm(r.time_off_ms) });
  }

  /* Cadre d'un QSO enchaîné par la station (`state.ft8.tx.qso`). */
  function qsoView(q) {
    const lim = (q && q.limits) || {};
    const call = typeof q.call === "string" ? q.call.slice(0, 20) : "";
    const who = call + (q.grid ? " (" + String(q.grid).slice(0, 6) + ")" : "");   // i18n-ok
    const title = call ? I18N.t("ft8.qso_title_with", { who: who })
      : I18N.t("ft8.qso_title_cq", { count: q.cq_count || 0, max: lim.cq_max || "?" });
    const reports = q.rst_sent || q.rst_rcvd ? I18N.t("ft8.qso_reports", { sent: q.rst_sent || "…", rcvd: q.rst_rcvd || "…" }) : "";   // i18n-ok
    const others = Array.isArray(q.others) && q.others.length
      ? I18N.t("ft8.qso_others", { calls: q.others.slice(0, 5).map((c) => String(c).slice(0, 20)).join(", ") }) : "";   // i18n-ok
    return { title: title, reports: reports, next: q.next ? I18N.t("ft8.qso_next", { message: String(q.next).slice(0, 40) }) : "",
             counts: I18N.t("ft8.qso_counts", { tx: q.tx_count || 0, max: lim.max_tx || "?", repeats: q.repeats || 0, retries: lim.retries || "?" }),
             others: others };
  }

  // Ce que la page retient de l'émission FT8 : derniers événements, refus, fin du QSO (comme Ft8TxClient).
  // cut(code) et refusal(code, detail) : textes des coupures et des refus de la station (catalogue client.*).
  function TxLog(cut, refusal) { this.cut = cut; this.refusal = refusal; this.reset(); }
  TxLog.prototype.reset = function () {
    this.notice = ""; this.noticeBad = false; this.events = []; this.qsoEnd = ""; this.qsoEndBad = false; this.qsoRecord = ""; this.qsoReason = "";
  };
  /* `ft8_qso` envoyé : la fin du QSO précédent n'est plus montrée. */
  TxLog.prototype.qsoSent = function () { this.notice = ""; this.qsoEnd = ""; this.qsoEndBad = false; this.qsoRecord = ""; this.qsoReason = ""; };
  /* Les motifs FT8 disent déjà « FT8 désarmé » (pas de « FT8 désarmé : FT8 désarmé »). */
  TxLog.prototype.disarmText = function (reason) {
    return String(reason).startsWith("ft8_") ? this.cut(reason) : I18N.t("ft8.tx_disarmed", { reason: this.cut(reason) });
  };
  TxLog.prototype.event = function (text, bad) {
    this.events.unshift({ text: text, bad: bad });
    if (this.events.length > 20) this.events.length = 20;
  };
  /* Réponse à une commande (null = rien envoyé) ; refus = avis en rouge. */
  TxLog.prototype.result = function (res) {
    if (res === null || res === undefined) return;
    if (res.ok) { this.notice = ""; return; }
    this.notice = this.refusal(res.reason, res.detail); this.noticeBad = true;
  };
  /* Message `ft8_tx_*` ou `ft8_qso` (au seul client armé) ; rend [texte, niveau] pour le journal de la page, ou null. */
  TxLog.prototype.message = function (msg) {
    const s = (k) => (msg && typeof msg[k] === "string" ? msg[k] : "");
    switch (msg && msg.type) {
      case "ft8_tx_sent":
        this.event(I18N.t("ft8.tx_sent", { time: Number.isFinite(msg.start_ms) ? utc(msg.start_ms) : "?", message: s("message").slice(0, 40) }), false);
        return null;
      case "ft8_tx_skipped":
        this.event(I18N.t("ft8.tx_skipped", { message: s("message").slice(0, 40) }), true);
        return null;
      case "ft8_tx_refused":
        this.notice = this.refusal(s("reason"), s("detail").slice(0, 300)); this.noticeBad = true; this.event(this.notice, true);
        return [I18N.t("ft8.tx_refused_log", { detail: this.notice }), "warn"];
      case "ft8_tx_alert":
        this.notice = s("alert").slice(0, 300); this.noticeBad = true; this.event(this.notice, true);
        return [this.notice, "warn"];
      case "ft8_qso": {
        const q = msg.qso && typeof msg.qso === "object" ? msg.qso : {};
        const call = typeof q.call === "string" ? q.call.slice(0, 20) : "";
        const done = s("state") === "done";
        const why = s("reason");
        this.qsoReason = why;
        this.qsoEnd = done ? I18N.t("ft8.qso_done", { call: call || "?" })
          : why === "ft8_stop" ? I18N.t("ft8.qso_stopped_stop")
            : why.startsWith("ft8_") ? this.cut(why) : I18N.t("ft8.qso_stopped", { reason: this.cut(why) });
        this.qsoEndBad = !done && !["ft8_stop", "ft8_stop_after", "ft8_qso_manual"].includes(why);
        this.qsoRecord = recordText(msg.record);
        this.event(this.qsoEnd, this.qsoEndBad);
        return [[this.qsoEnd, this.qsoRecord].filter((x) => x).join(" — "), this.qsoEndBad ? "warn" : ""];   // i18n-ok
      }
      case "ft8_tx_state": {
        if (msg.armed !== false) return null;
        const why = s("reason");
        // désarmement qui suit la fin d'un QSO déjà montrée : pas répété
        this.notice = this.qsoEnd && why === this.qsoReason && why !== "ft8_stop" ? "" : this.disarmText(why);
        this.noticeBad = !["ft8_stop", "ft8_stop_after", "ft8_off"].includes(why);
        return [I18N.t("ft8.tx_disarmed", { reason: this.cut(why) }), ""];
      }
      default:
        return null;
    }
  };

  /* Ce que le panneau d'émission montre ; null = pas offert (visiteur, station sans `ft8_tx`, émission non permise). */
  function txView(client) {
    if (!client || !client.ft8TxOffered) return null;
    const h = client.ft8Hello || {};
    const st = (client.state && client.state.ft8) || {};
    const tx = st.tx && typeof st.tx === "object" ? st.tx : null;
    const mine = !!(tx && tx.armed && client.clientId && tx.owner === client.clientId);
    return { callsign: typeof h.callsign === "string" ? h.callsign : "", locator: typeof h.locator === "string" ? h.locator : "",
             on: !!st.on, armed: mine, otherOwner: tx && tx.armed && !mine ? String(tx.owner || "?").slice(0, 40) : "",
             arming: !!client.ft8Arming && !mine,
             next: mine && tx.next ? String(tx.next.message || "") : "", nextParity: mine && tx.next ? tx.next.parity : null,
             sending: mine && tx.sending ? String(tx.sending.message || "") : "", stopAfter: mine && tx.stop_after === true,
             sent: mine ? tx.sent || 0 : 0, skipped: mine ? tx.skipped || 0 : 0,
             level: tx && Number.isFinite(tx.level_dbfs) ? I18N.decimal(tx.level_dbfs, 1) : "?",
             qsoOffered: !!client.ft8QsoOffered,
             qso: mine && tx.qso && typeof tx.qso === "object" && tx.qso.done === false ? qsoView(tx.qso) : null };
  }

  /* Bouton « FT8 » : opérateurs seulement, fonction annoncée. */
  function buttonShown(client) { return !!(client && client.ft8Offered); }

  function mount(doc, client, store) {
    const $ = (id) => doc.getElementById(id);
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
    const book = new Book();
    let filt = "all", requested = false, notice = "", timer = null, lastOn = false, listKey = "";

    function status() { return (client.state && client.state.ft8) || null; }

    async function setOn(want) {
      notice = ""; requested = want;
      render();
      const res = await client.ft8Set(want).catch(() => null);
      requested = false;
      if (!res || !res.ok) notice = client.refusalText(res && res.reason, res && res.detail);
      render();
    }

    function button() {
      const box = $("digital-buttons");
      if (!box) return;
      const shown = buttonShown(client) && !!client.connected;
      box.hidden = !shown;
      if (!shown) return;
      let b = $("ft8-mode");
      if (!b) {
        b = el("button", "chip", "FT8");   // i18n-ok (nom du mode)
        b.id = "ft8-mode";
        b.title = I18N.t("ft8.button_title");
        b.addEventListener("click", () => setOn(!(status() && status().on)));
        box.appendChild(b);
      }
      const st = status();
      b.className = "chip" + (st && st.on ? " on" : "");   // i18n-ok (classes CSS)
      b.disabled = requested || !!(client.view && client.view().controlsLocked);
      $("ft8-notice").textContent = notice;
      $("ft8-notice").hidden = !notice;
    }

    function header(now) {
      const st = status() || {};
      const rig = (client.state && client.state.rig) || {};
      const freq = Number.isFinite(rig.frequency_hz) ? I18N.decimal(rig.frequency_hz / 1e6, 3) + " MHz" : "";   // i18n-ok
      $("ft8-head").textContent = [freq, String(st.mode || rig.mode || ""), I18N.t("ft8.utc", { time: utcColon(now) })]
        .filter((x) => x).join(" · ");   // i18n-ok
      const clock = $("ft8-clock");
      clock.textContent = clockText(st.clock);
      clock.className = "ft8-clock " + level(st.clock);   // i18n-ok (classes CSS)
      const sys = systemText(st.clock && st.clock.system);
      $("ft8-system").textContent = sys;
      $("ft8-system").className = "note" + (st.clock && st.clock.system && st.clock.system.synced === false ? " warn-text" : "");   // i18n-ok
      $("ft8-slot-bar").style.width = ((now % SLOT_MS) / SLOT_MS * 100).toFixed(1) + "%";
      $("ft8-slot").textContent = I18N.t("ft8.slot", { s: two(slotSecond(now)) });
      const notes = [engineText(st.engine), !st.on && st.reason === "mode_left" ? I18N.t("ft8.mode_left", { mode: st.mode || "" }) : "",
                     !st.on && requested ? I18N.t("ft8.entering") : "", secondPassText(st.second_pass && st.second_pass.state),
                     client.ft8Offered && !client.ft8TxOffered ? I18N.t("ft8.rx_only") : ""].filter((x) => x);
      $("ft8-notes").textContent = notes.join(" · ");   // i18n-ok
    }

    function list() {
      const box = $("ft8-filters");
      const known = newKnown(book.rows);
      if (filt === "new" && !known && !book.rows.length) filt = "all";
      const key = filt + (known ? "1" : "0");
      if (box.getAttribute("data-key") !== key) {
        box.setAttribute("data-key", key);
        box.textContent = "";
        for (const f of FILTERS) {
          if (f === "new" && !known && filt !== "new") continue;
          const b = el("button", "chip" + (f === filt ? " on" : ""), I18N.t("ft8.filter_" + f));
          b.addEventListener("click", () => { filt = f; box.removeAttribute("data-key"); listKey = ""; list(); });
          box.appendChild(b);
        }
      }
      $("ft8-new-hint").hidden = filt !== "new";
      const rows = filter(book.rows, filt);
      const pick = view && view.armed;
      const lk = filt + "|" + rows.length + "|" + (rows[0] ? rows[0].startMs + rows[0].msg : "") + "|" + (pick ? "1" : "0")
                 + "|" + (selected ? selected.startMs + selected.msg : "");
      if (lk === listKey) return;
      listKey = lk;
      const out = $("ft8-list");
      out.textContent = "";
      if (!rows.length) { out.appendChild(el("li", "note", I18N.t(book.rows.length ? "ft8.empty_filter" : "ft8.empty"))); return; }
      for (const r of rows.slice(0, SHOWN_MAX)) {
        const chosen = !!selected && selected.startMs === r.startMs && selected.msg === r.msg;
        const li = el("li", "ft8-row" + (r.toMe ? " me" : r.cq ? " cq" : "") + (isNew(r) ? " new" : "")   // i18n-ok
                      + (pick ? " pick" : "") + (chosen ? " sel" : ""));                                  // i18n-ok
        if (pick) li.addEventListener("click", () => choose(r));
        li.appendChild(el("span", "ft8-msg", rowText(r)));
        const where = whereText(r);
        if (where) li.appendChild(el("span", "ft8-where note", where));   // i18n-ok (classes CSS)
        out.appendChild(li);
      }
    }

    // ---- panneau d'émission (lot W5b) : construit une fois, textes mis à jour (le champ de saisie garde son contenu)
    const txlog = new TxLog((c) => client.cutText(c), (c, d) => client.refusalText(c, d));
    let selected = null, parity = nextParity(Date.now()), txHz = 1500, nodes = null, view = null;
    try {
      const v = parseInt(store ? store.get("trx.ft8.txhz", "1500") : "1500", 10);
      if (Number.isFinite(v)) txHz = Math.max(200, Math.min(2900, Math.round(v / 50) * 50));
    } catch (e) { /* sans stockage : 1 500 Hz */ }

    function setHz(hz) {
      txHz = Math.max(200, Math.min(2900, hz));
      try { if (store) store.set("trx.ft8.txhz", String(txHz)); } catch (e) { /* réglage non mémorisé */ }
      render();
    }
    /* Une commande envoyée : sa réponse (refus) s'affiche dans le panneau. */
    function done(p) {
      render();
      Promise.resolve(p).then((res) => { txlog.result(res); render(); }).catch(() => {});
    }
    function send(message, p) { parity = p; selected = null; listKey = ""; done(client.ft8Send(message, p)); }
    function sendFree() {
      const text = nodes.input.value;
      if (!view || !sendable(text, view.callsign)) return;
      nodes.input.value = "";
      send(text, parity);
    }

    function build(box) {
      const n = {};
      const add = (parent, key, tag, cls, text) => { const x = el(tag, cls, text); parent.appendChild(x); n[key] = x; return x; };
      const click = (node, fn) => { node.type = "button"; node.addEventListener("click", fn); return node; };   // i18n-ok
      const head = add(box, "head", "div", "ft8-tx-head");
      add(head, "title", "strong", "", I18N.t("ft8.tx_title"));
      add(head, "counts", "span", "note");
      add(box, "noCall", "p", "note warn-text", I18N.t("ft8.tx_no_call"));   // i18n-ok (classes CSS)
      add(box, "other", "p", "note warn-text");                              // i18n-ok (classes CSS)
      const off = add(box, "off", "div", "ft8-tx-off");
      const hzRow = add(off, "hzRow", "div", "row");
      click(add(hzRow, "minus", "button", "chip", "−"), () => setHz(txHz - 50));   // i18n-ok (symbole)
      add(hzRow, "hz", "span", "ft8-mono");
      click(add(hzRow, "plus", "button", "chip", "+"), () => setHz(txHz + 50));    // i18n-ok (symbole)
      click(add(off, "arm", "button", "ft8-arm", I18N.t("ft8.tx_arm")), () => done(client.ft8Arm(txHz)));
      add(off, "arming", "p", "note", I18N.t("ft8.tx_arming"));
      const on = add(box, "on", "div", "ft8-tx-on");
      add(on, "sending", "p", "ft8-sending");
      add(on, "armedNote", "p", "note ok-text", I18N.t("ft8.tx_armed"));     // i18n-ok (classes CSS)
      const qso = add(on, "qso", "div", "ft8-qso");
      add(qso, "qTitle", "strong", "");
      add(qso, "qReports", "p", "note");
      add(qso, "qNext", "p", "ft8-mono");
      add(qso, "qCounts", "p", "note");
      add(qso, "qOthers", "p", "note");
      const man = add(on, "manual", "div", "ft8-manual");
      add(man, "next", "p", "ft8-mono");
      const chips = add(man, "chips", "div", "bands");
      click(add(chips, "p0", "button", "chip", parityText(0)), () => { parity = 0; render(); });
      click(add(chips, "p1", "button", "chip", parityText(1)), () => { parity = 1; render(); });
      click(add(chips, "cq", "button", "chip", I18N.t("ft8.tx_cq")), () => { if (view) send(cq(view.callsign, view.locator), parity); });
      click(add(chips, "qsoCq", "button", "chip", I18N.t("ft8.qso_cq_button")), () => {
        txlog.qsoSent(); selected = null; listKey = ""; done(client.ft8QsoCq(parity));
      });
      click(add(man, "qsoReply", "button", "ft8-wide"), () => {
        const r = selected;
        if (!r) return;
        txlog.qsoSent(); selected = null; listKey = ""; done(client.ft8QsoReply(r));
      });
      click(add(man, "reply", "button", "ft8-wide"), () => {
        const r = selected;
        const text = r && view ? reply(r, view.callsign, view.locator) : null;
        if (text) send(text, replyParity(r));
      });
      const free = add(man, "freeRow", "div", "row");
      const input = add(free, "input", "input", "ft8-input");
      input.maxLength = 40;
      input.placeholder = I18N.t("ft8.tx_free");
      input.setAttribute("aria-label", I18N.t("ft8.tx_free"));
      input.setAttribute("autocomplete", "off");                             // i18n-ok
      input.addEventListener("input", () => { const up = input.value.toUpperCase(); if (up !== input.value) input.value = up; render(); });
      input.addEventListener("keydown", (ev) => { if (ev && ev.key === "Enter") { ev.preventDefault(); sendFree(); } });   // i18n-ok (touche)
      click(add(free, "send", "button", "chip", I18N.t("ft8.tx_send")), sendFree);
      add(man, "bad", "p", "note warn-text", I18N.t("ft8.tx_bad_message"));   // i18n-ok (classes CSS)
      add(man, "hint", "p", "note", I18N.t("ft8.page_tx_hint"));
      add(man, "qsoHint", "p", "note", I18N.t("ft8.qso_hint"));
      const stops = add(on, "stops", "div", "ft8-stops");
      click(add(stops, "stopAfter", "button", "chip", I18N.t("ft8.tx_stop_after")), () => done(client.ft8StopAfter()));
      add(stops, "stopping", "span", "note", I18N.t("ft8.tx_stopping"));
      // STOP toujours visible pendant l'armement : émission en cours coupée net, désarmé (ft8_stop)
      click(add(stops, "stop", "button", "ft8-stop", I18N.t("ft8.tx_stop")), () => done(client.ft8Stop()));
      add(box, "qsoEnd", "p", "ft8-qso-end");
      add(box, "record", "p", "ft8-mono");
      add(box, "notice", "p", "note");
      add(box, "events", "ul", "ft8-events");
      return n;
    }

    function show(node, on) { node.hidden = !on; }

    function panel() {
      const box = $("ft8-tx");
      if (!box) return;
      view = txView(client);
      box.hidden = !view;
      if (!view) { selected = null; return; }
      if (!nodes) nodes = build(box);
      const n = nodes, v = view;
      if (!v.armed && selected) { selected = null; listKey = ""; }
      n.counts.textContent = v.armed ? I18N.t("ft8.tx_counts", { sent: v.sent, skipped: v.skipped, level: v.level }) : "";
      show(n.noCall, !v.callsign);
      n.other.textContent = v.otherOwner ? I18N.t("ft8.tx_other", { owner: v.otherOwner }) : "";
      show(n.other, !!v.otherOwner);
      show(n.off, !!v.callsign && !v.armed);
      show(n.on, !!v.callsign && v.armed);
      n.hz.textContent = I18N.t("ft8.tx_offset", { hz: txHz });
      n.minus.disabled = n.plus.disabled = v.arming;
      n.arm.disabled = !v.on || v.arming || !!v.otherOwner;
      show(n.arming, v.arming);
      n.sending.textContent = v.sending ? I18N.t("ft8.tx_sending", { message: v.sending }) : "";
      show(n.sending, !!v.sending);
      show(n.armedNote, !v.sending);
      show(n.qso, !!v.qso);
      show(n.manual, !v.qso);                     // un message manuel arrêterait le QSO : commandes cachées pendant le QSO
      if (v.qso) {
        n.qTitle.textContent = v.qso.title;
        n.qReports.textContent = v.qso.reports; show(n.qReports, !!v.qso.reports);
        n.qNext.textContent = v.qso.next; show(n.qNext, !!v.qso.next);
        n.qCounts.textContent = v.qso.counts;
        n.qOthers.textContent = v.qso.others; show(n.qOthers, !!v.qso.others);
      }
      n.next.textContent = v.next ? I18N.t("ft8.tx_next", { parity: parityText(v.nextParity), message: v.next }) : "";
      show(n.next, !!v.next);
      n.p0.className = "chip" + (parity === 0 ? " on" : "");   // i18n-ok (classes CSS)
      n.p1.className = "chip" + (parity === 1 ? " on" : "");   // i18n-ok (classes CSS)
      show(n.qsoCq, v.qsoOffered);
      const call = v.qsoOffered && selected ? qsoWith(selected, v.callsign, v.locator) : null;
      n.qsoReply.textContent = call ? I18N.t("ft8.qso_reply_button", { call: call }) : "";
      show(n.qsoReply, !!call);
      const rep = selected ? reply(selected, v.callsign, v.locator) : null;
      n.reply.textContent = rep ? I18N.t("ft8.tx_reply", { message: rep }) : "";
      show(n.reply, !!rep);
      const typed = n.input.value;
      const ok = sendable(typed, v.callsign);
      n.send.disabled = !ok;
      show(n.bad, !!typed.trim() && !ok);
      show(n.qsoHint, v.qsoOffered);
      show(n.stopAfter, !v.stopAfter);
      show(n.stopping, v.stopAfter);
      n.qsoEnd.textContent = txlog.qsoEnd;
      n.qsoEnd.className = "ft8-qso-end" + (txlog.qsoEndBad ? " bad" : "");   // i18n-ok (classes CSS)
      show(n.qsoEnd, !!txlog.qsoEnd);
      n.record.textContent = txlog.qsoRecord; show(n.record, !!txlog.qsoRecord);
      n.notice.textContent = txlog.notice;
      n.notice.className = "note" + (txlog.noticeBad ? " warn-text" : "");   // i18n-ok (classes CSS)
      show(n.notice, !!txlog.notice);
      const evKey = txlog.events.slice(0, 5).map((e) => e.text).join("|");
      if (n.events.getAttribute("data-key") !== evKey) {
        n.events.setAttribute("data-key", evKey);
        n.events.textContent = "";
        for (const e of txlog.events.slice(0, 5)) n.events.appendChild(el("li", e.bad ? "warn-text" : "note", e.text));   // i18n-ok (classes CSS)
      }
    }

    /* Message touché dans la liste (FT8 armé par cette page) : réponse et QSO auto proposés. */
    function choose(r) {
      if (!view || !view.armed) return;
      selected = selected && selected.startMs === r.startMs && selected.msg === r.msg ? null : r;
      listKey = "";
      render();
    }

    // rubrique fermée (aussi par un autre onglet du modèle B) pendant l'armement : STOP n'est plus visible, désarmé
    const section = $("sec-ft8");
    if (section && section.addEventListener) {
      section.addEventListener("toggle", () => { if (!section.open && client.ft8TxActive && client.ft8TxActive()) client.ft8Stop(); });
    }

    function render() {
      button();
      const st = status();
      const on = !!(st && st.on);
      const sec = $("sec-ft8");
      const shown = !!client.connected && !!st && (on || requested || book.rows.length > 0 || (client.ft8Offered && st.reason === "mode_left"));
      sec.hidden = !shown;
      if (on && !lastOn) sec.open = true;                         // entrée en FT8 : rubrique ouverte d'elle-même
      lastOn = on;
      if (!shown) { stopTimer(); return; }
      header(Date.now());
      panel();
      list();
      if (timer === null && typeof root.setInterval === "function") timer = root.setInterval(() => header(Date.now()), 250);
    }

    function stopTimer() { if (timer !== null) { root.clearInterval(timer); timer = null; } }

    return {
      reset() { book.clear(); requested = false; notice = ""; listKey = ""; selected = null; txlog.reset(); render(); },
      /* Message `ft8_tx_*` / `ft8_qso` de la station : panneau et journal de la page. */
      tx(msg) {
        const line = txlog.message(msg);
        if (line && line[0] && client.ui && client.ui.log) client.ui.log(line[0], line[1]);
        render();
      },
      decodes(msg) { if (book.add(msg)) render(); },
      state() { render(); },
      leave() { if (status() && status().on && client.ft8Offered) return setOn(false); return Promise.resolve(); },
    };
  }

  const api = { utc, utcColon, slotSecond, level, seconds, clockText, systemText, engineText, secondPassText, row, rowText,
                newText, isNew, newKnown, whereText, filter, Book, buttonShown, mount, SLOT_MS, MAX_ROWS, FILTERS,
                normalize, report, cq, replyParity, nextParity, reply, qsoWith, freeOk, sendable, parityText, recordText,
                qsoView, TxLog, txView, FREE_MAX };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; } else { root.TrxFt8 = api; }
})(typeof window !== "undefined" ? window : globalThis);
