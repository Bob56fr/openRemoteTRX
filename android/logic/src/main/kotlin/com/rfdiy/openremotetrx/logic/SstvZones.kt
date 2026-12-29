// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull

/**
 * Zone de texte d'un gabarit SSTV (lot SS5, docs/sstv-cahier-des-charges.md § 21) : rectangle en points de l'image où
 * le téléphone écrit un texte à l'envoi, champs remplis (`{CALL}`, `{TO}`…). Rangée et vérifiée par la station
 * (sstv/templates.py `clean_zones`) ; relue ici sans confiance (bornes refaites).
 */
data class SstvZone(
    val x: Int, val y: Int, val w: Int, val h: Int, val text: String, val size: Int,
    /** Couleur ARGB opaque. */
    val color: Int, val align: String, val bold: Boolean, val outline: Boolean,
) {
    companion object {
        private val COLOR = Regex("#[0-9a-fA-F]{6}")

        fun of(o: JsonObject?, width: Int, height: Int): SstvZone? {
            o ?: return null
            fun i(k: String) = (o[k] as? JsonPrimitive)?.intOrNull
            fun b(k: String) = (o[k] as? JsonPrimitive)?.booleanOrNull
            val x = i("x")?.takeIf { it in 0..width - 8 } ?: return null
            val y = i("y")?.takeIf { it in 0..height - 8 } ?: return null
            val w = i("w")?.takeIf { it in 8..width - x } ?: return null
            val h = i("h")?.takeIf { it in 8..height - y } ?: return null
            val text = (o["text"] as? JsonPrimitive)?.contentOrNull?.take(SstvZones.TEXT_MAX)?.takeIf { it.isNotBlank() } ?: return null
            val c = (o["color"] as? JsonPrimitive)?.contentOrNull?.takeIf { COLOR.matches(it) } ?: "#ffffff"
            val align = (o["align"] as? JsonPrimitive)?.contentOrNull?.takeIf { it in SstvZones.ALIGNS } ?: "center"
            return SstvZone(x, y, w, h, text, (i("size") ?: 20).coerceIn(8, 64),
                            (0xFF000000.toInt() or c.substring(1).toInt(16)), align, b("bold") ?: true, b("outline") ?: true)
        }

        fun list(e: Any?, width: Int, height: Int): List<SstvZone> =
            (e as? JsonArray)?.mapNotNull { of(it as? JsonObject, width, height) }?.take(SstvZones.MAX).orEmpty()
    }
}

/**
 * Règles du dessin des zones, À L'IDENTIQUE de la page (gateway/api/static/sstv.js : fillZone, fitSize, zoneAnchor) :
 * toute modification touche les deux et leurs tests (SstvZonesTest, tests/js/sstv_test.js).
 */
object SstvZones {
    val FIELDS = listOf("CALL", "TO", "RST", "DATE", "TIME", "FREQ", "MODE", "LOC")
    val ALIGNS = listOf("left", "center", "right")
    const val MAX = 8
    const val TEXT_MAX = 60
    private val FIELD = Regex("\\{([A-Z]+)\\}")
    private val CONTROL = Regex("[\\u0000-\\u001f\\u007f]")

    /** Texte de la zone, champs remplis ; champ vide = retiré, champ inconnu gardé tel quel, espaces réunies. */
    fun fill(text: String, values: Map<String, String>): String =
        FIELD.replace(text) { m ->
            val k = m.groupValues[1]
            if (k !in FIELDS) m.value else CONTROL.replace(values[k].orEmpty(), "").take(20)
        }.split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ").take(120)

    /** Taille du texte : celle de la zone (jamais plus haute qu'elle), réduite d'un point à la fois jusqu'à tenir dans
     * la largeur moins 4 points ; 8 au moins. [measure] (texte, taille) = largeur en points. */
    fun fitSize(z: SstvZone, text: String, measure: (String, Int) -> Float): Int {
        var size = minOf(z.size, z.h)
        while (size > 8 && measure(text, size) > z.w - 4) size -= 1
        return maxOf(8, size)
    }

    /** Point d'ancrage (milieu vertical) selon l'alignement. */
    fun anchor(z: SstvZone): Pair<Float, Float> {
        val x = when (z.align) { "left" -> z.x + 2f; "right" -> z.x + z.w - 2f; else -> z.x + z.w / 2f }
        return x to z.y + z.h / 2f
    }

    /** Épaisseur du contour noir (lisible sur n'importe quelle photo). */
    fun outlineWidth(size: Int): Float = maxOf(2, Math.round(size / 6f)).toFloat()

    /** Valeurs des champs au moment de la composition (UTC). */
    fun values(callsign: String, to: String, rst: String, freqHz: Long?, modeLabel: String, locator: String,
               nowMs: Long): Map<String, String> {
        val u = Sstvs.utc(nowMs)
        return mapOf("CALL" to callsign, "TO" to to.trim().uppercase(), "RST" to rst.trim(), "DATE" to u.date,
                     "TIME" to u.time.take(5) + "Z", "FREQ" to (freqHz?.takeIf { it > 0 }?.let { "%.3f".format(java.util.Locale.ROOT, it / 1e6) } ?: ""),
                     "MODE" to modeLabel, "LOC" to locator)
    }

    /** La zone utilise ce champ (pour ne montrer que les cases utiles : correspondant, report). */
    fun uses(zones: List<SstvZone>, field: String): Boolean = zones.any { "{$field}" in it.text }
}
