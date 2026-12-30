// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put
import java.util.Base64
import kotlin.math.roundToInt

/*
 * Waterfall du module SDR dans l'application (lot S1c-1, docs/sdr-cahier-des-charges.md § 19 ; protocole § 18).
 * Mêmes règles que la page (static/sdr.js) : lignes `sdr_line` (une case uint8 par point, -150 + 0,5 × valeur
 * dBFS), état `sdr_state`, canaux de fond (lot MC2d). Le module n'a AUCUN droit sur le poste : « SDR -> TRX » est
 * une commande de fréquence ordinaire de l'opérateur (refusée pendant l'émission par la station).
 */

/** Une ligne du waterfall : centre et largeur de la fenêtre montrée, cases (0..255), niveau du canal écouté. */
class SdrLine(val centerHz: Long, val spanHz: Long, val bins: ByteArray, val levelDb: Double?) {
    val size: Int get() = bins.size
    fun value(i: Int): Int = bins[i].toInt() and 0xFF
    val lowHz: Long get() = centerHz - spanHz / 2
    val highHz: Long get() = centerHz + spanHz / 2
}

/** Canal de fond du SDR (champ `channels` de l'état, lots MC2a à MC2d). */
data class SdrChannel(val freqHz: Long, val mode: String, val bwHz: Long, val usage: String, val state: String, val reason: String)

/** Repère d'un canal sur la fenêtre montrée : bord gauche et largeur en fraction (0..1). */
data class SdrMark(val left: Float, val width: Float, val label: String, val active: Boolean)

/** État du SDR tel que l'application l'affiche ; null dans RigState = pas offert (ou visiteur). */
data class SdrStatus(
    val state: String = "",
    val serial: String = "",
    val code: String = "",
    val detail: String = "",
    val centerHz: Long? = null,
    val fsHz: Long? = null,
    val dfreqHz: Long? = null,
    val mode: String = "",
    val zoom: Int = 1,
    val zoomOffHz: Long = 0,
    val cpu: Double? = null,
    val channels: List<SdrChannel> = emptyList(),
    /** Vue ouverte (l'application a demandé `watch`). */
    val watching: Boolean = false,
    /** Dernier refus d'un réglage (texte dans la langue de l'opérateur), vide sinon. */
    val notice: String = "",
    /** Son du SDR offert par la station (fonction « sdr_audio ») et écoute confirmée par la station (lot S1c-2). */
    val audioOffered: Boolean = false,
    val listening: Boolean = false,
    /** Le module démodule (`audio` de l'état : faux au bridage de niveau 1 ou plus). */
    val demodulating: Boolean = true,
) {
    /** Fenêtre montrée par le waterfall (zoom compris), ou null. */
    val viewCenterHz: Long? get() = centerHz?.let { it + if (zoom > 1) zoomOffHz else 0 }
    val viewSpanHz: Long? get() = fsHz?.let { it / maxOf(1, zoom) }
}

object Sdrs {
    val MODES = listOf("USB", "LSB", "AM", "NFM", "CW")
    val ZOOMS = listOf(1, 2, 4, 8, 16, 32, 64)
    const val DEFAULT_RANGE_DB = 50
    private val CHAN_WHY = listOf("hors_plage", "charge", "source_reservee")

    private fun str(o: JsonObject, k: String) = (o[k] as? JsonPrimitive)?.contentOrNull.orEmpty()
    private fun long(o: JsonObject, k: String) = (o[k] as? JsonPrimitive)?.let { it.longOrNull ?: it.doubleOrNull?.toLong() }

    fun levelDb(v: Int): Double = -150.0 + 0.5 * v

    /** Ligne `sdr_line` (données du message du module) ; null si illisible. */
    fun parseLine(d: JsonObject): SdrLine? {
        if (str(d, "kind") != "sdr_line") return null
        val c = long(d, "c") ?: return null
        val s = long(d, "s")?.takeIf { it > 0 } ?: return null
        val bins = try { Base64.getDecoder().decode(str(d, "d")) } catch (_: IllegalArgumentException) { return null }
        if (bins.isEmpty()) return null
        return SdrLine(c, s, bins, (d["l"] as? JsonPrimitive)?.doubleOrNull)
    }

