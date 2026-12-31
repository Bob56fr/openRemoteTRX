// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Page d'installation du premier démarrage (installation express, lot E2, étape 561 ; cahier § 6.2, § 6.3).
// Elle ne fait que LIRE l'état de l'installation et envoyer trois actions (recommencer, « je suis devant le poste »,
// « j'ai noté mon mot de passe ») : aucune émission n'est possible d'ici. Tout texte vient du catalogue
// express.<langue>.json de la station ; tout ce qui vient de la station est posé en textContent.
"use strict";
(function () {
  let T = {};
  let lastPhase = "";
  let lastKey = "";
  let starting = false;
  let lang = "fr";
  let current = {};
  const view = document.getElementById("view");

  function t(key, fields) {
    let text = Object.prototype.hasOwnProperty.call(T, key) ? T[key] : key;
    for (const [name, value] of Object.entries(fields || {})) text = text.split("{" + name + "}").join(String(value));
    return text;
  }

  function el(tag, cls, text) {
    const node = document.createElement(tag);
    if (cls) node.className = cls;
    if (text !== undefined) node.textContent = text;
    return node;
  }

  function button(text, action, second) {
    const b = el("button", second ? "second" : "", text);
    b.type = "button";
    b.addEventListener("click", action);
    return b;
  }

  async function post(path, body) {
    try {
      const r = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" },
                                    body: JSON.stringify(body || {}) });
      return r.ok ? await r.json() : { ok: false };
    } catch (e) {
      return { ok: false };
    }
  }

  function mhz(freq) {
    const hz = Number(freq);
    if (!Number.isFinite(hz) || hz <= 0) return "";
    return (hz / 1e6).toFixed(3).replace(".", t("decimal")) + " MHz";
  }

  // Essais de déploiement sans émission (lot E6a, étape 570) : verdict et constats, textes déjà traduits par la station
  function deployBlock(d) {
    const box = el("section", "deploy " + (d.verdict || ""));
    box.append(el("h3", "", t("deploy.title")),
               el("p", d.verdict === "blocked" ? "bad" : d.verdict === "warnings" ? "warn" : "ok",
                  t("deploy.verdict." + d.verdict, { count: d.count })));
    const list = el("ul");
    for (const item of d.items || []) {
      const li = el("li", item.level === "bad" ? "bad" : "warn", item.text);
      if (item.fix) li.append(el("p", "muted", item.fix));
      if (item.help && item.help.startsWith("https://")) {     // conclusion du dépanneur (étape 571)
        const a = el("a", "", t("deploy.help"));
        a.href = item.help;
        a.target = "_blank";
        a.rel = "noopener";
        li.append(a);
      }
      list.append(li);
    }
    if (list.childNodes.length) box.append(list);
    return box;
  }

  function show(nodes) {
    if (current.deploy) nodes.push(deployBlock(current.deploy));
    view.replaceChildren(...nodes);
  }

  function render(s) {
    const key = JSON.stringify([s.phase, s.reason, s.freq, s.waiting, s.rig, s.deploy]);
    if (key === lastKey) return;
    lastKey = key;
    current = s;
    lastPhase = s.phase;
    const rig = s.rig || "";
    if (s.phase === "detecting") {
      const p = el("p");
      p.append(el("span", "spin"), document.createTextNode(t("detecting")));
      show([el("h2", "", t("title.detect")), p, el("p", "muted", t("detecting.note"))]);
    } else if (s.phase === "failed") {
      const nodes = [el("h2", "bad", t("title.failed")), el("p", "", t("reason." + (s.reason || "silent"))),
                     el("p", "muted", s.detail || "")];
      for (const d of s.drivers || []) {            // pilote USB manquant, en erreur ou ancien (Windows, étape 566)
        nodes.push(el("p", "warn", t("driver." + d.kind, d)));
        const link = el("a", "", t("driver.link"));
        link.href = d.url;
        link.target = "_blank";
        link.rel = "noopener";
        nodes.push(link);
      }
      nodes.push(button(t("retry"), retry), el("p", "muted", t("guided")));
      show(nodes);
    } else if (s.phase === "presence" && s.waiting === false) {
      const nodes = [el("h2", "", t("title.found")), el("p", "", t("found", { rig: rig }))];
      if (s.compatible) nodes.push(el("p", "warn", t("compatible")));
      nodes.push(el("p", "", t("presence.why")), button(t("presence.start"), startPresence));
      show(nodes);
    } else if (s.phase === "presence") {
      show([el("h2", "", t("title.presence")), el("p", "knob", t("presence.turn")),
            el("p", "freq", mhz(s.freq)), el("p", "muted", t("presence.note"))]);
    } else if (s.phase === "conflict") {
      show([el("h2", "warn", t("title.conflict")), el("p", "", t("conflict"))]);
    } else if (s.phase === "other") {
      show([el("h2", "", t("title.other")), el("p", "", t("other"))]);
    } else if (s.phase === "writing") {
      const p = el("p");
      p.append(el("span", "spin"), document.createTextNode(t("writing")));
      show([el("h2", "", t("title.writing")), p]);
    } else if (s.phase === "show") {
      renderPassword(s);
    } else if (s.phase === "done") {
      const link = el("a", "", t("done.open"));
      link.href = "/";
      show([el("h2", "", t("title.done")), el("p", "", t("done")), link]);
    } else if (s.phase === "reload") {
      location.reload();
    }
  }

  function renderPassword(s) {
    const nodes = [el("h2", "", t("title.show")), el("p", "", t("show.account", { login: s.login })),
                   el("p", "", t("show.password")), el("p", "big", s.password)];
    nodes.push(button(t("show.copy"), async () => {
      try { await navigator.clipboard.writeText(s.password); } catch (e) { /* copie refusée : le mot reste affiché */ }
    }, true));
    nodes.push(el("p", "warn", t("show.once")));
    if (s.qr) {
      const img = el("img", "qr");
      img.src = s.qr;
      img.alt = t("show.qr_alt");
      nodes.push(el("p", "", t("show.qr")), img);
    }
    const list = el("ul");
    for (const url of s.urls || []) list.append(el("li", "", url));
    nodes.push(el("p", "", t("show.urls")), list, el("p", "muted", t("show.bookmark")),
               el("p", "muted", t("show.certificate")),
               el("p", "", t("show.bands", { count: s.bands, menu: "3.2" })));
    if (s.compatible) nodes.push(el("p", "warn", t("compatible")));
    // Accès par Internet (rf-diy.com) : proposé NON coché ; la demande se fait ensuite au menu 4.7 de la console
    const remote = el("input");
    remote.type = "checkbox";
    remote.id = "remote-access";
    const label = el("label", "", " " + t("show.remote_access"));
    label.htmlFor = remote.id;
    const line = el("p");
    line.append(remote, label);
    nodes.push(line, el("p", "muted", t("show.remote_access_note", { menu: "4.7" })));
    nodes.push(button(t("show.noted"), () => noted(remote.checked)));
    show(nodes);
  }

  async function retry() { lastKey = ""; await post("/api/retry"); }
  async function startPresence() { lastKey = ""; await post("/api/presence"); poll(); }

  async function noted(remoteAccess) {
    const r = await post("/api/noted", { remote_access: remoteAccess === true });
    if (!r.ok) return;
    starting = true;
    const p = el("p");
    p.append(el("span", "spin"), document.createTextNode(t("starting")));
    show([el("h2", "", t("title.starting")), p, el("p", "muted", t("starting.note"))]);
    waitStation();
  }

  // Le petit serveur s'arrête, la station prend le même port : quand /static/install.js n'existe plus, c'est elle.
  async function waitStation() {
    for (;;) {
      await new Promise((ok) => setTimeout(ok, 2000));
      try {
        const r = await fetch("/static/install.js", { cache: "no-store" });
        if (r.status === 404) { location.href = "/"; return; }
      } catch (e) { /* port fermé le temps du démarrage */ }
    }
  }

  async function poll() {
    if (starting) return;
    try {
      const r = await fetch("/api/state?lang=" + encodeURIComponent(lang), { cache: "no-store" });
      if (r.ok) render(await r.json());
    } catch (e) { /* réseau coupé : on réessaie */ }
  }

  async function start() {
    const lang = (navigator.language || "fr").slice(0, 2).toLowerCase();
    try {
      const r = await fetch("/api/texts?lang=" + encodeURIComponent(lang), { cache: "no-store" });
      const data = await r.json();
      T = data.texts || {};
      lang = data.lang || "fr";
      document.documentElement.lang = lang;
      document.title = t("page.title");
      document.getElementById("title").textContent = t("page.title");
    } catch (e) { /* textes absents : clés affichées, la page reste utilisable */ }
    await poll();
    setInterval(() => { if (lastPhase !== "show" && lastPhase !== "done") poll(); }, 1000);
  }

  start();
})();
