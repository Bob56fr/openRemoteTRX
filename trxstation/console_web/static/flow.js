// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Menu ouvert en formulaires (étape 235) : la station joue le menu d'openRemoteTRX Console sans terminal et envoie ses
// messages ; la page les dessine (texte, boutons de choix, oui / non, nombre et bornes, mot de passe, mot de
// confirmation, sortie des commandes) et renvoie les réponses. Une réponse libre reste toujours possible.
"use strict";
(function () {
  const $ = (s) => document.querySelector(s);
  let ui = (k) => k, send = () => {}, inTerminal = () => {}, wantTerminal = false, flow = null, asking = null, sudo = null, running = null, outPre = null, lastAsked = null, editing = null, cd = null;
  const QR = /[█▀▄]{6}/;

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
  function answer(value, label) {
    if (!asking) return;
    lastAsked = asking;                                 // « answered » arrive après : la question y reste connue
    asking = null;
    send({ type: "flow_answer", value, label: label || "" });
    renderForm();
  }

  // Mise en forme des lignes (messages et sortie des commandes), d'après des signes communs aux cinq langues :
  // « === Titre === » titre, [OK] vert, [ATTENTION] ou « ! » orange, [ERREUR] rouge, « -> conseil » en retrait.
  const TONES = [[/^\s*={2,}.*={2,}\s*$/, "head"], [/^\s*\[(OK)\]/, "ok"],
    [/^\s*(!|\[(ATTENTION|WARNING|WARN|ACHTUNG|AVISO|ATENÇÃO)\])/i, "warn"],
    [/^\s*\[(ERREUR|ERROR|FEHLER|ÉCHEC|FAIL|ERRO|FALHA)\]|^\s*(Erreur|Error|Fehler|Erro)\b/i, "bad"], [/^\s*->/, "hint"]];
  const toneOf = (line) => { const t = TONES.find(([re]) => re.test(line)); return t ? t[1] : ""; };
  // Une adresse https:// d'un message devient un lien (nouvel onglet), ex. l'analyseur des rapports (menu 6.6,
  // étape 352) ; tout le reste reste du texte (jamais de HTML venu de la console).
  // rapport du menu 6.3, ou rapport d'une station aidée copié par le choix 10 du menu 6.5 (étape 416)
  const REPORT = /trx-remote-rapport-\d{8}-\d{4}\.zip|(?<![\w-])rapport-[A-Za-z0-9_-]{1,80}-\d{8}-\d{6}\.zip/;
  const SQUELCH_EXPORT = /squelch-\d{1,6}-\d{8}-\d{4}\.zip/;   // export de l'étalonnage du squelch, menu 2.10 (étape 411)
  const CONFIG_COPY = /station-\d{8}-\d{4}\.toml/;          // copie de station.toml du menu 8.5 (étape 399)
  const URL_RE = /(https:\/\/[^\s"<>«»]+[^\s"<>«».,;:!?)])/;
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

  // Sortie d'une commande, ligne par ligne : la question d'un outil (texte avant ce que l'opérateur a tapé) et sa
  // réponse sont mises en évidence ; la ligne en cours (question qui attend) reste visible.
  function newOut(parent) {
    const o = { box: el("div", "out"), buf: "", partial: el("div", "ln partial"), stick: true };
    o.box.append(o.partial);
    parent.append(o.box);
    // L'opérateur remonte : on ne bouge plus ; il redescend en bas : on suit de nouveau.
    o.box.addEventListener("scroll", () => {
      o.stick = o.box.scrollHeight - o.box.scrollTop - o.box.clientHeight < 24;
    });
    if (window.ResizeObserver) new ResizeObserver(() => bottom(o)).observe(o.box);
    return o;
  }
  function bottom(o) {
    if (!o.stick) return;
    o.box.scrollTop = o.box.scrollHeight;
    requestAnimationFrame(() => { if (o.stick) o.box.scrollTop = o.box.scrollHeight; });
  }
  function outLine(o, text) {
    const tone = toneOf(text);
    const line = el("div", "ln" + (tone ? " " + tone : "") + (text.trim() ? "" : " blank"), text);
    o.box.insertBefore(line, o.partial);
  }
  // Le cadre suit la fin de la sortie, sauf si l'opérateur est remonté pour relire (il reprend en bas).
  function follow(o, change) {
    change();
    bottom(o);
  }
  function outWrite(o, data) {
    follow(o, () => {
      const parts = (o.buf + data).split("\n");
      o.buf = parts.pop();
      for (const p of parts) outLine(o, p);
      o.partial.textContent = o.buf;
    });
  }
  function outTyped(o, data) {
    const qa = el("div", "ln qa");
    const question = o.buf.replace(/\s+$/, "");
    const m = question.match(/^([\s\S]*?)(\s*\[[^\]]*\])?(\s*:)?$/);
    qa.append(el("span", "q", m ? m[1] : question));
    if (m && m[2]) qa.append(el("span", "def", m[2].trim()));
    const value = data.replace(/\n$/, "");
    qa.append(el("span", "ans", value || "↵"));
    follow(o, () => o.box.insertBefore(qa, o.partial));
    o.buf = "";
    o.partial.textContent = "";
  }
  // Réponse à une question d'un outil posée en formulaire (étape 236) : même bloc qu'une réponse tapée.
  function outAnswer(o, q, value) {
    const qa = el("div", "ln qa");
    qa.append(el("span", "q", String(q.prompt || "").replace(/\s*:\s*$/, "")));
    qa.append(el("span", "ans", value || "↵"));
    follow(o, () => o.box.insertBefore(qa, o.partial));
  }
  function outEnd(o) {
    follow(o, () => {
      if (o.buf) outLine(o, o.buf);
      o.buf = "";
      o.partial.remove();
    });
  }

  // ---------------------------------------------------------------- journal du menu
  function log() { return $("#flow-log"); }
  function scroll() { const l = log(); l.scrollTop = l.scrollHeight; }
  function add(ev) {
    const l = log();
    if (ev.type === "say") {
      const text = String(ev.text || "").replace(/^\n+/, "");
      if (!text.trim()) return;
      const box = QR.test(text) ? el("pre", "qr", text) : message(text);
      box.dataset.id = ev.id;
      const report = REPORT.exec(text);                    // rapport 6.3 ou 6.5 : téléchargeable (étapes 359, 416)
      if (report) {
        const a = el("a", "btn download", "⬇ " + ui("web.report.download"));
        a.href = "/api/report/" + report[0];
        a.download = report[0];
        box.append(document.createTextNode("\n"), a);
      }
      const copy = CONFIG_COPY.exec(text);                 // copie de station.toml du menu 8.5 (étape 399)
      if (copy) {
        const a = el("a", "btn download", "⬇ " + ui("web.config.download"));
        a.href = "/api/config/" + copy[0];
        a.download = copy[0];
        box.append(document.createTextNode("\n"), a);
      }
      const squelch = SQUELCH_EXPORT.exec(text);
      if (squelch) {
        const a = el("a", "btn download", "⬇ " + ui("web.squelch.download"));
        a.href = "/api/squelch/" + squelch[0];
        a.download = squelch[0];
        box.append(document.createTextNode("\n"), a);
      }
      if (/ORT-\d{4}/.test(text)) box.classList.add("warn");
      if (["bad", "unchanged", "success"].includes(ev.tone)) box.classList.add(ev.tone);  // refus, abandon, réussite
      l.append(box);
    } else if (ev.type === "form") {
      for (const id of ev.hide || []) { const m = l.querySelector('[data-id="' + id + '"]'); if (m) m.remove(); }
      for (const [id, text] of ev.rewrite || []) {
        const m = l.querySelector('[data-id="' + id + '"]');
        if (m) { if (text.trim()) m.textContent = text.replace(/^\n+/, ""); else m.remove(); }
      }
      if (ev.intro && ev.intro.trim()) l.append(el(QR.test(ev.intro) ? "pre" : "div", QR.test(ev.intro) ? "qr" : "msg", ev.intro.replace(/^\n+/, "")));
      asking = ev;
    } else if (ev.type === "answered") {
      const q = asking || lastAsked;
      lastAsked = null;
      if (q && q.tool && outPre) outAnswer(outPre, q, ev.value);    // question d'un outil : dans sa sortie, à sa place
      else if (ev.value) l.append(el("div", "me", ev.value));
      asking = null;
    } else if (ev.type === "run") {
      running = ev.cmd || "…";
      const box = el("div", "cmd");
      box.append(el("div", "cmd-name", ui("web.flow.running").replace("{cmd}", running)));
      if (ev.admin) box.firstChild.append(el("span", "admin", "🔒 sudo"));
      outPre = newOut(box);
      l.append(box);
    } else if (ev.type === "out") {
      if (!outPre) outPre = newOut(l);
      outWrite(outPre, String(ev.data || "").replace(/\r/g, ""));
    } else if (ev.type === "edit") {                    // menu 8.1 : station.toml dans un champ de la page
      editing = ev;
    } else if (ev.type === "edited") {
      editing = null;
    } else if (ev.type === "typed") {
      if (outPre) outTyped(outPre, String(ev.data || ""));
    } else if (ev.type === "end") {
      running = null;
      if (outPre) { outEnd(outPre); if (ev.code) outPre.box.classList.add("failed"); }
      outPre = null;
    } else if (ev.type === "done") {
      running = null; asking = null; sudo = null;
      flow.done = true;
      l.append(el("div", "done", ui("web.flow.done")));
      if (wantTerminal) {                               // « Ouvrir dans le terminal » : le même menu, au terminal
        wantTerminal = false;
        const key = flow.key;
        setTimeout(() => { close(); inTerminal(key); }, 0);
      }
    } else if (ev.type === "sudo") {
      sudo = { retry: ev.retry || 0 };
    } else if (ev.type === "sudo_bad" || ev.type === "sudo_sent") {
      sudo = null;
    }
  }

  // ---------------------------------------------------------------- question en cours
  // Éditeur de station.toml (menu 8.1, étape 238) : le texte revient à la station, qui le vérifie, montre les
  // différences et demande confirmation avant d'écrire (même chemin qu'avec nano).
  function editForm(f) {
    f.append(el("p", "prompt edit", (editing.name || "station.toml") + " — " + ui("web.edit.hint")));
    const ta = el("textarea", "editor");
    ta.value = editing.text || "";
    ta.spellcheck = false;
    ta.setAttribute("autocapitalize", "off");
    ta.setAttribute("autocomplete", "off");
    const row = el("div", "row");
    const done = (message) => { editing = null; send(message); renderForm(); };
    row.append(button(ui("web.edit.save"), "primary", () => done({ type: "flow_edit", text: ta.value })),
      button(ui("web.edit.cancel"), "", () => done({ type: "flow_edit", cancel: true })));
    f.append(ta, row);
    ta.setSelectionRange(0, 0);                         // début du fichier, pas la fin
    ta.focus();
    ta.scrollTop = 0;
  }
  // Décompte avant un ordre sans retour (arrêt / redémarrage de l'ordinateur, menus 1.5 et 1.6, étape 417) : plein
  // écran rouge PAR-DESSUS tout (téléphone compris), chiffre géant, bouton ANNULER pleine largeur à portée de pouce.
  // « GO » n'est envoyé qu'à la FIN ; ANNULER, Échap, Entrée (le bouton ANNULER a le focus), page masquée ou menu
  // arrêté = rien n'est lancé.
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
    const timer = setInterval(() => {
      left -= 1;
      if (left <= 0) countdownEnd(true);
      else num.textContent = String(left);
    }, 1000);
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
    if (asking === q) answer(go ? "GO" : "", go ? "" : (q.cancel || ""));
  }

  function renderForm() {
    if (cd && asking !== cd.q) countdownClear();         // menu arrêté ou question passée : plus de décompte
    const f = $("#flow-form");
    $("#flow-stop").textContent = ui(flow && flow.done ? "web.flow.close" : "web.flow.stop");
    $("#flow-term").textContent = "⌨ " + ui("web.flow.terminal");
    $("#flow").classList.toggle("wide", !!(editing && flow && !flow.done));   // éditeur : panneau élargi
    const tool = flow && !sudo && !asking && running;
    if (tool && f.dataset.mode === "tool") { toolChoices(); return; }   // la ligne en cours de frappe reste
    if (editing && !flow.done && f.dataset.mode === "edit") return;     // le texte en cours de modification reste
    f.replaceChildren();
    f.dataset.mode = tool ? "tool" : "";
    if (!flow) return;
    if (sudo) return sudoForm(f);
    if (editing && !flow.done) { f.dataset.mode = "edit"; return editForm(f); }
    if (asking) return questionForm(f, asking);
    if (running) {
      const input = el("input", "line");
      input.placeholder = ui("web.flow.input");
      input.autocomplete = "off";
      input.addEventListener("keydown", (e) => {
        if (e.key === "Enter") { send({ type: "flow_stdin", data: input.value + "\n" }); input.value = ""; }
      });
      f.append(el("div", "choices tool"), input);
      toolChoices();
    }
  }
  // Un outil lancé par le menu (ex. Cluster DX) affiche « a) … b) … » puis attend : ses choix deviennent des boutons.
  const TOOL_CHOICE = /^\s{0,8}([0-9]{1,2}|[a-zA-Z])\)\s+(\S.*)$/;
  function toolChoices() {
    const box = $("#flow-form .choices.tool");
    if (!box) return;
    const found = [];
    if (outPre && outPre.buf.trim()) {                       // une question attend (ligne sans fin)
      let n = outPre.partial.previousElementSibling;
      while (n && n.classList.contains("blank")) n = n.previousElementSibling;
      while (n) {
        const m = TOOL_CHOICE.exec(n.textContent);
        if (!m) break;
        found.unshift([m[1], m[2].trim()]);
        n = n.previousElementSibling;
      }
    }
    const sig = JSON.stringify(found);
    if (box.dataset.sig === sig) return;
    box.dataset.sig = sig;
    box.replaceChildren();
    for (const [v, label] of found) {
      const b = button("", "choice", () => send({ type: "flow_stdin", data: v + "\n" }));
      b.append(el("span", "k", v), el("span", "", label));
      box.append(b);
    }
  }
  // Champ secret SANS « type=password » (étape 434) : Chrome proposait d'enregistrer un identifiant à chaque mot de
  // passe sudo ou de compte (champ de connexion qui disparaît après la saisie = connexion réussie pour lui). Champ texte
  // masqué par CSS (-webkit-text-security) ; navigateur qui ne sait pas masquer : vrai champ mot de passe, jamais en clair.
  const MASK = typeof CSS !== "undefined" && CSS.supports && CSS.supports("-webkit-text-security", "disc");
  function secretField() {
    const input = el("input", "line" + (MASK ? " masked" : ""));
    input.type = MASK ? "text" : "password";
    input.autocomplete = "off";
    input.setAttribute("autocapitalize", "none");
    input.spellcheck = false;
    input.setAttribute("data-lpignore", "true");                // gestionnaires de mots de passe (LastPass…)
    input.setAttribute("data-1p-ignore", "true");               // 1Password
    return input;
  }
  function sudoForm(f) {
    const p = el("p", "prompt", ui("web.flow.sudo"));
    const input = secretField();
    const go = () => { send({ type: "flow_password", value: input.value }); sudo = null; renderForm(); };
    input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
    f.append(p);
    if (sudo.retry) f.append(el("p", "bad", ui("web.flow.sudo_bad")));
    const row = el("div", "row");
    row.append(input, button(ui("web.flow.send"), "primary", go),
      button(ui("web.flow.cancel"), "", () => { send({ type: "flow_password", value: "" }); sudo = null; renderForm(); }));
    f.append(row);
    input.focus();
  }
  function questionForm(f, q) {
    const prompt = String(q.prompt || "").replace(/\s*:\s*$/, "");
    f.append(el("p", "prompt " + (q.kind || ""), prompt));        // question : mise en avant (CSS)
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
      if (q.default) input.value = q.default;           // valeur actuelle proposée (Entrée = la garder)
      row.append(input, button(ui("web.flow.send"), "primary", () => answer(input.value)));
      focus = input;
    }
    for (const [v, label] of q.extra || []) row.append(button(label, "", () => answer(v, label)));
    if (row.childElementCount) f.append(row);
    if (["choice", "yesno", "word"].includes(q.kind)) {
      const more = el("details", "free");
      more.append(el("summary", "", ui("web.flow.free")));
      const input = textField("text");
      const r2 = el("div", "row");
      r2.append(input, button(ui("web.flow.send"), "", () => answer(input.value)));
      more.append(r2);
      f.append(more);
    }
    if (focus) focus.focus();
  }

  // ---------------------------------------------------------------- panneau
  function open(summary) {
    flow = { key: summary.key, label: summary.label, done: !!summary.done };
    asking = sudo = running = outPre = editing = null;
    $("#flow-key").textContent = summary.key;
    $("#flow-title").textContent = summary.label;
    log().replaceChildren();
    for (const ev of summary.events || []) add(ev);
    if (summary.done) flow.done = true;
    show();
    renderForm();
    scroll();
  }
  function event(ev) {
    if (!flow) return;
    add(ev);
    renderForm();
    scroll();
    if (!shown()) tab();                                // panneau masqué : l'onglet signale une question en attente
  }
  // Panneau masqué par un clic dans la page (le menu continue) ; l'onglet du bas le rouvre.
  function shown() { return $("#flow").classList.contains("show"); }
  function show() {
    if (!flow) return;
    $("#flow").classList.add("show");
    $("#flow-tab").hidden = true;
  }
  function tab() {
    const t = $("#flow-tab");
    t.hidden = !(flow && !flow.done);
    t.textContent = "▸ " + ui("web.flow.tab").replace("{key}", flow ? flow.key : "");
    t.classList.toggle("ask", !!(asking || sudo));
  }
  function hide() {
    if (!flow || !shown()) return;
    $("#flow").classList.remove("show");
    if (flow.done) flow = null;
    tab();
  }
  function close() {
    if (flow && !flow.done) { send({ type: "flow_stop" }); return; }
    flow = null;
    $("#flow").classList.remove("show");
    $("#flow-tab").hidden = true;
  }
  function busy() { return !!(flow && !flow.done); }
  window.TRXFlow = {
    init(uiFn, sendFn, terminalFn) {
      ui = uiFn; send = sendFn; inTerminal = terminalFn;
      $("#flow-stop").addEventListener("click", close);
      $("#flow-tab").addEventListener("click", show);
      $("#flow-term").addEventListener("click", () => {
        if (!flow) return;
        if (flow.done) { const key = flow.key; close(); inTerminal(key); return; }
        wantTerminal = true;
        send({ type: "flow_stop" });
      });
    },
    open, event, busy, hide, show, shown,
  };
})();
