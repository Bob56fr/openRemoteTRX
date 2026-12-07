// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

/**
 * Barre de pic des bargraphs S-mètre, puissance, ALC et TOS (demande de l'utilisateur, étape 496). Montée immédiate sur
 * une crête, maintien [HOLD_S], puis chute AMORTIE vers la mesure (ressort à amortissement critique : départ en douceur,
 * arrivée sans rebond, jamais de saut à la fin du maintien). Calcul IDENTIQUE à la page (static/peakhold.js) : toute
 * modification touche les deux et leurs tests (PeakHoldTest, tests/js/peakhold_test.js).
 */
class PeakHold {
    var pos = 0.0
        private set
    private var vel = 0.0
    private var hold = 0.0
    private var value = 0.0

    fun reset() { pos = 0.0; vel = 0.0; hold = 0.0; value = 0.0 }

    /** Avance de [dt] secondes avec la mesure courante (fraction 0..1) ; rend la position de la barre (0..1). */
    fun step(measure: Double, dt: Double): Double {
        val v = if (measure.isFinite()) measure.coerceIn(0.0, 1.0) else 0.0
        var t = if (dt.isFinite()) dt.coerceIn(0.0, MAX_DT) else 0.0
        value = v
        if (v >= pos) { pos = v; vel = 0.0; hold = HOLD_S; return pos }          // nouvelle crête
        if (hold > 0) {
            val used = minOf(hold, t)
            hold -= used; t -= used
            if (t <= 0) return pos
        }
        while (t > 0) {                  // ressort à amortissement critique vers la mesure (Euler semi-implicite)
            val h = minOf(SUBSTEP, t)
            val acc = -OMEGA * OMEGA * (pos - v) - 2 * OMEGA * vel
            vel += acc * h; pos += vel * h; t -= h
        }
        if (pos - v < EPS) { pos = v; vel = 0.0 }                                  // posée sur la mesure
        return pos
    }

    /**
     * Barre au-dessus de la mesure (maintien ou chute) : l'animation doit continuer. Posée sur la mesure, elle s'arrête ;
     * le maintien repart de la dernière crête à la mesure suivante plus basse.
     */
    fun moving(): Boolean = pos - value >= EPS

    /** Barre à montrer : seulement au-dessus du zéro. */
    fun visible(): Boolean = pos >= EPS

    companion object {
        const val HOLD_S = 1.5           // maintien de la crête, en secondes
        const val OMEGA = 7.0            // raideur du ressort (rad/s) : chute pleine échelle en ~1 s
        const val MAX_DT = 0.1           // un écart plus long (écran en pause) compte pour 0,1 s
        const val SUBSTEP = 1.0 / 60     // pas d'intégration
        const val EPS = 0.002            // barre posée sur la mesure en dessous de cet écart
    }
}
