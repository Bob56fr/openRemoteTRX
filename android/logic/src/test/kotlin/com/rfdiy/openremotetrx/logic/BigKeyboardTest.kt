// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** Grand clavier du journal (lot J3, cahier § 6). */
class BigKeyboardTest {
    private val all = ("ABCDEFGHIJKLMNOPQRSTUVWXYZ1234567890".map { it.toString() } + listOf("/", BigKeyboards.DEL, BigKeyboards.OK)).sorted()

    @Test
    fun `chaque disposition a les 39 touches une fois, rangees de meme largeur`() {
        for (layout in KeyLayout.entries) for (land in listOf(false, true)) for (left in listOf(false, true)) {
            val rows = BigKeyboards.rows(layout, land, left, cb = false)
            assertEquals(all, rows.flatten().map { it.code }.sorted(), "$layout $land $left")
            assertEquals(1, rows.map { r -> r.sumOf { it.weight } }.distinct().size, "$layout $land $left")
            val cb = BigKeyboards.rows(layout, land, left, cb = true)
            assertEquals(listOf("-", BigKeyboards.SPACE), cb.last().map { it.code })
            assertEquals(1, cb.map { r -> r.sumOf { it.weight } }.distinct().size)
        }
        assertEquals(5, BigKeyboards.rows(KeyLayout.ABCD, false, false, false)[0].size)       // maquette 2
        assertEquals(listOf("Z", "/", "DEL", "OK"), BigKeyboards.rows(KeyLayout.ABCD, false, false, false).last().map { it.code })
        assertEquals(listOf("OK", "DEL", "Z", "/"), BigKeyboards.rows(KeyLayout.ABCD, false, true, false).last().map { it.code })
        assertEquals("AZERTYUIOP", BigKeyboards.rows(KeyLayout.AZERTY, false, false, false)[1].joinToString("") { it.code })
        assertEquals("QWERTYUIOP", BigKeyboards.rows(KeyLayout.QWERTY, true, false, false)[1].joinToString("") { it.code })
        assertEquals(KeyLayout.ABCD, KeyLayout.of("inconnu"))
        assertEquals(KeyLayout.QWERTY, KeyLayout.of("qwerty"))
    }

    @Test
    fun `saisie RA en majuscules et bornee, CB libre`() {
        var t = ""
        for (c in listOf("f", "4", "a", "b", "c", " ", "-")) t = BigKeyboards.type(t, c, Journals.RA)
        assertEquals("F4ABC", t)
        assertEquals("F4AB", BigKeyboards.type(t, BigKeyboards.DEL, Journals.RA))
        assertEquals("F4ABC", BigKeyboards.type(t, BigKeyboards.OK, Journals.RA))
        assertEquals("A".repeat(20), BigKeyboards.type("A".repeat(20), "B", Journals.RA))
        assertEquals("14 XY-", BigKeyboards.type(BigKeyboards.type("14", " ", Journals.CB) + "XY", "-", Journals.CB))
        assertEquals(64, BigKeyboards.type("A".repeat(64), "B", Journals.CB).length)
    }

    @Test
    fun `masque du locator AA00aa00`() {
        var t = ""
        for (c in listOf("9", "I", "s", "N", "8", "x", "7", "Y", "K", "Q", "1", "2", "3")) t = BigKeyboards.type(t, c, Journals.RA, locator = true)
        assertEquals("IN87KQ12", t)
        assertFalse(BigKeyboards.locatorAllows("", "S"))
        assertTrue(BigKeyboards.locatorAllows("IN87", "X"))
        assertFalse(BigKeyboards.locatorAllows("IN87", "Y"))
        assertEquals(KeyHint.OFF, BigKeyboards.hint("IN", "A", Journals.RA, false, locator = true))
        assertEquals(KeyHint.NORMAL, BigKeyboards.hint("IN", "8", Journals.RA, false, locator = true))
        assertEquals(KeyHint.OFF, BigKeyboards.hint("", "/", Journals.RA, false, locator = true))
    }

    @Test
    fun `touches probables prefixe chiffre suffixe, jamais bloquees`() {
        fun h(t: String, c: String, special: Boolean = false, act: String = Journals.RA) = BigKeyboards.hint(t, c, act, special)
        assertEquals(KeyHint.NORMAL, h("", "F")); assertEquals(KeyHint.NORMAL, h("", "9")); assertEquals(KeyHint.DIM, h("", "/"))
        assertEquals(KeyHint.NORMAL, h("F", "4")); assertEquals(KeyHint.NORMAL, h("F", "A"))
        assertEquals(KeyHint.DIM, h("EA", "B")); assertEquals(KeyHint.NORMAL, h("EA", "8"))
        assertEquals(KeyHint.NORMAL, h("F4", "A")); assertEquals(KeyHint.DIM, h("F4", "5"))
        assertEquals(KeyHint.DIM, h("F4AB", "1")); assertEquals(KeyHint.NORMAL, h("F4AB", "C")); assertEquals(KeyHint.NORMAL, h("F4AB", "/"))
        assertEquals(KeyHint.DIM, h("F4ABCD", "E"))
        assertEquals(KeyHint.NORMAL, h("9", "A")); assertEquals(KeyHint.DIM, h("9", "1"))
        assertEquals(KeyHint.NORMAL, h("F4AB/", "P")); assertEquals(KeyHint.NORMAL, h("F4AB/", "8"))
        assertEquals(KeyHint.NORMAL, h("F4AB", "1", special = true))
        assertEquals(KeyHint.NORMAL, h("14XY", "1", act = Journals.CB))
        assertEquals(KeyHint.NORMAL, h("F4AB", BigKeyboards.DEL))
    }
}
