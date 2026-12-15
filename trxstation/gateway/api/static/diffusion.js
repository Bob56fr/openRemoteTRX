// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
/* Diffusion en direct dans la page (docs/diffusion-cahier-des-charges.md, lot D2 ; protocole : docs/protocole.md § 20) :
   calculs purs, testés sous Node (tests/js/diffusion_test.js), sans DOM. Le dessin est dans ui.js (indicateur
   « DIFFUSION » de l'en-tête, rubrique « Diffusion en direct »). L'état vient de state.diffusion (opérateurs) ; le   // i18n-ok (commentaire)
   module « diffusion » n'agit jamais sur le poste. */
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  // Cahier § 1.1 : à confirmer une fois, au premier lancement (la station s'en souvient).
  function warning() { return I18N.t("diffusion.warning"); }
  const HOURS = [1, 2, 3, 4, 6, 8, 12, 24, null];       // null : sans limite (24 h/24, choix explicite)
  const DEFAULT_HOURS = 1;
  // Ordre et libellés de la liste proposée à l'opérateur (cahier § 7, protocol.CHOICE_FIELDS) ; TOUT coché par
  // défaut, comme le POC (décision de l'utilisateur du 2026-11-18, étape 248). Textes relus à l'affichage.
  const META_KEYS = ["pseudo", "indicatif", "frequence_hz", "mode", "bande", "tx", "s_metre", "filtre", "voyants", "message"];
  function meta() { return META_KEYS.map((key) => [key, I18N.t("diffusion.meta_" + key)]); }
  const DEFAULT_META = META_KEYS.slice();
  const LIMITS = { pseudo: 32, indicatif: 16, message: 140 };
  const STOP_KEYS = ["operator", "duration", "overload", "gateway_restart", "auth", "disabled", "station_stop"];
  const PHASE_KEYS = ["connexion", "en_direct", "nouvel_essai"];
  function table(keys, prefix) { const out = {}; for (const k of keys) out[k] = I18N.t(prefix + k); return out; }
  function stops() { return table(STOP_KEYS, "diffusion.stop_"); }
  function phases() { return table(PHASE_KEYS, "diffusion.phase_"); }

  function remaining(s) {
    if (s === null || s === undefined) return I18N.t("diffusion.no_limit");
    const m = Math.max(0, Math.round(s / 60));
    if (m < 60) return m + " min";
    return Math.floor(m / 60) + " h " + String(m % 60).padStart(2, "0");
  }

  function hoursLabel(h) { return h === null ? I18N.t("diffusion.hours_no_limit") : h + " h"; }

  /* Raison d'un silence voulu (la station la dit aussi aux auditeurs, docs/protocole-diffusion.md § 3.1). */
  const SILENCE_KEYS = ["hors_bandes", "emission", "pas_de_son", "poste_eteint"];
  function silences() { return table(SILENCE_KEYS, "diffusion.silence_"); }
  function access(a) { return I18N.t(a === "public" ? "diffusion.access_public" : "diffusion.access_private"); }

  // Diffusion depuis le SDR (station 0.371.0+, fonction « diffusion_sdr », docs/protocole.md § 20.1, lot AN1b)
  const SDR_MODES = ["USB", "LSB", "AM", "NFM", "CW"];
  const FOLLOW_OFFSET_HZ = 25000;          // centre du SDR décalé de la fréquence écoutée (essai AN0, comme la station)
  const SDR_WHAT = ["listen", "view", "diffusion"];

  /* Qui utilise le SDR (state.diffusion.sdr_use) ; "" quand la station ne le dit pas. */
  function sdrUse(d) {
    const u = d && d.sdr_use;
    if (!u || typeof u !== "object") return "";
    const what = (w) => (SDR_WHAT.includes(w) ? I18N.t("diffusion.sdr_what_" + w) : String(w || ""));
    if (u.owner && typeof u.owner === "object") {
      return I18N.t("diffusion.sdr_owner", { who: String(u.owner.who || "?"),
        how: I18N.t(u.owner.follow ? "diffusion.sdr_how_follow" : "diffusion.sdr_how_free") });
    }
    const users = Array.isArray(u.users) ? u.users : [];
    if (users.length) {
      return I18N.t("diffusion.sdr_users", { list: users.map((x) => String(x.who || "?") + " (" + what(x.what) + ")").join(", ") });
    }
    return I18N.t("diffusion.sdr_free_now");
  }

  /* Indicateur de l'en-tête : toujours visible pendant une diffusion (cahier § 8). null hors diffusion. */
  function indicator(d) {
    if (!d || d.active !== true) return null;
    const n = typeof d.listeners === "number" ? d.listeners : null;
    const live = d.phase === "en_direct";
    const parts = [I18N.t("diffusion.indicator")];
    if (n !== null) parts.push("🎧 " + n);
    parts.push(remaining(d.remaining_s));
    const silence = silences()[d.silence];
    if (silence) parts.push("🔇");
    const title = I18N.t("diffusion.title", {
      access: access(d.access), phase: phases()[d.phase] || d.phase || "",
      listeners: n !== null ? I18N.plural("diffusion.title_listeners", n) : "", remaining: remaining(d.remaining_s),
      silence: silence ? I18N.t("diffusion.title_silence", { silence: silence }) : "",
    });
    return {
      text: parts.join(" · "),
      level: live ? "live" : "retry",
      title: I18N.t("diffusion.title_touch", { title: title }),
    };
  }

  /* Texte d'état de la rubrique. */
  function status(d) {
    if (!d) return I18N.t("diffusion.status_unavailable");
    if (d.enabled === false) return I18N.t("diffusion.status_disabled");
    if (d.problem) return I18N.t("diffusion.status_problem", { problem: d.problem });
    if (d.active) {
      const silence = silences()[d.silence];
      return I18N.t("diffusion.status_active", {
        who: d.operator ? I18N.t("diffusion.status_by", { operator: d.operator }) : "",
        access: access(d.access), phase: phases()[d.phase] || d.phase, remaining: remaining(d.remaining_s),
        voice: d.source === "sdr" ? I18N.t("diffusion.status_source_sdr")
          : I18N.t(d.voice ? "diffusion.status_voice_on" : "diffusion.status_voice_off"),
        bands: d.source === "sdr" ? "" : I18N.t(d.outside_bands ? "diffusion.status_bands_on" : "diffusion.status_bands_off"),
        silence: silence ? I18N.t("diffusion.status_silence", { silence: silence }) : "",
      }) + analysisText(d.analysis);
    }
    const stop = d.last_stop && stops()[d.last_stop.cause];
    return I18N.t("diffusion.status_idle", { last: stop ? I18N.t("diffusion.status_last", { stop: stop }) : "" });
  }

  const ANALYSIS_STATES = ["ok", "pas_de_signal", "non_significatif", "interrompu", "transition", "attente_tx", "trop_courte"];
  // montages étalonnés (sdr/calib.py), mode A (lot AN5a)
  const MONTAGES = ["bascule_b", "derivation", "coupleur"];

  /* Analyse du signal en cours (lot AN3b) : état et verdicts des gabarits ; "" sans analyse. */
  function analysisText(a) {
    if (!a || typeof a !== "object") return "";
    const st = a.mode === "A" && a.state === "transition" ? I18N.t("diffusion.analysis_state_tx_guard")   // mode A : garde
      : ANALYSIS_STATES.includes(a.state) ? I18N.t("diffusion.analysis_state_" + a.state) : I18N.t("diffusion.analysis_state_wait");
    const v = a.verdicts && typeof a.verdicts === "object" ? a.verdicts : {};
    const out = Object.keys(v).filter((k) => v[k] === "hors").length;
    const near = Object.keys(v).filter((k) => v[k] === "voisin").length;
    let txt = " " + I18N.t("diffusion.analysis_status", { state: st });
    if (out) txt += " " + I18N.t("diffusion.analysis_out", { n: out });
    if (near) txt += " " + I18N.t("diffusion.analysis_neighbour", { n: near });
    if (a.refused) txt += " " + I18N.t("diffusion.analysis_refused");
    const c = a.capture && typeof a.capture === "object" ? a.capture : null;   // capture envoyée au serveur (AN4b)
    if (c && c.state === "envoi") txt += " " + I18N.t("diffusion.capture_sending", { pct: Math.max(0, Math.min(100, Number(c.pct) || 0)) });
    else if (c && c.state === "envoyee") txt += " " + I18N.t("diffusion.capture_sent");
    else if (c && c.state === "refusee") txt += " " + I18N.t("diffusion.capture_send_refused");
    const k = a.kept && typeof a.kept === "object" ? a.kept : null;   // captures sauvegardées gardées par le serveur (AN4d)
    if (k && k.state === "envoi") txt += " " + I18N.t("diffusion.kept_sending", { pct: Math.max(0, Math.min(100, Number(k.pct) || 0)) });
    else if (k && k.state === "ok" && Number(k.total) > 0) txt += " " + I18N.t("diffusion.kept_ok", { n: Number(k.n) || 0, total: Number(k.total) || 0 });
    else if (k && k.state === "refusee") txt += " " + I18N.t("diffusion.kept_refused", { n: Number(k.n) || 0, total: Number(k.total) || 0 });
    else if (k && k.state === "indisponible") txt += " " + I18N.t("diffusion.kept_unavailable");
    return txt;
  }

  const CAPTURE_ENDS = ["emission", "reglage", "analyse", "sdr", "fin_emission"];

  /* Choix de l'analyse au lancement (lot AN5a) : mode B, puis mode A pour chaque montage étalonné du SDR de la station
     (sdr_state.calibrated) ; valeurs "B" ou "A:<montage>". */
  function analysisChoices(sdrState) {
    const cal = sdrState && Array.isArray(sdrState.calibrated) ? sdrState.calibrated.filter((m) => MONTAGES.includes(m)) : [];
    return [{ value: "B", label: I18N.t("diffusion.analysis_mode_b") }].concat(cal.map((m) => ({
      value: "A:" + m, label: I18N.t("diffusion.analysis_mode_a", { montage: I18N.t("sdrcalib.montage_" + m) }) })));
  }

  /* Valeur du choix -> option `analysis` du lancement ; null si rien de valable. */
  function analysisArg(v) {
    if (v === true || v === "B") return true;
    if (typeof v === "string" && v.startsWith("A:") && MONTAGES.includes(v.slice(2))) return { mode: "A", montage: v.slice(2) };
    return null;
  }

  /* Capture de l'analyse (lot AN4a, sdr_state.capture) : {text, recording, processing, ready} ; text "" sans rien. */
  function captureView(c) {
    const out = { text: "", recording: false, processing: false, ready: false };
    if (!c || typeof c !== "object") return out;
    const cut = CAPTURE_ENDS.includes(c.end) ? " " + I18N.t("diffusion.capture_cut_" + c.end) : "";
    const last = c.last && typeof c.last === "object" ? c.last : null;
    if (c.state === "recording") {
      out.recording = true;
      out.text = I18N.t("diffusion.capture_recording", { s: Math.floor(Number(c.elapsed_s) || 0), max: c.max_s || 60 });
      return out;
    }
    if (c.state === "processing") {
      out.processing = true;
      const pct = Math.max(0, Math.min(100, Number(c.progress) || 0));
      out.text = c.redo ? I18N.t("diffusion.capture_redoing", { pct: pct })        // analyse refaite (lot AN4e)
        : I18N.t("diffusion.capture_processing", { pct: pct }) + cut;
      return out;
    }
    if (c.state === "error") out.text = I18N.t("diffusion.capture_error") + " ";
    else if (c.short) out.text = I18N.t("diffusion.capture_short") + " ";
    if (last && typeof last.name === "string") {
      out.ready = true;
      const mb = (Number(last.size) || 0) / 1048576;
      out.text += I18N.t("diffusion.capture_last", { s: Math.round(Number(last.duration_s) || 0),
                                                    khz: ((Number(last.freq_hz) || 0) / 1000).toFixed((Number(last.freq_hz) || 0) % 1000 ? 1 : 0),
                                                    mode: String(last.mode || ""), mb: mb.toFixed(1) });
      if (c.state === "ready") out.text += cut;
      if (typeof last.redo_from === "string" && last.redo_from) out.text += " " + I18N.t("diffusion.capture_redone", { from: last.redo_from });
      if (c.memory_only) out.text += " " + I18N.t("diffusion.capture_memory");
    }
    out.text = out.text.trim();
    return out;
  }

  /* Captures sauvegardées (lot AN4c, cahier § 13.5) : durées proposées et lignes de la liste, depuis
     sdr_state.capture.saved ; `now` en secondes (horloge de l'appareil, échéances approximatives). */
  const KEEPS = ["1d", "7d", "30d", "always"];
  /* Analyse refaite (lot AN4e) : sources proposées (dernière capture, captures sauvegardées, fichier de l'appareil) et
     gabarits ; valeur d'une source = "last", "saved:<id>" ou "file". */
  function redoChoices(c) {
    const out = [];
    const v = captureView(c);
    if (v.ready) out.push(["last", I18N.t("diffusion.redo_last")]);
    for (const it of savedView(c).items) out.push(["saved:" + it.id, I18N.t("diffusion.redo_saved", { item: it.text })]);
    out.push(["file", I18N.t("diffusion.redo_file")]);
    return out;
  }
  function redoMasks() { return [["file", I18N.t("diffusion.redo_masks_file")], ["station", I18N.t("diffusion.redo_masks_station")]]; }
  function redoArgs(src, masks) {
    if (src === "last") return { source: "last", masks: masks };
    if (typeof src === "string" && src.startsWith("saved:")) return { source: "saved", id: src.slice(6), masks: masks };
    return null;                                           // fichier : envoyé d'abord par morceaux
  }

  function keepChoices() { return KEEPS.map((k) => [k, I18N.t("diffusion.keep_" + k)]); }
  function savedView(c) {
    const out = { items: [], title: "", memory: false };
    const list = c && Array.isArray(c.saved) ? c.saved : [];
    for (const x of list) {
      if (!x || typeof x.id !== "string") continue;
      const hz = Number(x.freq_hz) || 0;
      const text = I18N.t("diffusion.saved_item", {
        date: Number.isFinite(x.t) ? I18N.dateTime(x.t * 1000) : "?",
        khz: I18N.decimal(hz / 1000, hz % 1000 ? 1 : 0), mode: String(x.mode || ""),
        s: Math.round(Number(x.duration_s) || 0), mb: I18N.decimal((Number(x.size) || 0) / 1048576, 1) });
      const until = Number.isFinite(x.until) ? I18N.t("diffusion.saved_until", { date: I18N.dateTime(x.until * 1000) })
        : I18N.t("diffusion.saved_forever");
      out.items.push({ id: x.id, text: text, until: until });
    }
    if (out.items.length) {
      out.title = I18N.t("diffusion.saved_title", { n: out.items.length, mb: I18N.decimal(Number(c.saved_mb) || 0, 1),
                                                    max: Number(c.saved_max_mb) || 0 });
      out.memory = !!c.memory_only;
    }
    return out;
  }

  /* Contrôle du formulaire avant envoi (la station vérifie de nouveau tout). */
  function startArgs(form) {
    const f = form || {};
    const access = f.access === "public" ? "public" : "prive";
    const hours = f.hours === null || f.hours === "none" ? null : Number(f.hours || DEFAULT_HOURS);
    if (hours !== null && !(Number.isInteger(hours) && hours >= 1 && hours <= 24)) return { error: I18N.t("diffusion.form_hours") };
    const meta = (Array.isArray(f.meta) ? f.meta : DEFAULT_META).filter((k) => META_KEYS.includes(k));
    const args = { access: access, hours: hours, voice: f.voice === true, meta: meta };
    if (f.source === "sdr") {               // source SDR : voix sans objet (sauf mode A) ; SDR qui suit le TRX ou libre
      const an = f.analysis === false || f.analysis === undefined ? null : analysisArg(f.analysis);
      if (!(an && an.mode === "A")) delete args.voice;
      args.source = "sdr";
      if (f.follow === false) {
        const khz = Number(typeof f.sdrKHz === "string" ? f.sdrKHz.trim().replace(",", ".") : f.sdrKHz);
        if (!Number.isFinite(khz) || khz < 1 || khz > 2000000) return { error: I18N.t("diffusion.form_sdr_freq") };
        const hz = Math.round(khz * 1000);
        args.sdr = { follow: false, dfreq_hz: hz, center_hz: hz + FOLLOW_OFFSET_HZ,
                     mode: SDR_MODES.includes(f.sdrMode) ? f.sdrMode : "USB" };
      } else {
        args.sdr = { follow: true };
      }
      if (an) args.analysis = an;            // analyse du signal : mode B (lot AN3b) ou A avec montage (lot AN5a)
    }
    for (const k of Object.keys(LIMITS)) {
      const v = typeof f[k] === "string" ? f[k].trim() : "";
      const label = I18N.t("diffusion.meta_" + k);
      if (v.length > LIMITS[k]) return { error: I18N.t("diffusion.form_too_long", { label: label, limit: LIMITS[k] }) };
      // eslint-disable-next-line no-control-regex
      if (/[\u0000-\u001f\u007f-\u009f]/.test(v)) return { error: I18N.t("diffusion.form_invalid", { label: label }) };
      if (v) args[k] = v;
    }
    return { args: args };
  }

  function passwordOk(pw) { return typeof pw === "string" && /^[A-Za-z0-9]{8,64}$/.test(pw); }

  const api = { get WARNING() { return warning(); }, HOURS, DEFAULT_HOURS, get META() { return meta(); }, DEFAULT_META,
                LIMITS, get STOPS() { return stops(); }, get PHASES() { return phases(); }, remaining, hoursLabel,
                indicator, status, startArgs, passwordOk, SDR_MODES, FOLLOW_OFFSET_HZ, sdrUse, analysisText, analysisChoices, analysisArg, MONTAGES, captureView, keepChoices, savedView, KEEPS,
                redoChoices, redoMasks, redoArgs };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; } else { root.TrxDiffusion = api; }
})(typeof window !== "undefined" ? window : globalThis);
