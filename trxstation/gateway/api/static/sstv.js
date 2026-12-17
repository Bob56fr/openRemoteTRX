// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Réception SSTV, lot SS1b (docs/sstv-cahier-des-charges.md § 5, § 10 ; docs/protocole.md § 30) : rubrique « SSTV »
// de la page. Rubrique ouverte = mode SSTV de cet opérateur (la station décode et pousse les lignes) ; fermée ou
// connexion perdue = sortie (l'image en cours est finie sur la station). Galerie de la station : voir, enregistrer,
// garder, effacer. RÉCEPTION SEULE : rien ici n'agit sur le poste ni n'émet. Calculs purs testés sous Node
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

  /* État de la réception (réponse de « set »). */
  function stateText(st) {
    if (!st) return "";
    const ch = Array.isArray(st.channels) ? st.channels : [];
    if (!ch.length) return I18N.t("sstv.state_none");
    const waiting = ch.filter((c) => c.state !== "actif").map((c) => c.source);
    const base = st.watch ? I18N.t("sstv.state_watch") : I18N.t("sstv.state_listening");
    return waiting.length ? base + " " + I18N.t("sstv.state_waiting", { sources: waiting.join(", ") }) : base;
  }

  // ---- affichage (navigateur) ----
  function mount(doc, client) {
    const $ = (id) => doc.getElementById(id);
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
    let on = false, live = null, images = [], armed = null, viewing = null;

    function offered() { return !!client.sstvOffered && !!client.connected; }

    async function setOn(want) {
      if (want === on) return;
      on = want;
      if (!client.sstvOffered) return;
      const res = await client.sstv("set", { on: want }).catch(() => null);
      if (!want) return;
      if (!res || !res.ok) { $("sstv-state").textContent = I18N.t("sstv.state_error"); on = false; return; }
      $("sstv-state").textContent = stateText(res.sstv);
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

    const sec = $("sec-sstv");
    sec.addEventListener("toggle", () => { setOn(sec.open && offered()); });
    $("sstv-refresh").addEventListener("click", () => refresh());
    $("sstv-view-close").addEventListener("click", () => { viewing = null; $("sstv-view-box").hidden = true; });

    function update(kind, msg) {
      if (kind === "reset") {                     // nouvelle connexion : la station a oublié le mode SSTV de ce client
        on = false; live = null; armed = null;
        sec.hidden = !client.sstvOffered;
        $("sstv-live-box").hidden = true;
        if (client.sstvOffered && sec.open) setOn(true);
        return;
      }
      if (kind !== "rx" || !msg || !on) return;
      if (msg.event === "start") start(msg);
      else if (msg.event === "rows") rows(msg);
      else if (msg.event === "end") end(msg);
    }
    return { update: update };
  }

  const api = { rowsRgba: rowsRgba, fileName: fileName, entryText: entryText, endText: endText, stateText: stateText,
                freqText: freqText, REASONS: REASONS, mount: mount };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.TrxSstv = api;
})(typeof window !== "undefined" ? window : globalThis);
