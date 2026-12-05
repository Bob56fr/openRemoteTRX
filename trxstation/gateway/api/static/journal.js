// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
/* Journal de trafic dans la page (lot J5 ; cahier docs/journal-trafic-cahier-des-charges.md § 13, contrat
   docs/protocole-journal.md) : calculs purs, testés sous Node (tests/js/journal_test.js) contre les vecteurs de la
   station (tests/protocol/journal_vectors.json), les mêmes que l'application (logic/Journal.kt). Le journal est TENU
   PAR LA STATION : la page affiche, complète et valide ; elle ne garde rien et n'agit jamais sur le poste. */   // i18n-ok (commentaire)
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  const RA = "ra", CB = "cb";
  const RA_MAX = 20, CB_MAX = 64;
  const RA_CHARS = /^[A-Z0-9/]+$/;
  const CB_CHARS = /^[A-Za-z0-9/\- ]+$/;
  const RA_SHAPE = /^(?:[A-Z0-9]{1,4}\/)?[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,4}[A-Z](?:\/[A-Z0-9]{1,4})?$/;
  const GRID = /^[A-R]{2}[0-9]{2}([A-X]{2}([0-9]{2})?)?$/;
  const QUICK_SUFFIXES = ["/P", "/M", "/MM", "/QRP"];
  const SOURCE_NAMES = { hamqth: "HamQTH", qrz: "QRZ.com" };   // noms propres, non traduits
  const CARD_FIELDS = ["name", "qth", "gridsquare", "state", "country", "dxcc", "cqz", "ituz", "utc_offset", "qsl_via", "lotw", "eqsl"];
  const PROBLEMS = ["nokey", "keyfile", "auth", "network", "format"];

  // Bandes amateur par défaut (plan IARU Région 1 du Cluster DX, sans le 11 m), en kHz : ailleurs = CB.
  const AMATEUR_KHZ = [[135.7, 137.8], [472, 479], [1810, 2000], [3500, 3800], [5351.5, 5366.5], [7000, 7200],
                       [10100, 10150], [14000, 14350], [18068, 18168], [21000, 21450], [24890, 24990], [28000, 29700],
                       [50000, 52000], [70000, 70500], [144000, 146000], [430000, 440000], [1240000, 1300000]];

  function activityOf(hz) {
    const k = hz / 1000;
    return AMATEUR_KHZ.some(([lo, hi]) => k >= lo && k <= hi) ? RA : CB;
  }

  /* Indicatif tel qu'enregistré par la station ; null s'il serait refusé (model.normalize_call). */
  function normalizeCall(text, activity) {
    if (typeof text !== "string") return null;
    if (activity === RA) {
      const t = text.replace(/\s+/g, "").toUpperCase();
      return t && t.length <= RA_MAX && RA_CHARS.test(t) ? t : null;
    }
    const t = text.replace(/\s+/g, " ").trim().toUpperCase();
    return t && t.length <= CB_MAX && CB_CHARS.test(t) ? t : null;
  }

  /* Forme d'un indicatif radioamateur : aide à la saisie, jamais un refus (coupée par « Indicatif spécial »). */
  function raLooksValid(call) { return RA_SHAPE.test(call || ""); }

  /* Correspondant d'un indicatif (F/EA8XYZ/P -> EA8XYZ ; CB : sans espace). */
  function baseCall(call, activity) {
    if (activity === CB) return call.replace(/ /g, "");
    const parts = call.split("/").filter(Boolean);
    const withDigit = parts.filter((p) => /[0-9]/.test(p) && /[A-Za-z]/.test(p));
    const pool = withDigit.length ? withDigit : (parts.length ? parts : [call]);
    return pool.reduce((best, p) => (p.length > best.length ? p : best), pool[0]);
  }

  const HAMLIB = { USB: ["SSB", "USB"], LSB: ["SSB", "LSB"], PKTUSB: ["SSB", "USB"], PKTLSB: ["SSB", "LSB"],
                   AM: ["AM", null], AMS: ["AM", null], PKTAM: ["AM", null], SAM: ["AM", null],
                   FM: ["FM", null], WFM: ["FM", null], PKTFM: ["FM", null], FMN: ["FM", null],
                   CW: ["CW", null], CWR: ["CW", null], RTTY: ["RTTY", null], RTTYR: ["RTTY", null] };
  const DIGITAL = { FT8: ["FT8", null], FT4: ["MFSK", "FT4"], JS8: ["MFSK", "JS8"], PSK31: ["PSK", "PSK31"],
                    PSK63: ["PSK", "PSK63"], RTTY: ["RTTY", null], OLIVIA: ["OLIVIA", null], FREEDV: ["DIGITALVOICE", "FREEDV"] };

  /* [MODE, SUBMODE] ADIF du mode du poste ; un mode décodé l'emporte ; null si inconnu (model.adif_mode). */
  function adifMode(rigMode, digital) {
    if (digital) return DIGITAL[String(digital).trim().toUpperCase()] || null;
    return HAMLIB[String(rigMode || "").trim().toUpperCase()] || null;
  }

  /* Report par défaut selon le MODE ADIF ; null = report en dB ou rempli par le décodeur. */
  function defaultRst(mode) {
    if (mode === "SSB" || mode === "AM" || mode === "FM") return "59";
    if (mode === "CW" || mode === "RTTY" || mode === "PSK" || mode === "OLIVIA") return "599";
    return null;
  }

  /* Report changé d'un cran par − / + : chiffre S entre 1 et 9 en phonie et en télégraphie, dB de −30 à +30 sinon. */
  function rstStep(rst, mode, delta) {
    const base = rst && rst.trim() ? rst.trim() : (defaultRst(mode) || "0");
    if (/^[0-9]{2,3}$/.test(base) && defaultRst(mode) !== null) {
      const s = Math.min(9, Math.max(1, Number(base[1]) + delta));
      return base[0] + s + base.slice(2);
    }
    const n = Number.parseInt(base, 10);
    const v = Math.min(30, Math.max(-30, (Number.isFinite(n) ? n : 0) + delta));
    return v > 0 ? "+" + v : String(v);
  }

  function normalizeLocator(grid) {
    const g = String(grid || "").trim().toUpperCase();
    if (!GRID.test(g)) return "";
    return g.slice(0, 4) + g.slice(4, 6).toLowerCase() + g.slice(6, 8);
  }

  function latLon(grid) {
    const g = normalizeLocator(grid).toUpperCase().slice(0, 6);
    if (!g) return null;
    const A = 65;
    let lon = (g.charCodeAt(0) - A) * 20 - 180 + Number(g[2]) * 2 + 1;
    let lat = (g.charCodeAt(1) - A) * 10 - 90 + Number(g[3]) + 0.5;
    if (g.length === 6) {
      lon += (g.charCodeAt(4) - A) / 12 - 1 + 1 / 24;
      lat += (g.charCodeAt(5) - A) / 24 - 0.5 + 1 / 48;
    }
    return [lat, lon];
  }

  const rad = (d) => d * Math.PI / 180;

  function distanceKm(from, to) {
    const a = latLon(from), b = latLon(to);
    if (!a || !b) return null;
    const p1 = rad(a[0]), p2 = rad(b[0]), dl = rad(b[1] - a[1]);
    const c = Math.sin(p1) * Math.sin(p2) + Math.cos(p1) * Math.cos(p2) * Math.cos(dl);
    return Math.round(6371 * Math.acos(Math.min(1, Math.max(-1, c))));
  }

  function azimuthDeg(from, to) {
    const a = latLon(from), b = latLon(to);
    if (!a || !b || (a[0] === b[0] && a[1] === b[1])) return null;
    const p1 = rad(a[0]), p2 = rad(b[0]), dl = rad(b[1] - a[1]);
    const y = Math.sin(dl) * Math.cos(p2);
    const x = Math.cos(p1) * Math.sin(p2) - Math.sin(p1) * Math.cos(p2) * Math.cos(dl);
    return ((Math.round(Math.atan2(y, x) * 180 / Math.PI) % 360) + 360) % 360;
  }

  /* Fréquence en MHz, 3 décimales au moins (14 195 000 -> « 14.195 », 14 195 500 -> « 14.1955 »). */
  function mhz(hz) {
    const s = (hz / 1e6).toFixed(6).replace(/0+$/, "");
    const dot = s.indexOf(".");
    return dot < 0 ? s : s.padEnd(dot + 4, "0");
  }

  const pad2 = (n) => String(n).padStart(2, "0");
  /* Heure UTC « HH:MM UTC » d'un instant en millisecondes. */
  function utc(ms) { const d = new Date(ms); return pad2(d.getUTCHours()) + ":" + pad2(d.getUTCMinutes()) + " UTC"; }
  /* Date UTC dans le format de la langue choisie. */
  function utcDate(ms) { return new Date(ms).toLocaleDateString(I18N.locale, { timeZone: "UTC" }); }
  /* Jour UTC « AAAA-MM-JJ » (champ date du navigateur) -> millisecondes du début du jour ; null si vide ou illisible. */
  function dayMs(text, endOfDay) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(text || ""));
    if (!m) return null;
    const t = Date.UTC(Number(m[1]), Number(m[2]) - 1, Number(m[3]));
    return Number.isFinite(t) ? t + (endOfDay ? 86400000 : 0) : null;
  }

  const FORM_TEXT = ["call", "rst_sent", "rst_rcvd", "name", "qth", "rig", "pota_ref", "sota_ref", "iota", "wwff_ref",
                     "qsl_via", "comment"];
  const FORM_APP = ["AMP_W", "ANTENNA"];

  /* Puissance en W saisie (« 100 », « 0,5 ») : null si illisible. */
  function watts(v) {
    const t = String(v === undefined || v === null ? "" : v).trim().replace(",", ".");
    if (!/^[0-9]+(\.[0-9]+)?$/.test(t)) return null;
    const n = Number(t);
    return n >= 0 && n <= 100000 ? n : null;
  }

  /* Champs du QSO (contrat § 3) d'après les valeurs texte de la fiche : texte vide = champ effacé (null), locator
     normalisé, puissance en W, champs propres dans `app`. Les clés absentes de `form` ne sont pas envoyées. */
  function formFields(form) {
    const out = {};
    const clean = (v) => { const t = String(v === undefined || v === null ? "" : v).trim(); return t ? t : null; };
    for (const k of FORM_TEXT) if (k in form) out[k] = clean(form[k]);
    if ("gridsquare" in form) out.gridsquare = normalizeLocator(form.gridsquare) || null;
    if ("rx_pwr_w" in form) out.rx_pwr_w = watts(form.rx_pwr_w);
    if (FORM_APP.some((k) => k in form)) {
      out.app = {};
      for (const k of FORM_APP) { const v = clean(form[k]); if (k in form && v !== null) out.app[k] = v; }
    }
    return out;
  }

  /* Valeurs texte de la fiche d'après un QSO de la station (null = nouveau QSO). */
  function formValues(q, rigMode) {
    const s = (k) => (q && typeof q[k] === "string" ? q[k] : "");
    const app = q && q.app && typeof q.app === "object" ? q.app : {};
    const adif = q ? [q.mode, q.submode] : adifMode(rigMode);
    const rst = defaultRst(adif && adif[0]) || "";
    return { call: s("call"), rst_sent: s("rst_sent") || rst, rst_rcvd: s("rst_rcvd") || rst,
             name: s("name"), qth: s("qth"), gridsquare: s("gridsquare"), rig: s("rig"),
             rx_pwr_w: q && Number.isFinite(q.rx_pwr_w) ? String(q.rx_pwr_w) : "", AMP_W: typeof app.AMP_W === "string" ? app.AMP_W : "",
             ANTENNA: typeof app.ANTENNA === "string" ? app.ANTENNA : "", pota_ref: s("pota_ref"), sota_ref: s("sota_ref"),
             iota: s("iota"), wwff_ref: s("wwff_ref"), qsl_via: s("qsl_via"), comment: s("comment") };
  }

  /* Un QSO reçu de la station (contrat § 3) ; null s'il est illisible. */
  function qso(o, activity) {
    if (!o || typeof o !== "object" || typeof o.id !== "string" || o.id.length !== 32) return null;
    return Object.assign({}, o, { activity: o.activity || activity, status: o.status || "draft",
                                  call: typeof o.call === "string" && o.call ? o.call : null,
                                  time_on_ms: Number.isFinite(o.time_on_ms) ? o.time_on_ms : 0,
                                  freq_hz: Number.isFinite(o.freq_hz) ? o.freq_hz : 0, mode: o.mode || "",
                                  revision: Number.isInteger(o.revision) ? o.revision : 1 });
  }
  function qsoList(list, activity) { return Array.isArray(list) ? list.map((o) => qso(o, activity)).filter(Boolean) : []; }

  /* Ligne d'un QSO dans une liste : indicatif, fréquence et mode, heure (brouillon) ou date et heure. */
  function qsoRow(q, draft) {
    const mode = q.submode || q.mode;
    return { call: q.call || "—", what: mhz(q.freq_hz) + " " + mode,
             when: draft ? utc(q.time_on_ms) : utcDate(q.time_on_ms) + " " + utc(q.time_on_ms) };
  }

  /* Fiche annuaire (action `lookup`, lot J4) ; null si illisible. */
  function card(o) {
    if (!o || typeof o !== "object" || typeof o.call !== "string") return null;
    const map = (m, keep) => {
      const out = {};
      if (m && typeof m === "object") for (const k of Object.keys(m)) {
        if (typeof m[k] === "string" && (!keep || keep.includes(k))) out[k] = m[k].slice(0, 100);
      }
      return out;
    };
    const problems = Array.isArray(o.problems) ? o.problems.filter((p) => p && typeof p.source === "string" && typeof p.kind === "string")
      .map((p) => ({ source: p.source, kind: p.kind })) : [];
    return { call: o.call, callKey: typeof o.call_key === "string" ? o.call_key : o.call, found: o.found === true,
             fields: map(o.fields, CARD_FIELDS), sources: map(o.sources), pending: o.pending === true, problems: problems };
  }

  /* Heure locale du correspondant « HH:MM » d'après son décalage UTC en heures (« -5 », « 5.5 ») ; null sinon. */
  function localTime(utcOffset, nowMs) {
    const h = Number(String(utcOffset === undefined || utcOffset === null ? "" : utcOffset).trim().replace(",", "."));
    if (utcOffset === undefined || utcOffset === null || String(utcOffset).trim() === "" || !Number.isFinite(h) || h < -12 || h > 14) return null;
    const min = (((Math.floor((nowMs + Math.trunc(h * 3600000)) / 60000)) % 1440) + 1440) % 1440;
    return pad2(Math.floor(min / 60)) + ":" + pad2(min % 60);
  }

  /* Lignes de la fiche annuaire à afficher : [texte, classe] ; classe « bold », « dim » ou « warn ». */
  function cardLines(c, nowMs) {
    const lines = [];
    const names = Array.from(new Set(Object.values(c.sources))).map((s) => SOURCE_NAMES[s] || s);
    lines.push([I18N.t("journal.lookup_title", { sources: names.join(", ") || "—" }), "dim"]);
    const f = c.fields;
    const main = ["name", "qth", "gridsquare", "state", "country"].map((k) => f[k]).filter(Boolean).join(" · ");
    if (main) lines.push([main, "bold"]);
    const qsl = [f.qsl_via, f.lotw === "Y" ? "LoTW" : null, f.eqsl === "Y" ? "eQSL" : null].filter(Boolean);   // i18n-ok
    if (qsl.length) lines.push([I18N.t("journal.lookup_qsl", { v: qsl.join(", ") }), ""]);
    const local = localTime(f.utc_offset, nowMs);
    if (local) lines.push([I18N.t("journal.lookup_local", { time: local }), "dim"]);
    if (c.pending) lines.push([I18N.t("journal.lookup_pending"), "dim"]);
    else if (!c.found && !c.problems.length) lines.push([I18N.t("journal.lookup_none"), "dim"]);
    for (const p of c.problems) {
      lines.push([I18N.t("journal.lookup_" + (PROBLEMS.includes(p.kind) ? p.kind : "format"), { source: SOURCE_NAMES[p.source] || p.source }), "warn"]);
    }
    return lines;
  }

  /* Rappel non bloquant (cahier § 3) : indicatif radioamateur sur une fréquence CB, forme inhabituelle en RA. */
  function hint(activity, call, special) {
    if (!call) return null;
    if (activity === CB && raLooksValid(call.replace(/ /g, ""))) return I18N.t("journal.hint_ra_on_cb");
    if (activity === RA && !special && !raLooksValid(call)) return I18N.t("journal.hint_shape");
    return null;
  }

  /* Synthèse de l'historique d'un correspondant (action `history`). */
  function historyText(h) {
    if (!h) return "";
    if (!h.count) return I18N.t("journal.history_new");
    const last = h.last ? qso(h.last, RA) : null;
    return I18N.plural("journal.history_count", h.count, { date: last ? utcDate(last.time_on_ms) : "—", mode: last ? (last.submode || last.mode) : "" });
  }

  /* Suggestions pour l'indicatif : spots du cluster à ±3 kHz de la fréquence puis indicatifs du journal, 8 au plus. */
  function suggestions(typed, hz, spots, journalCalls) {
    const t = String(typed || "").trim().toUpperCase();
    const near = Number.isFinite(hz) && Array.isArray(spots) ? spots.filter((s) => s && typeof s.dx === "string" && Math.abs(s.hz - hz) <= 3000) : [];
    const fromCluster = Array.from(new Set(near.map((s) => s.dx.toUpperCase()).filter((c) => !t || c.includes(t)))).slice(0, 3);
    const fromLog = (journalCalls || []).filter((c) => !fromCluster.includes(c) && c !== t).slice(0, 8 - fromCluster.length);
    return fromCluster.concat(fromLog);
  }

  /* Fichier ADIF reçu par morceaux (action `export`, base64) : octets réunis. */
  function joinParts(parts) {
    const chunks = parts.map((b64) => {
      const bin = typeof atob === "function" ? atob(b64) : Buffer.from(b64, "base64").toString("binary");
      const out = new Uint8Array(bin.length);
      for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
      return out;
    });
    const all = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
    let at = 0;
    for (const c of chunks) { all.set(c, at); at += c.length; }
    return all;
  }

  const api = { RA, CB, QUICK_SUFFIXES, SOURCE_NAMES, CARD_FIELDS, activityOf, normalizeCall, raLooksValid, baseCall,
                adifMode, defaultRst, rstStep, normalizeLocator, distanceKm, azimuthDeg, mhz, utc, utcDate, dayMs, watts,
                formFields, formValues, qso, qsoList, qsoRow, card, localTime, cardLines, hint, historyText, suggestions,
                joinParts };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.TrxJournal = api;
})(typeof window !== "undefined" ? window : globalThis);
