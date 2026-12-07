// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
/* Façade reconstituée du traceur CAT (lot T3 ; cahier docs/trace-cat-cahier-des-charges.md § 7, protocole
   docs/protocole.md § 27, action « panel ») : ce que la CAPTURE a appris de chaque bouton du poste, construite par la
   station. LECTURE SEULE : cliquer un bouton montre son détail, n'envoie JAMAIS rien au poste. Ancrée dans la rubrique
   « Traceur CAT », ou détachée dans une autre fenêtre (facade.html, plusieurs écrans) : la page de la station reste
   seule à parler à la station et envoie la façade à la fenêtre par un BroadcastChannel (même origine).
   Calculs purs testés sous Node (tests/js/cattrace_panel_test.js). */
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  const CHANNEL = "openremotetrx-cattrace-facade";   // i18n-ok (nom technique)
  const STATES = ["on", "off", "val", "never", "uncertain", "refused", "unknown"];
  const GROUPS = ["display", "rx", "mode", "tx", "meters", "rig", "raw"];
  const VIAS = ["vfo", "active", "unknown", "cat"];
  const RXNAME = { main: "MAIN", sub: "SUB" };          // i18n-ok (noms des récepteurs, comme sur les postes)

  // ------------------------------------------------------------------ calculs purs

  /* Clé d'un échange (même calcul que trxstation/cattrace/panel.py, entry_key) : « freq », « level AF »… */
  function entryKey(e) {
    if (!e) return "";
    if (e.key) return e.key;
    const base = String(e.name || "").replace(/^(get|set)_/, "");
    return e.arg && (base === "level" || base === "func") ? base + " " + e.arg : base;
  }

  /* L'échange concerne-t-il cette commande de la façade (filtre de la capture) ? « cat FT » : trames CAT brutes. */
  function matchesKey(e, key) {
    if (!key) return true;
    const raw = /^(cat|civ) (.+)$/.exec(key);
    if (raw) {
      const code = raw[2];
      const frames = ((e.cat && e.cat.frames) || []).concat((e.cat && e.cat.reply) || []);
      return frames.some((f) => (f.code || [f.cmd, f.sub].filter(Boolean).join(" ")) === code);
    }
    if (e.cat) return false;
    return entryKey(e) === key || e.cmd === key;
  }

  function stateText(state) { return STATES.includes(state) ? I18N.t("cattrace.st_" + state) : String(state || ""); }

  function groupText(id) { return GROUPS.includes(id) ? I18N.t("cattrace.grp_" + id) : String(id || ""); }

  function columnText(column, receivers) {
    if (column === "common") return I18N.t("cattrace.col_common");
    if (receivers === 1) return "";
    return RXNAME[column] || column;
  }

  function pad(n, w) { return String(n).padStart(w, "0"); }

  function timeText(t) {
    if (typeof t !== "number") return "";
    const d = new Date(t * 1000);
    return pad(d.getHours(), 2) + ":" + pad(d.getMinutes(), 2) + ":" + pad(d.getSeconds(), 2) + "." + pad(d.getMilliseconds(), 3);
  }

  /* Marques d'une commande : ◆ changé sur le poste, ≈ dernière réponse donnée par rigctld sans interroger le poste,
     ⇄ basculement de VFO fait par Hamlib (≈ et ⇄ : couche B, mode diagnostic, lot T4), ? aussi vu sans savoir pour
     quel récepteur. */
  function marks(c) {
    return (c.local ? " ◆" : "") + (c.cache ? " ≈" : "") + (c.swap ? " ⇄" : "") + (c.uncertain ? " ?" : "");   // i18n-ok (symboles)
  }

  function findControl(panel, sel) {
    if (!panel || !sel) return null;
    const [column, id] = [sel.slice(0, sel.indexOf("|")), sel.slice(sel.indexOf("|") + 1)];
    if (column === "unknown") {
      const u = (panel.unknown || []).find((x) => x.id === id);
      return u ? Object.assign({ state: "unknown", label: u.id, display: u.value, key: u.id }, u) : null;
    }
    for (const g of (panel.columns && panel.columns[column]) || []) {
      for (const c of g.controls) if (c.id === id) return Object.assign({ column: column }, c);
    }
    return null;
  }

  /* Détail d'une commande choisie : { title, state, rows: [[libellé, valeur]] }. */
  function detailOf(c, receivers) {
    if (!c) return null;
    const L = (k) => I18N.t("cattrace.f_" + k);
    const name = (c.column && c.column !== "common" && receivers === 2 ? RXNAME[c.column] + " · " : "") + c.label;   // i18n-ok
    const rows = [];
    if (c.column && (receivers === 2 || c.column === "common")) rows.push([L("receiver"), c.state === "uncertain" ? "? · " + stateText("uncertain") : columnText(c.column, receivers) || RXNAME.main]);   // i18n-ok
    if (c.state === "never") {
      rows.push([L("seen"), I18N.t("cattrace.f_seen_n", { n: 0 })]);
      rows.push([L("note"), I18N.t("cattrace.never_note")]);
      return { title: name, state: c.state, rows: rows };
    }
    if (c.state === "refused") rows.push([L("note"), I18N.t("cattrace.refused_note")]);
    if (c.display && c.display !== "—") rows.push([L("value"), c.display + (c.name ? " · " + c.name : "")]);   // i18n-ok
    rows.push([L("seen"), I18N.t("cattrace.f_seen_n", { n: c.n || 0 })]);
    if (c.last_t) rows.push([L("last"), timeText(c.last_t) + (c.last_seq ? " · n° " + c.last_seq : "")]);   // i18n-ok
    if (c.cmd) rows.push([L("command"), c.cmd]);
    if (c.via && VIAS.includes(c.via)) rows.push([L("attrib"), I18N.t("cattrace.via_" + c.via)]);
    if (c.local) rows.push([L("origin"), I18N.t("cattrace.src_local") + (c.local_t ? " · " + timeText(c.local_t) : "")]);   // i18n-ok
    else if (c.src === "read" || c.src === "write") rows.push([L("origin"), I18N.t("cattrace.src_" + c.src)]);
    if (c.cache) rows.push([L("cache"), I18N.t("cattrace.cache_note") + (c.cache_t ? " · " + timeText(c.cache_t) : "")]);   // i18n-ok
    if (c.swap) rows.push([L("swap"), I18N.t("cattrace.swap_note") + (c.swap_t ? " · " + timeText(c.swap_t) : "")]);   // i18n-ok
    if (c.errors) rows.push([L("errors"), String(c.errors)]);
    if (c.uncertain) rows.push([L("uncertain"), c.uncertain.display + " · " + I18N.t("cattrace.f_seen_n", { n: c.uncertain.n })]);   // i18n-ok
    return { title: name, state: c.state, rows: rows };
  }

  /* Afficheur d'un récepteur : fréquences, mode, filtre, RIT, S-mètre (commandes de la colonne). */
  function displayOf(panel, column) {
    const pick = (id) => findControl(panel, column + "|" + id);
    const tx = findControl(panel, "common|PTT");
    return { column: column, freq: pick("FREQ"), freqB: pick("FREQB"), mode: pick("MODE"), fil: pick("FIL"),
             rit: pick("RIT"), s: pick("S"), ptt: tx && tx.state !== "never" ? tx.display : "" };
  }

  // ------------------------------------------------------------------ dessin (page ancrée ou fenêtre détachée)

  /* model : { panel, mode: "live" | "file", name, range, upto, marks, sel, detached, filterKey }.
     on : { select(sel), cursor(upto), live(), filter(key, label), detach(), dock() } (absents = boutons cachés). */
  function render(doc, box, model, on) {
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
    box.textContent = "";
    const panel = model && model.panel;
    if (!panel) { box.appendChild(el("p", "note", I18N.t("cattrace.facade_waiting"))); return; }
    const n = panel.receivers === 2 ? 2 : 1;

    const head = el("div", "row ct-fhead");   // i18n-ok (classes CSS)
    head.appendChild(el("strong", "grow", I18N.t("cattrace.facade_title")));
    if (on.detach) { const b = el("button", "chip", I18N.t("cattrace.facade_detach")); b.addEventListener("click", on.detach); head.appendChild(b); }
    if (on.dock) { const b = el("button", "chip", I18N.t("cattrace.facade_dock")); b.addEventListener("click", on.dock); head.appendChild(b); }
    box.appendChild(head);

    const legend = el("div", "ct-legend");
    for (const s of ["on", "off", "val", "never", "uncertain", "refused", "unknown"]) {
      if (s === "uncertain" && n === 1) continue;
      const item = el("span", "ct-leg");
      item.appendChild(el("span", "ct-sw ct-st-" + s));   // i18n-ok
      item.appendChild(doc.createTextNode(stateText(s)));
      legend.appendChild(item);
    }
    legend.appendChild(el("span", "ct-leg", "◆ " + I18N.t("cattrace.mark_local")));   // i18n-ok
    legend.appendChild(el("span", "ct-leg", "≈ " + I18N.t("cattrace.mark_cache")));   // i18n-ok
    legend.appendChild(el("span", "ct-leg", "⇄ " + I18N.t("cattrace.mark_swap")));   // i18n-ok
    box.appendChild(legend);

    const layout = el("div", "ct-flayout");
    const mainArea = el("div", "ct-fmain");
    const side = el("aside", "ct-fside");
    layout.appendChild(mainArea); layout.appendChild(side);
    box.appendChild(layout);

    const button = (c, column) => {
      const sel = column + "|" + c.id;
      const b = el("button", "ct-ctl ct-st-" + c.state + (model.sel === sel ? " sel" : ""));   // i18n-ok
      b.setAttribute("aria-pressed", model.sel === sel ? "true" : "false");
      const top = el("span", "", c.label);
      const mk = marks(c);
      if (mk) top.appendChild(el("span", "ct-mk", mk));
      b.appendChild(top);
      b.appendChild(el("small", "", c.display));
      b.title = (columnText(column, n) ? columnText(column, n) + " · " : "") + c.label + " : " + stateText(c.state);   // i18n-ok
      b.addEventListener("click", () => on.select && on.select(sel));
      return b;
    };

    // afficheurs
    const displays = el("div", "ct-displays");
    for (const column of n === 2 ? ["main", "sub"] : ["main"]) {
      const d = displayOf(panel, column);
      const card = el("div", "ct-disp ct-disp-" + column);   // i18n-ok
      const top = el("div", "row");
      top.appendChild(el("strong", "ct-dname", n === 2 ? RXNAME[column] : "VFO"));   // i18n-ok
      top.appendChild(el("span", "grow"));
      if (d.ptt && column === "main") top.appendChild(el("span", "ct-ptt" + (d.ptt === "TX" ? " tx" : ""), d.ptt));   // i18n-ok
      card.appendChild(top);
      const big = el("div", "ct-dfreq");
      const f = d.freq && d.freq.state !== "never" ? d.freq : null;
      const freq = el("button", "ct-dbig" + (model.sel === column + "|FREQ" ? " sel" : "") + (f && f.state === "uncertain" ? " ct-st-uncertain" : ""),   // i18n-ok
                      (f ? f.display : "—") + (f && f.local ? " ◆" : ""));   // i18n-ok
      freq.addEventListener("click", () => on.select && on.select(column + "|FREQ"));
      big.appendChild(freq);
      for (const c of [d.mode, d.fil]) if (c) big.appendChild(button(c, column));
      card.appendChild(big);
      const small = el("div", "row ct-dsmall");   // i18n-ok (classes CSS)
      for (const c of [d.freqB, d.rit, d.s]) if (c) small.appendChild(button(c, column));
      card.appendChild(small);
      displays.appendChild(card);
    }
    mainArea.appendChild(displays);

    // colonnes MAIN / COMMUN / SUB
    const order = n === 2 ? ["main", "common", "sub"] : ["main", "common"];
    const grid = el("div", "ct-cols ct-cols-" + order.length);   // i18n-ok
    for (const column of order) {
      const col = el("div", "ct-col");
      const title = columnText(column, n);
      if (title) col.appendChild(el("div", "ct-coltitle ct-coltitle-" + column, title));   // i18n-ok
      for (const g of (panel.columns[column] || [])) {
        const controls = g.id === "display" ? [] : g.controls.filter((c) => !(g.id === "mode" && (c.id === "MODE" || c.id === "FIL" || c.id === "RIT")));
        if (!controls.length) continue;
        const sec = el("section", "ct-grp");
        sec.appendChild(el("h5", "", groupText(g.id)));
        const wrap = el("div", "ct-ctls");
        for (const c of controls) wrap.appendChild(button(c, column));
        sec.appendChild(wrap);
        col.appendChild(sec);
      }
      grid.appendChild(col);
    }
    mainArea.appendChild(grid);

    // inconnues
    if ((panel.unknown || []).length) {
      const sec = el("section", "ct-grp ct-grp-unknown");   // i18n-ok (classes CSS)
      sec.appendChild(el("h5", "", I18N.t("cattrace.unknown_title")));
      const wrap = el("div", "ct-ctls");
      for (const u of panel.unknown) {
        const sel = "unknown|" + u.id;
        const b = el("button", "ct-ctl ct-st-unknown" + (model.sel === sel ? " sel" : ""));   // i18n-ok
        b.appendChild(el("span", "ct-mono", u.id));
        b.appendChild(el("small", "", u.value || "×" + u.n));   // i18n-ok
        b.addEventListener("click", () => on.select && on.select(sel));
        wrap.appendChild(b);
      }
      sec.appendChild(wrap);
      mainArea.appendChild(sec);
    }

    // instant affiché (curseur de temps d'une trace figée)
    const inst = el("section", "ct-grp");
    inst.appendChild(el("h5", "", I18N.t("cattrace.instant")));
    if (model.mode === "file" && model.range) {
      const r = model.range;
      inst.appendChild(el("div", "ct-mono ct-inst", timeText(model.t || panel.t) + " · n° " + (model.upto || r.last_seq)));   // i18n-ok
      inst.appendChild(el("div", "note", model.name || ""));
      const label = el("label", "ct-cursor");
      label.appendChild(el("span", "dim", I18N.t("cattrace.cursor")));
      const input = el("input");
      input.type = "range";   // i18n-ok
      input.min = String(r.first_seq); input.max = String(r.last_seq); input.step = "1";
      input.value = String(model.upto || r.last_seq);
      input.addEventListener("change", () => on.cursor && on.cursor(Number(input.value)));
      label.appendChild(input);
      inst.appendChild(label);
      const ends = el("div", "row dim ct-mono");   // i18n-ok (classes CSS)
      ends.appendChild(el("span", "grow", timeText(r.first_t)));
      ends.appendChild(el("span", "", timeText(r.last_t)));
      inst.appendChild(ends);
      const jumps = el("div", "row");
      for (const [key, seq] of [["cursor_start", r.first_seq], ["cursor_trigger", r.trigger_seq], ["cursor_end", r.last_seq]]) {
        if (typeof seq !== "number") continue;
        const b = el("button", "chip", I18N.t("cattrace." + key));
        b.addEventListener("click", () => on.cursor && on.cursor(seq));
        jumps.appendChild(b);
      }
      inst.appendChild(jumps);
      if (!r.initial) inst.appendChild(el("p", "note", I18N.t("cattrace.no_initial")));
      if (on.live) { const b = el("button", "chip", I18N.t("cattrace.follow_live")); b.addEventListener("click", on.live); inst.appendChild(b); }
    } else {
      inst.appendChild(el("div", "ct-mono ct-inst", "● " + I18N.t("cattrace.live") + (panel.t ? " · " + timeText(panel.t) : "")));   // i18n-ok
    }
    side.appendChild(inst);

    // élément choisi
    const det = el("section", "ct-grp");
    det.appendChild(el("h5", "", I18N.t("cattrace.selected")));
    const d = detailOf(findControl(panel, model.sel), n);
    if (!d) det.appendChild(el("p", "note", I18N.t("cattrace.select_hint")));
    else {
      det.appendChild(el("div", "ct-dtitle", d.title));
      det.appendChild(el("div", "ct-dstate ct-txt-" + d.state, stateText(d.state)));   // i18n-ok
      const dl = el("dl", "ct-dl");
      for (const [k, v] of d.rows) { dl.appendChild(el("dt", "", k)); dl.appendChild(el("dd", "", v)); }
      det.appendChild(dl);
      const c = findControl(panel, model.sel);
      if (on.filter && c && c.key) {
        const b = el("button", "chip", I18N.t("cattrace.filter_capture"));
        b.addEventListener("click", () => on.filter(c.key, d.title));
        det.appendChild(b);
      }
    }
    side.appendChild(det);
    side.appendChild(el("p", "note", I18N.t("cattrace.facade_note")));
  }

  // ------------------------------------------------------------------ fenêtre détachée (facade.html)

  function startWindow(doc) {
    const box = doc.getElementById("ct-facade-window");
    if (!box || typeof root.BroadcastChannel !== "function") return null;
    const channel = new root.BroadcastChannel(CHANNEL);
    let model = null;
    const send = (msg) => channel.postMessage(msg);
    const draw = () => render(doc, box, model, {
      select: (sel) => send({ type: "select", sel: sel }),
      cursor: (upto) => send({ type: "cursor", upto: upto }),
      live: () => send({ type: "live" }),
      filter: (key, label) => send({ type: "filter", key: key, label: label }),
      dock: () => { send({ type: "dock" }); root.close(); },
    });
    channel.onmessage = (ev) => {
      const msg = ev.data || {};
      if (msg.type === "model") { model = msg.model; draw(); }
      else if (msg.type === "close") root.close();
    };
    root.addEventListener("beforeunload", () => send({ type: "bye" }));
    I18N.ready.then(() => { doc.title = I18N.t("cattrace.facade_window"); I18N.apply(doc); draw(); send({ type: "hello" }); });
    return channel;
  }

  const api = { CHANNEL, STATES, GROUPS, entryKey, matchesKey, stateText, groupText, columnText, timeText, marks,
                findControl, detailOf, displayOf, render, startWindow };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.TrxCattracePanel = api;
  if (typeof document !== "undefined" && document.getElementById && document.getElementById("ct-facade-window")) startWindow(document);
})(typeof window !== "undefined" ? window : globalThis);
