// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

/** Disposition du grand clavier (cahier du journal § 6 : trois claviers au choix, décision du 2026-12-04). */
enum class KeyLayout(val id: String) {
    ABCD("abcd"), AZERTY("azerty"), QWERTY("qwerty");

    companion object {
        fun of(id: String?): KeyLayout = entries.firstOrNull { it.id == id } ?: ABCD
    }
}

/** Touche : `code` = caractère tapé, ou [BigKeyboards.DEL] / [BigKeyboards.OK] ; `weight` = largeur en colonnes. */
data class BigKey(val code: String, val weight: Int = 1)

/** Aspect d'une touche : normale, atténuée (peu probable, toujours active) ou hors service (masque du locator). */
enum class KeyHint { NORMAL, DIM, OFF }

/**
 * Grand clavier du journal (lot J3, cahier § 6) : dispositions, saisie, touches probables. Aucun mot de l'alphabet
 * phonétique (décision v2), aucun appui long. Analyse de l'indicatif seulement en RA, coupée par « Indicatif spécial » ;
 * en CB saisie libre (lettres, chiffres, `/`, `-`, espace).
 */
object BigKeyboards {
    const val DEL = "DEL"
    const val OK = "OK"
    const val SPACE = " "
    const val LOCATOR_MAX = 8
    private const val DIGITS = "1234567890"
    private const val ABC = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"

    private fun keys(s: String) = s.map { BigKey(it.toString()) }
    private val TAIL = listOf(BigKey("/"), BigKey(DEL), BigKey(OK, 2))

    /**
     * Rangées de touches : 26 lettres, 10 chiffres, `/`, effacer, valider (deux de large). ABCD en portrait : 5 colonnes
     * (touches d'environ 1,5 cm, maquette 2) ; ABCD en paysage, AZERTY et QWERTY : 10 colonnes. Gaucher : effacer et
     * valider en tête de leur rangée. CB : rangée de plus avec `-` et l'espace.
     */
    fun rows(layout: KeyLayout, landscape: Boolean, leftHanded: Boolean, cb: Boolean): List<List<BigKey>> {
        val base: List<List<BigKey>> = when (layout) {
            KeyLayout.ABCD -> if (landscape) {
                listOf(keys(DIGITS), keys("ABCDEFGHIJ"), keys("KLMNOPQRST"), keys("UVWXYZ") + TAIL)
            } else {
                listOf(keys("12345"), keys("67890"), keys("ABCDE"), keys("FGHIJ"), keys("KLMNO"), keys("PQRST"),
                       keys("UVWXY"), keys("Z") + TAIL)
            }
            KeyLayout.AZERTY -> listOf(keys(DIGITS), keys("AZERTYUIOP"), keys("QSDFGHJKLM"), keys("WXCVBN") + TAIL)
            KeyLayout.QWERTY -> listOf(keys(DIGITS), keys("QWERTYUIOP"), keys("ASDFGHJKL/"),
                                       keys("ZXCVBNM") + listOf(BigKey(DEL), BigKey(OK, 2)))
        }
        val cols = base[0].sumOf { it.weight }
        val out = if (leftHanded) base.map { row ->
            val (special, rest) = row.partition { it.code == DEL || it.code == OK }
            special.sortedBy { if (it.code == OK) 0 else 1 } + rest
        } else base
        return if (cb) out + listOf(listOf(BigKey("-"), BigKey(SPACE, cols - 1))) else out
    }

    /** Touche appuyée : texte suivant (majuscules, longueur bornée ; locator : seulement ce que le masque permet). */
    fun type(text: String, code: String, activity: String, locator: Boolean = false): String = when {
        code == DEL -> text.dropLast(1)
        code == OK -> text
        locator -> if (text.length < LOCATOR_MAX && locatorAllows(text, code)) text + code.uppercase() else text
        activity == Journals.CB -> if (text.length < 64) text + code else text
        else -> if (text.length < 20 && code != SPACE && code != "-") text + code.uppercase() else text
    }

    /** Masque AA00aa00 : champ (A-R), carré (0-9), sous-carré (A-X), sous-sous-carré (0-9). */
    fun locatorAllows(text: String, code: String): Boolean {
        val c = code.singleOrNull()?.uppercaseChar() ?: return false
        return when (text.length) {
            0, 1 -> c in 'A'..'R'
            2, 3, 6, 7 -> c in '0'..'9'
            4, 5 -> c in 'A'..'X'
            else -> false
        }
    }

    private val ONLY_DIGIT = Regex("^[0-9]$")
    private val PREFIX = Regex("^[0-9]?([A-Z]+)$")
    private val AREA = Regex("^[0-9]?[A-Z]+[0-9]+$")
    private val SUFFIX = Regex("^[0-9]?[A-Z]+[0-9]+([A-Z]+)$")

    /**
     * Aspect d'une touche d'après la structure préfixe + chiffre + suffixe (RA, analyse en service). Mise en avant SANS
     * blocage : une touche atténuée reste active. Locator : touches hors masque hors service. CB ou « Indicatif spécial » :
     * tout normal.
     */
    fun hint(text: String, code: String, activity: String, special: Boolean, locator: Boolean = false): KeyHint {
        if (code == DEL || code == OK) return KeyHint.NORMAL
        if (locator) return if (text.length < LOCATOR_MAX && locatorAllows(text, code)) KeyHint.NORMAL else KeyHint.OFF
        if (activity == Journals.CB || special) return KeyHint.NORMAL
        val c = code.singleOrNull() ?: return KeyHint.NORMAL
        val letter = c in ABC
        val digit = c in DIGITS
        val slash = c == '/'
        if (text.isEmpty()) return if (slash) KeyHint.DIM else KeyHint.NORMAL
        val token = text.substringAfterLast('/')
        if (token.length < text.length) return KeyHint.NORMAL         // après « / » : suffixe ou préfixe d'emprunt
        fun dimIf(b: Boolean) = if (b) KeyHint.DIM else KeyHint.NORMAL
        PREFIX.find(token)?.let { m -> return if (m.groupValues[1].length >= 2) dimIf(letter) else KeyHint.NORMAL }
        if (ONLY_DIGIT.matches(token)) return dimIf(digit || slash)
        if (AREA.matches(token)) return dimIf(digit || slash)
        SUFFIX.find(token)?.let { m -> return dimIf(digit || (letter && m.groupValues[1].length >= 4)) }
        return KeyHint.NORMAL
    }
}
