// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
//
// Scan de fréquences dans la page (lot SC5, docs/scan-cahier-des-charges.md § 27, docs/protocole.md § 25) : mêmes
// règles et mêmes textes que l'application (android logic/Scan.kt, app/ScanViews.kt, MemoriesTab.kt). Le scan est
// piloté par la STATION, réception seule ; la page n'en est que la télécommande : lancer, arrêter, passer, voir.
// Bandeau pour tous (visiteurs compris : sans bouton) ; partie « Scan » en tête de la rubrique Mémoires pour les
// opérateurs : SCAN (fenêtre des choix), fréquences sautées, stations entendues (clic = QSY, le scan s'arrête).
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  const PHASES = ["preparing", "searching", "acquiring", "identifying", "listening", "pause", "watching", "stopped"];
  const MUTED = ["searching", "acquiring", "identifying"];             // son ouvert seulement sur une station
  const SIGNAL_MODES = ["AM", "FM", "LSB", "USB"];
  const REASONS = ["user", "stop", "ptt", "qsy", "owner_left", "local", "rig", "cut", "tx", "found", "error", "station_stop"];
  const MODES = ["USB", "LSB", "AM", "FM"];
  const STEPS = [0, 500, 1000, 2500, 5000, 10000, 12500, 25000];        // 0 = pas proposé par la station
  const DWELLS = [1000, 2000, 3000];
  const HANGS = [0, 2, 5, 10, 20];
  const ACQUIRES = [10, 20, 30, 60];
  const PRESENTS = [5, 10, 20, 30, 60];
  const STORE_KEY = "trx.scan.choice";

  /* 7 122 000 Hz -> « 7.122.00 », comme l'afficheur du poste (Radio.formatIcom). */
  function freqText(hz) {
    if (!Number.isFinite(hz)) return "—";
    const w = Math.round(hz), mhz = Math.floor(w / 1e6), rest = w % 1e6;
    return mhz + "." + String(Math.floor(rest / 1000)).padStart(3, "0") + "." + String(Math.floor((rest % 1000) / 10)).padStart(2, "0");
  }

  function defaults() {
    return { source: "memories", favoritesOnly: false, stepHz: 0, dwellMs: 1000, hangS: 5, resume: "resume", silence: true,
             acquireS: 20, presentS: 10, zone: "", lowKhz: null, highKhz: null, modes: MODES.slice() };
  }

  /* Choix gardés dans le navigateur, revus contre les listes permises (valeur inconnue = défaut). */
  function cleanChoice(c) {
    const d = defaults();
    if (!c || typeof c !== "object") return d;
    const pick = (v, list, dft) => (list.indexOf(v) >= 0 ? v : dft);
    const khz = (v) => (Number.isInteger(v) && v > 0 && v < 1e8 ? v : null);
    const modes = Array.isArray(c.modes) ? MODES.filter((m) => c.modes.indexOf(m) >= 0) : [];
    return { source: pick(c.source, ["memories", "range"], d.source), favoritesOnly: c.favoritesOnly === true,
             stepHz: pick(c.stepHz, STEPS, 0), dwellMs: pick(c.dwellMs, DWELLS, 1000), hangS: pick(c.hangS, HANGS, 5),
             resume: pick(c.resume, ["resume", "stop"], "resume"), silence: c.silence !== false,
             acquireS: pick(c.acquireS, ACQUIRES, 20), presentS: pick(c.presentS, PRESENTS, 10),
             zone: typeof c.zone === "string" && /^[a-z0-9_]{0,16}$/.test(c.zone) ? c.zone : "",
             lowKhz: khz(c.lowKhz), highKhz: khz(c.highKhz), modes: modes.length ? modes : MODES.slice() };
  }

  /* Plage saisie valable : vide, ou basse < haute de 5 kHz au moins (la station vérifie bande et segment). */
  function rangeOk(c) {
    return (c.lowKhz === null && c.highKhz === null) || (c.lowKhz !== null && c.highKhz !== null && c.highKhz - c.lowKhz >= 5);
  }

  /* Zones proposées quand le poste est dans leur plage (« Zone DX » du 27 MHz). */
  function zones(offered, freqHz) {
    if (!Number.isFinite(freqHz) || !Array.isArray(offered)) return [];
    return offered.filter((z) => z && typeof z.id === "string" && freqHz >= z.range_low_hz && freqHz <= z.range_high_hz && z.low_hz < z.high_hz);
  }

  function zoneText(z) {
    const t = I18N.t("scan.zone_" + z.id, { low: I18N.decimal(z.low_hz / 1e6, 3), high: I18N.decimal(z.high_hz / 1e6, 3) });
    return t === "scan.zone_" + z.id ? z.id : t;
  }

  /* Modèle chargé dans la fenêtre : scan guidé de toute la bande ou d'une plage. */
  function fromTemplate(t, base) {
    const modes = Array.isArray(t.modes) ? MODES.filter((m) => t.modes.indexOf(m) >= 0) : [];
    return Object.assign({}, base, { source: "range", zone: "",
      lowKhz: Number.isFinite(t.low_hz) ? Math.round(t.low_hz / 1000) : null,
      highKhz: Number.isFinite(t.high_hz) ? Math.round(t.high_hz / 1000) : null,
      modes: modes.length ? modes : MODES.slice(),
      acquireS: ACQUIRES.indexOf(t.acquire_s) >= 0 ? t.acquire_s : base.acquireS,
      presentS: PRESENTS.indexOf(t.present_s) >= 0 ? t.present_s : base.presentS,
      resume: t.resume === "stop" ? "stop" : "resume", silence: t.silence !== false });
  }

  /* Champs de scan_template_save (sans `replace`). */
  function toTemplate(name, c) {
    const both = c.lowKhz !== null && c.highKhz !== null;
    const out = { name: String(name || "").trim().slice(0, 40), modes: MODES.filter((m) => c.modes.indexOf(m) >= 0),
                  acquire_s: c.acquireS, present_s: c.presentS, resume: c.resume === "stop" ? "stop" : "resume", silence: !!c.silence };
    if (!out.modes.length) out.modes = MODES.slice();
    if (both) { out.low_hz = c.lowKhz * 1000; out.high_hz = c.highKhz * 1000; }
    return out;
  }

  /* Paramètres de scan_start d'après les choix (ScanSession.scanStart de l'application). */
  function startParams(c, feats, freqHz, offeredZones) {
    const source = c.source === "range" && feats.spectrum ? "range" : "memories";   // toute la bande : toujours guidée
    const guided = source === "range";
    const custom = guided && feats.template && c.lowKhz !== null && c.highKhz !== null && rangeOk(c);
    const p = { source: source, favorites_only: !!c.favoritesOnly, dwell_ms: c.dwellMs, hang_s: c.hangS,
                resume: c.resume === "stop" ? "stop" : "resume", spectrum: guided };
    if (c.stepHz > 0 && guided) p.step_hz = c.stepHz;
    if (guided && c.acquireS !== 20) p.acquire_s = c.acquireS;
    if (guided && c.presentS !== 10) p.present_s = c.presentS;
    if (custom) { p.low_hz = c.lowKhz * 1000; p.high_hz = c.highKhz * 1000; }
    const modes = MODES.filter((m) => c.modes.indexOf(m) >= 0);
    if (guided && feats.template && modes.length >= 1 && modes.length <= 3) p.modes = modes;
    if (!custom && c.zone && feats.zone && zones(offeredZones, freqHz).some((z) => z.id === c.zone)) p.zone = c.zone;
    return p;
  }

  /* Même règle que la station : à moins de 1 kHz et du même mode. */
  function excluded(list, hz, mode) {
    return !!mode && (list || []).some((e) => Math.abs(e.hz - hz) < 1000 && e.mode === mode);
  }

  function excludeText(e) { return freqText(e.hz) + "  " + e.mode; }

  /* « S7 » ou « S9+10 » d'après le S-mètre en dB par rapport à S9 ; vide sans mesure. */
  function sLabel(db) {
    if (!Number.isFinite(db)) return "";
    return db <= 0 ? "S" + Math.max(0, Math.min(9, Math.round(9 + db / 6))) : "S9+" + Math.round(db);   // i18n-ok
  }

  function heardRow(h) {
    const mode = SIGNAL_MODES.indexOf(h.mode) >= 0 ? h.mode : null;
    const text = [freqText(h.hz), mode || "", sLabel(h.s_db)].filter((x) => x).join("  ");
    return { hz: h.hz, mode: mode, text: text, stars: "★".repeat(Math.max(0, Math.min(3, Number(h.stars) || 0))), fresh: h.fresh === true };
  }

  function heardAge(since, now) {
    return since === null || since === undefined ? "" : I18N.t("scan.heard_age", { min: String(Math.max(0, Math.floor((now - since) / 60000))) });
  }

  function reasonText(reason, refusal) {
    if (!reason) return "";
    if (REASONS.indexOf(reason) >= 0) return I18N.t("scan.reason_" + reason);
    return refusal ? refusal(reason) : reason;                         // motif de refus de la station (scan_tuner...)
  }

  /* Vue du dernier message `scan` (Scan.view de l'application) ; null sans message. */
  function view(msg, me, silence, refusal) {
    if (!msg || typeof msg !== "object") return null;
    const phase = PHASES.indexOf(msg.phase) >= 0 ? msg.phase : "searching";
    const mine = !!msg.owner && msg.owner === me;
    const range = msg.range && typeof msg.range.name === "string" ? msg.range.name.slice(0, 24) : "";
    const freq = Number.isFinite(msg.hz) ? freqText(msg.hz) : "";
    if (!msg.active) {
      const why = reasonText(msg.reason, refusal);
      const diffs = Array.isArray(msg.differences) ? msg.differences.slice(0, 4).map((d) => String(d).slice(0, 60)) : [];
      const ended = !why ? "" : I18N.t("scan.stopped", { reason: why }) + (diffs.length ? " · " + I18N.t("scan.not_restored", { list: diffs.join(", ") }) : "");
      return { active: false, mine: mine, phase: "stopped", banner: "", mute: false, sideband: "", ended: ended, canSkip: false,
               presenting: false, presentHz: null, presentMode: null, heard: [] };
    }
    const owner = typeof msg.owner === "string" ? msg.owner : null;
    const signal = SIGNAL_MODES.indexOf(msg.signal_mode) >= 0 && (phase === "listening" || phase === "pause") ? msg.signal_mode : null;
    const left = phase === "listening" && msg.spectrum && Number.isFinite(msg.present_left) ? " · " + msg.present_left + " s" : "";   // i18n-ok
    let guided;
    if (signal) guided = " · " + signal + left;
    else if (phase === "acquiring") {
      const w = Number(msg.windows) || 1;
      guided = " · " + I18N.t("scan.acquiring", { s: String(msg.acquired_s || 0), t: String(msg.acquire_s || 0) }) +
               (w > 1 ? " (" + ((Number(msg.window_index) || 0) + 1) + "/" + w + ")" : "");
    } else if (msg.spectrum) guided = " · " + I18N.t("scan.guided", { n: String(msg.candidates || 0) }) + left;
    else guided = left;
    const banner = (mine || !owner
      ? I18N.t("scan.banner", { range: range, freq: freq, phase: I18N.t("scan.phase_" + phase) })
      : I18N.t("scan.banner_other", { owner: owner.slice(0, 24), range: range, freq: freq })) + guided;
    const sideband = msg.sideband === "LSB" || msg.sideband === "USB"
      ? I18N.t("scan.sideband", { sideband: msg.sideband, mode: msg.sideband === "LSB" ? "USB" : "LSB" }) : "";
    const presenting = !!msg.spectrum && phase === "listening";
    return { active: true, mine: mine, phase: phase, banner: banner, mute: !!silence && MUTED.indexOf(phase) >= 0,
             sideband: sideband, ended: "", canSkip: ["listening", "pause", "identifying"].indexOf(phase) >= 0,
             presenting: presenting, presentHz: presenting && signal && Number.isFinite(msg.hz) ? msg.hz : null,
             presentMode: presenting ? signal : null,
             heard: (Array.isArray(msg.heard) ? msg.heard : []).filter((h) => h && h.hz > 0).slice(0, 30).map(heardRow) };
  }

  // ---- affichage (navigateur) ----
  function mount(doc, client, store) {
    const $ = (id) => doc.getElementById(id);
    const bannerBox = $("scan-banner"), box = $("scan-box");
    if (!bannerBox || !box) return null;
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
    const add = (parent, ...kids) => { for (const k of kids) parent.appendChild(k); };
    const btn = (text, cls) => el("button", cls || "chip", text);
    const refusal = (code) => (client.refusalText ? client.refusalText(code) : code);

    let choice = cleanChoice(null);
    try { choice = cleanChoice(JSON.parse((store && store.get(STORE_KEY, "")) || "null")); } catch (e) { /* choix par défaut */ }
    let formOpen = false, excludesOpen = false, loaded = "", saveAs = null, deleting = false, closedEnd = "";

    // bandeau (tous)
    const bText = el("span", "scan-banner-text");
    const bExclude = btn(I18N.t("scan.exclude")), bSkip = btn(I18N.t("scan.skip")), bStop = btn("", "scan-stop");
    const bSide = el("p", "alert warn");   // i18n-ok (classes CSS)
    const bRow = el("div", "alert scan-run"); add(bRow, bText, bExclude, bSkip, bStop);   // i18n-ok (classes CSS)
    const eText = el("span", "grow"), eBack = btn(I18N.t("scan.back")), eClose = btn("✕");   // i18n-ok
    const eRow = el("div", "alert warn scan-ended"); add(eRow, eText, eBack, eClose);   // i18n-ok (classes CSS)
    const notice = el("p", "alert warn");   // i18n-ok (classes CSS)
    add(bannerBox, bRow, bSide, eRow, notice);

    // partie « Scan » de la rubrique Mémoires (opérateurs)
    const head = el("div", "row scan-head");   // i18n-ok (classes CSS)
    const title = el("strong", "", I18N.t("scan.section"));
    const scanBtn = btn(I18N.t("scan.button"), "primary");
    const exBtn = btn("");
    add(head, title, scanBtn, exBtn);
    const exBox = el("div", "scan-excludes");
    const form = el("div", "scan-form");
    const heardHint = el("p", "note", I18N.t("scan.page_heard_hint"));
    const heardAgeP = el("p", "note");
    const heardList = el("ul", "scan-heard");
    add(box, head, exBox, form, heardHint, heardAgeP, heardList);

    function save() { try { if (store) store.set(STORE_KEY, JSON.stringify(choice)); } catch (e) { /* non mémorisé */ } }
    function feats() { return client.scanFeatures ? client.scanFeatures() : { spectrum: false, zone: false, exclude: false, template: false }; }
    function freqHz() { const r = client.state && client.state.rig; return r && Number.isFinite(r.frequency_hz) ? r.frequency_hz : null; }
    function canSet() { const p = client.state && client.state.ptt; return !!client.connected && (!p || p.state === "RX"); }

    function chips(parent, items, current, label, onPick) {
      const row = el("div", "row scan-chips");   // i18n-ok (classes CSS)
      for (const it of items) {
        const c = btn(label(it), "chip" + (it === current ? " on" : ""));
        c.setAttribute("aria-pressed", it === current ? "true" : "false");
        c.addEventListener("click", () => { onPick(it); renderForm(); });
        row.appendChild(c);
      }
      parent.appendChild(row);
    }

    function check(parent, text, on, onChange) {
      const l = el("label", "check"); const i = el("input", ""); i.type = "checkbox"; i.checked = on;
      i.addEventListener("change", () => { onChange(i.checked); renderForm(); });
      add(l, i, el("span", "", text)); parent.appendChild(l);
    }

    function khzInput(label, value, onChange) {
      const l = el("label", "grow"); const i = el("input", ""); i.inputMode = "numeric"; i.maxLength = 8; i.value = value === null ? "" : String(value);   // i18n-ok
      i.addEventListener("change", () => { const v = parseInt(String(i.value).replace(/\D/g, ""), 10); onChange(Number.isFinite(v) && v > 0 ? v : null); renderForm(); });
      add(l, el("span", "", label), i); return l;
    }

    function renderForm() {
      form.textContent = "";
      form.hidden = !formOpen;
      if (!formOpen) return;
      const f = feats(), templates = client.scanTemplates || [], zs = zones(client.scanZones || [], freqHz());
      if (!f.spectrum) choice.source = "memories";
      if (!zs.some((z) => z.id === choice.zone)) choice.zone = "";
      add(form, el("p", "sstvtx-title", I18N.t("scan.title")), el("p", "note", I18N.t("scan.intro")));
      if (f.template && f.spectrum && templates.length) {
        add(form, el("strong", "", I18N.t("scan.templates")));
        const row = el("div", "row scan-chips");   // i18n-ok (classes CSS)
        for (const t of templates) {
          const c = btn(String(t.name || "").slice(0, 40), "chip" + (loaded === t.name ? " on" : ""));
          c.addEventListener("click", () => { choice = fromTemplate(t, choice); loaded = t.name; renderForm(); });
          row.appendChild(c);
        }
        form.appendChild(row);
      }
      add(form, el("strong", "", I18N.t("scan.source")));
      chips(form, f.spectrum ? ["memories", "range"] : ["memories"], choice.source,
            (s) => I18N.t("scan.source_" + s), (s) => { choice.source = s; });
      if (choice.source === "memories") {
        check(form, I18N.t("scan.favorites"), choice.favoritesOnly, (v) => { choice.favoritesOnly = v; });
      } else {
        add(form, el("p", "note", I18N.t("scan.spectrum_hint")));
        if (f.template) {
          add(form, el("strong", "", I18N.t("scan.range")));
          const row = el("div", "row");
          add(row, khzInput(I18N.t("scan.from_khz"), choice.lowKhz, (v) => { choice.lowKhz = v; }),
                   khzInput(I18N.t("scan.to_khz"), choice.highKhz, (v) => { choice.highKhz = v; }));
          form.appendChild(row);
          add(form, el("p", rangeOk(choice) ? "note" : "note warn", I18N.t(rangeOk(choice) ? "scan.range_hint" : "scan.range_bad")));   // i18n-ok (classes CSS)
          add(form, el("strong", "", I18N.t("scan.modes")));
          const mrow = el("div", "row scan-chips");   // i18n-ok (classes CSS)
          for (const m of MODES) {
            const on = choice.modes.indexOf(m) >= 0;
            const c = btn(m, "chip" + (on ? " on" : ""));
            c.addEventListener("click", () => {
              const next = on ? choice.modes.filter((x) => x !== m) : MODES.filter((x) => x === m || choice.modes.indexOf(x) >= 0);
              if (next.length) choice.modes = next;                       // au moins un mode
              renderForm();
            });
            mrow.appendChild(c);
          }
          form.appendChild(mrow);
        }
        add(form, el("span", "", I18N.t("scan.acquire", { s: String(choice.acquireS) })));
        chips(form, ACQUIRES, choice.acquireS, String, (v) => { choice.acquireS = v; });
        add(form, el("span", "", I18N.t("scan.present", { s: String(choice.presentS) })));
        chips(form, PRESENTS, choice.presentS, String, (v) => { choice.presentS = v; });
        const stepLabel = (s) => (s === 0 ? "auto" : String(s / 1000));   // i18n-ok
        add(form, el("span", "", I18N.t("scan.step", { step: stepLabel(choice.stepHz) })));
        chips(form, STEPS, choice.stepHz, stepLabel, (v) => { choice.stepHz = v; });
      }
      if (zs.length) {
        add(form, el("strong", "", I18N.t("scan.zone")));
        chips(form, [""].concat(zs.map((z) => z.id)), choice.zone,
              (id) => (id ? zoneText(zs.find((z) => z.id === id)) : I18N.t("scan.zone_all")), (id) => { choice.zone = id; });
      }
      add(form, el("span", "", I18N.t("scan.dwell", { s: String(choice.dwellMs / 1000) })));
      chips(form, DWELLS, choice.dwellMs, (d) => d / 1000 + " s", (v) => { choice.dwellMs = v; });   // i18n-ok
      add(form, el("strong", "", I18N.t("scan.after")));
      chips(form, ["resume", "stop"], choice.resume, (r) => I18N.t("scan.resume_" + r), (v) => { choice.resume = v; });
      add(form, el("span", "", I18N.t("scan.hang", { s: String(choice.hangS) })));
      chips(form, HANGS, choice.hangS, String, (v) => { choice.hangS = v; });
      check(form, I18N.t("scan.silence"), choice.silence, (v) => { choice.silence = v; });
      // modèles : « Mettre à jour », « Enregistrer sous… », « Supprimer » (gardés sur la station)
      if (f.template && f.spectrum && choice.source === "range") {
        const row = el("div", "row");
        if (loaded) {
          const up = btn(I18N.t("scan.update")); up.disabled = !rangeOk(choice);
          up.addEventListener("click", () => client.scanTemplateSave(toTemplate(loaded, choice), true).catch(() => {}));
          row.appendChild(up);
        }
        const as = btn(I18N.t("scan.save_as")); as.disabled = !rangeOk(choice);
        as.addEventListener("click", () => { saveAs = loaded; renderForm(); });
        row.appendChild(as);
        if (loaded) {
          const del = btn(I18N.t("common.delete"));
          del.addEventListener("click", () => { deleting = true; renderForm(); });
          row.appendChild(del);
        }
        form.appendChild(row);
        if (saveAs !== null) {
          const ask = el("div", "scan-ask");
          const name = el("input", ""); name.type = "text"; name.maxLength = 40; name.value = saveAs; name.placeholder = I18N.t("scan.template_name");
          const ok = btn(I18N.t("common.save")), no = btn(I18N.t("common.cancel"));
          ok.addEventListener("click", () => {
            const n = String(name.value || "").trim();
            if (!n) return;
            client.scanTemplateSave(toTemplate(n, choice), false).catch(() => {});
            loaded = n; saveAs = null; renderForm();
          });
          no.addEventListener("click", () => { saveAs = null; renderForm(); });
          const r = el("div", "row"); add(r, ok, no);
          add(ask, el("strong", "", I18N.t("scan.save_as_title")), name, r);
          form.appendChild(ask);
        }
        if (deleting) {
          const ask = el("div", "scan-ask");
          const ok = btn(I18N.t("common.delete"), "danger"), no = btn(I18N.t("common.cancel"));
          ok.addEventListener("click", () => { client.scanTemplateDelete(loaded).catch(() => {}); loaded = ""; deleting = false; renderForm(); });
          no.addEventListener("click", () => { deleting = false; renderForm(); });
          const r = el("div", "row"); add(r, ok, no);
          add(ask, el("strong", "", I18N.t("scan.delete_title")), el("p", "note", I18N.t("scan.delete_confirm", { name: loaded })), r);
          form.appendChild(ask);
        }
      }
      const row = el("div", "row");
      const go = btn(I18N.t("scan.start"), "primary"), cancel = btn(I18N.t("common.cancel"));
      go.disabled = !rangeOk(choice) || !canSet();
      go.addEventListener("click", () => {
        save();
        client.scanStart(startParams(choice, f, freqHz(), client.scanZones || []), choice.silence).catch(() => {});
        formOpen = false; render();
      });
      cancel.addEventListener("click", () => { formOpen = false; render(); });
      add(row, go, cancel);
      form.appendChild(row);
    }

    function render() {
      const v = view(client.scanMsg, client.clientId, client.scanSilence !== false, refusal);
      const listener = client.isListener ? client.isListener() : false;
      const active = !!(v && v.active);
      bRow.hidden = !active; bSide.hidden = true;
      if (active) {
        bText.textContent = v.banner;
        const f = feats();
        bExclude.hidden = listener || !f.exclude || v.presentHz === null || !v.presentMode;
        bSkip.hidden = listener || !v.canSkip;
        bStop.hidden = listener;
        bStop.textContent = I18N.t(v.presenting ? "scan.keep" : "scan.stop");   // Rester = arrêt sur la station
        bSide.textContent = v.sideband;
        bSide.hidden = !(v.sideband && v.mine);
      }
      const showEnd = !active && !!v && !!v.ended && v.ended !== closedEnd;
      eRow.hidden = !showEnd;
      if (showEnd) { eText.textContent = v.ended; eBack.hidden = !(v.mine && canSet()) || listener; }
      notice.textContent = client.scanNotice || "";
      notice.hidden = !client.scanNotice || active;
      bannerBox.hidden = bRow.hidden && eRow.hidden && notice.hidden;

      // partie des opérateurs
      const offered = !!client.scanOffered && !listener;
      const heard = (client.scanHeard || []).filter((h) => h && h.hz > 0 && !excluded(client.scanExcludes, h.hz, h.mode)).slice(0, 30).map(heardRow);
      box.hidden = !offered && !heard.length;
      if (box.hidden) return;
      scanBtn.hidden = !offered;
      scanBtn.disabled = !canSet() || active;
      const f = feats();
      exBtn.hidden = !f.exclude;
      exBtn.textContent = I18N.t("scan.excludes_button", { n: String((client.scanExcludes || []).length) });
      exBox.hidden = !excludesOpen || !f.exclude;
      if (!exBox.hidden) {
        exBox.textContent = "";
        add(exBox, el("strong", "", I18N.t("scan.excludes_title")), el("p", "note", I18N.t("scan.excludes_hint")));
        if (!(client.scanExcludes || []).length) exBox.appendChild(el("p", "note", I18N.t("scan.excludes_empty")));
        for (const e of client.scanExcludes || []) {
          const r = el("div", "row scan-row");   // i18n-ok (classes CSS)
          const x = btn("✕"); x.disabled = !client.connected;   // i18n-ok
          x.title = I18N.t("common.delete");
          x.addEventListener("click", () => client.scanUnexclude(e.hz, e.mode).catch(() => {}));
          add(r, el("span", "grow", excludeText(e)), x);
          exBox.appendChild(r);
        }
      }
      if (formOpen && (active || !offered)) formOpen = false;
      form.hidden = !formOpen;
      heardAgeP.textContent = heard.length ? heardAge(client.scanHeardSince, Date.now()) : I18N.t("scan.heard_empty");
      heardList.textContent = "";
      for (const h of heard) {
        const li = el("li", "scan-heard-row" + (h.fresh && active ? "" : " old"));
        const go = el("button", "scan-heard-go", h.text + (h.stars ? "  " + h.stars : ""));
        go.disabled = !canSet() || listener;
        go.addEventListener("click", () => client.qsy(h.hz, h.mode).catch(() => {}));   // QSY : la station arrête le scan d'abord
        li.appendChild(go);
        if (f.exclude && h.mode && !listener) {
          const x = btn(I18N.t("scan.exclude"));
          x.addEventListener("click", () => client.scanExclude(h.hz, h.mode, false).catch(() => {}));
          li.appendChild(x);
        }
        heardList.appendChild(li);
      }
    }

    scanBtn.addEventListener("click", () => { formOpen = !formOpen; loaded = ""; saveAs = null; deleting = false; render(); renderForm(); });
    exBtn.addEventListener("click", () => { excludesOpen = !excludesOpen; render(); });
    bStop.addEventListener("click", () => client.scanStop().catch(() => {}));
    bSkip.addEventListener("click", () => client.scanSkip().catch(() => {}));
    bExclude.addEventListener("click", () => {
      const v = view(client.scanMsg, client.clientId, true, refusal);
      if (v && v.presentHz !== null && v.presentMode) client.scanExclude(v.presentHz, v.presentMode, true).catch(() => {});
    });
    eBack.addEventListener("click", () => { closedEnd = eText.textContent; client.scanReturn().catch(() => {}); render(); });
    eClose.addEventListener("click", () => { closedEnd = eText.textContent; render(); });

    function reset() { formOpen = false; excludesOpen = false; loaded = ""; saveAs = null; deleting = false; closedEnd = ""; render(); }
    return { render: render, reset: reset };
  }

  const api = { PHASES, MODES, STEPS, DWELLS, HANGS, ACQUIRES, PRESENTS, freqText, defaults, cleanChoice, rangeOk, zones, zoneText,
                fromTemplate, toTemplate, startParams, excluded, excludeText, sLabel, heardRow, heardAge, reasonText, view, mount };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.TrxScan = api;
})(typeof window !== "undefined" ? window : globalThis);
