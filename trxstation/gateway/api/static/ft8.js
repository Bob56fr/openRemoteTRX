// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Mode FT8 dans la page, lot W5a (docs/ft8-cahier-des-charges.md § 4, § 12, décision 21 ; docs/protocole.md § 31) :
// RÉCEPTION. La STATION décode ; la page lit `state.ft8`, garde les messages des derniers créneaux (`ft8_decodes`) et
// envoie `ft8_set`. Bouton « FT8 » à côté des modes (opérateurs, fonction `ft8`), allumé d'après `state.ft8.on`
// (jamais d'après une supposition) ; rubrique « FT8 » (onglet F6 du modèle B) : horloge, créneau, filtres, liste.
// Les visiteurs voient la liste quand la station est en FT8, sans bouton. Rien ici n'émet (émission : lot W5b).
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

  /* Bouton « FT8 » : opérateurs seulement, fonction annoncée. */
  function buttonShown(client) { return !!(client && client.ft8Offered); }

  function mount(doc, client) {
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
                     client.ft8Offered ? I18N.t("ft8.page_rx_only") : ""].filter((x) => x);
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
      const lk = filt + "|" + rows.length + "|" + (rows[0] ? rows[0].startMs + rows[0].msg : "");
      if (lk === listKey) return;
      listKey = lk;
      const out = $("ft8-list");
      out.textContent = "";
      if (!rows.length) { out.appendChild(el("li", "note", I18N.t(book.rows.length ? "ft8.empty_filter" : "ft8.empty"))); return; }
      for (const r of rows.slice(0, SHOWN_MAX)) {
        const li = el("li", "ft8-row" + (r.toMe ? " me" : r.cq ? " cq" : "") + (isNew(r) ? " new" : ""));   // i18n-ok
        li.appendChild(el("span", "ft8-msg", rowText(r)));
        const where = whereText(r);
        if (where) li.appendChild(el("span", "ft8-where note", where));   // i18n-ok (classes CSS)
        out.appendChild(li);
      }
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
      list();
      if (timer === null && typeof root.setInterval === "function") timer = root.setInterval(() => header(Date.now()), 250);
    }

    function stopTimer() { if (timer !== null) { root.clearInterval(timer); timer = null; } }

    return {
      reset() { book.clear(); requested = false; notice = ""; listKey = ""; render(); },
      decodes(msg) { if (book.add(msg)) render(); },
      state() { render(); },
      leave() { if (status() && status().on && client.ft8Offered) return setOn(false); return Promise.resolve(); },
    };
  }

  const api = { utc, utcColon, slotSecond, level, seconds, clockText, systemText, engineText, secondPassText, row, rowText,
                newText, isNew, newKnown, whereText, filter, Book, buttonShown, mount, SLOT_MS, MAX_ROWS, FILTERS };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; } else { root.TrxFt8 = api; }
})(typeof window !== "undefined" ? window : globalThis);
