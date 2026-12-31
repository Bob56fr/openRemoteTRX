// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Console web « modèle B » en bêta (étape 650, docs/console-web-b-cahier-des-charges.md) : bandeau d'état, arbre des
// menus à gauche (recherche par mot ou par numéro, récents, niveau), accueil, menu ouvert dans la zone centrale
// (menu.js). Ouvrir un autre menu ne demande rien quand celui en cours attend à sa liste de choix (`/api/switch`) ;
// sinon une fenêtre de la page demande, et une commande d'un menu qui ne s'interrompt pas n'est jamais arrêtée.
"use strict";
(function () {
  const $ = (s) => document.querySelector(s);
  const RECENT_KEY = "trx-console-b-recent";
  const RANK = { basic: 0, normal: 1, expert: 2 };
  let state = null, lang = null, level = null, ws = null, toastTimer = null, query = "";
  let term = null, fit = null;                        // terminal intégré (lot B2)
  let open = new Set(), view = { kind: "home" };       // home | menu {key} | page {key, mode}
  let menuState = {};                                 // clé du menu ouvert -> état (arbre)
  let helpShut = null;                                // menu dont l'aide a été repliée à la première action
  const ui = (k, vars) => {
    let s = (state && state.ui && state.ui[k]) || k;
    for (const [a, b] of Object.entries(vars || {})) s = s.split("{" + a + "}").join(b);
    return s;
  };
  const FLAGS = {
    fr: [["rect", { width: 20, height: 40, fill: "#002395" }], ["rect", { x: 20, width: 20, height: 40, fill: "#fff" }],
      ["rect", { x: 40, width: 20, height: 40, fill: "#ED2939" }]],
    de: [["rect", { width: 60, height: 14, fill: "#000" }], ["rect", { y: 13, width: 60, height: 14, fill: "#DD0000" }],
      ["rect", { y: 26, width: 60, height: 14, fill: "#FFCE00" }]],
    es: [["rect", { width: 60, height: 40, fill: "#AA151B" }], ["rect", { y: 10, width: 60, height: 20, fill: "#F1BF00" }]],
    pt: [["rect", { width: 60, height: 40, fill: "#009C3B" }], ["path", { d: "M30,4 L56,20 L30,36 L4,20 Z", fill: "#FFDF00" }],
      ["circle", { cx: 30, cy: 20, r: 8, fill: "#002776" }]],
    en: [["rect", { width: 60, height: 40, fill: "#012169" }],
      ["path", { d: "M0,0 L60,40 M60,0 L0,40", stroke: "#fff", "stroke-width": 8 }],
      ["path", { d: "M0,0 L60,40 M60,0 L0,40", stroke: "#C8102E", "stroke-width": 3 }],
      ["path", { d: "M30,0 V40 M0,20 H60", stroke: "#fff", "stroke-width": 13 }],
      ["path", { d: "M30,0 V40 M0,20 H60", stroke: "#C8102E", "stroke-width": 8 }]],
  };
  function flag(code) {
    const shapes = FLAGS[code];
    if (!shapes) return document.createTextNode(code.toUpperCase());
    const ns = "http://www.w3.org/2000/svg";
    const svg = document.createElementNS(ns, "svg");
    svg.setAttribute("viewBox", "0 0 60 40");
    svg.setAttribute("aria-hidden", "true");
    for (const [tag, attrs] of shapes) {
      const s = document.createElementNS(ns, tag);
      for (const [k, v] of Object.entries(attrs)) s.setAttribute(k, String(v));
      svg.append(s);
    }
    return svg;
  }
  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function btn(text, cls, fn) {
    const b = el("button", "btn " + (cls || ""), text);
    b.type = "button";
    b.addEventListener("click", fn);
    return b;
  }
  const items = () => (state ? state.themes.flatMap((th) => th.items.map((it) => Object.assign({ theme: th }, it))) : []);
  const find = (key) => items().find((it) => it.key === key) || null;
  const post = (url, body) => fetch(url, { method: "POST", credentials: "same-origin",
    headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });

  // ---------------------------------------------------------------- état (relu toutes les 3 s)
  async function refresh() {
    try {
      const r = await fetch("/api/state", { credentials: "same-origin", cache: "no-store" });
      if (r.status === 403) { location.reload(); return; }
      if (!r.ok) return;
      state = await r.json();
    } catch (e) { return; }
    header();
    if (state.lang !== lang || state.level !== level) {
      lang = state.lang; level = state.level; document.documentElement.lang = lang;
      texts(); tree();
      if (view.kind === "home") home();
      else menuView(view.key);
    } else tree();
    $("#term-state").textContent = state.idle ? "" : "…";
  }
  function header() {
    $("#title").textContent = ui("web.title");
    $("#sub").replaceChildren(document.createTextNode(ui("web.version", { version: state.version })), el("span", "beta", ui("web.b.beta")));
    const pills = $("#pills");
    pills.replaceChildren();
    const pill = (cls, text, go, title) => {
      const p = el("span", "pill " + cls);
      p.append(el("span", "dot"), document.createTextNode(text));
      if (go) {
        p.setAttribute("role", "button");
        p.tabIndex = 0;
        p.title = title || "";
        p.addEventListener("click", go);
        p.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); go(); } });
      }
      pills.append(p);
    };
    if (!state.configured) pill("warn", ui("web.not_configured"));
    else pill(state.running ? "on" : "off", ui(state.running ? "web.running" : "web.stopped"));
    if (state.safe_mode) pill("safe", ui("web.safe_mode"), () => openMenu(state.safe_menu), ui("web.safe_mode_open", { reason: state.safe_mode, menu: state.safe_menu }));
    const rigOk = !!(state.rig && state.rig.connected);
    if (state.running && state.ptt !== "RX") pill("tx", ui("web.tx"));
    else if (state.running) pill(rigOk ? "" : "warn", ui(rigOk ? "web.rx" : "web.no_rig"));
    if (state.update) pill("warn", ui("web.update", { version: state.update }), () => openMenu(state.update_menu), ui("web.update_open", { menu: state.update_menu }));
    const rig = state.rig || {};
    $("#freq").textContent = rig.frequency_hz ? fmtFreq(rig.frequency_hz) : "--.---.--";
    const meta = [];
    if (rig.connected) {
      if (rig.mode) meta.push(rig.mode);
      if (typeof rig.strength_db === "number") meta.push(sText(rig.strength_db));
      if (typeof rig.vd === "number") meta.push(rig.vd.toFixed(1).replace(".", ",") + " V");
    }
    $("#meta").textContent = meta.join(" · ");
    links();
    requestAnimationFrame(topHeight);
  }
  function topHeight() {                              // bandeau sur plusieurs lignes : l'arbre et le menu dessous
    document.documentElement.style.setProperty("--top-h", document.querySelector(".top").offsetHeight + "px");
  }
  function fmtFreq(hz) {
    const s = String(Math.round(hz / 10)).padStart(6, "0");
    return s.slice(0, -5) + "." + s.slice(-5, -2) + "." + s.slice(-2);
  }
  function sText(db) { return db >= 0 ? (db === 0 ? "S9" : "S9+" + db) : "S" + Math.max(0, Math.round(9 + db / 6)); }
  // Liens du bandeau : mêmes règles que la page actuelle (app.js : webappLink, dashboardLink, depanneurLink, consoleOff)
  function links() {
    const host = location.hostname;
    const here = host === "localhost" || host === "127.0.0.1" || host === "[::1]" || host === "::1";
    const w = state.webapp;
    const a = $("#webapp");
    if (!w || (w.local && !here)) a.hidden = true;
    else {
      const name = host.includes(":") && !host.startsWith("[") ? "[" + host + "]" : host;
      const url = w.scheme + "://" + (w.local ? "127.0.0.1" : name) + ":" + w.port + "/";
      a.href = url; a.textContent = ui("web.webapp", { url: url.replace(/\/$/, "") }); a.title = ui("web.webapp_open"); a.hidden = false;
    }
    const d = w && w.dashboard, da = $("#dashboard"), hosts = (d && d.hosts) || [];
    if (!d || (!hosts.length && !here)) da.hidden = true;
    else {
      const bare = host.replace(/^\[|\]$/g, "");
      const pick = hosts.length ? (hosts.includes(bare) ? bare : hosts[0]) : "127.0.0.1";
      const url = (hosts.length ? d.scheme : "http") + "://" + (pick.includes(":") ? "[" + pick + "]" : pick) + ":" + d.port + "/";
      da.href = url; da.textContent = ui("web.dashboard", { url: url.replace(/\/$/, "") }); da.title = ui("web.dashboard_open"); da.hidden = false;
    }
    const dep = $("#depanneur");
    dep.hidden = !state.depanneur;
    if (state.depanneur) { dep.href = state.depanneur; dep.textContent = ui("web.depanneur"); dep.title = ui("web.depanneur_open"); }
    const c = w && w.console, off = $("#consoleoff");
    off.hidden = !c || c.enabled || state.network;
    if (!off.hidden) { off.textContent = ui("web.console_off", { menu: c.menu }); off.onclick = () => openMenu(c.menu); }
    $("#discussions").textContent = ui("web.discussions");
    $("#discord").textContent = ui("web.discord");
    $("#oldpage").textContent = ui("web.b.back_old");
  }
  function texts() {
    $("#q").placeholder = ui("web.b.search");
    $("#burger").title = ui("web.b.burger");
    $("#burger").setAttribute("aria-label", ui("web.b.burger"));
    $("#tree").setAttribute("aria-label", ui("web.b.menus"));
    const langs = $("#langs");
    langs.replaceChildren();
    langs.setAttribute("aria-label", ui("web.language"));
    for (const [code, name] of state.langs || []) {
      const b = el("button", code === state.lang ? "on" : "");
      b.type = "button"; b.dataset.lang = code; b.title = name; b.setAttribute("aria-label", name);
      b.append(flag(code));
      langs.append(b);
    }
    const levels = $("#levels");
    levels.replaceChildren();
    levels.setAttribute("aria-label", ui("web.level"));
    for (const lv of ["basic", "normal", "expert"]) {
      const b = el("button", lv === state.level ? "on" : "", ui("level." + lv));
      b.type = "button"; b.dataset.level = lv; b.title = ui("level." + lv + ".desc");
      levels.append(b);
    }
    $("#logout").textContent = ui("web.logout");
    $("#logout").hidden = !state.network;
    termTexts();
  }

  // ---------------------------------------------------------------- arbre
  const byNumber = (q) => /^\d{1,2}(\.\d{0,2})?$/.test(q);
  function matches(it, th) {
    if (!query) return true;
    if (byNumber(query)) return it.key === query || it.key.startsWith(query.endsWith(".") ? query : query + ".");
    return [it.label, it.role, it.when, th.title].join(" ").toLowerCase().includes(query.toLowerCase());
  }
  function marked(text) {
    if (!query || byNumber(query)) return document.createTextNode(text);
    const i = text.toLowerCase().indexOf(query.toLowerCase());
    if (i < 0) return document.createTextNode(text);
    const f = document.createDocumentFragment();
    f.append(text.slice(0, i), el("mark", "", text.slice(i, i + query.length)), text.slice(i + query.length));
    return f;
  }
  function tree() {
    if (!state) return;
    const t = $("#tree");
    const scroll = t.scrollTop;
    t.replaceChildren();
    const openKey = view.kind === "menu" || view.kind === "page" ? view.key : null;
    for (const th of state.themes) {
      const shown = th.items.filter((it) => matches(it, th) && (it.visible || query));
      if (query && !shown.length) continue;
      const box = el("div", "th" + (open.has(th.number) || query ? " open" : ""));
      box.style.setProperty("--c", th.color);
      const head = el("button");
      head.type = "button";
      head.title = th.summary;
      head.append(el("span", "ico", th.icon), el("span", "tn", th.number), el("span", "tt", th.title),
        el("span", "cnt", String(th.items.filter((it) => it.visible).length)), el("span", "car", "▸"));
      head.addEventListener("click", () => { open.has(th.number) ? open.delete(th.number) : open.add(th.number); tree(); });
      const ul = el("ul");
      for (const it of shown) {
        const li = el("li"), b = el("button", "it");
        b.type = "button";
        b.dataset.k = it.key;
        b.title = it.label;
        const l = el("span", "l");
        l.append(marked(it.short));
        b.append(el("span", "k", it.key), l);
        if (!it.visible) { b.classList.add("other"); b.append(el("span", "lvl", ui("level." + it.level))); }
        if (it.key === openKey) b.classList.add("on");
        const st = menuState[it.key];
        if (st === "running") b.classList.add("run");
        if (st === "asking") b.classList.add("ask");
        if (state.safe_mode && it.key === state.safe_menu) { b.classList.add("alarm"); box.classList.add("alarm"); }
        b.addEventListener("click", () => openMenu(it.key));
        li.append(b);
        ul.append(li);
      }
      box.append(head, ul);
      t.append(box);
    }
    // guides et références (liens externes), comme les tuiles « docs » de la page actuelle
    for (const g of state.docs || []) {
      const links = g.links.filter((ln) => !query || byNumber(query) ? !query : ln.label.toLowerCase().includes(query.toLowerCase()));
      if (query && !links.length) continue;
      const box = el("div", "th" + (open.has("docs:" + g.id) || query ? " open" : ""));
      box.style.setProperty("--c", g.color);
      const head = el("button");
      head.type = "button";
      head.append(el("span", "ico", g.icon), el("span", "tt", g.title), el("span", "car", "▸"));
      head.addEventListener("click", () => { const k = "docs:" + g.id; open.has(k) ? open.delete(k) : open.add(k); tree(); });
      const ul = el("ul");
      for (const ln of links) {
        const li = el("li"), a = el("a", "it");
        a.href = ln.url; a.target = "_blank"; a.rel = "noopener noreferrer";
        const l = el("span", "l");
        l.append(marked(ln.label));
        a.append(l, el("span", "ext", "↗"));
        li.append(a);
        ul.append(li);
      }
      box.append(head, ul);
      t.append(box);
    }
    if (query && !t.children.length) t.append(el("p", "none", ui("web.b.none")));
    t.scrollTop = scroll;
    recent();
  }
  function recentList() {
    try { return (JSON.parse(localStorage.getItem(RECENT_KEY) || "[]") || []).filter((k) => typeof k === "string"); } catch (e) { return []; }
  }
  function remember(key) {
    const list = [key, ...recentList().filter((k) => k !== key)].slice(0, 4);
    try { localStorage.setItem(RECENT_KEY, JSON.stringify(list)); } catch (e) { /* navigateur sans stockage : pas de récents */ }
  }
  function recent() {
    const r = $("#recent");
    r.replaceChildren();
    const list = recentList().map(find).filter(Boolean);
    if (!list.length) return;
    r.append(el("span", "lbl", ui("web.b.recent")));
    for (const it of list) {
      const b = el("button");
      b.type = "button";
      b.title = it.label;
      b.append(el("b", "", it.key), document.createTextNode(it.short));
      b.addEventListener("click", () => openMenu(it.key));
      r.append(b);
    }
  }

  // ---------------------------------------------------------------- accueil
  function home() {
    view = { kind: "home" };
    window.TRXMenuB.forget();
    park();
    const w = $("#work");
    w.replaceChildren();
    const h = el("div", "hello");
    h.append(el("h1", "", ui("web.title")), el("p", "lead", ui("web.b.hello")));
    if (!state.configured) h.append(el("p", "first", ui("web.first_use", { menu: state.assistant })));
    const cards = el("div", "cards");
    for (const th of state.themes) {
      const c = el("article", "card");
      c.style.setProperty("--c", th.color);
      const h3 = el("h3");
      h3.append(th.icon + " ", el("small", "", th.number), document.createTextNode(th.title));
      c.append(h3, el("p", "", th.summary));
      for (const it of th.items.filter((x) => x.visible)) {
        const b = el("button");
        b.type = "button";
        b.title = it.label;
        b.append(el("b", "", it.key), document.createTextNode(it.short));
        b.addEventListener("click", () => openMenu(it.key));
        c.append(b);
      }
      cards.append(c);
    }
    h.append(cards);
    w.append(h);
    w.scrollTop = 0;
    tree();
  }

  // ---------------------------------------------------------------- menu ouvert
  // Tableau de bord 1.3 et stations suivies 6.5 : sections de dash.js et mon.js, rangées hors de la zone centrale
  // (et leur relecture arrêtée) avant que la zone soit redessinée.
  function park() {
    window.TRXDash.close();
    window.TRXMon.close();
    $("#parking").append($("#dash"), $("#mon"));
  }
  function menuHead(it) {
    park();
    const w = $("#work");
    w.replaceChildren();
    w.style.setProperty("--c", it.theme.color);
    const crumb = el("div", "crumb");
    const hb = el("button", "", ui("web.b.home"));
    hb.type = "button";
    hb.addEventListener("click", quit);
    crumb.append(hb, " › ", it.theme.icon + " " + it.theme.number + " " + it.theme.title, " › ", it.key);
    const head = el("div", "mhead");
    const h1 = el("h1");
    h1.append(el("b", "", it.key), document.createTextNode(it.short));
    head.append(h1);
    if (it.admin) head.append(el("span", "tag", ui("web.admin")));
    head.append(btn("⌨ " + ui("web.flow.terminal"), "", () => openInTerminal(it.key)), btn(ui("web.b.quit"), "", quit));
    const help = el("details", "help");
    help.open = helpShut !== it.key && view.kind !== "page";       // 1.3, 6.5 : le tableau d'abord
    help.append(el("summary", "", ui("web.b.help")));
    const g = el("div", "helpgrid");
    for (const [k, v] of [["web.role", it.role], ["web.when", it.when], ["web.changes", it.changes]]) {
      if (!v) continue;
      const d = el("div");
      d.append(el("h4", "", ui(k)), el("p", "", v));
      g.append(d);
    }
    if (!g.children.length) g.append(el("p", "", it.label));
    help.append(g);
    w.append(crumb, head, help);
    return w;
  }
  function menuView(key) {
    const it = find(key);
    if (!it) return home();
    const w = menuHead(it);
    if (view.kind === "page") {                          // 1.3 et 6.5 dessinés dans la zone centrale (lot B2)
      const sec = view.mode === "dashboard" ? $("#dash") : $("#mon");
      w.append(sec);
      if (view.mode === "dashboard") window.TRXDash.open(key + "  " + it.label);
      else window.TRXMon.open(key, key + "  " + it.label);
      return;
    }
    const rootEl = el("div", "menu-root");
    w.append(rootEl);
    window.TRXMenuB.mount(rootEl);
  }

  // Ouvrir un menu (arbre, récents, accueil, pastilles) : /api/switch ferme d'un bloc le menu qui attend à sa liste.
  async function openMenu(key, force, direct) {
    $("#side").classList.remove("show");
    const it = find(key);
    if (!it) return;
    let r, answer;
    try {
      r = await post("/api/switch", { key, force: !!force, direct: !!direct });
      answer = await r.json().catch(() => null);
    } catch (e) { return; }
    if (r.status === 409 && answer && answer.busy === "flow") return confirmLeave(answer, it, () => openMenu(key, true, direct));
    if (r.status === 409) { toast(ui("web.busy")); return; }
    if (!r.ok || !answer) return;
    remember(key);
    open.add(it.theme.number);
    if (answer.left) {
      delete menuState[answer.left];
      if (!force) toast(ui("web.b.left", { key: answer.left }));   // fermé sans question : il attendait à sa liste
    }
    if (answer.mode === "dashboard" || answer.mode === "monitoring") {
      view = { kind: "page", key, mode: answer.mode };
      menuView(key);
      tree();
      return;
    }
    view = { kind: "menu", key };
    if (answer.same) menuView(key);                      // déjà ouvert : rien de relancé
    // sinon le menu arrive par le WebSocket (flow_start), qui le dessine
    tree();
  }
  // « Ouvrir dans le terminal » (lot B2) : mêmes règles que le changement de menu ; le numéro n'est tapé que si la
  // console texte attend à son menu, sinon le terminal s'ouvre seulement (avis « occupé »).
  async function openInTerminal(key, force) {
    const it = find(key);
    if (!it) return;
    let r, answer;
    try {
      r = await post("/api/switch", { key, force: !!force, terminal: true });
      answer = await r.json().catch(() => null);
    } catch (e) { return; }
    if (r.status === 409 && answer && answer.busy === "flow") return confirmLeave(answer, it, () => openInTerminal(key, true), true);
    if (answer && answer.left) delete menuState[answer.left];
    if (view.kind !== "home" && (r.ok || (answer && answer.left))) home();   // menu fermé : il continue dans le terminal
    if (r.status === 409) { toast(ui("web.busy")); showTerm(true, false); return; }
    if (!r.ok || !answer) return;
    remember(key);
    showTerm(true, !!answer.full);
    if (term) term.focus();
  }
  function confirmLeave(answer, next, go, toTerm) {
    const cur = find(answer.key) || { key: answer.key, short: answer.key };
    if (answer.nostop) {
      dialog(ui("web.b.run_title", { key: cur.key }), ui("web.b.nostop_text", { label: cur.short }),
        [[ui("web.b.let_finish"), "primary", null]]);
      return;
    }
    if (answer.state === "running") {
      dialog(ui("web.b.run_title", { key: cur.key }), ui("web.b.run_text", { label: cur.short }),
        [[ui("web.b.let_finish"), "", null], [ui(toTerm ? "web.b.stop_term" : "web.b.stop_open", { key: next.key }), "danger", go]]);
      return;
    }
    dialog(ui("web.b.ask_title", { key: cur.key }), ui("web.b.ask_text"),
      [[ui("web.b.stay", { key: cur.key }), "", null], [ui(toTerm ? "web.b.leave_term" : "web.b.leave_open", { key: next.key }), "primary", go]]);
  }
  // « Quitter le menu » : à sa liste de choix, la réponse de sortie du menu (il se termine normalement) ; ailleurs,
  // après confirmation, arrêt du menu (jamais une commande d'un menu qui ne s'interrompt pas).
  function quit() {
    const st = window.TRXMenuB.state();
    const key = window.TRXMenuB.key();
    if (view.kind !== "menu" || !key || st === null || st === "done") { home(); return; }
    if (st === "home") {
      const ex = window.TRXMenuB.exit();
      if (ex) { window.TRXMenuB.answer(ex.value, ex.label); }
      else sendWs({ type: "flow_stop" });
      home();
      return;
    }
    const it = find(key) || { key, short: key, nostop: false };
    if (it.nostop && st === "running") {
      dialog(ui("web.b.run_title", { key }), ui("web.b.nostop_text", { label: it.short }), [[ui("web.b.let_finish"), "primary", null]]);
      return;
    }
    const running = st === "running";
    dialog(running ? ui("web.b.run_title", { key }) : ui("web.b.ask_title", { key }),
      running ? ui("web.b.run_text", { label: it.short }) : ui("web.b.ask_text"),
      [[running ? ui("web.b.let_finish") : ui("web.b.stay", { key }), "", null],
        [running ? ui("web.b.stop") : ui("web.b.leave"), running ? "danger" : "primary", () => { sendWs({ type: "flow_stop" }); home(); }]]);
  }

  // ---------------------------------------------------------------- fenêtre, avis
  function dialog(title, text, buttons) {
    const d = $("#dialog");
    d.replaceChildren(el("h3", "", title), el("p", "", text));
    const row = el("div", "row");
    for (const [label, cls, fn] of buttons) row.append(btn(label, cls, () => { $("#veil").hidden = true; if (fn) fn(); }));
    d.append(row);
    $("#veil").hidden = false;
    row.lastChild.focus();
  }
  function toast(text) {
    const t = $("#toast");
    t.textContent = text;
    t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, 5000);
  }

  // ---------------------------------------------------------------- terminal intégré (lot B2)
  function termTexts() {
    const on = document.body.classList.contains("term-on");
    $("#term-toggle").textContent = (on ? "▾ " : "▸ ") + ui("web.terminal");
    $("#term-toggle").title = ui(on ? "web.hide" : "web.show");
    $("#term-max").textContent = ui("web.max");
  }
  function showTerm(on, max) {
    document.body.classList.toggle("term-on", on);
    document.body.classList.toggle("term-max", on && !!max);
    termTexts();
    if (on && fit) setTimeout(() => { fit.fit(); sendSize(); }, 60);
  }
  function sendSize() {
    if (ws && ws.readyState === 1 && term) ws.send(JSON.stringify({ type: "resize", rows: term.rows, cols: term.cols }));
  }
  function startTerm() {
    if (typeof Terminal === "undefined") return;     // xterm.js absent : la page marche sans terminal
    term = new Terminal({ fontFamily: getComputedStyle(document.body).getPropertyValue("--f-mono") || "monospace",
      fontSize: 14, cursorBlink: true, convertEol: false, scrollback: 5000,
      theme: { background: "#0b1115", foreground: "#cfe6df", cursor: "#53f3d8" } });
    fit = new FitAddon.FitAddon();
    term.loadAddon(fit);
    term.open($("#term-body"));
    term.onData((d) => sendWs({ type: "input", data: d }));
    addEventListener("resize", () => { if (document.body.classList.contains("term-on")) { fit.fit(); sendSize(); } });
  }

  // ---------------------------------------------------------------- liaison avec la station
  function sendWs(msg) { if (ws && ws.readyState === 1) ws.send(JSON.stringify(msg)); }
  function connect() {
    ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
    ws.onopen = () => { if (term) { term.reset(); sendSize(); } };
    ws.onmessage = (ev) => {
      let msg;
      try { msg = JSON.parse(ev.data); } catch (e) { return; }
      if (msg.type === "output" && term) term.write(msg.data);
      if (msg.type === "flow_start") {
        const f = msg.flow || {};
        menuState = {};
        if (f.done && !(view.kind === "menu" && view.key === f.key)) return;   // ancien menu fini : l'accueil reste
        if (!(view.kind === "menu" && view.key === f.key)) helpShut = null;
        view = { kind: "menu", key: f.key };
        window.TRXMenuB.open(f);
        if (state) { menuView(f.key); open.add(f.key.split(".")[0]); tree(); }
      }
      if (msg.type === "flow" && view.kind === "menu") window.TRXMenuB.event(msg.event);
      if (msg.type === "expired") location.reload();
    };
    ws.onclose = () => setTimeout(connect, 2000);
  }
  window.TRXMenuB.init(ui, sendWs, {
    state(key, st) {
      const before = menuState[key];
      menuState = { [key]: st };
      if (before !== st) tree();
    },
    reopen: (key) => openMenu(key, false, true),        // « Rouvrir » : le menu lui-même (6.5 compris)
    home,
    acted(key) {                                      // premier choix du sous-menu : l'aide se replie
      if (helpShut === key) return;
      helpShut = key;
      const h = document.querySelector("#work details.help");
      if (h) h.open = false;
    },
  });

  window.TRXDash.init(ui, () => { const it = items().find((x) => x.mode === "dashboard"); if (it) openInTerminal(it.key); });
  window.TRXMon.init(ui, (key) => openMenu(key, false, true));      // « Ouvrir le menu » : le vrai menu 6.5
  $("#dash-close").addEventListener("click", home);
  $("#mon-close").addEventListener("click", home);
  $("#term-toggle").addEventListener("click", () => {
    const on = !document.body.classList.contains("term-on");
    showTerm(on, false);
    if (on && term) term.focus();
  });
  $("#term-max").addEventListener("click", () => {
    showTerm(true, !document.body.classList.contains("term-max"));
    if (term) term.focus();
  });
  // Téléphone (moins de 900 px, lot B2) : niveau, langues, liens et déconnexion passent dans le tiroir de l'arbre.
  const PHONE = matchMedia("(max-width: 900px)");
  function placePrefs() {
    const to = PHONE.matches ? $("#sideprefs") : $(".top");
    for (const id of ["#toplinks", "#levels", "#langs", "#logout"]) to.append($(id));
    requestAnimationFrame(topHeight);
  }
  PHONE.addEventListener("change", placePrefs);
  placePrefs();
  $("#work").addEventListener("click", () => $("#side").classList.remove("show"));   // tiroir fermé d'un toucher

  // ---------------------------------------------------------------- recherche, boutons
  $("#q").addEventListener("input", (e) => { query = e.target.value.trim(); tree(); });
  $("#q").addEventListener("keydown", (e) => {
    if (e.key === "Escape") { e.target.value = ""; query = ""; tree(); return; }
    if (e.key !== "Enter") return;
    const exact = find(query);
    const first = $("#tree button.it");
    const key = exact ? exact.key : first ? first.dataset.k : null;
    if (!key) return;
    e.target.value = ""; query = "";
    openMenu(key);
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "/" && !["INPUT", "TEXTAREA"].includes(document.activeElement.tagName)) { e.preventDefault(); $("#q").focus(); }
    if (e.key === "Escape" && !$("#veil").hidden) $("#veil").hidden = true;
  });
  $("#veil").addEventListener("click", (e) => { if (e.target.id === "veil") $("#veil").hidden = true; });
  $("#burger").addEventListener("click", () => $("#side").classList.toggle("show"));
  $("#langs").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-lang]");
    if (!b || b.dataset.lang === state.lang) return;
    try { await post("/api/lang", { lang: b.dataset.lang }); } catch (err) { return; }
    refresh();
  });
  $("#levels").addEventListener("click", async (e) => {
    const b = e.target.closest("button[data-level]");
    if (!b || b.dataset.level === state.level) return;
    try { await post("/api/level", { level: b.dataset.level }); } catch (err) { return; }
    refresh();
  });
  $("#logout").addEventListener("click", async () => {
    try { await fetch("/api/logout", { method: "POST", credentials: "same-origin" }); } catch (e) { /* page rechargée */ }
    location.reload();
  });
  addEventListener("resize", topHeight);

  refresh().then(() => {
    if (view.kind === "home") home();
    startTerm();
    connect();
  });
  setInterval(refresh, 3000);
})();
