// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Étalonnage du SDR depuis la page (diffusion avec analyse du signal, lot AN2b ; docs/analyseur-signal-cahier-des-charges.md
// § 17). Calculs et textes seulement (aucun accès au DOM) : la page appelle ces fonctions, la station mesure (commande
// « sdr » action « calibrate », opérateurs). L'émission de référence est faite PAR L'OPÉRATEUR, par une prise normale,
// sur charge fictive : rien ici ne touche au poste.
(function (root) {
  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  const MONTAGES = ["bascule_b", "derivation", "coupleur"];
  const TESTS = ["noise", "frequency", "levels", "delays"];
  // crans [entrée, LNA, gR] du moins sensible au plus sensible ; l'entrée B seulement si le SDR l'a
  const STEPS_A = [["A", 8, 59], ["A", 6, 50], ["A", 4, 40], ["A", 2, 30]];
  const STEPS_B = [["B", 8, 59], ["B", 4, 40], ["B", 2, 30]];

  function montages() { return MONTAGES.map((m) => [m, I18N.t("sdrcalib.montage_" + m)]); }

  function steps(antChoices) {
    /* Crans essayés par l'épreuve « niveaux » ; le même cran sur A et B donne l'isolement. */
    const withB = Array.isArray(antChoices) && antChoices.includes("B");
    return withB ? STEPS_A.concat(STEPS_B) : STEPS_A.slice();
  }

  function delaySteps() { return [["A", 4, 40], ["A", 6, 50]]; }

  function carrierHz(text) {
    /* Fréquence de la porteuse de référence saisie en kHz (virgule acceptée) ; null si hors de 100 kHz à 1,999 GHz. */
    const khz = Number(String(text === undefined || text === null ? "" : text).trim().replace(",", "."));
    if (!Number.isFinite(khz) || khz < 100 || khz > 1999000) return null;
    return Math.round(khz * 1000);
  }

  function powerW(text) {
    const v = Number(String(text === undefined || text === null ? "" : text).trim().replace(",", "."));
    return Number.isFinite(v) && v > 0 && v <= 2000 ? v : null;
  }

  function args(test, form) {
    /* Arguments d'une épreuve (la station vérifie de nouveau tout) ; { error } si le formulaire est faux. */
    const f = form || {};
    if (test === "end") return { args: { test: "end" } };
    if (test === "get") return { args: { test: "get", montage: f.montage } };
    if (!MONTAGES.includes(f.montage)) return { error: I18N.t("sdrcalib.err_montage") };
    if (test === "save") {
      const out = { test: "save", montage: f.montage };
      const c = carrierHz(f.carrierKHz);
      if (c === null) return { error: I18N.t("sdrcalib.err_freq") };
      out.carrier_hz = c;
      const p = powerW(f.powerW);
      if (p !== null) out.power_w = p;
      return { args: out };
    }
    if (!TESTS.includes(test)) return { error: I18N.t("sdrcalib.err_test") };
    const c = carrierHz(f.carrierKHz);
    if (c === null) return { error: I18N.t("sdrcalib.err_freq") };
    const out = { test: test, carrier_hz: c };
    if (test === "levels" || test === "noise") out.steps = steps(f.antChoices);
    if (test === "delays") out.steps = delaySteps();
    return { args: out };
  }

  function num(v, digits) {
    if (typeof v !== "number" || !Number.isFinite(v)) return "—";
    return v.toFixed(digits === undefined ? 1 : digits).replace(".", ",");
  }

  function levelRows(levels) {
    /* Tableau des niveaux : [cran, porteuse, bruit, crête, état]. */
    return (Array.isArray(levels) ? levels : []).map((r) => [
      r.ant + " · LNA " + r.lna + " · gR " + r.gr,
      num(r.carrier_dbfs) + " dBFS", num(r.noise_dbfs) + " dBFS", num(r.peak_dbfs) + " dBFS",
      r.carrier_ok === false ? I18N.t("sdrcalib.absent") : r.overload ? I18N.t("sdrcalib.overload") : I18N.t("sdrcalib.ok"),
    ]);
  }

  function noiseRows(levels) {
    /* Épreuve « bruit » (sans émission) : [cran, bruit]. */
    return (Array.isArray(levels) ? levels : []).map((r) => [r.ant + " · LNA " + r.lna + " · gR " + r.gr, num(r.noise_dbfs) + " dBFS"]);
  }

  function warnings(res) {
    /* Avertissements d'un résultat : émission finie pendant la mesure, crans sans porteuse. */
    const out = [];
    if (res && res.tx_dropped) out.push(I18N.t("sdrcalib.warn_tx_dropped"));
    if (res && typeof res.missing === "number" && res.missing > 0) out.push(I18N.t("sdrcalib.warn_missing", { n: res.missing }));
    return out;
  }

  function delayText(rows) {
    const parts = (Array.isArray(rows) ? rows : []).map((r) => I18N.t("sdrcalib.delay_" + (r.what === "ant" ? "ant" : "gain"))
      + " : " + (typeof r.delay_ms === "number" ? num(r.delay_ms) + " ms" : I18N.t("sdrcalib.delay_none")));
    return parts.length ? parts.join(" · ") : I18N.t("sdrcalib.delay_none");
  }

  function frequencyText(res) {
    if (!res || typeof res.foff_hz !== "number") return I18N.t("sdrcalib.freq_none");
    return I18N.t("sdrcalib.freq_result", { hz: num(res.foff_hz, 2), ppm: num(res.ppm, 3) });
  }

  function sheetLines(sheet) {
    /* Fiche gardée : lignes [libellé, valeur] ; vide sans fiche. */
    if (!sheet || typeof sheet !== "object") return [];
    const tx = sheet.tx_gain;
    const delays = sheet.delays_ms || {};
    return [
      [I18N.t("sdrcalib.sheet_date"), new Date((sheet.date || 0) * 1000).toISOString().slice(0, 16).replace("T", " ") + " UTC"],
      [I18N.t("sdrcalib.sheet_ppm"), num(sheet.ppm, 3) + " ppm"],
      [I18N.t("sdrcalib.sheet_delays"), Object.keys(delays).map((k) => I18N.t("sdrcalib.delay_" + (k === "ant" ? "ant" : "gain")) + " " + num(delays[k]) + " ms").join(" · ") || "—"],
      [I18N.t("sdrcalib.sheet_guard"), num(sheet.guard_ms, 0) + " ms"],
      [I18N.t("sdrcalib.sheet_tx_gain"), tx ? tx.ant + " · LNA " + tx.lna + " · gR " + tx.gr + " (" + num(tx.carrier_dbfs) + " dBFS)" : I18N.t("sdrcalib.sheet_no_gain")],
      [I18N.t("sdrcalib.sheet_isolation"), typeof sheet.isolation_db === "number" ? num(sheet.isolation_db) + " dB" : "—"],
      [I18N.t("sdrcalib.sheet_floor"), typeof sheet.floor_db === "number" ? num(sheet.floor_db) + " dB" : I18N.t("sdrcalib.sheet_floor_none")],
      [I18N.t("sdrcalib.sheet_tx_noise"), typeof sheet.tx_noise_dbc === "number" ? num(sheet.tx_noise_dbc) + " dBc" : "—"],
    ];
  }

  const api = { get MONTAGES() { return montages(); }, TESTS, steps, delaySteps, carrierHz, powerW, args, levelRows,
                delayText, frequencyText, sheetLines, noiseRows, warnings };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; } else { root.TrxSdrCalib = api; }
})(typeof window !== "undefined" ? window : globalThis);
