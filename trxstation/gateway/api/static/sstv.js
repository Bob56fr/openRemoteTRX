// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Réception SSTV, lot SS1b (docs/sstv-cahier-des-charges.md § 5, § 10 ; docs/protocole.md § 30) : rubrique « SSTV »
// de la page. Rubrique ouverte = mode SSTV de cet opérateur (la station décode et pousse les lignes) ; fermée ou
// connexion perdue = sortie (l'image en cours est finie sur la station). Galerie de la station : voir, enregistrer,
// garder, effacer. Gabarits de l'émission (lot SS3) : envoyer, voir, renommer, supprimer, gabarits vierges.
// Rien ici n'agit sur le poste ni n'émet. Calculs purs testés sous Node
// (tests/js/sstv_test.js).
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  function bytesOf(b64) {
    if (typeof atob === "function") return Uint8Array.from(atob(b64), (c) => c.charCodeAt(0));
    return new Uint8Array(Buffer.from(b64, "base64"));                // Node (tests)
  }

  /* Lignes reçues (RGB, 3 octets par point) -> RGBA pour un ImageData ; null si le message est incohérent. */
  function rowsRgba(msg) {
    const width = Number(msg && msg.width), count = Number(msg && msg.count);
    if (!Number.isInteger(width) || !Number.isInteger(count) || width < 1 || width > 1024 || count < 1 || count > 64
        || typeof msg.rgb !== "string") return null;
    const rgb = bytesOf(msg.rgb);
    if (rgb.length !== width * count * 3) return null;
    const out = new Uint8ClampedArray(width * count * 4);
    for (let i = 0, j = 0; i < rgb.length; i += 3, j += 4) {
      out[j] = rgb[i]; out[j + 1] = rgb[i + 1]; out[j + 2] = rgb[i + 2]; out[j + 3] = 255;
    }
    return out;
  }

  function two(n) { return String(n).padStart(2, "0"); }

  function utcParts(ms) {
    const d = new Date(Number.isFinite(ms) ? ms : 0);
    return { date: d.getUTCFullYear() + "-" + two(d.getUTCMonth() + 1) + "-" + two(d.getUTCDate()),
             time: two(d.getUTCHours()) + ":" + two(d.getUTCMinutes()) + ":" + two(d.getUTCSeconds()),
             compact: two(d.getUTCHours()) + two(d.getUTCMinutes()) + two(d.getUTCSeconds()) };
  }

  /* Nom de fichier d'une image (cahier § 5.4) : AAAA-MM-JJ_HHMMSS_<fréquence>kHz_<mode>[_SDR].png */
  function fileName(e) {
    const p = utcParts(e && e.utc_ms);
    const khz = Number.isFinite(e && e.freq_hz) ? "_" + Math.round(e.freq_hz / 1000) + "kHz" : "";   // i18n-ok
    const mode = String((e && e.mode) || "sstv").replace(/[^a-z0-9_]/g, "").slice(0, 16);
    return p.date + "_" + p.compact + khz + "_" + mode + (e && e.source === "sdr" ? "_SDR" : "") + ".png";   // i18n-ok
  }

  function freqText(hz) {
    return Number.isFinite(hz) ? I18N.decimal(hz / 1e6, 3) + " MHz" : "";   // i18n-ok
  }

  /* Ligne d'une image de la galerie. */
  function entryText(e) {
    const p = utcParts(e.utc_ms);
    const fields = { date: p.date, time: p.time, mode: String(e.label || e.mode || "").slice(0, 24),
                     freq: freqText(e.freq_hz) || I18N.t("sstv.freq_unknown") };
    let text = I18N.t("sstv.entry", fields);
    if (e.source === "sdr") text += " · SDR";   // i18n-ok
    if (e.status === "incomplete") {
      const pct = e.height > 0 ? Math.round(100 * e.lines / e.height) : 0;
      text += " · " + I18N.t("sstv.incomplete", { pct: pct });   // i18n-ok
    }
    return text;
  }

  const REASONS = ["signal_perdu", "nouvelle_image", "trou", "emission", "trop_courte"];

  /* Fin d'une image (message sstv_rx « end »). */
  function endText(msg) {
    const label = String(msg.label || msg.mode || "").slice(0, 24);
    const reason = REASONS.includes(msg.reason) ? I18N.t("sstv.reason_" + msg.reason) : "";
    if (msg.status === "complete") return I18N.t("sstv.end_complete", { mode: label });
    if (msg.status === "incomplete") return I18N.t("sstv.end_incomplete", { mode: label, reason: reason });
    return I18N.t("sstv.end_discarded", { mode: label, reason: reason });
  }

  const WAITS = ["hors_plage", "source_absente", "charge", "source_reservee"];

  /* Canal qui n'est pas actif (lot SS6) : sa source et pourquoi il attend (texte commun avec l'application). */
  function waitText(c) {
    const source = c.source === "sdr" ? I18N.t("sstv.src_sdr") : c.source === "rig" ? I18N.t("sstv.src_rig") : String(c.source || "");
    const fields = { source: source, freq: freqText(c.freq_hz) };
    return WAITS.includes(c.reason) ? I18N.t("sstv.wait_" + c.reason, fields) : I18N.t("sstv.wait_other", fields);
  }

  /* Canal actif : sur quoi la station écoute (étape 628 : le poste suit sa propre fréquence, le SDR une fréquence fixe). */
  function activeText(c) {
    if (c.source === "sdr" && Number.isFinite(c.freq_hz)) return I18N.t("sstv.active_sdr", { freq: freqText(c.freq_hz) });
    if (c.source === "rig") return I18N.t("sstv.active_rig");
    return c.source === "sdr" ? I18N.t("sstv.src_sdr") : String(c.source || "");
  }

  /* État de la réception (réponse de « set », message sstv_rx « state »). */
  function stateText(st) {
    if (!st) return "";
    const ch = Array.isArray(st.channels) ? st.channels : [];
    if (!ch.length) return I18N.t("sstv.state_none");
    const active = ch.filter((c) => c.state === "actif").map(activeText);
    const waiting = ch.filter((c) => c.state !== "actif").map(waitText);
    let text = st.watch ? I18N.t("sstv.state_watch") : I18N.t("sstv.state_listening");
    if (active.length) text += " " + I18N.t("sstv.state_active", { list: active.join(", ") });
    if (waiting.length) text += " " + I18N.t("sstv.state_waiting", { sources: waiting.join(", ") });
    return text;
  }

  // ---- gabarits (lot SS3, cahier § 8) : rangés sur la station, posés sur la photo avant l'émission ----
  // Limites = sstv/templates.MAX_BYTES et SIZES (tailles des modes d'émission ; test)
  const TEMPLATE_MAX_BYTES = 300000;
  const TEMPLATE_SIZES = [[320, 256], [320, 240]];

  /* Ligne d'un gabarit de la liste. */
  function templateText(t) {
    const fields = { name: String((t && t.name) || "").slice(0, 40), width: Number(t && t.width) || 0,
                     height: Number(t && t.height) || 0, owner: String((t && t.owner) || "?").slice(0, 40) };
    return I18N.t("sstv.tpl_entry", fields);
  }

  /* Nom proposé d'après le nom du fichier (sans extension, 40 caractères au plus). */
  function nameFromFile(file) {
    return String(file || "").replace(/\.[^.]*$/, "").replace(/[\u0000-\u001f\u007f]/g, " ").replace(/\s+/g, " ").trim().slice(0, 40);
  }

  /* Contrôle avant l'envoi (la station refait tout) : null si bon, sinon la clé du texte d'erreur. */
  function precheck(bytes) {
    if (!bytes || !bytes.length) return "sstv.tpl_bad_png";
    if (bytes.length > TEMPLATE_MAX_BYTES) return "sstv.tpl_too_big";
    const magic = [0x89, 0x50, 0x4e, 0x47, 0x0d, 0x0a, 0x1a, 0x0a];
    return magic.every((b, i) => bytes[i] === b) ? null : "sstv.tpl_bad_png";
  }

  /* Zones d'un gabarit vierge (points) : cadre, bandeau du haut (indicatif), bandeau du bas (report, date), centre
   * laissé libre pour la photo. */
  function blankZones(width, height) {
    const m = Math.round(width / 40), band = Math.round(height / 7);
    return { frame: m, top: [m, m, width - 2 * m, band], bottom: [m, height - m - band, width - 2 * m, band],
             free: [m, m + band, width - 2 * m, height - 2 * m - 2 * band] };
  }

  /* Dessin d'un gabarit vierge sur un canevas (fond transparent) ; withText === false : bandeaux sans texte d'exemple
   * (lot SS5 : les textes viennent des zones). */
  function drawBlank(ctx, width, height, withText) {
    const z = blankZones(width, height);
    ctx.clearRect(0, 0, width, height);
    ctx.fillStyle = "rgba(20, 40, 90, 0.85)";   // i18n-ok (couleur)
    ctx.fillRect(0, 0, width, z.frame); ctx.fillRect(0, height - z.frame, width, z.frame);
    ctx.fillRect(0, 0, z.frame, height); ctx.fillRect(width - z.frame, 0, z.frame, height);
    ctx.fillStyle = "rgba(20, 40, 90, 0.6)";   // i18n-ok (couleur)
    ctx.fillRect.apply(ctx, z.top); ctx.fillRect.apply(ctx, z.bottom);
    if (withText !== false) {
      ctx.fillStyle = "#ffffff";   // i18n-ok (couleur)
      ctx.textAlign = "center"; ctx.textBaseline = "middle";   // i18n-ok
      ctx.font = "bold " + Math.round(z.top[3] * 0.6) + "px sans-serif";   // i18n-ok
      ctx.fillText(I18N.t("sstv.tpl_blank_call"), width / 2, z.top[1] + z.top[3] / 2);
      ctx.font = Math.round(z.bottom[3] * 0.45) + "px sans-serif";   // i18n-ok
      ctx.fillText(I18N.t("sstv.tpl_blank_info"), width / 2, z.bottom[1] + z.bottom[3] / 2);
    }
    ctx.setLineDash([6, 4]); ctx.strokeStyle = "rgba(255, 255, 255, 0.7)"; ctx.lineWidth = 1;   // i18n-ok
    ctx.strokeRect(z.free[0] + 0.5, z.free[1] + 0.5, z.free[2] - 1, z.free[3] - 1);
  }

  // ---- zones de texte des gabarits (lot SS5, cahier § 21) ----
  // Règles = sstv/templates.py (FIELDS, MAX_ZONES, bornes) ; dessin fait À L'IDENTIQUE par l'application
  // (android logic/SstvZones.kt : remplissage, taille réduite jusqu'à tenir, contour) : toute modification touche les deux.
  const ZONE_FIELDS = ["CALL", "TO", "RST", "DATE", "TIME", "FREQ", "MODE", "LOC"];
  const MAX_ZONES = 8;
  const ZONE_TEXT_MAX = 60;

  /* Champs montrés dans les textes d'aide : {call} -> « {CALL} » (les catalogues n'écrivent que des variables en
   * minuscules). */
  function fieldTokens() {
    const out = {};
    for (const f of ZONE_FIELDS) out[f.toLowerCase()] = "{" + f + "}";
    return out;
  }

  /* Texte d'une zone avec ses champs remplis ({CALL} -> F4ABC) ; champ vide = retiré, espaces réunies. */
  function fillZone(text, values) {
    const out = String(text || "").replace(/\{([A-Z]+)\}/g, (m, k) => {
      if (ZONE_FIELDS.indexOf(k) < 0) return m;
      return String((values && values[k]) || "").replace(/[\u0000-\u001f\u007f]/g, "").slice(0, 20);
    });
    return out.replace(/\s+/g, " ").trim().slice(0, 120);
  }

  /* Taille du texte : celle de la zone, réduite d'un point à la fois jusqu'à tenir dans la largeur (8 au moins),
   * jamais plus haute que la zone. measure(texte, taille) = largeur en points. */
  function fitSize(zone, text, measure) {
    let size = Math.min(Number(zone.size) || 20, Number(zone.h) || 20);
    while (size > 8 && measure(text, size) > (Number(zone.w) || 0) - 4) size -= 1;
    return Math.max(8, size);
  }

  /* Point d'ancrage du texte (milieu vertical) selon l'alignement. */
  function zoneAnchor(zone) {
    const x = zone.align === "left" ? zone.x + 2 : zone.align === "right" ? zone.x + zone.w - 2 : zone.x + zone.w / 2;
    return { x: x, y: zone.y + zone.h / 2 };
  }

  /* Zones types posées sur les bandeaux d'un gabarit vierge (blankZones) : indicatif en haut, le reste en bas. */
  function standardZones(width, height) {
    const z = blankZones(width, height);
    return [
      { x: z.top[0], y: z.top[1], w: z.top[2], h: z.top[3], text: "{CALL}", size: Math.round(z.top[3] * 0.7),
        color: "#ffffff", align: "center", bold: true, outline: true },
      { x: z.bottom[0], y: z.bottom[1], w: z.bottom[2], h: z.bottom[3], text: "{TO} {RST} {DATE} {TIME}",   // i18n-ok (champs)
        size: Math.round(z.bottom[3] * 0.5), color: "#ffffff", align: "center", bold: false, outline: true },
    ];
  }

  /* Valeurs d'exemple de l'aperçu de la page (l'application met les vraies). */
  function sampleValues(ident, nowMs) {
    const d = new Date(Number.isFinite(nowMs) ? nowMs : Date.now());
    const two = (n) => String(n).padStart(2, "0");
    return { CALL: (ident && ident.callsign) || "F4ABC", TO: "EA1XYZ", RST: "595",   // i18n-ok (exemples d'indicatifs)
             DATE: d.getUTCFullYear() + "-" + two(d.getUTCMonth() + 1) + "-" + two(d.getUTCDate()),
             TIME: two(d.getUTCHours()) + ":" + two(d.getUTCMinutes()) + "Z",   // i18n-ok
             FREQ: "14.230", MODE: "Martin M1", LOC: (ident && ident.locator) || "IN88" };   // i18n-ok
  }

  /* Dessin des zones sur un canevas (par-dessus le gabarit). */
  function drawZones(ctx, zones, values) {
    for (const z of zones || []) {
      const text = fillZone(z.text, values);
      if (!text) continue;
      const font = (size) => (z.bold ? "bold " : "") + size + "px sans-serif";   // i18n-ok
      const size = fitSize(z, text, (t, s) => { ctx.font = font(s); return ctx.measureText(t).width; });
      const at = zoneAnchor(z);
      ctx.font = font(size);
      ctx.textAlign = z.align === "left" ? "left" : z.align === "right" ? "right" : "center";   // i18n-ok
      ctx.textBaseline = "middle";   // i18n-ok
      if (z.outline) {
        ctx.lineJoin = "round"; ctx.strokeStyle = "#000000"; ctx.lineWidth = Math.max(2, Math.round(size / 6));   // i18n-ok
        ctx.strokeText(text, at.x, at.y);
      }
      ctx.fillStyle = z.color || "#ffffff";   // i18n-ok
      ctx.fillText(text, at.x, at.y);
    }
  }

  // ---- affichage (navigateur) ----
  function mount(doc, client) {
    const $ = (id) => doc.getElementById(id);
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
    let on = false, live = null, images = [], armed = null, viewing = null, ident = null;

    function offered() { return !!client.sstvOffered && !!client.connected; }

    async function setOn(want) {
      if (want === on) return;
      on = want;
      if (!client.sstvOffered) return;
      const res = await client.sstv("set", { on: want }).catch(() => null);
      if (!want) return;
      if (!res || !res.ok) { $("sstv-state").textContent = I18N.t("sstv.state_error"); on = false; return; }
      $("sstv-state").textContent = stateText(res.sstv);
      if (res.tx && typeof res.tx.callsign === "string") ident = { callsign: res.tx.callsign, locator: String(res.tx.locator || "") };
      for (const d of (res.sstv && res.sstv.decoding) || []) {
        $("sstv-live-text").textContent = I18N.t("sstv.live_join", { mode: String(d.label || d.mode || ""), pct: d.height > 0 ? Math.round(100 * d.lines / d.height) : 0 });
      }
      refresh();
    }

    function start(msg) {
      const w = Number(msg.width), h = Number(msg.height);
      if (!Number.isInteger(w) || !Number.isInteger(h) || w < 1 || h < 1 || w > 1024 || h > 1024) return;
      const canvas = $("sstv-live");
      canvas.width = w; canvas.height = h;
      const ctx = canvas.getContext("2d");
      ctx.fillStyle = "#000"; ctx.fillRect(0, 0, w, h);   // i18n-ok
      live = { ctx: ctx, width: w, height: h, source: msg.source };
      $("sstv-live-box").hidden = false;
      $("sstv-live-text").textContent = I18N.t("sstv.live_start", { mode: String(msg.label || msg.mode || "").slice(0, 24),
                                                                    freq: freqText(msg.freq_hz) });
    }

    function rows(msg) {
      if (!live || msg.source !== live.source || msg.width !== live.width) return;
      const rgba = rowsRgba(msg);
      if (!rgba || typeof root.ImageData !== "function") return;
      live.ctx.putImageData(new root.ImageData(rgba, msg.width, msg.count), 0, msg.first);
      $("sstv-live-text").textContent = I18N.t("sstv.live_rows", { pct: Math.round(100 * (msg.first + msg.count) / live.height) });
    }

    function end(msg) {
      $("sstv-live-text").textContent = endText(msg);
      if (live && msg.source === live.source) live = null;
      if (msg.image) refresh();
    }

    async function refresh() {
      if (!offered()) return;
      const res = await client.sstv("gallery").catch(() => null);
      if (!res || !res.ok || !Array.isArray(res.images)) return;
      images = res.images.slice(0, 1000);
      $("sstv-count").textContent = I18N.t("sstv.count", { count: images.length, max: Number(res.max) || 0 });
      render();
    }

    async function blobOf(e) {
      const bytes = await client.sstvImage(e.id).catch(() => null);
      if (!bytes) { client.ui.log(I18N.t("sstv.image_gone"), "warn"); refresh(); return null; }
      return new Blob([bytes], { type: "image/png" });   // i18n-ok
    }

    async function show(e) {
      const blob = await blobOf(e);
      if (!blob || typeof root.createImageBitmap !== "function") return;
      const bmp = await root.createImageBitmap(blob);       // sans URL d'image : rien à ouvrir dans la politique de la page
      const canvas = $("sstv-view");
      canvas.width = bmp.width; canvas.height = bmp.height;
      canvas.getContext("2d").drawImage(bmp, 0, 0);
      viewing = e.id;
      $("sstv-view-text").textContent = entryText(e);
      $("sstv-view-box").hidden = false;
    }

    async function save(e) {
      const blob = await blobOf(e);
      if (!blob) return;
      const link = el("a", "");
      link.href = URL.createObjectURL(blob);
      link.download = fileName(e);
      link.click();
      setTimeout(() => URL.revokeObjectURL(link.href), 10000);
    }

    async function act(action, args) {
      const res = await client.sstv(action, args).catch(() => null);
      if (!res || !res.ok) client.ui.log(I18N.t("sstv.action_failed"), "warn");
      if (action === "delete" && viewing === args.image) { viewing = null; $("sstv-view-box").hidden = true; }
      armed = null;
      refresh();
    }

    function render() {
      const box = $("sstv-gallery");
      box.textContent = "";
      if (!images.length) { box.appendChild(el("p", "note", I18N.t("sstv.empty"))); return; }
      for (const e of images) {
        const row = el("div", "row sstv-row");   // i18n-ok (classes CSS)
        row.appendChild(el("span", "sstv-entry" + (e.keep ? " keep" : ""), entryText(e)));
        const view = el("button", "chip", I18N.t("sstv.view"));
        view.addEventListener("click", () => show(e));
        const dl = el("button", "chip", I18N.t("sstv.save"));
        dl.addEventListener("click", () => save(e));
        const keep = el("button", "chip" + (e.keep ? " on" : ""), I18N.t(e.keep ? "sstv.unkeep" : "sstv.keep"));
        keep.setAttribute("aria-pressed", e.keep ? "true" : "false");
        keep.addEventListener("click", () => act("keep", { image: e.id, keep: !e.keep }));
        const del = el("button", "chip", I18N.t(armed === e.id ? "sstv.delete_confirm" : "sstv.delete"));
        del.addEventListener("click", () => {
          if (armed === e.id) act("delete", { image: e.id });
          else { armed = e.id; render(); }                    // deux appuis : jamais d'effacement par mégarde
        });
        row.append(view, dl, keep, del);
        box.appendChild(row);
      }
    }

    // ---- gabarits ----
    let templates = [], tplArmed = null, tplRenaming = null;

    function refusal(res) {
      const web = root.TrxWeb;
      return web && web.reasonText && res ? web.reasonText(res.reason, res.detail, res.ort) : I18N.t("sstv.action_failed");
    }

    function tplNote(text, bad) {
      const n = $("sstv-tpl-note");
      n.textContent = text || "";
      n.className = "note" + (bad ? " warn" : "");   // i18n-ok (classes CSS)
    }

    async function tplRefresh() {
      if (!offered()) return;
      const res = await client.sstv("templates").catch(() => null);
      if (!res || !res.ok || !Array.isArray(res.templates)) { tplNote(refusal(res), true); return; }
      templates = res.templates.slice(0, 200);
      $("sstv-tpl-count").textContent = I18N.t("sstv.count", { count: templates.length, max: Number(res.max) || 0 });
      tplRender();
    }

    let editing = null;                 // { t, bmp, zones } : gabarit ouvert et ses zones en cours de réglage

    async function tplShow(t) {
      const bytes = await client.sstvTemplate(t.id).catch(() => null);
      if (!bytes || typeof root.createImageBitmap !== "function") { tplNote(I18N.t("sstv.tpl_gone"), true); tplRefresh(); return; }
      const bmp = await root.createImageBitmap(new Blob([bytes], { type: "image/png" }));   // i18n-ok
      editing = { t: t, bmp: bmp, zones: (Array.isArray(t.zones) ? t.zones : []).slice(0, MAX_ZONES).map((z) => Object.assign({}, z)) };
      $("sstv-tpl-view-text").textContent = templateText(t);
      $("sstv-zones-intro").textContent = I18N.t("sstv.zones_intro", fieldTokens());
      $("sstv-tpl-view-box").hidden = false;
      zonesRender();
    }

    function tplDraw() {
      if (!editing) return;
      const canvas = $("sstv-tpl-view"), bmp = editing.bmp;
      canvas.width = bmp.width; canvas.height = bmp.height;
      const ctx = canvas.getContext("2d");
      ctx.clearRect(0, 0, bmp.width, bmp.height);
      ctx.drawImage(bmp, 0, 0);
      ctx.save();
      ctx.setLineDash([3, 3]); ctx.strokeStyle = "rgba(255, 220, 0, 0.9)"; ctx.lineWidth = 1;   // i18n-ok (couleur)
      for (const z of editing.zones) ctx.strokeRect(z.x + 0.5, z.y + 0.5, z.w - 1, z.h - 1);
      ctx.restore();
      drawZones(ctx, editing.zones, sampleValues(ident));
    }

    function zonesRender() {
      if (!editing) return;
      const box = $("sstv-zones-list"), W = editing.bmp.width, H = editing.bmp.height;
      box.textContent = "";
      editing.zones.forEach((z, i) => {
        const row = el("div", "row sstv-zone");   // i18n-ok (classes CSS)
        const text = el("input", "");
        text.type = "text"; text.maxLength = ZONE_TEXT_MAX; text.value = z.text || "";
        text.title = I18N.t("sstv.zone_text", fieldTokens());
        text.addEventListener("input", () => { z.text = text.value; tplDraw(); });
        row.appendChild(text);
        for (const [key, max] of [["x", W - 8], ["y", H - 8], ["w", W], ["h", H], ["size", 64]]) {
          const lab = el("label", "note", I18N.t("sstv.zone_" + key) + " ");
          const n = el("input", "sstv-zone-num");
          n.type = "number"; n.min = key === "x" || key === "y" ? 0 : 8; n.max = max; n.value = z[key];
          n.addEventListener("input", () => { const v = parseInt(n.value, 10); if (Number.isFinite(v)) { z[key] = v; tplDraw(); } });
          lab.appendChild(n); row.appendChild(lab);
        }
        const color = el("input", "");
        color.type = "color"; color.value = z.color || "#ffffff"; color.title = I18N.t("sstv.zone_color");   // i18n-ok
        color.addEventListener("input", () => { z.color = color.value; tplDraw(); });
        row.appendChild(color);
        const align = el("select", "");
        for (const a of ["left", "center", "right"]) {
          const o = el("option", "", I18N.t("sstv.zone_align_" + a)); o.value = a; align.appendChild(o);
        }
        align.value = z.align || "center";   // i18n-ok
        align.addEventListener("change", () => { z.align = align.value; tplDraw(); });
        row.appendChild(align);
        for (const key of ["bold", "outline"]) {
          const lab = el("label", "note");
          const c = el("input", "");
          c.type = "checkbox"; c.checked = z[key] !== false;
          c.addEventListener("change", () => { z[key] = c.checked; tplDraw(); });
          lab.append(c, " " + I18N.t("sstv.zone_" + key));
          row.appendChild(lab);
        }
        const del = el("button", "chip", I18N.t("sstv.zone_remove"));
        del.addEventListener("click", () => { editing.zones.splice(i, 1); zonesRender(); });
        row.appendChild(del);
        box.appendChild(row);
      });
      $("sstv-zones-add").disabled = editing.zones.length >= MAX_ZONES;
      tplDraw();
    }

    function zonesAdd() {
      if (!editing || editing.zones.length >= MAX_ZONES) return;
      const W = editing.bmp.width, H = editing.bmp.height;
      editing.zones.push({ x: 8, y: Math.round(H / 2) - 14, w: W - 16, h: 28, text: "{CALL}", size: 20, color: "#ffffff",
                           align: "center", bold: true, outline: true });   // i18n-ok
      zonesRender();
    }

    async function zonesSave() {
      if (!editing) return;
      const zones = editing.zones.map((z) => ({ x: z.x, y: z.y, w: z.w, h: z.h, text: String(z.text || "").slice(0, ZONE_TEXT_MAX),
                                               size: z.size, color: z.color, align: z.align, bold: z.bold !== false, outline: z.outline !== false }));
      const res = await client.sstv("template_zones", { template: editing.t.id, zones: zones }).catch(() => null);
      if (!res || !res.ok) { tplNote(refusal(res), true); return; }
      if (res.template) { editing.t = res.template; editing.zones = (res.template.zones || []).map((z) => Object.assign({}, z)); }
      tplNote(I18N.t("sstv.zones_saved", { count: editing.zones.length }), false);
      zonesRender();
      if (Array.isArray(res.templates)) { templates = res.templates.slice(0, 200); tplRender(); }
    }

    async function tplAct(action, args) {
      const res = await client.sstv(action, args).catch(() => null);
      tplArmed = null; tplRenaming = null;
      if (!res || !res.ok) tplNote(refusal(res), true);
      else tplNote(I18N.t(action === "template_delete" ? "sstv.tpl_deleted" : "sstv.tpl_renamed"), false);
      tplRefresh();
    }

    function tplRender() {
      const box = $("sstv-tpl-list");
      box.textContent = "";
      if (!templates.length) { box.appendChild(el("p", "note", I18N.t("sstv.tpl_empty"))); return; }
      for (const t of templates) {
        const row = el("div", "row sstv-row");   // i18n-ok (classes CSS)
        if (tplRenaming === t.id) {
          const input = el("input", "");
          input.type = "text"; input.maxLength = 40; input.value = t.name || "";   // i18n-ok
          const ok = el("button", "chip", I18N.t("sstv.tpl_rename_ok"));
          ok.addEventListener("click", () => tplAct("template_rename", { template: t.id, name: input.value.trim().slice(0, 40) }));
          const cancel = el("button", "chip", I18N.t("sstv.tpl_cancel"));
          cancel.addEventListener("click", () => { tplRenaming = null; tplRender(); });
          row.append(input, ok, cancel);
        } else {
          row.appendChild(el("span", "sstv-entry", templateText(t)));
          const view = el("button", "chip", I18N.t("sstv.view"));
          view.addEventListener("click", () => tplShow(t));
          const ren = el("button", "chip", I18N.t("sstv.tpl_rename"));
          ren.addEventListener("click", () => { tplRenaming = t.id; tplRender(); });
          const del = el("button", "chip", I18N.t(tplArmed === t.id ? "sstv.delete_confirm" : "sstv.delete"));
          del.addEventListener("click", () => {
            if (tplArmed === t.id) tplAct("template_delete", { template: t.id });
            else { tplArmed = t.id; tplRender(); }                 // deux appuis : jamais d'effacement par mégarde
          });
          row.append(view, ren, del);
        }
        box.appendChild(row);
      }
    }

    async function tplSend() {
      const file = $("sstv-tpl-file").files && $("sstv-tpl-file").files[0];
      if (!file) { tplNote(I18N.t("sstv.tpl_pick_first"), true); return; }
      const bytes = new Uint8Array(await file.arrayBuffer());
      const bad = precheck(bytes);
      if (bad) { tplNote(I18N.t(bad), true); return; }
      const name = $("sstv-tpl-name").value.trim().slice(0, 40) || nameFromFile(file.name) || I18N.t("sstv.tpl_default_name");
      $("sstv-tpl-send").disabled = true;
      const res = await client.sstvTemplateUpload(name, bytes, (pct) => tplNote(I18N.t("sstv.tpl_sending", { pct: pct }), false)).catch(() => null);
      $("sstv-tpl-send").disabled = false;
      if (!res || !res.ok) { tplNote(refusal(res), true); return; }
      tplNote(I18N.t("sstv.tpl_added", { name: (res.template && res.template.name) || name }), false);
      $("sstv-tpl-file").value = ""; $("sstv-tpl-name").value = "";
      tplRefresh();
    }

    function blank(width, height) {
      const canvas = doc.createElement("canvas");
      canvas.width = width; canvas.height = height;
      drawBlank(canvas.getContext("2d"), width, height, false);   // lot SS5 : textes par les zones (« Zones types »)
      canvas.toBlob((blob) => {
        if (!blob) return;
        const link = el("a", "");
        link.href = URL.createObjectURL(blob);
        link.download = I18N.t("sstv.tpl_blank_file", { width: width, height: height });
        link.click();
        setTimeout(() => URL.revokeObjectURL(link.href), 10000);
      }, "image/png");   // i18n-ok
    }

    $("sstv-tpl-file").addEventListener("change", () => {
      const f = $("sstv-tpl-file").files && $("sstv-tpl-file").files[0];
      if (f && !$("sstv-tpl-name").value) $("sstv-tpl-name").value = nameFromFile(f.name);
    });
    $("sstv-tpl-send").addEventListener("click", () => tplSend());
    $("sstv-tpl-refresh").addEventListener("click", () => tplRefresh());
    $("sstv-tpl-blank-256").addEventListener("click", () => blank(320, 256));
    $("sstv-tpl-blank-240").addEventListener("click", () => blank(320, 240));
    $("sstv-tpl-view-close").addEventListener("click", () => { editing = null; $("sstv-tpl-view-box").hidden = true; });
    $("sstv-zones-add").addEventListener("click", () => zonesAdd());
    $("sstv-zones-std").addEventListener("click", () => {
      if (!editing) return;
      editing.zones = standardZones(editing.bmp.width, editing.bmp.height);
      zonesRender();
    });
    $("sstv-zones-save").addEventListener("click", () => zonesSave());

    const sec = $("sec-sstv");
    sec.addEventListener("toggle", () => { setOn(sec.open && offered()); if (sec.open && offered()) tplRefresh(); });
    $("sstv-refresh").addEventListener("click", () => refresh());
    $("sstv-view-close").addEventListener("click", () => { viewing = null; $("sstv-view-box").hidden = true; });

    function update(kind, msg) {
      if (kind === "reset") {                     // nouvelle connexion : la station a oublié le mode SSTV de ce client
        on = false; live = null; armed = null;
        sec.hidden = !client.sstvOffered;
        $("sstv-live-box").hidden = true;
        if (client.sstvOffered && sec.open) { setOn(true); tplRefresh(); }
        return;
      }
      if (kind !== "rx" || !msg || !on) return;
      if (msg.event === "start") start(msg);
      else if (msg.event === "rows") rows(msg);
      else if (msg.event === "end") end(msg);
      else if (msg.event === "state" && msg.sstv) $("sstv-state").textContent = stateText(msg.sstv);
    }
    return { update: update };
  }

  const api = { rowsRgba: rowsRgba, fileName: fileName, entryText: entryText, endText: endText, stateText: stateText, waitText: waitText, activeText: activeText,
                freqText: freqText, REASONS: REASONS, mount: mount,
                templateText: templateText, nameFromFile: nameFromFile, precheck: precheck, blankZones: blankZones,
                drawBlank: drawBlank, TEMPLATE_MAX_BYTES: TEMPLATE_MAX_BYTES, TEMPLATE_SIZES: TEMPLATE_SIZES,
                fillZone: fillZone, fitSize: fitSize, zoneAnchor: zoneAnchor, standardZones: standardZones,
                sampleValues: sampleValues, drawZones: drawZones, fieldTokens: fieldTokens, ZONE_FIELDS: ZONE_FIELDS, MAX_ZONES: MAX_ZONES };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.TrxSstv = api;
})(typeof window !== "undefined" ? window : globalThis);
