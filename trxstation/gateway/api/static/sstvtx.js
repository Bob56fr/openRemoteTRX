// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
//
// Émission SSTV dans la page (lot SS7, docs/sstv-cahier-des-charges.md § 23, docs/protocole.md § 30.1) : même
// déroulé et mêmes gardes que l'application (android logic/SstvTx.kt, app/SstvTxPanel.kt). Fenêtre du TOT réservé
// une fois au passage en mode SSTV ; mode choisi AVANT la photo (il fixe le cadre) ; photo du PC cadrée à la souris ;
// gabarit de la station posé par-dessus avec ses zones de texte ; aperçu à la taille réelle ; envoi à la station
// (n'émet rien) ; « Émettre l'image » = UNE prise d'émission normale vérifiée par la station ; STOP.
// Rien ici ne décide d'une émission : la station refuse ou accepte, l'état affiché est celui qu'elle renvoie.
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);
  // sstv.js lu à l'usage (dessin des zones) : l'ordre de chargement des scripts ne peut pas le casser
  const sstvLib = () => root.TrxSstv || (typeof require === "function" ? require("./sstv.js") : null);

  // Limites de la station (sstv_upload) : morceaux de 48 000 caractères base64, 12 au plus
  const CHUNK = 48000;
  const PARTS_MAX = 12;
  const PNG_MAX = CHUNK / 4 * 3 * PARTS_MAX;
  const ZOOM_MAX = 8;
  const PHOTO_MAX = 1600;               // plus grand côté gardé d'une photo : assez pour agrandir ×4 une image de 320
  const NAME = /^[a-z0-9_]{1,16}$/;

  /* Morceaux d'un PNG déjà en base64 ; null s'il est vide ou trop lourd. */
  function chunks(b64) {
    if (typeof b64 !== "string" || !b64 || b64.length > CHUNK * PARTS_MAX) return null;
    const out = [];
    for (let at = 0; at < b64.length; at += CHUNK) out.push(b64.slice(at, at + CHUNK));
    return out.length >= 1 && out.length <= PARTS_MAX ? out : null;
  }

  /* Un mode proposé à l'émission (champ `tx.modes`), validé ; null s'il est illisible. */
  function modeOf(o) {
    if (!o || typeof o !== "object" || typeof o.name !== "string" || !NAME.test(o.name)) return null;
    const w = Number(o.width), h = Number(o.height);
    if (!Number.isInteger(w) || !Number.isInteger(h) || w < 1 || h < 1 || w > 1024 || h > 1024) return null;
    return { name: o.name, label: String(o.label || o.name).slice(0, 24), seconds: Number(o.seconds) || 0,
             width: w, height: h, totS: Number.isFinite(Number(o.tot_s)) ? Math.round(Number(o.tot_s)) : 0,
             allowed: o.allowed === true, needsAck: o.needs_ack !== false };
  }

  /* Rectangle [gauche, haut, largeur, hauteur] de la photo recadrée AU CENTRE au format du mode : rien n'est
   * déformé, la plus grande zone possible est gardée (SstvTxs.centerCrop de l'application). */
  function centerCrop(srcW, srcH, dstW, dstH) {
    if (srcW <= 0 || srcH <= 0 || dstW <= 0 || dstH <= 0) return [0, 0, Math.max(srcW, 0), Math.max(srcH, 0)];
    if (srcW * dstH > srcH * dstW) {
      const w = Math.min(srcW, Math.max(1, Math.floor(srcH * dstW / dstH)));
      return [Math.floor((srcW - w) / 2), 0, w, srcH];
    }
    const h = Math.min(srcH, Math.max(1, Math.floor(srcW * dstH / dstW)));
    return [0, Math.floor((srcH - h) / 2), srcW, h];
  }

  const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

  /* Rectangle gardé pour un cadrage {zoom, cx, cy} (SstvCrops.rect) : la zone reste toujours DANS la photo. */
  function cropRect(srcW, srcH, dstW, dstH, c) {
    const base = centerCrop(srcW, srcH, dstW, dstH);
    const z = clamp(Number(c && c.zoom) || 1, 1, ZOOM_MAX);
    const w = clamp(Math.trunc(base[2] / z), 1, Math.max(1, srcW));
    const h = clamp(Math.trunc(base[3] / z), 1, Math.max(1, srcH));
    const cx = c && Number.isFinite(c.cx) ? c.cx : srcW / 2;
    const cy = c && Number.isFinite(c.cy) ? c.cy : srcH / 2;
    const left = clamp(Math.trunc(cx - w / 2), 0, Math.max(0, srcW - w));
    const top = clamp(Math.trunc(cy - h / 2), 0, Math.max(0, srcH - h));
    return [left, top, w, h];
  }

  /* Geste sur l'éditeur (SstvCrops.gesture) : déplacement en points de l'écran, agrandissement, cadre de boxW points
   * de large ; le centre revient dans la photo (jamais de bord vide). */
  function cropMove(srcW, srcH, dstW, dstH, c, panX, panY, zoomBy, boxW) {
    const before = cropRect(srcW, srcH, dstW, dstH, c);
    const k = boxW > 0 ? before[2] / boxW : 0;
    const moved = { zoom: clamp((Number(c && c.zoom) || 1) * (Number(zoomBy) || 1), 1, ZOOM_MAX),
                    cx: before[0] + before[2] / 2 - panX * k, cy: before[1] + before[3] / 2 - panY * k };
    const r = cropRect(srcW, srcH, dstW, dstH, moved);
    return { zoom: moved.zoom, cx: r[0] + r[2] / 2, cy: r[1] + r[3] / 2 };
  }

  /* Valeurs des champs des zones au moment de la composition, en UTC (SstvZones.values). */
  function values(callsign, to, rst, freqHz, modeLabel, locator, nowMs) {
    const d = new Date(Number.isFinite(nowMs) ? nowMs : Date.now());
    const two = (n) => String(n).padStart(2, "0");
    return { CALL: String(callsign || ""), TO: String(to || "").trim().toUpperCase(), RST: String(rst || "").trim(),
             DATE: d.getUTCFullYear() + "-" + two(d.getUTCMonth() + 1) + "-" + two(d.getUTCDate()),
             TIME: two(d.getUTCHours()) + ":" + two(d.getUTCMinutes()) + "Z",   // i18n-ok
             FREQ: Number.isFinite(freqHz) && freqHz > 0 ? (freqHz / 1e6).toFixed(3) : "",
             MODE: String(modeLabel || ""), LOC: String(locator || "") };
  }

  /* La zone utilise ce champ (pour ne montrer que les cases utiles : correspondant, report). */
  function uses(zones, field) { return (zones || []).some((z) => String(z.text || "").indexOf("{" + field + "}") >= 0); }

  function callOf(v) { return String(v || "").toUpperCase().replace(/[^A-Z0-9/]/g, "").slice(0, 16); }
  function rstOf(v) { return String(v || "").replace(/[^A-Za-z0-9+-]/g, "").slice(0, 8); }

  /* État de l'émission SSTV d'une page (SstvTxClient de l'application). Appelé par client.js. */
  class TxState {
    constructor() { this.offered = false; this.left(); this.endText = ""; this.endBad = false; }

    reset(offered) { this.offered = !!offered; this.left(); this.endText = ""; this.endBad = false; }

    /* Sortie du mode SSTV ou nouvelle connexion : la station a tout oublié (autorisation, image) ; nous aussi. */
    left() {
      this.modes = []; this.userTotS = 0; this.ceilingS = 0; this.neededS = 0; this.ack = false; this.ready = null;
      this.asked = false; this.callsign = ""; this.locator = ""; this.otherOwner = "";
      this.upMode = null; this.upChunks = []; this.sentParts = 0; this.upToken = (this.upToken || 0) + 1;
      this.preview = null; this.previewMode = null;
      this.starting = false; this.sendingLabel = ""; this.elapsedS = 0; this.seconds = 0; this.leftS = 0;
      this.notice = ""; this.noticeBad = false; this.reason = "";
    }

    get wantsBeats() { return this.starting || !!this.sendingLabel; }   // sstv_send en route ou image de cette page
    get isSending() { return this.starting || !!this.sendingLabel; }

    /* Champ `tx` d'une réponse de la station. */
    onStatus(tx, myId) {
      if (!tx || typeof tx !== "object") return;
      if (tx.enabled === false) { this.offered = false; return; }
      const i = (k) => (Number.isFinite(Number(tx[k])) ? Math.round(Number(tx[k])) : 0);
      this.modes = (Array.isArray(tx.modes) ? tx.modes : []).map(modeOf).filter((m) => m).slice(0, 16);
      this.userTotS = i("user_tot_s"); this.ceilingS = i("ceiling_s"); this.neededS = i("needed_s");
      if (typeof tx.callsign === "string") this.callsign = callOf(tx.callsign);
      if (typeof tx.locator === "string") this.locator = tx.locator.replace(/[^A-Za-z0-9]/g, "").slice(0, 6);
      this.ack = tx.ack === true;
      this.ready = typeof tx.image === "string" ? tx.image : null;
      const s = tx.sending && typeof tx.sending === "object" ? tx.sending : null;
      const owner = s && typeof s.owner === "string" ? s.owner : "";
      this.otherOwner = s && owner !== myId ? (owner.slice(0, 40) || "?") : "";
      if (!s && !this.starting) this.sendingLabel = "";
    }

    view() {
      if (!this.offered || (!this.modes.length && !this.userTotS)) return null;
      const usable = this.modes.filter((m) => m.allowed && (!m.needsAck || this.ack));
      const long = this.modes.filter((m) => m.allowed && m.needsAck && !this.ack);
      const longest = this.modes.filter((m) => m.allowed).reduce((a, m) => (!a || m.totS > a.totS ? m : a), null);
      const ackText = longest ? I18N.t("sstvtx.ack_question", { mode: longest.label, seconds: Math.round(longest.seconds),
                                                                tot: this.userTotS, needed: this.neededS }) : "";
      const pct = this.upMode && this.upChunks.length ? Math.round(100 * this.sentParts / this.upChunks.length) : null;
      return { modes: usable, longModes: long, userTotS: this.userTotS, ceilingS: this.ceilingS,
               askAck: this.neededS > 0 && !this.ack && !this.asked && long.length > 0, ackText: ackText, ack: this.ack,
               ready: this.ready, uploadPct: pct, preview: this.preview, previewMode: this.previewMode,
               starting: this.starting, sending: !!this.sendingLabel, sendingLabel: this.sendingLabel,
               elapsedS: this.elapsedS, seconds: this.seconds, leftS: this.leftS, otherOwner: this.otherOwner,
               notice: this.notice, noticeBad: this.noticeBad, endText: this.endText, endBad: this.endBad,
               callsign: this.callsign, locator: this.locator, modeRefused: this.reason === "sstv_mode" };
    }

    declineAck() { this.asked = true; }
    askAgain() { this.asked = false; }
    ackSent() { this.asked = true; this.notice = ""; }

    /* PNG composé (aperçu) et son base64 : morceaux à envoyer, ou null (trop lourd, avis montré). */
    prepare(mode, png, b64) {
      if (!this.offered || this.isSending) return null;
      const parts = chunks(b64);
      this.preview = png; this.previewMode = mode; this.ready = null; this.endText = ""; this.reason = "";
      this.upToken += 1;
      if (!parts) {
        this.upMode = null; this.upChunks = [];
        this.notice = I18N.t("sstvtx.too_big", { kb: Math.round((png ? png.length : 0) / 1000), max: Math.round(PNG_MAX / 1000) });
        this.noticeBad = true;
        return null;
      }
      this.upMode = mode; this.upChunks = parts; this.sentParts = 0; this.notice = "";
      return parts;
    }

    sendSent() { this.starting = true; this.notice = ""; this.endText = ""; this.reason = ""; }

    /* Réponse à une commande de l'émission SSTV (part = numéro du morceau de sstv_upload). */
    onResult(cmd, part, res, myId, refusal) {
      const ok = !!(res && res.ok);
      if (cmd === "sstv_send") this.starting = false;
      if (!ok) {
        if (cmd === "sstv_upload") { this.upMode = null; this.upChunks = []; }
        if (cmd === "sstv_tot_ack") this.asked = false;
        this.reason = (res && typeof res.reason === "string") ? res.reason : "";
        this.notice = refusal(res); this.noticeBad = true;
        return;
      }
      if (cmd === "sstv_upload" && this.upMode) {
        this.sentParts = part + 1;
        if (res.ready === true) {
          const m = this.modes.find((x) => x.name === this.upMode);
          this.notice = I18N.t("sstvtx.ready", { mode: m ? m.label : this.upMode }); this.noticeBad = false;
          this.upMode = null; this.upChunks = [];
        }
      }
      this.onStatus(res.tx, myId);
      if (cmd === "sstv_send" && res.tx && res.tx.sending && typeof res.tx.sending === "object") {
        this.sendingLabel = String(res.tx.sending.label || "").slice(0, 24) || "SSTV";   // i18n-ok
        this.seconds = Number(res.tx.sending.seconds) || 0;
      }
    }

    /* Commande restée sans réponse : envoi abandonné, « Émettre » débloqué, avis montré. */
    onTimeout(cmd) {
      if (cmd === "sstv_upload") {
        this.upMode = null; this.upChunks = []; this.notice = I18N.t("sstvtx.upload_no_response"); this.noticeBad = true;
      } else if (cmd === "sstv_send") {
        if (!this.sendingLabel) this.starting = false;
        this.notice = I18N.t("sstvtx.send_no_response"); this.noticeBad = true;
      }
    }

    /* Message `sstv_tx` (au seul propriétaire de l'image) ; cut(code) = texte d'une coupure. */
    onMessage(msg, cut) {
      if (!msg || typeof msg !== "object") return;
      const s = (k) => (typeof msg[k] === "string" ? msg[k] : "");
      const d = (k) => Number(msg[k]) || 0;
      if (msg.event === "start") {
        this.starting = false; this.sendingLabel = s("label").slice(0, 24) || s("mode"); this.seconds = d("seconds");
        this.elapsedS = 0; this.leftS = this.seconds; this.endText = "";
      } else if (msg.event === "progress") {
        if (!this.sendingLabel) this.sendingLabel = s("mode") || "SSTV";   // i18n-ok
        this.elapsedS = d("elapsed_s"); this.seconds = d("seconds"); this.leftS = d("left_s");
      } else if (msg.event === "alert") {
        this.notice = s("alert").slice(0, 300); this.noticeBad = true;
      } else if (msg.event === "end") {
        const label = this.sendingLabel || s("mode");
        const sent = s("status") === "sent";
        this.endText = sent ? I18N.t("sstvtx.end_sent", { mode: label })
                            : I18N.t("sstvtx.end_cut", { mode: label, reason: (cut && cut(s("reason"))) || s("reason") });
        this.endBad = !sent && s("reason") !== "sstv_stop";
        this.starting = false; this.sendingLabel = ""; this.elapsedS = 0; this.leftS = 0;
      }
    }
  }

  // ---- affichage (navigateur) ----
  function mount(doc, client) {
    const $ = (id) => doc.getElementById(id);
    const box = $("sstv-tx");
    if (!box) return null;
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
    const add = (parent, ...kids) => { for (const k of kids) parent.appendChild(k); };
    const note = (cls) => el("p", "note" + (cls ? " " + cls : ""));   // i18n-ok (classes CSS)

    // composition locale (rien n'est envoyé avant « Utiliser cette image »)
    let modeName = "", photo = null, crop = { zoom: 1, cx: NaN, cy: NaN }, tplId = "", toCall = "", rst = "595";
    let reading = false, readFailed = false, composing = false;
    let templates = null, tplLoading = false;
    const tplBmp = {};
    let previewSrc = null, previewBmp = null;

    const title = el("p", "sstvtx-title", I18N.t("sstvtab.tx_title"));
    const other = note("warn");
    const banner = el("p", "sstvtx-banner");
    const bar = el("div", "sstvtx-bar"); const barFill = el("div", "sstvtx-bar-fill"); bar.appendChild(barFill);
    const stop = el("button", "sstvtx-stop", I18N.t("sstvtab.tx_stop"));
    const noMode = note("warn");
    const modeLabel = note(""); modeLabel.textContent = I18N.t("sstvtab.tx_mode");
    const modes = el("div", "row sstvtx-chips");   // i18n-ok (classes CSS)
    const ackBox = el("div", "sstvtx-ack");
    const ackTitle = el("p", "sstvtx-ack-title", I18N.t("sstvtab.tx_ack_title"));
    const ackText = note("");
    const ackYes = el("button", "chip", I18N.t("sstvtab.tx_ack_yes"));
    const ackNo = el("button", "chip", I18N.t("sstvtab.tx_ack_no"));
    const ackRow = el("div", "row"); add(ackRow, ackYes, ackNo);
    add(ackBox, ackTitle, ackText, ackRow);
    const ackAgain = el("button", "chip", I18N.t("sstvtab.tx_ack_again"));
    const file = el("input", ""); file.type = "file"; file.accept = "image/*"; file.hidden = true;   // i18n-ok
    const pick = el("button", "chip", I18N.t("sstvtab.tx_pick"));
    const pickRow = el("div", "row"); add(pickRow, pick, file);
    const editor = el("canvas", "sstvtx-editor");
    const cropHint = note(""); cropHint.textContent = I18N.t("sstvtx.page_crop_hint");
    const zoomRow = el("label", "row sstvtx-zoom");   // i18n-ok (classes CSS)
    const zoom = el("input", ""); zoom.type = "range"; zoom.min = "1"; zoom.max = String(ZOOM_MAX); zoom.step = "0.1"; zoom.value = "1";
    add(zoomRow, el("span", "note", I18N.t("sstvtx.page_zoom")), zoom);
    const tplLabel = note(""); tplLabel.textContent = I18N.t("sstvtab.tx_template");
    const tplChips = el("div", "row sstvtx-chips");   // i18n-ok (classes CSS)
    const tplWait = note(""); tplWait.textContent = I18N.t("sstvtab.tx_template_loading");
    const tplNone = note("");
    const zonesNote = note(""); zonesNote.textContent = I18N.t("sstvtab.tx_zones");
    const toIn = el("input", ""); toIn.type = "text"; toIn.maxLength = 16; toIn.placeholder = I18N.t("sstvtab.tx_to"); toIn.title = I18N.t("sstvtab.tx_to");
    const rstIn = el("input", ""); rstIn.type = "text"; rstIn.maxLength = 8; rstIn.value = rst; rstIn.placeholder = I18N.t("sstvtab.tx_rst"); rstIn.title = I18N.t("sstvtab.tx_rst");
    const zonesRow = el("div", "row"); add(zonesRow, toIn, rstIn);
    const noCall = note("warn"); noCall.textContent = I18N.t("sstvtab.tx_no_call");
    const use = el("button", "chip", I18N.t("sstvtab.tx_use"));
    const readingNote = note(""); readingNote.textContent = I18N.t("sstvtab.tx_reading");
    const failedNote = note("warn"); failedNote.textContent = I18N.t("sstvtab.tx_read_failed");
    const preview = el("canvas", "sstvtx-preview"); preview.title = I18N.t("sstvtab.tx_preview");
    const uploading = note("");
    const send = el("button", "sstvtx-send");
    const modeSwitch = el("button", "chip");
    const noticeP = note("");
    const endP = el("p", "sstvtx-end");
    const hint = note(""); hint.textContent = I18N.t("sstvtab.tx_hint");
    const power = note(""); power.textContent = I18N.t("sstvtab.tx_power");
    const reserved = note("");
    const editBox = el("div", "sstvtx-edit");
    add(editBox, editor, cropHint, zoomRow, tplLabel, tplChips, tplWait, tplNone, zonesNote, zonesRow, noCall, use);
    const previewBox = el("div", "sstvtx-preview-box");
    add(previewBox, preview, uploading, send);
    add(box, title, other, banner, bar, stop, noMode, modeLabel, modes, ackBox, ackAgain, pickRow, editBox,
               readingNote, failedNote, previewBox, modeSwitch, noticeP, endP, hint, power, reserved);

    const show = (n, on) => { n.hidden = !on; };

    function current(v) { return v.modes.find((m) => m.name === modeName) || v.modes[0] || null; }
    function fitting(mode) { return mode && templates ? templates.filter((t) => t.width === mode.width && t.height === mode.height) : []; }
    function template(mode) { return fitting(mode).find((t) => t.id === tplId) || null; }
    function freqHz() { const r = client.state && client.state.rig; return r && Number.isFinite(r.frequency_hz) ? r.frequency_hz : null; }
    function zoneValues(v, mode) { return values(v.callsign, toCall, rst, freqHz(), mode ? mode.label : "", v.locator, Date.now()); }

    async function loadTemplates() {
      if (templates || tplLoading || !client.sstvTxOffered) return;
      tplLoading = true;
      const res = await client.sstv("templates").catch(() => null);
      tplLoading = false;
      templates = res && res.ok && Array.isArray(res.templates) ? res.templates.slice(0, 200) : [];
      render();
    }

    async function loadTemplate(t) {
      if (tplBmp[t.id] || typeof root.createImageBitmap !== "function") return;
      const bytes = await client.sstvTemplate(t.id).catch(() => null);
      if (!bytes) { client.ui.log(I18N.t("sstvtx.template_gone"), "warn"); templates = null; tplId = ""; render(); return; }
      tplBmp[t.id] = await root.createImageBitmap(new Blob([bytes], { type: "image/png" }));   // i18n-ok
      render();
    }

    /* Photo + gabarit + zones à la taille du mode, sur un canevas (éditeur ou image à envoyer). */
    function draw(ctx, mode, v) {
      const w = mode.width, h = mode.height;
      ctx.fillStyle = "#000"; ctx.fillRect(0, 0, w, h);   // i18n-ok
      if (photo) {
        const r = cropRect(photo.width, photo.height, w, h, crop);
        ctx.imageSmoothingEnabled = true; ctx.imageSmoothingQuality = "high";   // i18n-ok
        ctx.drawImage(photo, r[0], r[1], r[2], r[3], 0, 0, w, h);
      }
      const t = template(mode);
      if (t && tplBmp[t.id]) {
        ctx.drawImage(tplBmp[t.id], 0, 0, w, h);
        sstvLib().drawZones(ctx, Array.isArray(t.zones) ? t.zones : [], zoneValues(v, mode));
      }
    }

    function drawEditor(v, mode) {
      if (editor.width !== mode.width) editor.width = mode.width;
      if (editor.height !== mode.height) editor.height = mode.height;
      draw(editor.getContext("2d"), mode, v);
    }

    async function loadPhoto(f) {
      if (!f || typeof root.createImageBitmap !== "function") return;
      reading = true; readFailed = false; render();
      try {
        let bmp = await root.createImageBitmap(f);
        const big = Math.max(bmp.width, bmp.height);
        if (big > PHOTO_MAX) {
          const k = PHOTO_MAX / big;
          bmp = await root.createImageBitmap(bmp, { resizeWidth: Math.max(1, Math.round(bmp.width * k)),
                                                    resizeHeight: Math.max(1, Math.round(bmp.height * k)), resizeQuality: "high" });   // i18n-ok
        }
        photo = bmp; crop = { zoom: 1, cx: NaN, cy: NaN }; zoom.value = "1";
      } catch (e) { readFailed = true; }
      reading = false;
      render();
    }

    async function compose(v, mode) {
      composing = true; render();
      const canvas = doc.createElement("canvas");
      canvas.width = mode.width; canvas.height = mode.height;
      draw(canvas.getContext("2d"), mode, v);
      const blob = await new Promise((ok) => canvas.toBlob(ok, "image/png"));   // i18n-ok (seul format accepté)
      composing = false;
      if (!blob) { readFailed = true; render(); return; }
      const bytes = new Uint8Array(await blob.arrayBuffer());
      client.sstvTxPrepare(mode.name, bytes).catch(() => {});
      render();
    }

    async function drawPreview(png) {
      previewSrc = png; previewBmp = null;
      if (!png || typeof root.createImageBitmap !== "function") return;
      const bmp = await root.createImageBitmap(new Blob([png], { type: "image/png" })).catch(() => null);   // i18n-ok
      if (previewSrc !== png || !bmp) return;
      previewBmp = bmp;
      preview.width = bmp.width; preview.height = bmp.height;
      preview.style.width = bmp.width + "px";          // taille RÉELLE : un texte fin illisible ici le sera chez le correspondant
      preview.getContext("2d").drawImage(bmp, 0, 0);
      render();
    }

    function render() {
      const v = client.sstvTxOffered ? client.sstvTxView() : null;
      box.hidden = !v;
      if (!v) { previewSrc = null; previewBmp = null; return; }
      if (!templates) loadTemplates();
      const mode = current(v);
      if (mode && mode.name !== modeName) modeName = mode.name;
      const busy = reading || composing || v.uploadPct !== null;
      const tx = v.sending || v.starting;
      other.textContent = v.otherOwner ? I18N.t("sstvtab.tx_other", { owner: v.otherOwner }) : "";
      show(other, !!v.otherOwner);
      banner.textContent = v.sending ? I18N.t("sstvtab.tx_sending", { mode: v.sendingLabel, left: Math.round(v.leftS) })
                                     : I18N.t("sstvtab.tx_starting");
      show(banner, tx); show(stop, tx);
      show(bar, v.sending && v.seconds > 0);
      barFill.style.width = (v.seconds > 0 ? clamp(100 * v.elapsedS / v.seconds, 0, 100) : 0) + "%";
      noMode.textContent = I18N.t("sstvtab.tx_no_mode", { tot: v.userTotS, ceiling: v.ceilingS });
      show(noMode, !tx && !v.modes.length);
      const composeOn = !tx && v.modes.length > 0;
      show(modeLabel, composeOn); show(modes, composeOn); show(pickRow, composeOn);
      modes.textContent = "";
      for (const m of v.modes) {
        const c = el("button", "chip" + (mode && m.name === mode.name ? " on" : ""),
                     I18N.t("sstvtab.tx_mode_chip", { mode: m.label, seconds: Math.round(m.seconds) }));
        c.disabled = busy;
        c.setAttribute("aria-pressed", mode && m.name === mode.name ? "true" : "false");
        c.addEventListener("click", () => { modeName = m.name; tplId = ""; render(); });
        modes.appendChild(c);
      }
      pick.disabled = !client.connected || !mode || busy;
      ackText.textContent = v.ackText;
      show(ackBox, v.askAck && !tx);
      show(ackAgain, v.longModes.length > 0 && !tx && !v.askAck);
      const editing = composeOn && !!photo && !!mode;
      show(editBox, editing);
      if (editing) {
        const fit = fitting(mode), t = template(mode), zones = t && Array.isArray(t.zones) ? t.zones : [];
        tplChips.textContent = "";
        const none = el("button", "chip" + (!t ? " on" : ""), I18N.t("sstvtab.tx_no_template"));
        none.disabled = busy;
        none.addEventListener("click", () => { tplId = ""; render(); });
        tplChips.appendChild(none);
        for (const x of fit) {
          const c = el("button", "chip" + (t && x.id === t.id ? " on" : ""), String(x.name || x.id).slice(0, 40));
          c.disabled = busy;
          c.addEventListener("click", () => { tplId = x.id; loadTemplate(x); render(); });
          tplChips.appendChild(c);
        }
        show(tplWait, !!t && !tplBmp[t.id]);
        tplNone.textContent = I18N.t("sstvtab.tx_template_none", { width: mode.width, height: mode.height });
        show(tplNone, templates !== null && !fit.length);
        show(zonesNote, zones.length > 0); show(zonesRow, zones.length > 0);
        show(toIn, uses(zones, "TO")); show(rstIn, uses(zones, "RST"));
        toIn.disabled = busy; rstIn.disabled = busy;
        show(noCall, uses(zones, "CALL") && !v.callsign);
        use.disabled = !client.connected || busy || (!!t && !tplBmp[t.id]);
        zoom.disabled = busy;
        drawEditor(v, mode);
      }
      show(readingNote, reading); show(failedNote, readFailed);
      const png = v.preview;
      if (png !== previewSrc) drawPreview(png);
      const showPreview = !!png && !!mode && v.previewMode === mode.name && !!previewBmp;
      show(previewBox, showPreview);
      uploading.textContent = v.uploadPct !== null ? I18N.t("sstvtab.tx_uploading", { pct: v.uploadPct }) : "";
      show(uploading, v.uploadPct !== null);
      if (mode) send.textContent = I18N.t("sstvtab.tx_send", { mode: mode.label, seconds: Math.round(mode.seconds) });
      show(send, showPreview && !tx);
      send.disabled = !client.connected || !mode || v.ready !== mode.name || !!v.otherOwner;
      const dig = client.digitalRigMode ? client.digitalRigMode() : "";
      modeSwitch.textContent = I18N.t("sstvtx.page_mode_switch", { mode: dig });
      show(modeSwitch, v.modeRefused && !!dig && !tx);
      noticeP.textContent = v.notice; noticeP.className = "note" + (v.noticeBad ? " warn" : " ok-text");   // i18n-ok (classes CSS)
      show(noticeP, !!v.notice);
      endP.textContent = v.endText; endP.className = "sstvtx-end " + (v.endBad ? "warn" : "ok-text");   // i18n-ok (classes CSS)
      show(endP, !!v.endText);
      reserved.textContent = I18N.t("sstvtab.tx_tot_reserved", { tot: v.userTotS, ceiling: v.ceilingS });
      show(reserved, v.ack);
    }

    // ---- gestes de l'éditeur : glisser pour déplacer, molette ou curseur pour agrandir
    let drag = null;
    editor.addEventListener("pointerdown", (e) => {
      if (!photo) return;
      drag = { x: e.clientX, y: e.clientY };
      if (editor.setPointerCapture) { try { editor.setPointerCapture(e.pointerId); } catch (err) { /* sans capture */ } }
    });
    const move = (dx, dy, by) => {
      const v = client.sstvTxView ? client.sstvTxView() : null;
      const mode = v && current(v);
      if (!photo || !mode) return;
      const boxW = editor.getBoundingClientRect ? editor.getBoundingClientRect().width : mode.width;
      crop = cropMove(photo.width, photo.height, mode.width, mode.height, crop, dx, dy, by, boxW);
      zoom.value = String(crop.zoom);
      drawEditor(v, mode);
    };
    editor.addEventListener("pointermove", (e) => {
      if (!drag) return;
      const dx = e.clientX - drag.x, dy = e.clientY - drag.y;
      drag = { x: e.clientX, y: e.clientY };
      move(dx, dy, 1);
    });
    const endDrag = () => { drag = null; };
    editor.addEventListener("pointerup", endDrag);
    editor.addEventListener("pointercancel", endDrag);
    editor.addEventListener("wheel", (e) => {
      if (!photo) return;
      e.preventDefault();
      move(0, 0, e.deltaY < 0 ? 1.1 : 1 / 1.1);
    }, { passive: false });
    zoom.addEventListener("input", () => {
      const want = clamp(Number(zoom.value) || 1, 1, ZOOM_MAX);
      move(0, 0, want / (Number(crop.zoom) || 1));
    });

    pick.addEventListener("click", () => { file.value = ""; file.click(); });
    file.addEventListener("change", () => { const f = file.files && file.files[0]; if (f) loadPhoto(f); });
    toIn.addEventListener("input", () => { toCall = callOf(toIn.value); if (toIn.value !== toCall) toIn.value = toCall; render(); });
    rstIn.addEventListener("input", () => { rst = rstOf(rstIn.value); if (rstIn.value !== rst) rstIn.value = rst; render(); });
    use.addEventListener("click", () => {
      const v = client.sstvTxView();
      const mode = v && current(v);
      if (v && mode && photo) compose(v, mode);
    });
    ackYes.addEventListener("click", () => client.sstvTxAck().catch(() => {}));
    ackNo.addEventListener("click", () => client.sstvTxDecline());
    ackAgain.addEventListener("click", () => client.sstvTxAskAgain());
    send.addEventListener("click", () => {
      const v = client.sstvTxView();
      const mode = v && current(v);
      if (mode) client.sstvTxSend(mode.name).catch(() => {});
    });
    stop.addEventListener("click", () => client.sstvTxStop().catch(() => {}));   // STOP toujours visible pendant l'image
    modeSwitch.addEventListener("click", () => {                     // commande de mode ORDINAIRE de l'opérateur
      const dig = client.digitalRigMode ? client.digitalRigMode() : "";
      if (dig) client.setMode(dig, 0).then(() => client.sstvTxClearReason()).catch(() => {});
    });

    function reset() {
      photo = null; tplId = ""; templates = null; previewSrc = null; previewBmp = null;
      reading = false; readFailed = false; composing = false;
      for (const k of Object.keys(tplBmp)) delete tplBmp[k];
      render();
    }

    return { render: render, reset: reset };
  }

  const api = { CHUNK: CHUNK, PARTS_MAX: PARTS_MAX, PNG_MAX: PNG_MAX, ZOOM_MAX: ZOOM_MAX, chunks: chunks, modeOf: modeOf,
                centerCrop: centerCrop, cropRect: cropRect, cropMove: cropMove, values: values, uses: uses,
                callOf: callOf, rstOf: rstOf, TxState: TxState, mount: mount };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.TrxSstvTx = api;
})(typeof window !== "undefined" ? window : globalThis);