    /** État `sdr_state` ; `previous` garde la vue ouverte et le dernier refus. */
    fun parseState(d: JsonObject, previous: SdrStatus?): SdrStatus? {
        if (str(d, "kind") != "sdr_state") return null
        val channels = (d["channels"] as? JsonArray)?.mapNotNull { it as? JsonObject }?.mapNotNull { c ->
            val f = long(c, "freq_hz") ?: return@mapNotNull null
            SdrChannel(f, str(c, "mode"), long(c, "bw_hz") ?: 0, str(c, "usage"), str(c, "state"), str(c, "reason"))
        }.orEmpty()
        return SdrStatus(
            state = str(d, "state"), serial = str(d, "serial"), code = str(d, "code"), detail = str(d, "detail"),
            centerHz = long(d, "center"), fsHz = long(d, "fs")?.takeIf { it > 0 }, dfreqHz = long(d, "dfreq"),
            mode = str(d, "mode"), zoom = ((d["zoom"] as? JsonPrimitive)?.intOrNull ?: 1).coerceAtLeast(1),
            zoomOffHz = long(d, "zoom_off") ?: 0,
            cpu = (d["cpu_total"] as? JsonPrimitive)?.doubleOrNull ?: (d["cpu"] as? JsonPrimitive)?.doubleOrNull,
            channels = channels, watching = previous?.watching ?: false, notice = previous?.notice.orEmpty(),
            audioOffered = previous?.audioOffered ?: false, listening = previous?.listening ?: false,
            demodulating = (d["audio"] as? JsonPrimitive)?.booleanOrNull ?: true,
        )
    }

    fun mhz(hz: Long?, digits: Int): String = hz?.let { Format.decimal(it / 1e6, digits) } ?: "—"

    /** Ligne d'état sous le waterfall. */
    fun stateText(s: SdrStatus?): String = when (s?.state) {
        null, "" -> Tr.t("sdrview.waiting")
        "running" -> Tr.t("sdrview.state_running", "serial" to s.serial, "center" to mhz(s.centerHz, 3), "fs" to mhz(s.fsHz, 1)) +
            (s.cpu?.let { " — CPU " + it.roundToInt() + " %" } ?: "")   // i18n-ok
        "idle" -> Tr.t("sdrview.state_idle")
        "starting" -> Tr.t("sdrview.state_starting")
        "suspended" -> Tr.t("sdrview.state_suspended")
        "error" -> Tr.t("sdrview.state_error", "cause" to s.detail.ifEmpty { s.code }.ifEmpty { "?" })
        else -> Tr.t("sdrview.state_other", "state" to s.state)
    }

    /** Fréquence écoutée et mode (« Écoute 14,2300 MHz USB »), vide sans écoute connue. */
    fun listenText(s: SdrStatus?): String =
        if (s?.dfreqHz == null) "" else Tr.t("sdrview.listen", "freq" to mhz(s.dfreqHz, 4), "mode" to s.mode)

    // ---- canaux de fond (mêmes textes que la page : domaine « shared ») ----
    fun chanLabel(c: SdrChannel): String {
        val u = c.usage.substringBefore(':').filter { it.isLetterOrDigit() || it == '_' || it == '-' }
        return if (u.isEmpty()) "?" else u.uppercase()   // i18n-ok
    }

    fun chanText(c: SdrChannel): String {
        val head = (chanLabel(c) + " " + mhz(c.freqHz, 3) + " MHz " + c.mode.uppercase()).trim()   // i18n-ok
        return when (c.state) {
            "actif" -> Tr.t("sdr.chan_active", "chan" to head)
            "suspendu" -> Tr.t("sdr.chan_waiting", "chan" to head,
                               "why" to if (c.reason in CHAN_WHY) Tr.t("sdr.chan_why_${c.reason}") else Tr.t("sdr.chan_why_other"))
            else -> Tr.t("sdr.chan_opening", "chan" to head)
        }
    }

    fun channelsText(s: SdrStatus?): String {
        if (s == null || s.state != "running" || s.channels.isEmpty()) return ""
        return Tr.t("sdr.chan_title", "list" to s.channels.joinToString(" · ") { chanText(it) })
    }

    /** Repères des canaux sur la fenêtre montrée (USB au-dessus de la fréquence, LSB en dessous, le reste centré). */
    fun channelMarks(s: SdrStatus?, centerHz: Long, spanHz: Long): List<SdrMark> {
        if (s == null || spanHz <= 0) return emptyList()
        val low = centerHz - spanHz / 2.0
        return s.channels.mapNotNull { c ->
            val bw = if (c.bwHz > 0) c.bwHz.toDouble() else 3000.0
            val lo = when (c.mode.lowercase()) { "usb" -> c.freqHz.toDouble(); "lsb" -> c.freqHz - bw; else -> c.freqHz - bw / 2 }
            if (lo + bw < low || lo > low + spanHz) null
            else SdrMark(((lo - low) / spanHz).toFloat(), (bw / spanHz).toFloat(), chanLabel(c), c.state == "actif")
        }
    }

