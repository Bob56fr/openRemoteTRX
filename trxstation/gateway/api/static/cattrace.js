// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
/* Traceur CAT dans la page (lot T2 ; cahier docs/trace-cat-cahier-des-charges.md, protocole docs/protocole.md § 27) :
   ADMINISTRATEURS seulement, LECTURE SEULE (rien n'est jamais envoyé au poste). La station capture ; la page relit la
   capture une fois par seconde (200 échanges au plus par lecture) ; la vue choisie (erreurs, PTT, couche B…) est
   filtrée PAR LA STATION sur toute sa mémoire (étape 498 : la copie de la page ne garde que 2 000 échanges), la page
   regroupe les lectures inchangées elle-même. Calculs purs testés sous Node (tests/js/cattrace_test.js) ; mount() construit l'affichage. */
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);
  const PANEL = root.TrxCattracePanel || (typeof require === "function" ? require("./cattrace-panel.js") : null);

  const SHOWS = ["all", "anomalies", "errors", "ptt", "main", "sub", "layer_a", "layer_b"];
  const STATES = ["ok", "slow", "error", "refused", "anomaly", "unknown", "planned"];   // planned : relance prévue (étape 498)
  const ORIGINS = ["relecture", "ptt", "commande", "hamlib"];
  const CODES = ["rprt", "timeout", "link", "protocol", "slow", "freq_jump", "ptt_mismatch", "reply_mismatch",
                 "unknown_cmd", "freq_change", "ptt_change", "command", "diag_restart"];
  const RX = { main: "MAIN", sub: "SUB", both: "MAIN+SUB", common: "—", "?": "?" };   // i18n-ok (noms des récepteurs)
  const MAX_LOCAL = 2000;          // échanges gardés par la page (les plus anciens tombent)
  const PAGE = 200;                // échanges demandés par lecture (limite de la station)
  const POLL_MS = 1000;
  const FILE_PAGES = 20;           // trace figée : 20 pages de 400 lignes au plus
  const PANEL_EVERY = 2;           // façade en direct relue toutes les 2 lectures (2 s)
  const DIAG_MINUTES = [1, 5, 10, 30];   // mode diagnostic (couche B, lot T4) : durées proposées

  // ------------------------------------------------------------------ calculs purs

  function shown(e, show) {
    if (show === "anomalies") return e.state !== "ok" || !!e.changed;
    if (show === "errors") return e.state === "error" || e.state === "slow";
    if (show === "ptt") return e.name === "get_ptt" || e.name === "set_ptt" || e.origin === "ptt";
    if (show === "main" || show === "sub") return e.rx === show;
    if (show === "layer_a") return (e.layer || "A") === "A";
    if (show === "layer_b") return e.layer === "B";
    return true;
  }

  /* Clé de regroupement : la commande (couche A) ; la fonction et la trame envoyée (couche B), comme la station. */
  function groupKey(e) { return e.layer === "B" ? "B " + e.name + " " + e.cmd : e.cmd; }   // i18n-ok

  /* Lectures inchangées regroupées sur la première (`repeat`, `last_t`), comme la station (tracer.view). */
  function collapse(entries) {
    const out = [];
    const last = new Map();
    for (const e of entries) {
      if (e.state === "ok" && !e.changed && last.has(groupKey(e))) {
        const kept = out[last.get(groupKey(e))];
        kept.repeat = (kept.repeat || 1) + 1;
        kept.last_t = e.t;
        continue;
      }
      out.push(Object.assign({}, e));
      last.set(groupKey(e), out.length - 1);
    }
    return out;
  }

  function view(entries, show, grouped) {
    const list = entries.filter((e) => shown(e, show));
    return grouped ? collapse(list) : list;
  }

  /* Ajoute les échanges reçus (numéros croissants) ; `missed` = échanges sautés faute de les avoir lus à temps. */
  function merge(list, incoming, lastSeq) {
    let missed = 0;
    const fresh = (incoming || []).filter((e) => e && typeof e.seq === "number" && e.seq > lastSeq);
    if (fresh.length && lastSeq > 0 && fresh[0].seq > lastSeq + 1) missed = fresh[0].seq - lastSeq - 1;
    const all = list.concat(fresh);
    const kept = all.length > MAX_LOCAL ? all.slice(all.length - MAX_LOCAL) : all;
    return { list: kept, missed: missed, lastSeq: fresh.length ? fresh[fresh.length - 1].seq : lastSeq };
  }

  /* Réponse utile en une ligne : valeurs, sans l'écho de la commande ni « RPRT 0 ». */
  function replySummary(e) {
    if (e.error) return anomalyText(e.error);
    if (e.layer === "B") {                      // couche B : trames reçues du poste (sans l'écho du bus CI-V)
      const got = (e.frames || []).filter((f) => f.dir === "rx" && !f.echo);
      const text = got.map((f) => (f.dec || []).map((d) => d.value || d.params || d.name || "").join(" ") || f.hex).join(" · ");   // i18n-ok
      const parts = [e.cache ? I18N.t("cattrace.b_cache") : text];
      if (typeof e.rprt === "number" && e.rprt !== 0) parts.push("RPRT " + e.rprt);   // i18n-ok
      return parts.filter(Boolean).join(" · ");   // i18n-ok
    }
    const lines = (e.reply || []).filter((l) => l && !/^RPRT /.test(l) && !/^[a-z]+_[a-z_]+:/.test(l));   // écho : « get_freq: », « send_cmd: FT; »
    const text = lines.map((l) => (l.indexOf(": ") > 0 ? l.slice(l.indexOf(": ") + 2) : l)).join(" · ");
    if (typeof e.rprt === "number" && e.rprt !== 0) return (text ? text + " · " : "") + "RPRT " + e.rprt;   // i18n-ok
    return text;
  }

  function rxText(rx) { return RX[rx] || rx || ""; }

  function pad(n, w) { return String(n).padStart(w, "0"); }

  function timeText(t) {
    if (typeof t !== "number") return "";
    const d = new Date(t * 1000);
    return pad(d.getHours(), 2) + ":" + pad(d.getMinutes(), 2) + ":" + pad(d.getSeconds(), 2) + "." + pad(d.getMilliseconds(), 3);
  }

  function stateText(state) { return STATES.includes(state) ? I18N.t("cattrace.state_" + state) : String(state || ""); }

  function originText(origin) { return ORIGINS.includes(origin) ? I18N.t("cattrace.origin_" + origin) : String(origin || ""); }

  function anomalyText(code) { return CODES.includes(code) ? I18N.t("cattrace.anom_" + code) : String(code || ""); }

  function msText(ms) { return typeof ms === "number" ? (ms >= 1000 ? (ms / 1000).toFixed(2) + " s" : Math.round(ms) + " ms") : ""; }   // i18n-ok (unités)

  /* Détail d'un échange : groupes { title, rows: [[libellé, valeur, état]] } (l'état colore la valeur). */
  function detail(e) {
    const groups = [];
    const L = (key) => I18N.t("cattrace.d_" + key);
    groups.push({ title: L("exchange"), rows: [
      [L("seq"), String(e.seq), ""], [L("time"), timeText(e.t), ""], [L("duration"), msText(e.ms), e.state === "slow" ? "warn" : ""],
      [L("origin"), originText(e.origin), ""], [L("layer"), I18N.t("cattrace.layer_" + (e.layer === "B" ? "b" : "a")), ""]] });
    const cmdRows = [[L("command"), e.cmd, ""], [L("function"), (e.name || "") + (e.op ? " (" + e.op + ")" : ""), ""],
                     [L("role"), e.role || "", ""], [L("receiver"), rxText(e.rx), e.rx === "?" ? "warn" : ""]];
    if (e.arg && !e.cat) cmdRows.push([L("arg"), e.arg, ""]);
    if (e.a_seq) cmdRows.push([L("a_seq"), "n° " + e.a_seq, ""]);   // i18n-ok
    if (e.b_seq && e.b_seq.length) cmdRows.push([L("b_seq"), e.b_seq.map((n) => "n° " + n).join(", "), ""]);   // i18n-ok
    if (e.cache) cmdRows.push([L("cache"), I18N.t("cattrace.cache_note"), "warn"]);
    if (e.swap) cmdRows.push([L("swap"), I18N.t("cattrace.swap_note"), "warn"]);
    if (e.vfo) cmdRows.push([L("vfo"), e.vfo, ""]);
    groups.push({ title: L("command_title"), rows: cmdRows });
    const replyRows = (e.reply || []).map((l) => ["", l, /^RPRT -/.test(l) ? "bad" : ""]);
    if (e.error) replyRows.push([L("error"), anomalyText(e.error), e.state === "planned" ? "" : "bad"]);
    if (typeof e.rprt === "number") replyRows.push([L("rprt"), String(e.rprt), e.rprt < 0 ? "bad" : ""]);
    if (e.expected !== undefined) replyRows.push([L("expected"), String(e.expected), "warn"]);
    if (e.repeat) replyRows.push([L("repeat"), I18N.t("cattrace.repeat", { n: e.repeat }), ""]);
    groups.push({ title: L("reply_title"), rows: replyRows });
    if (e.cat) {
      const frame = (f, dir) => [dir + " " + (f.code || f.cmd || "") + (f.sub ? " " + f.sub : ""),
                                 (f.name || "") + (f.role ? " — " + f.role : "") + " · " + rxText(f.rx)
                                 + (f.params ? " · " + f.params : "") + (f.data ? " · " + f.data : ""),
                                 f.known === false ? "unknown" : ""];
      groups.push({ title: L("cat_title"), rows: (e.cat.frames || []).map((f) => frame(f, "→"))   // i18n-ok (flèches)
                                                  .concat((e.cat.reply || []).map((f) => frame(f, "←"))) });   // i18n-ok
    }
    if (e.layer === "B") {                      // octets échangés avec le poste, trame par trame
      const rows = [];
      for (const f of e.frames || []) {
        const offset = typeof f.ms === "number" && f.ms < 10 ? f.ms.toFixed(1) + " ms" : msText(f.ms);   // i18n-ok (unité)
        const arrow = (f.dir === "tx" ? "→ " : "← ") + "+" + offset;   // i18n-ok (flèches)
        rows.push([arrow, f.hex.toUpperCase() + (f.echo ? " · " + I18N.t("cattrace.b_echo") : ""), ""]);   // i18n-ok
        if (f.echo) continue;
        for (const d of f.dec || []) {
          rows.push(["", [d.code || [d.cmd, d.sub].filter(Boolean).join(" "), d.name, d.role, rxText(d.rx), d.value || d.params || d.data]   // i18n-ok
            .filter((x) => x && x !== "—").join(" · ") + (d.vfo_switch ? " ⇄" : ""), d.known === false ? "unknown" : ""]);   // i18n-ok
        }
      }
      if (e.truncated) rows.push(["", I18N.t("cattrace.b_truncated"), "warn"]);
      if (!rows.length) rows.push(["", I18N.t("cattrace.b_none"), e.cache ? "warn" : ""]);
      groups.push({ title: L("bytes_title"), rows: rows });
    }
    const codes = (e.anomalies || []).concat(e.events || []);
    if (codes.length) groups.push({ title: L("anomalies_title"), rows: codes.map((c) => ["", anomalyText(c), (e.anomalies || []).includes(c) ? "bad" : ""]) });
    return groups;
  }

  /* Trace figée (lignes JSON) : première ligne = en-tête ; lignes illisibles ignorées. */
  function parseTrace(lines) {
    const out = { header: null, entries: [] };
    for (const line of lines || []) {
      let obj;
      try { obj = JSON.parse(line); } catch (err) { continue; }
      if (!out.header && obj && obj.format) out.header = obj;
      else if (obj && typeof obj.seq === "number") out.entries.push(obj);
    }
    return out;
  }

  function toJsonl(entries) { return entries.map((e) => JSON.stringify(e)).join("\n") + "\n"; }

  /* État du mode diagnostic affiché : off, waiting (demandé, rigctld pas encore relancé), active, no_bytes (relancé,
     mais ce Hamlib n'écrit pas les octets), ending (fin demandée ou échue, rigctld encore en diagnostic). */
  function diagState(d) {
    if (!d) return "off";
    if (d.requested && d.active) return d.no_bytes ? "no_bytes" : "active";
    if (d.requested) return "waiting";
    return d.applied ? "ending" : "off";
  }

  function summaryText(s) {
    if (!s) return "";
    return I18N.t("cattrace.summary", { entries: s.entries, capacity: s.capacity, rate: s.rate });
  }

  /* Compteurs cliquables (étape 498) : texte, et vue ouverte par le clic (erreurs d'abord) ; null sans rien à montrer. */
  function countsLink(s) {
    if (!s || !(s.anomalies || s.errors)) return null;
    return { text: I18N.t("cattrace.counts", { anomalies: s.anomalies || 0, errors: s.errors || 0 }),
             show: s.errors ? "errors" : "anomalies" };
  }

  // ------------------------------------------------------------------ affichage

  function mount(doc, client) {
    const $ = (id) => doc.getElementById(id);
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
    let list = [], lastSeq = 0, missed = 0, show = "all", paused = false, selected = null, timer = null, busy = false;
    let summary = null, frozen = null;       // frozen = trace figée ouverte (sinon : le direct)
    // Façade reconstituée (lot T3, cattrace-panel.js) : ancrée (facadeOn) ou détachée dans une autre fenêtre (win)
    let facadeOn = false, win = null, channel = null, ticks = 0, panelBusy = false, filterKey = null, filterLabel = "";
    let model = { panel: null, mode: "live", sel: null };

    function offered() { return !!client.cattraceOffered && !!client.connected; }

    function shownEntries() {
      const all = frozen ? frozen.entries : list;
      return view(filterKey ? all.filter((e) => PANEL.matchesKey(e, filterKey)) : all, show, $("ct-collapse").checked);
    }

    function renderViews() {
      const box = $("ct-views");
      box.textContent = "";
      for (const s of SHOWS) {
        const b = el("button", "chip" + (s === show ? " on" : ""), I18N.t("cattrace.view_" + s));
        b.setAttribute("aria-pressed", s === show ? "true" : "false");
        b.addEventListener("click", () => setShow(s));
        box.appendChild(b);
      }
    }

    function row(e) {
      const b = el("button", "ct-row ct-" + (e.state || "ok") + (selected && selected.seq === e.seq ? " sel" : ""));   // i18n-ok (classes CSS)
      const mark = (e.swap ? "⇄ " : "") + (e.cache ? "≈ " : "");   // i18n-ok (symboles)
      const cells = [String(e.seq), timeText(e.t), e.layer || "A", rxText(e.rx), originText(e.origin), e.cmd,
                     mark + (e.role || "") + (e.repeat ? " ×" + e.repeat : ""), replySummary(e), msText(e.ms), stateText(e.state)];   // i18n-ok
      cells.forEach((c, i) => b.appendChild(el("span", "ct-c" + i, c)));
      b.addEventListener("click", () => { selected = e; renderList(); renderDetail(); });
      return b;
    }

    function renderList() {
      const box = $("ct-list");
      const rows = shownEntries();
      box.textContent = "";
      const head = el("div", "ct-row ct-head");   // i18n-ok (classes CSS)
      ["seq", "time", "layer", "rx", "origin", "command", "role", "reply", "duration", "state"]
        .forEach((k, i) => head.appendChild(el("span", "ct-c" + i, I18N.t("cattrace.col_" + k))));
      box.appendChild(head);
      if (!rows.length) box.appendChild(el("p", "note", I18N.t("cattrace.empty")));
      for (const e of rows.slice(-500)) box.appendChild(row(e));
      if (!paused && !frozen) box.scrollTop = box.scrollHeight;
      $("ct-status").textContent = frozen
        ? I18N.t("cattrace.frozen_open", { name: frozen.name, n: frozen.entries.length })
        : summaryText(summary) + (missed ? " · " + I18N.t("cattrace.missed", { n: missed }) : "");
      const counts = frozen ? null : countsLink(summary);
      $("ct-counts").hidden = !counts;
      $("ct-counts").textContent = counts ? counts.text : "";
      $("ct-badge").textContent = summary && summary.anomalies ? "⚠ " + summary.anomalies : "";   // i18n-ok
      $("ct-live").hidden = !frozen;
      $("ct-filter").hidden = !filterKey;
      $("ct-filter").textContent = I18N.t("cattrace.filter_on", { label: filterLabel });
      $("ct-pause").textContent = I18N.t(paused ? "cattrace.resume" : "cattrace.pause");
    }

    function renderDetail() {
      const box = $("ct-detail");
      box.textContent = "";
      box.hidden = !selected;
      if (!selected) return;
      for (const g of detail(selected)) {
        box.appendChild(el("h4", "", g.title));
        const dl = el("dl", "ct-dl");
        for (const [k, v, cls] of g.rows) { dl.appendChild(el("dt", "", k)); dl.appendChild(el("dd", cls ? "ct-" + cls : "", v)); }
        box.appendChild(dl);
      }
    }

    // ---------------------------------------------------------------- mode diagnostic (couche B, lot T4)

    function renderDiag() {
      const d = summary && summary.diag;
      const box = $("ct-diag");
      box.hidden = !d;
      if (!d) return;
      const state = diagState(d);
      $("ct-diag-state").textContent = I18N.t("cattrace.diag_" + state, { until: timeText(d.until).slice(0, 8), n: d.frames || 0 });
      $("ct-diag-state").className = "note" + (state === "no_bytes" ? " ct-warn" : "");   // i18n-ok (classes CSS)
      $("ct-diag-start").hidden = d.requested;
      $("ct-diag-min").hidden = d.requested;
      $("ct-diag-stop").hidden = !d.requested;
    }

    async function diagStart() {
      const minutes = Number($("ct-diag-min").value) || 5;
      if (!root.confirm(I18N.t("cattrace.diag_confirm", { n: minutes }))) return;
      const res = await client.cattrace("diag_start", { minutes: minutes }).catch(() => null);
      client.ui.log(I18N.t(res && res.ok ? "cattrace.diag_asked" : "cattrace.diag_failed"), res && res.ok ? "" : "warn");
    }

    async function diagStop() {
      const res = await client.cattrace("diag_stop").catch(() => null);
      client.ui.log(I18N.t(res && res.ok ? "cattrace.diag_stopping" : "cattrace.diag_failed"), res && res.ok ? "" : "warn");
    }

    // ---------------------------------------------------------------- façade

    function facadeShown() { return (facadeOn && $("sec-cattrace").open) || !!win; }

    const handlers = {
      select(sel) { model.sel = sel; renderFacade(); },
      cursor(upto) { if (frozen) loadFilePanel(frozen.name, upto); },
      live() { frozen = null; selected = null; model = { panel: null, mode: "live", sel: model.sel }; renderList(); renderDetail(); pollPanel(true); },
      filter(key, label) { filterKey = key; filterLabel = label; renderList(); },
      detach() { detach(); },
      dock() { dock(); },
    };

    function renderFacade() {
      const box = $("ct-facade");
      box.hidden = !facadeOn || !!win;
      $("ct-facade-toggle").textContent = I18N.t(facadeOn || win ? "cattrace.facade_hide" : "cattrace.facade");
      if (win && channel) channel.postMessage({ type: "model", model: model });   // i18n-ok (message technique)
      if (!box.hidden) PANEL.render(doc, box, model, { select: handlers.select, cursor: handlers.cursor,
        live: frozen ? handlers.live : null, filter: handlers.filter, detach: channel ? handlers.detach : null });
    }

    async function pollPanel(force) {
      if (panelBusy || frozen || !offered() || !facadeShown() || (!force && paused)) return;
      panelBusy = true;
      try {
        const res = await client.cattrace("panel");
        if (res && res.ok && res.data && !frozen) { model = { panel: res.data.panel, mode: "live", sel: model.sel }; renderFacade(); }
      } catch (err) { /* connexion perdue : la prochaine lecture réessaie */ } finally { panelBusy = false; }
    }

    async function loadFilePanel(name, upto) {
      if (!facadeShown() || !offered()) return;
      const args = typeof upto === "number" ? { name: name, upto: upto } : { name: name };
      const res = await client.cattrace("panel", args).catch(() => null);
      if (!res || !res.ok || !res.data || !frozen || frozen.name !== name) return;
      const d = res.data;
      model = { panel: d.panel, mode: "file", name: name, range: d.range, upto: d.upto, marks: d.marks, sel: model.sel };
      renderFacade();
    }

    function openChannel() {
      if (channel || typeof root.BroadcastChannel !== "function") return;
      channel = new root.BroadcastChannel(PANEL.CHANNEL);
      channel.onmessage = (ev) => {
        const msg = ev.data || {};
        if (msg.type === "hello") renderFacade();
        else if (msg.type === "select") handlers.select(String(msg.sel || ""));
        else if (msg.type === "cursor" && typeof msg.upto === "number") handlers.cursor(msg.upto);
        else if (msg.type === "live") handlers.live();
        else if (msg.type === "filter") handlers.filter(String(msg.key || ""), String(msg.label || ""));
        else if (msg.type === "dock" || msg.type === "bye") { win = null; facadeOn = true; renderFacade(); }
      };
    }

    function detach() {
      openChannel();
      const w = root.open("facade.html", "openremotetrx-facade", "popup,width=1400,height=900");   // i18n-ok
      if (!w) { client.ui.log(I18N.t("cattrace.popup_blocked"), "warn"); return; }
      win = w;
      renderFacade();
    }

    function dock() {
      if (channel) channel.postMessage({ type: "close" });   // i18n-ok
      win = null; facadeOn = true;
      renderFacade(); pollPanel(true);
    }

    /* Vue choisie : la page repart de zéro et demande à la STATION les échanges de cette vue (toute sa mémoire). */
    function setShow(s) {
      show = s; list = []; lastSeq = 0; missed = 0; selected = null;
      renderViews(); renderList(); renderDetail();
      poll(true);
    }

    async function poll(force) {
      if (force !== true) {
        if (win && win.closed) { win = null; renderFacade(); }
        if (++ticks % PANEL_EVERY === 0) pollPanel(false);
      }
      if (busy || (paused && force !== true) || frozen || !offered() || !$("sec-cattrace").open) return;
      busy = true;
      const asked = show;
      try {
        const res = await client.cattrace("view", { show: asked, collapse: false, limit: PAGE, since: lastSeq });
        if (asked !== show) return;                // vue changée pendant la lecture : réponse ignorée
        if (res && res.ok && res.data) {
          if (res.data.summary && lastSeq > res.data.summary.seq) { list = []; lastSeq = 0; }   // passerelle redémarrée
          const m = merge(list, res.data.entries, lastSeq);
          if (asked === "all") missed += m.missed;   // vue filtrée : les numéros sautés sont normaux
          list = m.list; lastSeq = m.lastSeq; summary = res.data.summary || summary;
          renderList(); renderDiag();
        }
      } catch (err) { /* connexion perdue : la prochaine lecture réessaie */ } finally { busy = false; }
    }

    async function refreshFiles() {
      if (!offered()) return;
      const box = $("ct-files");
      const res = await client.cattrace("files").catch(() => null);
      box.textContent = "";
      const files = res && res.ok && res.data ? res.data.files || [] : [];
      if (!files.length) box.appendChild(el("p", "note", I18N.t("cattrace.files_none")));
      for (const f of files) {
        const line = el("div", "row");
        line.appendChild(el("span", "ct-file", f.name + " · " + Math.ceil(f.size / 1024) + " ko"));   // i18n-ok (unité)
        const open = el("button", "chip", I18N.t("cattrace.open"));
        open.addEventListener("click", () => openFile(f.name, false));
        const save = el("button", "chip", I18N.t("cattrace.download"));
        save.addEventListener("click", () => openFile(f.name, true));
        line.appendChild(open); line.appendChild(save);
        box.appendChild(line);
      }
    }

    async function readFile(name) {
      const lines = [];
      for (let page = 0; page < FILE_PAGES; page++) {
        const res = await client.cattrace("file", { name: name, offset: lines.length });
        if (!res || !res.ok || !res.data) throw new Error((res && res.detail) || I18N.t("cattrace.file_error"));
        lines.push(...res.data.lines);
        if (!res.data.lines.length || lines.length >= res.data.total) break;
      }
      return lines;
    }

    function download(name, text) {
      const link = el("a", "");
      link.href = URL.createObjectURL(new Blob([text], { type: "application/x-ndjson" }));   // i18n-ok
      link.download = name;
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    }

    async function openFile(name, save) {
      try {
        const lines = await readFile(name);
        if (save) { download(name, lines.join("\n") + "\n"); return; }
        const t = parseTrace(lines);
        frozen = { name: name, header: t.header, entries: t.entries };
        selected = null;
        renderList(); renderDetail();
        loadFilePanel(name, null);
      } catch (err) { client.ui.log(I18N.t("cattrace.file_error"), "warn"); }
    }

    function reset() {
      list = []; lastSeq = 0; missed = 0; summary = null; selected = null; frozen = null;
      model = { panel: null, mode: "live", sel: model.sel };
      $("sec-cattrace").hidden = !offered();
      if (!offered()) { if (channel) channel.postMessage({ type: "close" }); win = null; return; }   // i18n-ok
      renderViews(); renderList(); renderDetail(); renderFacade(); renderDiag();
    }

    const minutes = $("ct-diag-min");
    for (const m of DIAG_MINUTES) {
      const o = el("option", "", I18N.t("cattrace.diag_minutes", { n: m }));
      o.value = String(m);
      if (m === 5) o.selected = true;
      minutes.appendChild(o);
    }
    $("ct-diag-start").addEventListener("click", diagStart);
    $("ct-diag-stop").addEventListener("click", diagStop);
    $("ct-collapse").addEventListener("change", renderList);
    $("ct-pause").addEventListener("click", () => { paused = !paused; renderList(); });
    $("ct-live").addEventListener("click", handlers.live);
    $("ct-filter").addEventListener("click", () => { filterKey = null; filterLabel = ""; renderList(); });
    $("ct-counts").addEventListener("click", () => { const c = countsLink(summary); if (c) setShow(c.show); });
    $("ct-facade-toggle").addEventListener("click", () => {
      if (win) { dock(); facadeOn = false; renderFacade(); return; }
      facadeOn = !facadeOn;
      if (facadeOn) openChannel();
      renderFacade();
      if (facadeOn) { if (frozen) loadFilePanel(frozen.name, model.upto); else pollPanel(true); }
    });
    $("ct-export").addEventListener("click", () => download((frozen ? "vue-" + frozen.name : "trace-direct.jsonl"), toJsonl(shownEntries())));   // i18n-ok (noms de fichier)
    $("ct-files-refresh").addEventListener("click", refreshFiles);
    $("ct-freeze").addEventListener("click", async () => {
      const res = await client.cattrace("freeze").catch(() => null);
      const started = !!(res && res.ok && res.data && res.data.started);
      client.ui.log(I18N.t(started ? "cattrace.freeze_started" : "cattrace.freeze_refused"), started ? "" : "warn");
      if (started) setTimeout(refreshFiles, ((summary && summary.post_s) || 10) * 1000 + 1500);
    });
    $("sec-cattrace").addEventListener("toggle", () => { if ($("sec-cattrace").open) { poll(); refreshFiles(); pollPanel(true); } });
    timer = setInterval(poll, POLL_MS);

    return { update(kind) { if (kind === "reset") reset(); }, stop() { clearInterval(timer); } };
  }

  const api = { SHOWS, STATES, CODES, ORIGINS, MAX_LOCAL, shown, collapse, view, merge, replySummary, rxText, timeText,
                stateText, originText, anomalyText, msText, detail, parseTrace, toJsonl, summaryText, countsLink, diagState, mount };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.TrxCattrace = api;
})(typeof window !== "undefined" ? window : globalThis);
