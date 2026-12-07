// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlin.math.abs
import kotlin.math.roundToInt
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** Mêmes cas que tests/js/peakhold_test.js (page) : le calcul doit rester identique des deux côtés. */
class PeakHoldTest {
    private val frame = 1.0 / 60

    private fun run(p: PeakHold, value: Double, seconds: Double): List<Double> =
        List((seconds / frame).roundToInt()) { p.step(value, frame) }

    @Test
    fun `montee immediate sur une crete`() {
        val p = PeakHold()
        assertEquals(0.6, p.step(0.6, frame))
        assertEquals(0.9, p.step(0.9, frame))
        assertTrue(p.visible() && !p.moving())             // posée sur la mesure : l'animation peut s'arrêter
        p.step(0.3, 0.0)                                   // mesure plus basse : maintien complet depuis la crête
        assertTrue(p.moving())
        assertTrue(run(p, 0.3, 1.45).all { it == 0.9 })
    }

    @Test
    fun `maintien de 1,5 s sans bouger`() {
        val p = PeakHold()
        p.step(0.8, frame)
        assertTrue(run(p, 0.1, 1.45).all { it == 0.8 })
    }

    @Test
    fun `chute amortie sans saut ni rebond, posee en une seconde environ`() {
        val p = PeakHold()
        p.step(1.0, frame)
        run(p, 0.0, PeakHold.HOLD_S)
        val fall = run(p, 0.0, 1.5)
        assertTrue(1 - fall[0] < 0.02, "premier pas presque nul : ${fall[0]}")
        for (i in 1 until fall.size) {
            assertTrue(fall[i] <= fall[i - 1])
            assertTrue(fall[i - 1] - fall[i] < 0.06)
            assertTrue(fall[i] >= 0)
        }
        val t50 = fall.indexOfFirst { it < 0.5 } * frame
        assertTrue(t50 > 0.15 && t50 < 0.5, "mi-course : $t50")
        assertEquals(0.0, fall.last())
        assertFalse(p.moving() || p.visible())
    }

    @Test
    fun `jamais sous la mesure courante`() {
        val p = PeakHold()
        p.step(0.9, frame)
        run(p, 0.4, PeakHold.HOLD_S)
        val fall = run(p, 0.4, 2.0)
        assertTrue(fall.all { it >= 0.4 })
        assertEquals(0.4, fall.last())
        assertFalse(p.moving())
    }

    @Test
    fun `nouvelle crete pendant la chute relance le maintien`() {
        val p = PeakHold()
        p.step(1.0, frame)
        run(p, 0.0, PeakHold.HOLD_S + 0.4)
        val mid = p.pos
        assertTrue(mid < 1 && mid > 0)
        assertEquals(mid + 0.05, p.step(mid + 0.05, frame))
        assertTrue(run(p, 0.0, 1.4).all { it == mid + 0.05 })
    }

    @Test
    fun `meme resultat quel que soit le rythme des images`() {
        val a = PeakHold(); val b = PeakHold()
        a.step(1.0, 0.0); b.step(1.0, 0.0)
        repeat(120) { a.step(0.0, frame) }
        repeat(40) { b.step(0.0, 0.05) }
        assertTrue(abs(a.pos - b.pos) < 0.01, "${a.pos} / ${b.pos}")
    }

    @Test
    fun `valeurs invalides et pause longue bornees`() {
        val p = PeakHold()
        assertEquals(0.0, p.step(Double.NaN, frame))
        assertEquals(1.0, p.step(3.0, frame))
        assertEquals(1.0, p.step(-1.0, 60.0))
        p.reset()
        assertEquals(0.0, p.pos)
        assertFalse(p.visible())
    }
}