    // ---- réglages envoyés (`set`), mêmes règles que la page ----
    /** Écouter `hz` : la fréquence seule si elle est dans la fenêtre (95 %), sinon le centre la suit. */
    fun tuneArgs(hz: Long, centerHz: Long?, spanHz: Long?): JsonObject = buildJsonObject {
        if (centerHz == null || spanHz == null || spanHz <= 0 || kotlin.math.abs(hz - centerHz) > spanHz * 0.475) put("center_hz", hz)
        put("dfreq_hz", hz)
    }

    fun zoomStep(current: Int, dir: Int): Int? {
        val i = ZOOMS.indexOf(current).coerceAtLeast(0) + if (dir > 0) 1 else -1
        return ZOOMS.getOrNull(i)
    }

    fun nextMode(mode: String): String = MODES[(MODES.indexOf(mode.uppercase()) + 1).mod(MODES.size)]

    /** Fréquence sous le doigt (fraction 0..1 de la fenêtre), arrondie au kHz comme la page (étape 545). */
    fun frequencyAt(fraction: Float, line: SdrLine): Long {
        val hz = line.lowHz + (fraction.coerceIn(0f, 1f) * line.spanHz).toLong()
        return (hz + 500) / 1000 * 1000
    }

    // ---- couleurs : du plancher (noir) au plancher + dynamique (blanc), plancher = 20e centile ----
    fun floorDb(line: SdrLine): Double {
        val sorted = IntArray(line.size) { line.value(it) }.also { it.sort() }
        return levelDb(sorted[(sorted.size * 0.2).toInt().coerceAtMost(sorted.size - 1)])
    }

    fun colorT(v: Int, floor: Double, rangeDb: Int): Float =
        ((levelDb(v) - (floor - 3)) / (if (rangeDb > 0) rangeDb else DEFAULT_RANGE_DB)).toFloat().coerceIn(0f, 1f)

    /** Balance TRX / SDR (-100 = TRX seul, +100 = SDR seul) -> facteurs de volume (TRX, SDR), comme la page. */
    fun balanceGains(balance: Int): Pair<Double, Double> {
        val v = balance.coerceIn(-100, 100) / 100.0
        return Pair(if (v > 0) 1 - v else 1.0, if (v < 0) 1 + v else 1.0)
    }

    /** Priorité TRX (lot S1b-4) : son du SDR baissé de 12 dB tant que le squelch du POSTE est ouvert (= sdr.js). */
    const val PRIORITY_GAIN = 0.25

    fun priorityFactor(on: Boolean, squelchOpen: Boolean?): Double = if (on && squelchOpen == true) PRIORITY_GAIN else 1.0

    /** Remarque sous la balance : SDR baissé, ou priorité sans effet (squelch du poste non lu) ; vide sinon. */
    fun priorityText(on: Boolean, squelchOpen: Boolean?): String = when {
        !on || squelchOpen == false -> ""
        squelchOpen == true -> Tr.t("sdr.prio_on")
        else -> Tr.t("sdr.prio_no_dcd")
    }

    /** Texte de l'écoute du SDR (bouton), vide si la station n'offre pas le son. */
    fun listenLabel(s: SdrStatus?): String = when {
        s == null || !s.audioOffered -> ""
        s.listening -> Tr.t("sdrview.listen_off")
        else -> Tr.t("sdrview.listen_on")
    }

    /** Remarque sur le son : bridé par la station (niveau 1 ou plus), sinon vide. */
    fun audioNote(s: SdrStatus?): String =
        if (s != null && s.listening && s.state == "running" && !s.demodulating) Tr.t("sdrview.audio_held") else ""

    /** Réponse d'un réglage accepté : l'état renvoyé (`data`) ; null sinon. */
    fun stateOfResult(raw: JsonObject): JsonObject? =
        (raw["data"] as? JsonObject)?.let { d -> if (d["kind"] == null) JsonObject(d + ("kind" to JsonPrimitive("sdr_state"))) else d }
}
