// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
/* Spectre HF du poste (second port CI-V) : calculs purs de la vue plein écran. Le dessin est dans ui.js, les couleurs
   viennent du thème (variables CSS) ; aucune couleur ici. Trames reçues : voir parseSpectrumFrame (client.js). */
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  const GAINS = [-12, -6, 0, 6, 12, 18];             // décalage de sensibilité des couleurs, en dB (2 niveaux du poste par dB)
  const LEVELS_PER_DB = 2;                           // Icom : 0..160 pour -80..0 dB
  const RANGES_DB = [80, 60, 40, 30, 20];            // plage de couleurs ; 80 = toute l'échelle du poste, sinon plancher de bruit automatique
  const DEFAULT_RANGE_DB = 40;
  const FLOOR_MARGIN_DB = 2;                         // le plancher de bruit apparaît juste au-dessus du noir
  const FLOOR_SMOOTHING = 0.2;                       // part du nouveau balayage dans le plancher (évite le scintillement)
  const TICK_STEPS = [1e3, 2e3, 2.5e3, 5e3, 1e4, 2e4, 2.5e4, 5e4, 1e5, 2e5, 2.5e5, 5e5, 1e6, 2e6, 5e6];
  const VIEWS = ["tx", "audio", "hf"];               // zone des graphiques : puissance -> spectre audio -> spectre HF

  function nextView(current, hfAvailable) {
    /* Bascule de la zone : le spectre HF n'est proposé que s'il est disponible ; HF -> retour aux graphiques. */
    if (current === "tx") return "audio";
    if (current === "audio") return hfAvailable ? "hf" : "tx";
    return "tx";
  }

  function available(hello, state) {
    /* Spectre HF annoncé par la station ET reçu en ce moment. */
    return !!(hello && hello.spectrum && state && state.spectrum && state.spectrum.state === "ok");
  }

  function configured(hello) {
    /* La station a un spectre configuré : la vue HF est TOUJOURS proposée (même s'il ne reçoit rien en ce moment :
       la vue dit pourquoi, et son ouverture relance un essai côté station). */
    return !!(hello && hello.spectrum);
  }

  function waitText(state) {
    /* Texte affiché à la place du spectre tant qu'aucun balayage n'arrive. */
    const sp = (state && state.spectrum) || {};
    if (sp.state === "ok") return I18N.t("hfscope.wait_ok");
    if (sp.state === "waiting" || sp.state === "starting") return I18N.t("hfscope.wait_starting");
    const why = typeof sp.message === "string" && sp.message ? sp.message.slice(0, 300) : (sp.code || I18N.t("hfscope.reason_unknown"));
    return I18N.t("hfscope.no_spectrum", { why: why });
  }

  function levelT(value, levelMax, gainDb) {
    const max = levelMax > 0 ? levelMax : 160;
    const v = Number.isFinite(value) ? value : 0;
    return Math.min(1, Math.max(0, (v + (gainDb || 0) * LEVELS_PER_DB) / max));
  }

  function noiseFloor(points) {
    /* Plancher de bruit d'un balayage : médiane des niveaux (la plupart des points sont du bruit). */
    if (!points || !points.length) return 0;
    const sorted = Array.from(points).sort((a, b) => a - b);
    return sorted[Math.floor(sorted.length / 2)];
  }

  function colorWindow(points, levelMax, rangeDb, previousFloor) {
    /* Fenêtre de niveaux colorée du noir au blanc : { bottom, span, floor }. Pleine échelle (80 dB) : 0..level_max ;
       sinon elle part juste sous le plancher de bruit (lissé d'un balayage à l'autre) et couvre `rangeDb`. */   // i18n-ok (commentaire)
    const max = levelMax > 0 ? levelMax : 160;
    const span = Math.min(max, (RANGES_DB.includes(rangeDb) ? rangeDb : DEFAULT_RANGE_DB) * LEVELS_PER_DB);
    if (span >= max) return { bottom: 0, span: max, floor: null };
    const current = noiseFloor(points);
    const floor = Number.isFinite(previousFloor) ? previousFloor + (current - previousFloor) * FLOOR_SMOOTHING : current;
    const bottom = Math.min(max - span, Math.max(0, floor - FLOOR_MARGIN_DB * LEVELS_PER_DB));
    return { bottom: bottom, span: span, floor: floor };
  }

  function windowT(value, win, gainDb) {
    /* Niveau du poste -> 0..1 dans la fenêtre ; le gain (dB) éclaircit ou assombrit. */
    const v = Number.isFinite(value) ? value : 0;
    return Math.min(1, Math.max(0, (v + (gainDb || 0) * LEVELS_PER_DB - win.bottom) / win.span));
  }

  function interpolateRow(points, width, out) {
    /* `width` valeurs par interpolation linéaire entre les points du poste (dessin à la résolution de l'écran,
       sans marches d'escalier). Le poste ne fournit pas plus de détail : on lisse, on n'invente pas de signal. */   // i18n-ok (commentaire)
    const result = out && out.length === width ? out : new Float32Array(width);
    const n = points.length;
    if (n === 1) { result.fill(points[0]); return result; }
    const scale = width > 1 ? (n - 1) / (width - 1) : 0;
    for (let x = 0; x < width; x++) {
      const pos = x * scale, i = Math.min(n - 2, Math.floor(pos)), k = pos - i;
      result[x] = points[i] * (1 - k) + points[i + 1] * k;
    }
    return result;
  }

  function canvasSize(cssWidth, cssHeight, ratio, fallbackWidth, fallbackHeight) {
    /* Taille en pixels réels de l'écran (taille affichée × densité), bornée pour la mémoire. */
    const r = ratio > 0 ? Math.min(ratio, 4) : 1;
    const w = cssWidth > 0 ? cssWidth : fallbackWidth, h = cssHeight > 0 ? cssHeight : fallbackHeight;
    return { width: Math.max(1, Math.min(4096, Math.round(w * r))), height: Math.max(1, Math.min(4096, Math.round(h * r))) };
  }

  function lineHeight(ratio) {
    /* Hauteur d'une ligne du waterfall : environ 2 pixels CSS, en pixels réels. */
    return Math.max(1, Math.round(2 * (ratio > 0 ? Math.min(ratio, 4) : 1)));
  }

  function tickStep(spanHz, maxTicks) {
    const most = maxTicks || 8;
    for (const step of TICK_STEPS) if (spanHz / step <= most) return step;
    return TICK_STEPS[TICK_STEPS.length - 1];
  }

  function mhzLabel(hz, stepHz) {
    /* 14.050 pour un pas de 5 kHz, 14.0525 pour 2,5 kHz, 14.1 pour 100 kHz : juste assez de décimales. */
    let decimals = 0;
    while (decimals < 6 && Math.abs(Math.round(stepHz / 10 ** (6 - decimals)) * 10 ** (6 - decimals) - stepHz) > 1e-6) decimals++;
    return (hz / 1e6).toFixed(decimals);
  }

  function scopeTicks(lowHz, highHz, maxTicks) {
    /* Graduations « rondes » entre les deux bords : { hz, fraction (0..1), label en MHz }. */
    const span = highHz - lowHz;
    if (!(span > 0)) return [];
    const step = tickStep(span, maxTicks);
    const ticks = [];
    for (let hz = Math.ceil(lowHz / step) * step; hz <= highHz; hz += step) {
      ticks.push({ hz: hz, fraction: (hz - lowHz) / span, label: mhzLabel(hz, step) });
    }
    return ticks;
  }

  function markerFraction(hz, lowHz, highHz) {
    /* Position de la fréquence du poste sur l'échelle (0..1), null hors de l'écran. */
    if (!Number.isFinite(hz) || !(highHz > lowHz) || hz < lowHz || hz > highHz) return null;
    return (hz - lowHz) / (highHz - lowHz);
  }

  // ---- couleurs chaudes selon le niveau S (étape 100) : jaune au-dessus de S7, orange au-dessus de S9, rouge au-dessus
  // de S9+20. Les niveaux du poste (0..level_max) sont RELATIFS au REF, au préampli et à l'atténuateur : ils sont recalés
  // sur le S-mètre (dB par rapport à S9, Hamlib STRENGTH) au repère de la fréquence, en réception. Approximatif.
  const HOT_STOPS = [[-12, [255, 216, 74]], [0, [255, 140, 26]], [20, [255, 42, 42]]];   // S7 jaune, S9 orange, S9+20 rouge
  const S_CAL_MIN_DB = -48;                          // sous S1 : le S-mètre ne dit rien d'utile, pas de recalage
  const S_CAL_SMOOTHING = 0.2;

  function levelNear(points, fraction) {
    /* Niveau le plus fort à ±2 points de `fraction` (le signal écouté, pas le creux voisin) ; null si inconnu. */
    if (!points || !points.length || !Number.isFinite(fraction)) return null;
    const c = Math.round(Math.min(1, Math.max(0, fraction)) * (points.length - 1));
    let best = -Infinity;
    for (let i = Math.max(0, c - 2); i <= Math.min(points.length - 1, c + 2); i++) best = Math.max(best, points[i]);
    return best;
  }

  function sCalibrate(previous, points, fraction, strengthDb, receiving) {
    /* Décalage (dB) tel que niveau / 2 + décalage = dB par rapport à S9 ; lissé. Inchangé en émission, hors écran,
       sans S-mètre ou sous S1. null tant qu'aucun recalage n'a pu se faire (couleurs chaudes absentes). */   // i18n-ok (commentaire)
    const v = levelNear(points, fraction);
    if (!receiving || v === null || !Number.isFinite(strengthDb) || strengthDb < S_CAL_MIN_DB) return Number.isFinite(previous) ? previous : null;
    const measured = strengthDb - v / LEVELS_PER_DB;
    return Number.isFinite(previous) ? previous + (measured - previous) * S_CAL_SMOOTHING : measured;
  }

  function hotColor(value, offset) {
    /* [r, g, b] chaud pour un niveau du poste au-dessus de S7, null en dessous (couleurs du thème) ou sans recalage. */
    if (!Number.isFinite(offset) || !Number.isFinite(value)) return null;
    const db = value / LEVELS_PER_DB + offset;
    if (db < HOT_STOPS[0][0]) return null;
    for (let i = 1; i < HOT_STOPS.length; i++) {
      const [d0, c0] = HOT_STOPS[i - 1], [d1, c1] = HOT_STOPS[i];
      if (db < d1) { const k = (db - d0) / (d1 - d0); return c0.map((c, j) => Math.round(c + (c1[j] - c) * k)); }
    }
    return HOT_STOPS[HOT_STOPS.length - 1][1].slice();
  }

  function sameScale(a, b) {
    /* Même échelle de fréquence et même nombre de points : l'historique du waterfall reste valable. */
    return !!(a && b && a.lowHz === b.lowHz && a.highHz === b.highHz && a.points.length === b.points.length);
  }

  function spanLabel(lowHz, highHz) {
    const span = highHz - lowHz;
    return span >= 1e6 ? (span / 1e6).toFixed(span % 1e6 ? 1 : 0) + " MHz" : (span / 1e3).toFixed(span % 1e3 ? 1 : 0) + " kHz";
  }

  const gainLabel = (v) => "GAIN " + (v > 0 ? "+" + v : v);
  const rangeLabel = (v) => I18N.t("hfscope.range", { db: v >= 80 ? 80 : v });

  function normalizeSettings(raw) {
    const r = raw && typeof raw === "object" ? raw : {};
    return { gain: GAINS.includes(r.gain) ? r.gain : 0, range: RANGES_DB.includes(r.range) ? r.range : DEFAULT_RANGE_DB,
             hot: r.hot !== false,                   // couleurs selon le niveau S (étape 100), allumées par défaut
             mini: r.mini !== false };               // petit waterfall avant les bandes, affiché par défaut
  }

  function nextRange(range) {
    const i = RANGES_DB.indexOf(range);
    return RANGES_DB[(i + 1) % RANGES_DB.length];
  }

  // ---- réglages du spectre DU POSTE (envoyés à la station : spectrum_set ; mêmes listes fermées que spectrum/civ.py)
  const SPANS_HZ = [2500, 5000, 10000, 25000, 50000, 100000, 250000, 500000];
  const MODE_LABELS = { center: "CENT", fixed: "FIX", scroll_center: "SCR-C", scroll_fixed: "SCR-F" };
  const SPEED_LABELS = { fast: "hfscope.speed_fast", mid: "hfscope.speed_mid", slow: "hfscope.speed_slow" };   // clés des textes
  const SPEED_ORDER = ["fast", "mid", "slow"];
  const REF_MIN = -20, REF_MAX = 20, REF_UI_STEP = 1;

  // libellés du poste (CENT, FIX…) ; en clair dans le modèle B de la page quand le catalogue a « hfscope.mode_<m> »
  const modeSettingLabel = (m) => (MODE_LABELS[m] && typeof I18N !== "undefined" && I18N.has && I18N.has("hfscope.mode_" + m)
    ? I18N.t("hfscope.mode_" + m) : MODE_LABELS[m] || "MODE ?");
  const nextMode = (m) => (m === "center" ? "fixed" : "center");          // défilement (lu seulement) -> centré
  function spanSettingLabel(hz) {
    if (!Number.isFinite(hz)) return "SPAN ?";
    return "±" + (hz >= 1000 ? I18N.decimal(hz / 1000) + "k" : hz);
  }
  function nextSpan(hz) {
    const i = SPANS_HZ.indexOf(hz);
    return SPANS_HZ[(i + 1) % SPANS_HZ.length];
  }
  const speedSettingLabel = (s) => I18N.t(SPEED_LABELS[s] || "hfscope.speed_unknown");
  function nextSpeed(s) {
    const i = SPEED_ORDER.indexOf(s);
    return SPEED_ORDER[(i + 1) % SPEED_ORDER.length];
  }
  function refLabel(db) {
    if (!Number.isFinite(db)) return "REF ?";
    return "REF " + (db > 0 ? "+" : "") + I18N.decimal(db, 1);
  }
  function stepRef(db, delta) {
    /* Pas de 1 dB, ramené sur la grille de 0,5 dB du poste et borné à ±20 dB ; null si la valeur actuelle est inconnue. */
    if (!Number.isFinite(db)) return null;
    const next = Math.round((db + delta) * 2) / 2;
    return Math.min(REF_MAX, Math.max(REF_MIN, next));
  }

  // ---- accord au doigt (bouton VFO allumé) : glisser le spectre comme on tourne le VFO
  const TUNE_STEPS = [10, 50, 100, 500, 1000];

  function tuneStep(spanHz) {
    /* Pas d'accord adapté à la largeur affichée : environ 400 pas sur l'écran (10 Hz à ±2,5 kHz, 500 Hz à ±100 kHz). */
    let step = TUNE_STEPS[0];
    for (const s of TUNE_STEPS) if (s <= spanHz / 400) step = s;
    return step;
  }

  function dragSteps(dxCss, plotWidthCss, spanHz, stepHz) {
    /* Nombre de pas pour un glissement : tirer le spectre vers la GAUCHE fait monter la fréquence (le signal vient
       vers le repère), comme un VFO. 0 si les dimensions sont inconnues. */
    if (!(plotWidthCss > 0) || !(spanHz > 0) || !(stepHz > 0) || !Number.isFinite(dxCss)) return 0;
    return Math.round((-dxCss * spanHz) / plotWidthCss / stepHz) || 0;
  }

  // Toucher le spectre = accorder (étape 97) : fréquence arrondie au kHz le plus proche, centaines de hertz à zéro
  const QSY_ROUND_HZ = 1000;

  function frequencyAt(fraction, lowHz, highHz) {
    /* Fréquence du point touché (0 = bord gauche, 1 = bord droit), arrondie au kHz ; null si l'échelle est inconnue. */
    if (!Number.isFinite(fraction) || !Number.isFinite(lowHz) || !Number.isFinite(highHz) || !(highHz > lowHz)) return null;
    const raw = lowHz + Math.min(1, Math.max(0, fraction)) * (highHz - lowHz);
    return Math.round(raw / QSY_ROUND_HZ) * QSY_ROUND_HZ;
  }

  function nextGain(gain) {
    const i = GAINS.indexOf(gain);
    return GAINS[(i + 1) % GAINS.length];
  }

  // Waterfall HF intégré en permanence (en haut de la colonne de droite) : critère d'AFFICHAGE seulement (paysage assez
  // large, page d'usine), jamais la catégorie d'appareil. Les sécurités d'émission sont dans la station, quel que soit l'affichage.
  const DOCK_MIN_WIDTH = 1000;

  function canDock(layoutName, width, customLayout) {
    return layoutName === "landscape" && Number.isFinite(width) && width >= DOCK_MIN_WIDTH && !customLayout;
  }

  const api = { DOCK_MIN_WIDTH, canDock, configured, waitText, GAINS, VIEWS, LEVELS_PER_DB, RANGES_DB, DEFAULT_RANGE_DB, nextView, available, levelT, noiseFloor, colorWindow,
                windowT, interpolateRow, canvasSize, lineHeight, tickStep, mhzLabel, scopeTicks, markerFraction,
                sameScale, spanLabel, gainLabel, rangeLabel, normalizeSettings, nextGain, nextRange,
                SPANS_HZ, REF_UI_STEP, modeSettingLabel, nextMode, spanSettingLabel, nextSpan, speedSettingLabel, nextSpeed,
                refLabel, stepRef, tuneStep, dragSteps, QSY_ROUND_HZ, frequencyAt,
                HOT_STOPS, levelNear, sCalibrate, hotColor };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; } else { root.TrxHfScope = api; }
})(typeof window !== "undefined" ? window : globalThis);
