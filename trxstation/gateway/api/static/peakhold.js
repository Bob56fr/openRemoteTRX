// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
/* Barre de pic des bargraphs S-mètre, puissance, ALC et TOS (demande de l'utilisateur, étape 496) : calcul pur, le dessin
   est dans ui.js. Montée immédiate sur une crête, maintien HOLD_S, puis chute AMORTIE vers la mesure (ressort à
   amortissement critique : départ en douceur, arrivée sans rebond, jamais de saut à la fin du maintien). Calcul identique
   dans l'application (android/logic PeakHold.kt) : toute modification touche les deux et leurs tests. */
(function (root) {
  "use strict";   // i18n-ok

  const HOLD_S = 1.5;                  // maintien de la crête, en secondes
  const OMEGA = 7.0;                   // raideur du ressort (rad/s) : chute pleine échelle en ~1 s
  const MAX_DT = 0.1;                  // un écart plus long (onglet caché) compte pour 0,1 s
  const SUBSTEP = 1 / 60;              // pas d'intégration (stable pour OMEGA * SUBSTEP << 1)
  const EPS = 0.002;                   // barre posée sur la mesure en dessous de cet écart
  const clamp01 = (v) => (Number.isFinite(v) ? Math.min(1, Math.max(0, v)) : 0);

  class PeakHold {
    constructor() { this.reset(); }
    reset() { this.pos = 0; this.vel = 0; this.hold = 0; this.value = 0; }
    /** Avance de dt secondes avec la mesure courante (fraction 0..1) ; rend la position de la barre (0..1). */
    step(value, dt) {
      const v = clamp01(value);
      let t = Math.min(MAX_DT, Math.max(0, Number.isFinite(dt) ? dt : 0));
      this.value = v;
      if (v >= this.pos) { this.pos = v; this.vel = 0; this.hold = HOLD_S; return this.pos; }   // nouvelle crête
      if (this.hold > 0) {
        const used = Math.min(this.hold, t);
        this.hold -= used; t -= used;
        if (t <= 0) return this.pos;
      }
      while (t > 0) {                  // ressort à amortissement critique vers la mesure (Euler semi-implicite)
        const h = Math.min(SUBSTEP, t);
        const acc = -OMEGA * OMEGA * (this.pos - v) - 2 * OMEGA * this.vel;
        this.vel += acc * h; this.pos += this.vel * h; t -= h;
      }
      if (this.pos - v < EPS) { this.pos = v; this.vel = 0; }   // posée sur la mesure : plus rien ne bouge
      return this.pos;
    }
    /** Barre au-dessus de la mesure (maintien ou chute) : l'animation doit continuer. Posée sur la mesure, elle s'arrête ;
        le maintien repart de la dernière crête à la mesure suivante plus basse. */
    moving() { return this.pos - this.value >= EPS; }
    /** Barre à montrer : seulement au-dessus du zéro. */
    visible() { return this.pos >= EPS; }
  }

  const api = { HOLD_S, OMEGA, MAX_DT, SUBSTEP, EPS, PeakHold };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; } else { root.TrxPeakHold = api; }
})(typeof window !== "undefined" ? window : globalThis);
