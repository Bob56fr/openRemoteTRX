// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Stations suivies (menu 6.5, monitoring lot 2, étape 643) : une ligne par station aidée (liaison, âge des
// nouvelles, code le plus grave des 24 h, assistance, rapport), calculée par la station (`/api/monitoring`, lecture
// seule) et dessinée ici. Aucune action : « Ouvrir le menu » lance le menu 6.5 lui-même (inviter, assistance...).
"use strict";
(function () {
  const $ = (s) => document.querySelector(s);
  const POLL_MS = 5000;
  const COLS = ["station", "state", "age", "worst", "assist", "report"];
  let ui = (k) => k, openMenu = () => {}, timer = null, busy = false, key = "";

  function el(tag, cls, text) {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function table(rows) {
    const t = el("table", "mon-table");
    const head = el("tr");
    for (const c of COLS) head.append(el("th", "", ui("web.mon.col." + c)));
    t.append(el("thead"), el("tbody"));
    t.tHead.append(head);
    for (const r of rows) {
      const tr = el("tr", "lv-" + (r.level || "ok"));
      for (const v of [r.pseudo, r.state, r.age, r.worst, r.assist, r.report]) tr.append(el("td", "", v || ""));
      t.tBodies[0].append(tr);
    }
    return t;
  }

  function render(data) {
    const body = $("#mon-body");
    if (!data.ok) {
      body.replaceChildren(el("p", "dash-error mon-off", data.message || "?"));
      $("#mon-situation").textContent = "";
      return;
    }
    $("#mon-situation").textContent = data.situation || "";
    const parts = [];
    if (data.problem) parts.push(el("p", "dash-error", data.problem));
    parts.push((data.rows || []).length ? table(data.rows) : el("p", "mon-empty", ui("web.mon.empty")));
    body.replaceChildren(...parts);
  }

  async function poll() {
    if (busy) return;
    busy = true;
    try {
      const r = await fetch("/api/monitoring", { credentials: "same-origin" });
      if (r.status === 403) { location.reload(); return; }   // session fermée : retour à la connexion
      render(await r.json());
    } catch (e) {
      /* station injoignable un instant : on garde le dernier affichage */
    } finally {
      busy = false;
    }
  }

  function open(menuKey, label) {
    key = menuKey;
    $("#mon-title").textContent = label || ui("web.mon.title");
    $("#mon-open").textContent = ui("web.mon.open");
    $("#mon-close").textContent = ui("web.dash.close");
    $("#mon-hint").textContent = ui("web.mon.hint");
    $("#mon").hidden = false;
    document.body.classList.add("dash-open");
    poll();
    clearInterval(timer);
    timer = setInterval(poll, POLL_MS);
  }
  function close() {
    clearInterval(timer);
    timer = null;
    $("#mon").hidden = true;
    document.body.classList.remove("dash-open");
  }
  function shown() { return !$("#mon").hidden; }

  window.TRXMon = {
    init(uiFn, openFn) {
      ui = uiFn;
      openMenu = openFn;
      $("#mon-open").addEventListener("click", () => { close(); openMenu(key); });
      $("#mon-close").addEventListener("click", close);
    },
    open, close, shown, render,
  };
})();
