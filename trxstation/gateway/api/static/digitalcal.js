// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Étalonnage de l'émission numérique dans la page, lot N4a (docs/numerique-etalonnage-cahier-des-charges.md § 5, § 6,
// § 8, § 23 ; docs/protocole.md § 32). La STATION fait tout (puissance à 50 %, tonalité par paliers, mesures, remise
// en état) ; la page demande l'autorisation, envoie `digital_calibrate`, montre la courbe et le résultat, contrôle les
// réglages (`digital_check`, lecture seule) et propose « Mettre USB MOD Level à 50 % » (`digital_mod_level_set`).
// L'étalonnage est une émission de CETTE page : « Émission autorisée » exigée, battements, STOP toujours visible
// (commandes envoyées par client.js). Même logique que l'application (android/logic/.../DigitalCal.kt) ; calculs
// purs testés sous Node (tests/js/digitalcal_test.js).
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);
  const RUNNING = ["sending", "preparing", "ramp", "restoring"];
  const FINISHED = ["done", "cut", "failed"];
  const FIRST_DBFS = -30, LAST_DBFS = -1;
  const REASONS = ["cut", "cal_unreadable", "cal_no_power", "cal_incoherent", "cal_no_knee", "cal_too_strong",
                   "cal_settings_unknown", "cal_power_unknown", "cal_power_not_restored", "digital_cal_failed",
                   "digital_cal_storage"];

  const str = (o, k) => (o && typeof o[k] === "string" ? o[k] : "");
  const num = (o, k) => (o && Number.isFinite(o[k]) ? o[k] : null);

  function running(p) { return !!p && RUNNING.includes(p.state); }
  function finished(p) { return !!p && FINISHED.includes(p.state); }

  function db(v) { return Number.isFinite(v) ? String(Math.round(v)) : "?"; }

  /* Réglages qui diffèrent (`changed` de `digital_check` ou de l'état). */
  function changed(list) {
    return (Array.isArray(list) ? list : []).filter((c) => c && typeof c === "object")
      .map((c) => ({ role: str(c, "role"), label: str(c, "label"), value: str(c, "value"), expected: str(c, "expected"), kind: str(c, "kind") }));
  }

  /* État de la station (`hello.digital.calibration`, `calibration` des messages) ; null si absent. */
  function calState(raw) {
    if (!raw || typeof raw !== "object") return null;
    return { state: str(raw, "state") || "none", running: str(raw, "running") || null, levelDbfs: num(raw, "level_dbfs"),
             kneeDbfs: num(raw, "knee_dbfs"), date: str(raw, "date") || null, advice: str(raw, "advice"),
             powerPct: num(raw, "power_pct"), trimDb: num(raw, "trim_db"), changed: changed(raw.changed) };
  }

  /* Progression (message `digital_calibration`). */
  function progress(raw) {
    const steps = (Array.isArray(raw && raw.steps) ? raw.steps : []).filter((s) => s && Number.isFinite(s.dbfs))
      .map((s) => ({ dbfs: s.dbfs, po: Number.isFinite(s.po) ? s.po : null, alc: Number.isFinite(s.alc) ? s.alc : null }));
    const result = raw && raw.result && typeof raw.result === "object" ? raw.result : null;
    const mod = raw && raw.mod_level && typeof raw.mod_level === "object" ? raw.mod_level : null;
    return { state: str(raw, "state"), steps: steps, powerPct: num(raw, "power_pct") === null ? 50 : raw.power_pct,
             maxPowerW: num(raw, "max_power_w") || 0, reason: str(raw, "reason"), detail: str(raw, "detail"),
             ok: !!(result && result.ok === true), levelDbfs: num(result, "level_dbfs"), kneeDbfs: num(result, "knee_dbfs"),
             advice: str(result, "advice"), modLevelLabel: str(mod, "label"), modLevelPct: num(mod, "pct"),
             modLevelPath: str(raw, "mod_level_path"), modLevelAdvised: num(raw, "mod_level_advised"),
             calibration: calState(raw && raw.calibration) };
  }

  /* Résultat de `digital_check` (réponse acceptée ou refusée). */
  function check(res, atMs) {
    return { checking: false, ok: !!(res && res.ok), reason: str(res, "reason"), detail: str(res, "detail"),
             changed: changed(res && res.changed), levelDbfs: num(res, "level_dbfs"), trimDb: num(res, "trim_db"),
             warnings: (Array.isArray(res && res.warnings) ? res.warnings : []).filter((w) => typeof w === "string").map((w) => w.slice(0, 300)),
             atMs: atMs || 0 };
  }

  /* Réponse à `digital_mod_level_set`. */
  function modLevelSet(res) {
    return { sending: false, ok: !!(res && res.ok), beforePct: num(res, "before_pct"), afterPct: num(res, "after_pct"),
             changed: !!(res && res.changed === true),
             recalibrate: !!(res && res.calibration && res.calibration.state === "none"),
             reason: str(res, "reason"), detail: str(res, "detail") };
  }

  function dateText(d) { return String(d || "?").slice(0, 16).replace("T", " "); }

  /* Ligne d'état : « étalonnée le … », « à faire », « en cours par … ». */
  function statusText(s) {
    if (!s) return "";
    if (s.running) return I18N.t("digitalcal.status_running", { account: s.running });
    if (s.state === "recalibrate") return I18N.t("digitalcal.status_recalibrate", { date: dateText(s.date) });
    if (s.state === "ok") return I18N.t("digitalcal.status_ok", { date: dateText(s.date), level: db(s.levelDbfs) });
    return I18N.t("digitalcal.status_none");
  }

  function changedText(c) { return I18N.t("digitalcal.changed_line", { label: c.label, value: c.value, expected: c.expected }); }

  /* Ligne du contrôle ; `refusal(code, detail)` : texte d'un refus de la station. */
  function checkText(c, refusal) {
    if (!c) return "";
    if (c.checking) return I18N.t("digitalcal.checking");
    if (c.ok && (c.trimDb || 0) < 0) return I18N.t("digitalcal.check_ok_trim", { level: db(c.levelDbfs), trim: db(-(c.trimDb || 0)) });
    if (c.ok) return I18N.t("digitalcal.check_ok", { level: db(c.levelDbfs) });
    if (c.reason === "digital_settings_changed") return I18N.t("digitalcal.check_changed");
    if (c.reason === "digital_recalibrate") return I18N.t("digitalcal.check_recalibrate");
    if (c.reason === "digital_uncalibrated") return I18N.t("digitalcal.check_uncalibrated");
    if (c.reason === "digital_settings_unknown") return I18N.t("digitalcal.check_unknown", { detail: c.detail });
    return refusal(c.reason, c.detail);
  }

  function checkedAtText(c) {
    if (!c || c.checking || !(c.atMs > 0)) return "";
    const d = new Date(c.atMs);
    const two = (n) => String(n).padStart(2, "0");
    return I18N.t("digitalcal.checked_at", { time: two(d.getHours()) + ":" + two(d.getMinutes()) + ":" + two(d.getSeconds()) });   // i18n-ok
  }

  /* Réglage illisible : la page propose d'envoyer un rapport au développeur (QN5). */
  function reportWanted(c) { return !!c && c.reason === "digital_settings_unknown"; }
  function reportDescription(c) { return I18N.t("digitalcal.report_description", { detail: c.detail || c.reason }); }

  function powerText(pct, maxW) {
    return maxW > 0 ? I18N.t("digitalcal.power_w", { pct: pct, w: Math.round(maxW * pct / 100) })
      : I18N.t("digitalcal.power_pct", { pct: pct });
  }

  function reasonText(p, refusal) {
    if (p.reason === "cal_settings_unknown") return I18N.t("digitalcal.reason_cal_settings_unknown", { detail: p.detail });
    if (REASONS.includes(p.reason)) return I18N.t("digitalcal.reason_" + p.reason);
    return refusal(p.reason, p.detail);
  }

  function stateText(p, refusal) {
    if (p.state === "sending" || p.state === "preparing") return I18N.t("digitalcal.preparing");
    if (p.state === "ramp") return I18N.t("digitalcal.ramp", { level: db(p.steps.length ? p.steps[p.steps.length - 1].dbfs : null) });
    if (p.state === "restoring") return I18N.t("digitalcal.restoring");
    if (p.state === "done") return I18N.t("digitalcal.done", { level: db(p.levelDbfs), knee: db(p.kneeDbfs) });
    return reasonText(p, refusal);
  }

  /* Avis sur le niveau d'entrée du poste (QN1) ; vide sans avis. */
  function adviceText(p) {
    const fields = { label: p.modLevelLabel || "USB MOD Level", path: p.modLevelPath || "-",   // i18n-ok (nom du menu du poste)
                     advised: p.modLevelAdvised === null ? 50 : p.modLevelAdvised };
    if (p.advice === "mod_level_high") return I18N.t("digitalcal.advice_high", fields);
    if (p.advice === "mod_level_low") return I18N.t("digitalcal.advice_low", fields);
    return "";
  }

  function modLevelText(p) {
    return p.modLevelPct === null ? "" : I18N.t("digitalcal.mod_level", { label: p.modLevelLabel, pct: p.modLevelPct });
  }

  /* « Mettre … à 50 % » offert : écriture prouvée, et avis de l'étalonnage ou niveau du poste en écart au contrôle. */
  function offerModLevel(info, offered, cal, p, c) {
    if (!info || info.writable !== true || !offered) return false;
    const advice = (p && p.advice) || (cal && cal.advice) || "";
    const role = (list) => (list || []).some((x) => x.role === "mod_level");
    return advice.startsWith("mod_level_") || role(c && c.changed) || role(cal && cal.changed);
  }

  function modLevelButton(info) { return I18N.t("digitalcal.mod_set_button", { label: info.label, pct: info.advised_pct }); }
  function modLevelAsk(info) { return I18N.t("digitalcal.mod_set_ask", { label: info.label, pct: info.advised_pct }); }

  function modLevelSetText(r, label, refusal) {
    if (r.sending) return I18N.t("digitalcal.mod_set_sending", { label: label });
    if (r.ok && r.changed) {
      return I18N.t("digitalcal.mod_set_done", { label: label, before: r.beforePct === null ? "?" : r.beforePct, after: r.afterPct === null ? "?" : r.afterPct })
        + (r.recalibrate ? " " + I18N.t("digitalcal.mod_set_recal") : "");
    }
    if (r.ok) return I18N.t("digitalcal.mod_set_same", { label: label, after: r.afterPct === null ? "?" : r.afterPct });
    return refusal(r.reason, r.detail);
  }

  /* Barre d'un palier : hauteur de la puissance (0 à 100 %) et de l'ALC (null = pas de point). */
  function bars(p) {
    const n = LAST_DBFS - FIRST_DBFS + 1;
    return p.steps.map((s) => ({ index: Math.max(0, Math.min(n - 1, Math.round(s.dbfs - FIRST_DBFS))),
                                 po: Math.round(Math.max(0, Math.min(1, s.po || 0)) * 100),
                                 alc: s.alc !== null && s.alc > 0 ? Math.round(Math.max(0, Math.min(1, s.alc)) * 100) : null }));
  }

  /* Panneau « Émission numérique » : `opts.report(texte)` ouvre « Signaler un problème » prérempli ; `opts.visible()`
     dit si la rubrique est affichée (contrôle automatique seulement alors). */
  function mount(doc, client, opts) {
    const $ = (id) => doc.getElementById(id);
    const el = (tag, cls, text) => { const n = doc.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
    const refusal = (code, detail) => client.refusalText(code, detail);
    let nodes = null, asking = false, askingMod = false, checkKey = "";

    function build(box) {
      const n = {};
      const add = (parent, key, tag, cls, text) => { const x = el(tag, cls, text); parent.appendChild(x); n[key] = x; return x; };
      const click = (node, fn) => { node.type = "button"; node.addEventListener("click", fn); return node; };   // i18n-ok
      const head = add(box, "head", "div", "dcal-head");
      const left = add(head, "left", "div", "dcal-left");
      add(left, "title", "strong", "", I18N.t("digitalcal.title"));
      add(left, "status", "p", "note");
      click(add(head, "calibrate", "button", "chip", I18N.t("digitalcal.button")), () => { asking = true; askingMod = false; render(); });
      add(box, "armFirst", "p", "note", I18N.t("digitalcal.page_arm_first"));
      // autorisation, demandée à chaque fois
      const ask = add(box, "ask", "div", "dcal-ask");
      add(ask, "askTitle", "strong", "", I18N.t("digitalcal.ask_title"));
      add(ask, "askFreq", "p", "note");
      add(ask, "askPower", "p", "note");
      add(ask, "askDuration", "p", "note", I18N.t("digitalcal.ask_duration"));
      add(ask, "askLoad", "p", "dcal-load", I18N.t("digitalcal.ask_load"));
      add(ask, "askStop", "p", "note", I18N.t("digitalcal.ask_stop"));
      const askRow = add(ask, "askRow", "div", "row");
      click(add(askRow, "go", "button", "dcal-go", I18N.t("digitalcal.ask_go")), () => { asking = false; client.digitalCalibrate(); render(); });
      click(add(askRow, "cancel", "button", "chip", I18N.t("common.cancel")), () => { asking = false; render(); });
      // contrôle des réglages
      const chk = add(box, "check", "div", "dcal-check");
      add(chk, "checkText", "p", "note");
      add(chk, "changed", "ul", "dcal-lines");
      add(chk, "checkedAt", "p", "note");
      const chkRow = add(chk, "checkRow", "div", "row");
      click(add(chkRow, "again", "button", "chip", I18N.t("digitalcal.check_again")), () => { client.digitalCheck(); render(); });
      click(add(chkRow, "report", "button", "chip", I18N.t("digitalcal.report")), () => {
        const c = client.digitalCheckResult;
        if (c && opts && opts.report) opts.report(reportDescription(c));
      });
      // progression de l'étalonnage
      const prog = add(box, "prog", "div", "dcal-prog");
      add(prog, "stateText", "p", "dcal-state");
      add(prog, "chart", "div", "dcal-chart");
      add(prog, "legend", "p", "note", I18N.t("digitalcal.legend"));
      // STOP toujours visible pendant l'essai : coupure immédiate par la station (commande stop ordinaire)
      click(add(prog, "stop", "button", "dcal-stop", I18N.t("digitalcal.stop")), () => { client.stop().catch(() => {}); });
      add(prog, "modText", "p", "note");
      add(prog, "advice", "p", "warn-text");
      click(add(prog, "close", "button", "chip", I18N.t("common.close")), () => { client.digitalCalDismiss(); render(); });
      // « Mettre USB MOD Level à 50 % » : seulement si le niveau est en cause, après confirmation
      click(add(box, "mod", "button", "chip"), () => { askingMod = true; asking = false; render(); });
      const askMod = add(box, "askMod", "div", "dcal-ask");
      add(askMod, "askModText", "p", "note");
      const modRow = add(askMod, "modRow", "div", "row");
      click(add(modRow, "modGo", "button", "chip", I18N.t("digitalcal.mod_set_go")), () => { askingMod = false; client.digitalModLevelSet(); render(); });
      click(add(modRow, "modCancel", "button", "chip", I18N.t("common.cancel")), () => { askingMod = false; render(); });
      add(box, "modResult", "p", "note");
      return n;
    }

    const show = (node, on) => { node.hidden = !on; };

    function chart(box, p) {
      const key = p.steps.map((s) => s.dbfs + ":" + s.po + ":" + s.alc).join("|");
      if (box.getAttribute("data-key") === key) return;
      box.setAttribute("data-key", key);
      box.textContent = "";
      const n = LAST_DBFS - FIRST_DBFS + 1;
      for (const b of bars(p)) {
        const col = el("div", "dcal-bar");
        col.style.left = (b.index * 100 / n).toFixed(2) + "%";
        col.style.width = (100 / n).toFixed(2) + "%";
        const po = el("div", "dcal-po");
        po.style.height = b.po + "%";
        col.appendChild(po);
        if (b.alc !== null) { const dot = el("div", "dcal-alc"); dot.style.bottom = b.alc + "%"; col.appendChild(dot); }
        box.appendChild(col);
      }
    }

    function render() {
      const box = $("digitalcal");
      if (!box) return;
      const cal = client.digitalCalState || null;
      const p = client.digitalCal || null;
      const shown = !!client.connected && !!client.digitalCalOffered && (cal !== null || p !== null);
      box.hidden = !shown;
      if (!shown) { asking = false; askingMod = false; checkKey = ""; return; }
      if (!nodes) nodes = build(box);
      const n = nodes;
      const ptt = client.state && client.state.ptt ? client.state.ptt.state : "RX";
      const rx = ptt === "RX";
      const run = running(p);
      const c = client.digitalCheckResult || null;
      const canCheck = !!client.connected && !!client.digitalCheckOffered && rx && !run && !(cal && cal.running) && !!cal && cal.state !== "none";
      // contrôle à l'affichage, après un étalonnage et à chaque changement de mode du poste (lecture seule)
      const rig = (client.state && client.state.rig) || {};
      const key = [cal && cal.date, rig.mode].join("|");
      const seen = !opts || !opts.visible || opts.visible();          // rubrique affichée et ouverte
      if (canCheck && seen && key !== checkKey && !(c && c.checking)) { checkKey = key; client.digitalCheck(); }
      n.status.textContent = statusText(cal);
      n.status.className = cal && cal.state === "ok" ? "note" : "warn-text";   // i18n-ok (classes CSS)
      show(n.calibrate, !run);
      n.calibrate.disabled = !client.connected || !client.armed || !rx || !!(cal && cal.running);
      show(n.armFirst, !client.armed && !run);
      if (asking && (run || !client.armed || !rx)) asking = false;
      show(n.ask, asking);
      if (asking) {
        const freq = Number.isFinite(rig.frequency_hz) ? I18N.decimal(rig.frequency_hz / 1e6, 4) + " MHz" : "?";   // i18n-ok
        const labels = root.TrxWeb && root.TrxWeb.MODE_LABELS ? root.TrxWeb.MODE_LABELS : {};
        n.askFreq.textContent = I18N.t("digitalcal.ask_freq", { freq: freq, mode: labels[rig.mode] || rig.mode || "?" });
        n.askPower.textContent = powerText(50, client.hello && Number.isFinite(client.hello.max_power_w) ? client.hello.max_power_w : 0);
      }
      show(n.check, !!c && !run);
      if (c && !run) {
        n.checkText.textContent = checkText(c, refusal);
        n.checkText.className = c.ok || c.checking ? "note" : "warn-text";   // i18n-ok (classes CSS)
        const lines = c.changed.map(changedText).concat(c.warnings);
        const lk = lines.join("|");
        if (n.changed.getAttribute("data-key") !== lk) {
          n.changed.setAttribute("data-key", lk);
          n.changed.textContent = "";
          for (const t of lines) n.changed.appendChild(el("li", "warn-text", t));   // i18n-ok (classes CSS)
        }
        n.checkedAt.textContent = checkedAtText(c);
        show(n.again, !c.checking);
        n.again.disabled = !canCheck;
        show(n.report, reportWanted(c) && !!(opts && opts.report));
      }
      show(n.prog, !!p);
      if (p) {
        n.stateText.textContent = stateText(p, refusal);
        n.stateText.className = "dcal-state" + (run ? " run" : p.state === "done" ? " ok" : " bad");   // i18n-ok (classes CSS)
        show(n.chart, p.steps.length > 0); show(n.legend, p.steps.length > 0);
        if (p.steps.length) chart(n.chart, p);
        show(n.stop, run);
        const mod = run ? "" : modLevelText(p);
        n.modText.textContent = mod; show(n.modText, !!mod);
        const advice = run ? "" : adviceText(p);
        n.advice.textContent = advice; show(n.advice, !!advice);
        show(n.close, finished(p));
      }
      const info = client.digitalModLevel || null;
      const set = client.modLevelSetResult || null;
      const offer = !!info && !run && offerModLevel(info, !!client.modLevelOffered, cal, p, c);
      show(n.mod, offer);
      if (offer) {
        n.mod.textContent = modLevelButton(info);
        n.mod.disabled = !client.connected || !rx || !!(cal && cal.running) || !!(set && set.sending);
      }
      if (askingMod && (!offer || !rx)) askingMod = false;
      show(n.askMod, askingMod);
      if (askingMod) n.askModText.textContent = modLevelAsk(info);
      const setText = info && set ? modLevelSetText(set, info.label, refusal) : "";
      n.modResult.textContent = setText;
      n.modResult.className = set && !set.ok && !set.sending ? "warn-text" : "note";   // i18n-ok (classes CSS)
      show(n.modResult, !!setText);
    }

    return { render: render };
  }

  const api = { running, finished, db, changed, calState, progress, check, modLevelSet, statusText, changedText, checkText,
                checkedAtText, reportWanted, reportDescription, powerText, reasonText, stateText, adviceText, modLevelText,
                offerModLevel, modLevelButton, modLevelAsk, modLevelSetText, bars, mount, RUNNING, FINISHED, REASONS };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; } else { root.TrxDigitalCal = api; }
})(typeof window !== "undefined" ? window : globalThis);
