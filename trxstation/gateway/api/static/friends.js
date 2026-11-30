// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
/* Présence de groupe « Amis » (docs/presence-cahier-des-charges.md, docs/protocole.md § 16) : calculs purs de la page,
   testés sous Node (tests/js/friends_test.js) ; âges, pseudo et texte libre vérifiés sur les vecteurs de la station
   (tests/protocol/presence_vectors.json). Rien ici n'agit sur le poste : le QSY vers un ami est confirmé par
   l'opérateur, refusé pendant l'émission, et passe par les commandes habituelles (mode puis fréquence). */   // i18n-ok (commentaire)
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  const OFFLINE_AFTER_S = 240;
  const ORDER = { Q: 0, R: 1, S: 2, A: 3, O: 4 };
  // Textes relus à l'affichage (catalogues chargés après ce script dans le navigateur).
  function codes() {
    const out = {};
    for (const c of ["Q", "R", "S", "A", "O"]) out[c] = { label: I18N.t("friends.label_" + c.toLowerCase()), cls: c.toLowerCase() };
    return out;
  }
  function roles() { return { a: I18N.t("friends.role_a"), c: I18N.t("friends.role_c"), m: I18N.t("friends.role_m") }; }
  function statuses() {
    return { member: "", pending: I18N.t("friends.status_pending"), removed: I18N.t("friends.status_removed") };
  }
  function levels() { return { f: I18N.t("friends.level_f"), o: I18N.t("friends.level_o"), x: I18N.t("friends.level_x") }; }
  const DISPLAY_MODES = ["section", "big", "pip"];
  const PSEUDO_RE = /^[A-Za-z0-9](?:[A-Za-z0-9 ./_-]{0,14}[A-Za-z0-9./_-])?$/;
  const TEXT_RE = /^[A-Za-z0-9./-](?:[A-Za-z0-9 ./-]{0,14}[A-Za-z0-9./-])?$/;
  function consent() {
    return [I18N.t("friends.consent_admin"), I18N.t("friends.consent_members"), I18N.t("friends.consent_relay")];
  }

  /* Mêmes règles que trxstation/presence/wire.py (vecteurs « pseudo » et « text ») : null si refusé. */
  function squeeze(s) { return s.split(/\s+/).filter(Boolean).join(" "); }
  function cleanPseudo(s) { if (typeof s !== "string") return null; const t = squeeze(s); return PSEUDO_RE.test(t) ? t : null; }
  function cleanText(s) { if (typeof s !== "string") return null; const t = squeeze(s); return TEXT_RE.test(t) ? t : null; }

  /* Comme trxstation/presence/status.py format_age (vecteurs « format_age ») : « 3 min », « 2 h », « 4 j ». */
  function formatAge(seconds) {
    const s = Math.max(0, Math.floor(seconds));
    if (s < 3600) return Math.max(1, Math.floor(s / 60)) + " min";
    if (s < 86400) return Math.floor(s / 3600) + " h";
    return I18N.t("friends.age_days", { days: Math.floor(s / 86400) });
  }

  /* Âge court pour « mis à jour il y a … » : secondes sous la minute. */
  function freshness(seconds) {
    const s = Math.max(0, Math.floor(seconds));
    return s < 60 ? s + " s" : formatAge(s);
  }

  function frequencyText(hz) {
    if (!Number.isFinite(hz)) return "";
    return I18N.decimal(hz / 1e6, 3) + " MHz";
  }

  function clock(epochS) {
    const d = new Date(epochS * 1000);
    return String(d.getHours()).padStart(2, "0") + ":" + String(d.getMinutes()).padStart(2, "0");
  }

  /* Un membre tel qu'affiché. `elapsedS` : secondes depuis la lecture de la vue (les âges avancent sans redemander). */
  function memberView(m, nowS, elapsedS) {
    const e = Math.max(0, elapsedS || 0);
    const CODES = codes();
    let code = CODES[m.code] ? m.code : "O";
    if ((m.age || 0) + e > OFFLINE_AFTER_S) code = "O";                // plus de nouvelles : hors ligne, sans attendre la vue
    const c = CODES[code];
    let detail;
    if (code === "O") detail = I18N.t("friends.label_o");
    else if (code === "S") detail = Number.isFinite(m.su) ? I18N.t("friends.shack_until", { time: clock(m.su) }) : I18N.t("friends.label_s");
    else if (code === "A") detail = Number.isFinite(m.sd) ? I18N.t("friends.absent_since", { age: formatAge(nowS - m.sd) }) : I18N.t("friends.label_a");
    else if (m.lv === "f" && Number.isFinite(m.f)) detail = frequencyText(m.f) + (m.m ? " " + m.m : "");   // En QSO, En RX
    else if (m.lv === "x" && m.x) detail = I18N.t("friends.quoted", { text: m.x });
    else detail = code === "Q" ? I18N.t("friends.on_air") : c.label;
    const lines = [];
    if (code !== "O") {
      if (Number.isFinite(m.sd)) lines.push(I18N.t("friends.since", { label: c.label, age: formatAge(nowS - m.sd) }));
      if (Number.isFinite(m.lt)) lines.push(I18N.t("friends.last_tx", { age: formatAge(nowS - m.lt) }));
      if (Number.isFinite(m.updated)) lines.push(I18N.t("friends.updated", { age: freshness(m.updated + e) }));
    } else {
      lines.push(I18N.t("friends.last_news", { age: formatAge((m.age || 0) + e) }));
    }
    return { id: m.id, pseudo: m.pseudo || "?", code: code, letter: code === "O" ? "" : code, cls: c.cls, label: c.label,
             detail: detail, lines: lines, qsy: code !== "O" && m.lv === "f" && Number.isFinite(m.f) && !!m.m,
             f: m.f, m: m.m, txOk: m.tx_ok, raw: m };
  }

  function sortMembers(list) {
    return list.slice().sort((a, b) => (ORDER[a.code] - ORDER[b.code]) || a.pseudo.localeCompare(b.pseudo, "fr", { sensitivity: "base" }));
  }

  /* Vue complète : par groupe (défaut) ou par membre (un membre de plusieurs groupes une seule fois, avec ses groupes). */
  function buildView(view, nowS, elapsedS, by) {
    const ROLES = roles(), STATUS = statuses();
    const groups = (view && Array.isArray(view.groups) ? view.groups : []).map((g) => ({
      g: g.g, name: g.name, role: g.role, roleText: ROLES[g.role] || "", status: g.status, statusText: STATUS[g.status] || "",
      share: g.share || {}, admin: g.role === "a" || g.role === "c", count: g.count,
      members: sortMembers((g.members || []).map((m) => memberView(m, nowS, elapsedS))),
    }));
    if (by !== "member") return { by: "group", groups: groups };
    const seen = new Map();
    for (const g of groups) {
      for (const m of g.members) {
        const known = seen.get(m.id);
        if (!known || ORDER[m.code] < ORDER[known.code]) seen.set(m.id, Object.assign({}, m, { groups: known ? known.groups : [] }));
        seen.get(m.id).groups.push(g.name);
      }
    }
    return { by: "member", groups: groups, members: sortMembers(Array.from(seen.values())) };
  }

  /* Pastilles du bandeau : actifs d'abord, `max` au plus. */
  function badges(view, nowS, elapsedS, max) {
    const all = buildView(view, nowS, elapsedS, "member").members;
    return { list: all.filter((m) => m.code !== "O").slice(0, max || 8), active: all.filter((m) => m.code === "Q" || m.code === "R").length,
             total: all.length };
  }

  const BAND_EDGES_KHZ = [[1810, 2000], [3500, 3800], [5351, 5367], [7000, 7200], [10100, 10150], [14000, 14350],
                          [18068, 18168], [21000, 21450], [24890, 24990], [26960, 27410], [28000, 29700], [50000, 54000],
                          [144000, 146000], [430000, 440000]];
  function bandOf(hz) {
    const k = hz / 1000;
    const b = BAND_EDGES_KHZ.find(([lo, hi]) => k >= lo && k <= hi);
    return b ? b[0] : null;
  }

  /* Ce que demande le QSY vers un ami : refus, ou texte de confirmation et avertissements.
     ctx : { pttState, rigHz, selfCode, nowS }. */
  function qsyPlan(member, ctx) {
    const c = ctx || {};
    if (c.pttState && c.pttState !== "RX") return { ok: false, reason: "tx_active", text: I18N.t("friends.qsy_tx") };
    if (!member || !member.qsy) return { ok: false, reason: "no_frequency", text: I18N.t("friends.qsy_no_frequency") };
    const warnings = [];
    if (c.selfCode === "Q") warnings.push({ level: "strong", text: I18N.t("friends.warn_qso") });
    if (member.lines.length) warnings.push({ level: "info", text: member.lines.join(" · ") });
    if (Number.isFinite(c.rigHz) && bandOf(c.rigHz) !== bandOf(member.f)) {
      warnings.push({ level: "warn", text: I18N.t("friends.warn_band") });
    }
    if (member.txOk === false) warnings.push({ level: "warn", text: I18N.t("friends.warn_rx_only") });
    return { ok: true, text: I18N.t("friends.qsy_confirm", { frequency: frequencyText(member.f), mode: member.m }), hz: member.f, mode: member.m,
             warnings: warnings };
  }

  /* Statistiques de l'administrateur (action « stats ») en lignes lisibles. */
  function statsRows(stats, pseudos) {
    return Object.keys(stats || {}).map((id) => {
      const s = stats[id] || {};
      const week = (s.weeks || [])[0] || { qso_min: 0, rx_min: 0 };
      return { id: id, pseudo: (pseudos && pseudos[id]) || id.slice(0, 8), lastActive: s.last_active || "—",
               days: s.active_days_month || 0, qsoMin: week.qso_min, rxMin: week.rx_min, weeks: s.weeks || [] };
    }).sort((a, b) => a.pseudo.localeCompare(b.pseudo, "fr", { sensitivity: "base" }));
  }

  /* Fenêtre détachée (Document Picture-in-Picture : Chrome, Edge) ; ailleurs le choix n'est pas proposé. */
  function pipSupported(win) {
    return !!(win && win.documentPictureInPicture && typeof win.documentPictureInPicture.requestWindow === "function");
  }

  function displayMode(stored, pip) {
    const mode = DISPLAY_MODES.includes(stored) ? stored : "section";
    return mode === "pip" && !pip ? "section" : mode;
  }

  /* Invitation collée : on garde l'URL entière (ou le seul code après #), sans espaces. */
  /* Mon statut (champ `me` de la vue, station 0.228.0+ ; null avant) : choix de l'opérateur (`choice` : « auto »,
     « 60 » ou « 120 », d'après le temps restant) et UNE phrase qui dit ce que voient les amis. Priorités de la station
     (cahier § 9.1, gardées par l'utilisateur à l'étape 299) : En QSO > En RX > Au shack > Absent : un « Au shack »   // i18n-ok (commentaire)
     déclaré ne se voit qu'une fois la station inactive. */
  function myStatus(me, nowS) {
    const CODES = codes();
    if (!me || typeof me !== "object" || !CODES[me.code] || me.code === "O") return null;
    const label = CODES[me.code].label;
    const once = Number.isFinite(me.once) && me.once > nowS ? me.once : null;
    let text;
    if (once === null) {
      text = me.code === "S" && Number.isFinite(me.su) ? I18N.t("friends.me_auto_until", { label: label, time: clock(me.su) })
        : I18N.t("friends.me_auto", { label: label });
    } else if (me.code === "S") {
      text = I18N.t("friends.me_shack", { time: clock(once) });
    } else {
      text = I18N.t("friends.me_shack_active", { time: clock(once), label: label });
    }
    const choice = once === null ? "auto" : (once - nowS > 3600 ? "120" : "60");
    return { code: me.code, cls: CODES[me.code].cls, label: label, text: text, choice: choice, shack: once !== null };
  }

  // Invitation de groupe lue dans un QR code (étape 425) : l'adresse « https://…/i#… » du relais, ou le code seul après
  // « # » ; refuse le QR code d'appairage d'une station et tout autre texte.
  const INVITATION_RE = /^(https?:\/\/[^\s#]+\/i#)?[A-Za-z0-9_-]{40,}$/;
  function isInvitation(text) {
    const t = cleanInvitation(text);
    return t !== null && INVITATION_RE.test(t);
  }

  function cleanInvitation(text) {
    if (typeof text !== "string") return null;
    const t = text.trim().replace(/\s+/g, "");
    return t.length >= 20 && t.length <= 1000 ? t : null;
  }

  const api = { OFFLINE_AFTER_S, ORDER, get CODES() { return codes(); }, get ROLES() { return roles(); },
                get STATUS() { return statuses(); }, get LEVELS() { return levels(); }, DISPLAY_MODES,
                get CONSENT() { return consent(); }, cleanPseudo, cleanText,
                formatAge, freshness, frequencyText, memberView, sortMembers, buildView, badges, bandOf, qsyPlan, statsRows,
                pipSupported, displayMode, cleanInvitation, isInvitation, myStatus };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.TrxFriends = api;
})(typeof window !== "undefined" ? window : globalThis);
