// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Console web « modèle B » (étape 650, docs/console-web-b-cahier-des-charges.md § 4) : un menu ouvert dans la zone
// centrale. Mêmes messages du worker que la page actuelle (flow.js, dont le rendu est repris ici) ; ce qui change :
// la liste de choix PROPRE au menu (question marquée `home` par le worker) devient une barre de sous-menu fixe, chaque
// choix ouvre un cadre « action », l'action finie passe repliée dans l'historique (5 au plus).
"use strict";
(function (root) {
  const HIST_MAX = 5;
  const EXIT_VALUES = ["", "q", "r"];
  const QR = /[█▀▄]{6}/;
  const REPORT = /trx-remote-rapport-\d{8}-\d{4}\.zip|(?<![\w-])rapport-[A-Za-z0-9_-]{1,80}-\d{8}-\d{6}\.zip/;
  const SQUELCH_EXPORT = /squelch-\d{1,6}-\d{8}-\d{4}\.zip/;
  const CONFIG_COPY = /station-\d{8}-\d{4}\.toml/;
  const URL_RE = /(https:\/\/[^\s"<>«»]+[^\s"<>«».,;:!?)])/;
  const TONES = [[/^\s*={2,}.*={2,}\s*$/, "head"], [/^\s*\[(OK)\]/, "ok"],
    [/^\s*(!|\[(ATTENTION|WARNING|WARN|ACHTUNG|AVISO|ATENÇÃO)\])/i, "warn"],
    [/^\s*\[(ERREUR|ERROR|FEHLER|ÉCHEC|FAIL|ERRO|FALHA)\]|^\s*(Erreur|Error|Fehler|Erro)\b/i, "bad"], [/^\s*->/, "hint"]];
  const TOOL_CHOICE = /^\s{0,8}([0-9]{1,2}|[a-zA-Z])\)\s+(\S.*)$/;

  // ---------------------------------------------------------------- calculs purs (testés sous Node)
  const toneOf = (line) => { const t = TONES.find(([re]) => re.test(line)); return t ? t[1] : ""; };
  // Sortie du menu : la valeur qui le fait revenir (« Entrée = retour », « q) Retour ») ; null s'il n'en a pas.
  function exitOf(form) {
    if (!form) return null;
    const pair = (form.extra || []).find((p) => p && EXIT_VALUES.includes(String(p[0])));
    if (pair) return { value: String(pair[0]), label: String(pair[1] || "") };
    const c = (form.choices || []).find((p) => p && ["q", "r"].includes(String(p[0])));
    return c ? { value: String(c[0]), label: String(c[1] || "") } : null;
  }
  // Boutons de la barre du sous-menu : les choix, puis les autres réponses proposées par l'invite (sauf la sortie).
  function subButtons(form) {
    if (!form) return [];
    const ex = exitOf(form);
    const out = (form.choices || []).filter((c) => !ex || String(c[0]) !== ex.value).map((c) => [String(c[0]), String(c[1])]);
    for (const p of form.extra || []) {
      if (ex && String(p[0]) === ex.value) continue;
      if (!out.some((c) => c[0] === String(p[0]))) out.push([String(p[0]), String(p[1])]);
    }
    return out;
  }
  // État du menu vu par la page, comme `Flow.state` côté station.
  function stateOf(m) {
    if (!m || m.done) return "done";
    if (m.asking) return m.asking.home && !m.running ? "home" : "asking";
    return m.sudo || m.editing ? "asking" : "running";
  }
  // Choix du sous-menu désigné par la réponse enregistrée (valeur ou libellé montré).
  function choiceOf(form, shown) {
    const s = String(shown || "");
    return subButtons(form).find((c) => c[0] === s || c[1] === s) || (exitOf(form) && (exitOf(form).value === s || exitOf(form).label === s)
      ? [s, ""] : [s, s]);
  }

  if (typeof document === "undefined") {                 // sous Node : seulement les calculs
    root.TRXMenuB = { exitOf, subButtons, stateOf, choiceOf, toneOf };
    if (typeof module !== "undefined") module.exports = root.TRXMenuB;
    return;
  }

  // ---------------------------------------------------------------- page
  let ui = (k) => k, send = () => {}, hooks = {};
  let m = null;          // menu ouvert : {key, label, done, asking, lastAsked, running, sudo, editing, outPre, cur, hist, home, byId}
  let rootEl = null, cd = null;

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }
  function button(text, cls, onClick) {
    const b = el("button", "btn " + (cls || ""), text);
    b.type = "button";
    b.addEventListener("click", onClick);
    return b;
  }
  function linked(cls, line) {
    const span = el("span", cls);
    line.split(URL_RE).forEach((part, i) => {
      if (i % 2) {
        const a = el("a", "", part);
        a.href = part; a.target = "_blank"; a.rel = "noopener noreferrer";
        span.append(a);
      } else if (part) span.append(document.createTextNode(part));
    });
    return span;
  }
  function message(text) {
    const box = el("div", "msg");
    const lines = text.split("\n");
    lines.forEach((line, i) => {
      const tone = toneOf(line);
      if (URL_RE.test(line)) box.append(linked(tone ? "tone " + tone : "", line));
      else box.append(tone ? el("span", "tone " + tone, line) : document.createTextNode(line));
      if (i < lines.length - 1) box.append(document.createTextNode("\n"));
    });
    return box;
  }
  function download(box, re, text, url, key) {
    const found = re.exec(text);
    if (!found) return;
    const a = el("a", "btn download", "⬇ " + ui(key));
    a.href = url + found[0];
    a.download = found[0];
    box.append(document.createTextNode("\n"), a);
  }

  // Sortie d'une commande (repris de flow.js) : lignes colorées, ligne en cours, question d'un outil et sa réponse.
  function newOut(parent) {
    const o = { box: el("div", "out"), buf: "", partial: el("div", "ln partial"), stick: true };
    o.box.append(o.partial);
    parent.append(o.box);
    o.box.addEventListener("scroll", () => { o.stick = o.box.scrollHeight - o.box.scrollTop - o.box.clientHeight < 24; });
    return o;
  }
  function bottom(o) {
    if (!o.stick) return;
    o.box.scrollTop = o.box.scrollHeight;
    if (typeof requestAnimationFrame === "function") requestAnimationFrame(() => { if (o.stick) o.box.scrollTop = o.box.scrollHeight; });
  }
  function outLine(o, text) {
    const tone = toneOf(text);
    o.box.insertBefore(el("div", "ln" + (tone ? " " + tone : "") + (text.trim() ? "" : " blank"), text), o.partial);
  }
  function outWrite(o, data) {
    const parts = (o.buf + data).split("\n");
    o.buf = parts.pop();
    for (const p of parts) outLine(o, p);
    o.partial.textContent = o.buf;
    bottom(o);
  }
  function outQa(o, question, value) {
    const qa = el("div", "ln qa");
    const mm = question.match(/^([\s\S]*?)(\s*\[[^\]]*\])?(\s*:)?$/);
    qa.append(el("span", "q", mm ? mm[1] : question));
    if (mm && mm[2]) qa.append(el("span", "def", mm[2].trim()));
    qa.append(el("span", "ans", value || "↵"));
    o.box.insertBefore(qa, o.partial);
    bottom(o);
  }
  function outEnd(o) {
    if (o.buf) outLine(o, o.buf);
    o.buf = "";
    o.partial.remove();
  }

  // ---------------------------------------------------------------- cadres
  function newAction(choice, title) {
    const box = el("section", "action");
    if (title || choice) {
      const h = el("h3");
      if (choice) h.append(el("b", "", choice));
      h.append(document.createTextNode(title || ""));
      box.append(h);
    }
    const body = el("div", "abody");
    body.style.display = "contents";
    box.append(body);
    return { choice, title, box, body, empty: true };
  }
  function put(node) {
    m.cur.body.append(node);
    m.cur.empty = false;
  }
  function archive() {
    const c = m.cur;
    if (!c.empty) {
      const d = el("details");
      const s = el("summary");
      if (c.choice) s.append(el("b", "", c.choice));
      s.append(document.createTextNode(c.title || m.label));
      d.append(s);
      const body = el("div", "body");
      while (c.body.firstChild) body.append(c.body.firstChild);
      d.append(body);
      m.hist.unshift(d);
      m.hist.length = Math.min(m.hist.length, HIST_MAX);
    }
    m.outPre = null;
  }

  // ---------------------------------------------------------------- messages du worker
  function add(ev) {
    if (ev.type === "say") {
      const text = String(ev.text || "").replace(/^\n+/, "");
      if (!text.trim()) return;
      const box = QR.test(text) ? el("pre", "qr", text) : message(text);
      download(box, REPORT, text, "/api/report/", "web.report.download");
      download(box, CONFIG_COPY, text, "/api/config/", "web.config.download");
      download(box, SQUELCH_EXPORT, text, "/api/squelch/", "web.squelch.download");
      if (/ORT-\d{4}/.test(text)) box.classList.add("warn");
      if (["bad", "unchanged", "success"].includes(ev.tone)) box.classList.add(ev.tone);
      m.byId[ev.id] = box;
      put(box);
    } else if (ev.type === "form") {
      for (const id of ev.hide || []) { const n = m.byId[id]; if (n) n.remove(); }
      for (const [id, text] of ev.rewrite || []) {
        const n = m.byId[id];
        if (n) { if (text.trim()) n.textContent = text.replace(/^\n+/, ""); else n.remove(); }
      }
      if (ev.intro && ev.intro.trim()) put(el(QR.test(ev.intro) ? "pre" : "div", QR.test(ev.intro) ? "qr" : "msg", ev.intro.replace(/^\n+/, "")));
      if (ev.home) m.home = ev;
      m.asking = ev;
    } else if (ev.type === "answered") {
      const q = m.asking || m.lastAsked;
      m.lastAsked = null;
      m.asking = null;
      if (q && q.home) {                                 // choix du sous-menu : nouveau cadre, l'ancien à l'historique
        const ex = exitOf(q);
        const [v, label] = choiceOf(q, ev.value);
        if (ex && v === ex.value) return;                // sortie du menu : le menu se termine
        archive();
        m.cur = newAction(v, label);
        if (hooks.acted) hooks.acted(m.key);
      } else if (q && q.tool && m.outPre) outQa(m.outPre, String(q.prompt || "").replace(/\s*:\s*$/, ""), ev.value);
      else if (ev.value) put(el("div", "me", ev.value));
    } else if (ev.type === "run") {
      m.running = ev.cmd || "…";
      const box = el("div", "cmd");
      const name = el("div", "cmd-name", ui("web.flow.running").replace("{cmd}", m.running));
      if (ev.admin) name.append(el("span", "admin", "🔒 sudo"));
      box.append(name);
      m.outPre = newOut(box);
      put(box);
    } else if (ev.type === "out") {
      if (!m.outPre) { m.outPre = newOut(m.cur.body); m.cur.empty = false; }
      outWrite(m.outPre, String(ev.data || "").replace(/\r/g, ""));
    } else if (ev.type === "typed") {
      if (m.outPre) { outQa(m.outPre, m.outPre.buf.replace(/\s+$/, ""), String(ev.data || "").replace(/\n$/, "")); m.outPre.buf = ""; m.outPre.partial.textContent = ""; }
    } else if (ev.type === "end") {
      m.running = null;
      if (m.outPre) { outEnd(m.outPre); if (ev.code) m.outPre.box.classList.add("failed"); }
      m.outPre = null;
    } else if (ev.type === "edit") {
      m.editing = ev;
    } else if (ev.type === "edited") {
      m.editing = null;
    } else if (ev.type === "done") {
      m.running = null; m.asking = null; m.sudo = null; m.editing = null;
      m.done = true;
    } else if (ev.type === "sudo") {
      m.sudo = { retry: ev.retry || 0 };
    } else if (ev.type === "sudo_bad" || ev.type === "sudo_sent") {
      m.sudo = null;
    }
  }

  // ---------------------------------------------------------------- dessin
  function answer(value, label) {
    if (!m || !m.asking) return;
    m.lastAsked = m.asking;
    m.asking = null;
    send({ type: "flow_answer", value, label: label || "" });
    render();
  }
  const MASK = typeof CSS !== "undefined" && CSS.supports && CSS.supports("-webkit-text-security", "disc");
  function secretField() {
    const input = el("input", "line" + (MASK ? " masked" : ""));
    input.type = MASK ? "text" : "password";
    input.autocomplete = "off";
    input.setAttribute("autocapitalize", "none");
    input.spellcheck = false;
    input.setAttribute("data-lpignore", "true");
    input.setAttribute("data-1p-ignore", "true");
    return input;
  }
  function freeAnswer(f, onSend) {
    const more = el("details", "free");
    more.append(el("summary", "", ui("web.flow.free")));
    const input = el("input", "line");
    input.autocomplete = "off";
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") onSend(input.value); });
    const r = el("div", "row");
    r.append(input, button(ui("web.flow.send"), "", () => onSend(input.value)));
    more.append(r);
    f.append(more);
  }
  function questionForm(f, q) {
    f.append(el("p", "prompt " + (q.kind || ""), String(q.prompt || "").replace(/\s*:\s*$/, "")));
    const row = el("div", "row");
    let focus = null;
    const textField = (type) => {
      const input = type === "password" ? secretField() : el("input", "line");
      if (type !== "password") { input.type = type || "text"; input.autocomplete = "off"; }
      input.addEventListener("keydown", (e) => { if (e.key === "Enter") answer(input.value); });
      return input;
    };
    if (q.kind === "choice") {
      const grid = el("div", "choices");
      for (const [v, label] of q.choices || []) {
        const b = button("", "choice", () => answer(v, label));
        b.append(el("span", "k", v), el("span", "", label));
        grid.append(b);
      }
      f.append(grid);
    } else if (q.kind === "yesno") {
      row.append(button(ui("web.flow.yes"), q.default ? "primary" : "", () => answer("o", ui("web.flow.yes"))),
        button(ui("web.flow.no"), q.default === false ? "primary" : "", () => answer("n", ui("web.flow.no"))));
    } else if (q.kind === "int") {
      const input = textField("number");
      input.min = q.low; input.max = q.high; input.value = q.current;
      row.append(input, button(ui("web.flow.send"), "primary", () => answer(input.value)),
        button(ui("web.flow.keep").replace("{v}", q.current), "", () => answer("", String(q.current))));
      focus = input;
    } else if (q.kind === "password") {
      const input = textField("password");
      row.append(input, button(ui("web.flow.send"), "primary", () => answer(input.value)));
      if (q.generate) row.append(button(ui("web.flow.generate"), "", () => answer("")));
      if (q.abandon) row.append(button(ui("web.flow.cancel"), "", () => answer(q.abandon)));
      focus = input;
    } else if (q.kind === "word") {
      row.append(button(ui("web.flow.confirm").replace("{word}", q.word), "danger", () => answer(q.word)),
        button(ui("web.flow.cancel"), "", () => answer("")));
    } else if (q.kind === "countdown") {
      countdownStart(q);
      row.append(button(q.cancel || ui("web.flow.cancel"), "danger", () => countdownEnd(false)));
    } else if (q.kind === "pause") {
      const b = button(ui("web.flow.continue"), "primary", () => answer(""));
      row.append(b);
      focus = b;
    } else {
      const input = textField("text");
      if (q.default) input.value = q.default;
      row.append(input, button(ui("web.flow.send"), "primary", () => answer(input.value)));
      focus = input;
    }
    for (const [v, label] of q.extra || []) row.append(button(label, "", () => answer(v, label)));
    if (row.childElementCount) f.append(row);
    if (["choice", "yesno", "word"].includes(q.kind)) freeAnswer(f, (v) => answer(v));
    if (focus) setTimeout(() => focus.focus(), 0);
  }
  function sudoForm(f) {
    f.append(el("p", "prompt", ui("web.flow.sudo")));
    if (m.sudo.retry) f.append(el("p", "bad", ui("web.flow.sudo_bad")));
    const input = secretField();
    const go = (value) => { send({ type: "flow_password", value }); m.sudo = null; render(); };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(input.value); });
    const row = el("div", "row");
    row.append(input, button(ui("web.flow.send"), "primary", () => go(input.value)), button(ui("web.flow.cancel"), "", () => go("")));
    f.append(row);
    setTimeout(() => input.focus(), 0);
  }
  function editForm(f) {
    f.append(el("p", "prompt", (m.editing.name || "station.toml") + " — " + ui("web.edit.hint")));
    const ta = el("textarea", "editor");
    ta.value = m.editing.text || "";
    ta.spellcheck = false;
    ta.setAttribute("autocapitalize", "off");
    ta.setAttribute("autocomplete", "off");
    const done = (msg) => { m.editing = null; send(msg); render(); };
    const row = el("div", "row");
    row.append(button(ui("web.edit.save"), "primary", () => done({ type: "flow_edit", text: ta.value })),
      button(ui("web.edit.cancel"), "", () => done({ type: "flow_edit", cancel: true })));
    f.append(ta, row);
    setTimeout(() => { ta.setSelectionRange(0, 0); ta.focus(); ta.scrollTop = 0; }, 0);
  }
  function toolForm(f) {
    // un outil lancé par le menu attend une ligne : ses choix « a) … » deviennent des boutons, ligne libre en dessous
    const found = [];
    const o = m.outPre;
    if (o && o.buf.trim()) {
      let n = o.partial.previousElementSibling;
      while (n && n.classList.contains("blank")) n = n.previousElementSibling;
      while (n) {
        const mm = TOOL_CHOICE.exec(n.textContent);
        if (!mm) break;
        found.unshift([mm[1], mm[2].trim()]);
        n = n.previousElementSibling;
      }
    }
    if (found.length) {
      const grid = el("div", "choices");
      for (const [v, label] of found) {
        const b = button("", "choice", () => send({ type: "flow_stdin", data: v + "\n" }));
        b.append(el("span", "k", v), el("span", "", label));
        grid.append(b);
      }
      f.append(grid);
    }
    const input = el("input", "line");
    input.placeholder = ui("web.flow.input");
    input.autocomplete = "off";
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") { send({ type: "flow_stdin", data: input.value + "\n" }); input.value = ""; } });
    f.append(input);
  }
  // Décompte avant un ordre sans retour (menus 1.5 et 1.6) : même plein écran rouge que la page actuelle.
  function countdownStart(q) {
    if (cd && cd.q === q) return;
    countdownClear();
    let left = Math.max(1, Math.min(30, Number(q.seconds) || 5));
    const box = el("div", "host-countdown");
    box.setAttribute("role", "alertdialog");
    box.setAttribute("aria-modal", "true");
    const num = el("div", "num", String(left));
    num.setAttribute("aria-live", "assertive");
    const cancel = button(q.cancel || ui("web.flow.cancel"), "cancel", () => countdownEnd(false));
    box.append(el("h2", "", q.title || ""), num, el("p", "", q.text || ""), cancel);
    document.body.append(box);
    const onKey = (e) => { if (e.key === "Escape") { e.preventDefault(); countdownEnd(false); } };
    const onHide = () => { if (document.hidden) countdownEnd(false); };
    document.addEventListener("keydown", onKey, true);
    document.addEventListener("visibilitychange", onHide);
    const timer = setInterval(() => { left -= 1; if (left <= 0) countdownEnd(true); else num.textContent = String(left); }, 1000);
    cd = { q, box, timer, onKey, onHide };
    cancel.focus();
  }
  function countdownClear() {
    if (!cd) return;
    clearInterval(cd.timer);
    document.removeEventListener("keydown", cd.onKey, true);
    document.removeEventListener("visibilitychange", cd.onHide);
    cd.box.remove();
    cd = null;
  }
  function countdownEnd(go) {
    if (!cd) return;
    const q = cd.q;
    countdownClear();
    if (m && m.asking === q) answer(go ? "GO" : "", go ? "" : (q.cancel || ""));
  }

  function subbar() {
    const form = m.home;
    const bar = el("div", "subbar");
    bar.append(el("div", "lbl", ui("web.b.submenu")));
    const subs = el("div", "subs");
    const st = stateOf(m);
    for (const [v, label] of subButtons(form)) {
      const b = el("button", "sub" + (m.cur.choice === v ? " on" : ""));
      b.type = "button";
      b.append(el("b", "", v), document.createTextNode(label));
      b.disabled = st !== "home";
      b.addEventListener("click", () => { if (stateOf(m) === "home") answer(v, label); });
      subs.append(b);
    }
    bar.append(subs);
    if (st === "home") freeAnswer(bar, (v) => answer(v));
    return bar;
  }
  // Dessine le menu dans `rootEl` : barre du sous-menu, historique, cadre en cours (et sa question), fin.
  function render() {
    if (!rootEl || !m) return;
    if (cd && m.asking !== cd.q) countdownClear();
    const st = stateOf(m);
    const keep = rootEl.querySelector("textarea.editor");  // texte en cours de modification : jamais redessiné
    if (keep && m.editing && st !== "done") return;
    const typing = rootEl.querySelector(".form-area input:focus");
    if (typing && st === "running" && rootEl.querySelector(".form-area.tool")) return;   // ligne d'outil en cours de frappe
    // Défilement gardé (étape 655) : la zone du menu et chaque boîte de sortie retrouvent leur position après le dessin
    // (un élément retiré puis remis repart en haut).
    const work = rootEl.closest(".work");
    const workTop = work ? work.scrollTop : 0;
    const outs = [...rootEl.querySelectorAll(".out")].map((b) => [b, b.scrollTop]);
    rootEl.replaceChildren();
    if (m.home) rootEl.append(subbar());
    if (m.hist.length) {
      const h = el("div", "hist");
      for (const d of m.hist) h.append(d);
      rootEl.append(h);
    }
    const area = el("div", "q form-area");
    if (m.sudo) sudoForm(area);
    else if (m.editing && st !== "done") editForm(area);
    else if (m.asking && !m.asking.home) questionForm(area, m.asking);
    else if (m.running) { area.classList.add("tool"); toolForm(area); }
    if (area.childElementCount) m.cur.body.append(area);
    if (!m.cur.empty || area.childElementCount) rootEl.append(m.cur.box);
    else if (st === "home") rootEl.append(el("div", "note", ui("web.b.pick")));
    if (st === "done") {
      const d = el("div", "done");
      d.append(el("span", "", ui("web.flow.done")), button(ui("web.b.reopen", { key: m.key }), "", () => hooks.reopen && hooks.reopen(m.key)),
        button(ui("web.b.home"), "", () => hooks.home && hooks.home()));
      rootEl.append(d);
    }
    // la forme est retirée du cadre au prochain dessin (elle n'est jamais archivée)
    m.cur.body.querySelectorAll(".form-area").forEach((n) => { if (n !== area) n.remove(); });
    if (hooks.state) hooks.state(m.key, st);
    if (work) work.scrollTop = workTop;
    for (const [b, top] of outs) b.scrollTop = top;
    if (m.outPre) bottom(m.outPre);
    // la zone ne descend vers la question que pour une NOUVELLE question (jamais pendant qu'on lit plus haut)
    const q = rootEl.querySelector(".form-area");
    const asked = m.sudo || m.editing || m.asking || null;
    if (q && work && asked && asked !== m.shown) q.scrollIntoView({ block: "nearest" });
    m.shown = asked;
  }

  function open(summary) {
    countdownClear();
    m = { key: summary.key, label: summary.label, done: false, asking: null, lastAsked: null, running: null, sudo: null,
      editing: null, outPre: null, hist: [], home: null, byId: {} };
    m.cur = newAction("", "");
    for (const ev of summary.events || []) add(ev);
    if (summary.done) m.done = true;
    render();
  }
  function event(ev) {
    if (!m) return;
    if (ev.type === "answered" || ev.type === "form" || ev.type === "done") {
      // la question en cours est retirée du cadre avant d'y ajouter la suite
      m.cur.body.querySelectorAll(".form-area").forEach((n) => n.remove());
    }
    const box = m.outPre && m.outPre.box;
    add(ev);
    // sortie d'une commande dans une boîte déjà affichée : seulement la boîte, le cadre n'est pas redessiné (étape 655)
    if ((ev.type === "out" || ev.type === "typed") && box && m.outPre && m.outPre.box === box && rootEl && rootEl.contains(box)) {
      const old = rootEl.querySelector(".form-area.tool");      // réponse à l'outil : ses boutons suivent la sortie
      if (old && m.running && !old.querySelector("input:focus")) {
        const area = el("div", "q form-area tool");
        toolForm(area);
        old.replaceWith(area);
      }
      return;
    }
    render();
  }

  root.TRXMenuB = {
    exitOf, subButtons, stateOf, choiceOf, toneOf,
    init(uiFn, sendFn, h) { ui = uiFn; send = sendFn; hooks = h || {}; },
    mount(el_) { rootEl = el_; render(); },
    open, event,
    key: () => (m ? m.key : null),
    state: () => (m ? stateOf(m) : null),
    exit: () => (m ? exitOf(m.home && stateOf(m) === "home" ? m.asking : null) : null),
    answer,
    forget() { countdownClear(); m = null; rootEl = null; },
  };
})(typeof window !== "undefined" ? window : globalThis);
