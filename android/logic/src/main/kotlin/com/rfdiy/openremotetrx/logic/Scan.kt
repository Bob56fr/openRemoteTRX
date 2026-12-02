// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.ScanTemplate
import com.rfdiy.openremotetrx.protocol.ScanExclude
import com.rfdiy.openremotetrx.protocol.ScanHeard
import com.rfdiy.openremotetrx.protocol.ScanZone
import com.rfdiy.openremotetrx.protocol.ScanMessage

/** Vue du scan de fréquences (message `scan`, station 0.333.0+, docs/scan-cahier-des-charges.md, lot SC4).
 *  Le scan est piloté par la STATION (réception seule) ; l'application n'en est que la télécommande. */
data class ScanView(
    val active: Boolean,
    /** Scan lancé par CET opérateur (boutons Passer / Arrêter) ; un autre opérateur voit le bandeau et peut l'arrêter. */
    val mine: Boolean,
    val phase: String,
    /** Bandeau toujours visible pendant le scan (le silence ne doit jamais faire croire à une panne). */
    val banner: String,
    /** Son coupé côté téléphone : recherche en cours et « Silence pendant la recherche » choisi au lancement. */
    val mute: Boolean,
    /** Avertissement de bande latérale (LSB sous 10 MHz) ; vide = rien. */
    val sideband: String,
    /** Dernière fin (« Scan arrêté : … »), montrée sous le bandeau après l'arrêt ; vide = rien. */
    val ended: String,
    val canSkip: Boolean,
    /** Scan guidé : une station est présentée son ouvert ; « Rester » l'arrête sur cette station. */
    val presenting: Boolean = false,
    /** Station présentée (bouton « Exclure ») : fréquence et mode reconnu ; null hors présentation. */
    val presentHz: Long? = null,
    val presentMode: String? = null,
    /** Stations entendues pendant ce scan (à la place des mémoires) ; toucher = arrêt du scan et QSY. */
    val heard: List<HeardRow> = emptyList(),
)

/** Ligne « 27.555.00  USB  S7  ★★ » ; `fresh` faux = plus vue à la dernière acquisition (grisée, plus bas). */
data class HeardRow(val hz: Long, val mode: String?, val text: String, val stars: String, val fresh: Boolean)

/** Choix de l'opérateur pour lancer un scan (fenêtre « Scan de fréquences »), gardés dans le téléphone. */
data class ScanChoice(
    val source: String = "memories",
    val favoritesOnly: Boolean = false,
    val stepHz: Int = 0,                   // 0 = pas proposé par la station (5 kHz CB, 1 kHz amateur)
    val dwellMs: Int = 1_000,
    val hangS: Double = 5.0,
    val resume: String = "resume",
    val silence: Boolean = true,
    /** Guidé par le waterfall du poste (toute la bande seulement, si la station l'annonce). */
    val spectrum: Boolean = true,
    /** Scan guidé : acquisition large du waterfall (10 à 60 s) et présentation de chaque station (5 à 60 s). */
    val acquireS: Int = 20,
    val presentS: Int = 10,
    /** Zone de la plage (`hello.scan_zones`, ex. « dx ») ; vide = toute la plage. */
    val zone: String = "",
    /** Plage choisie (modèle de scan), en kHz ; null = toute la bande (ou la zone). */
    val lowKhz: Long? = null,
    val highKhz: Long? = null,
    /** Modes cherchés par le scan guidé (tous par défaut). */
    val modes: Set<String> = Scan.MODES.toSet(),
)

object Scan {
    val PHASES = setOf("preparing", "searching", "acquiring", "identifying", "listening", "pause", "watching", "stopped")
    val ACQUIRES = listOf(10, 20, 30, 60)
    val PRESENTS = listOf(5, 10, 20, 30, 60)
    private val MUTED = setOf("searching", "acquiring", "identifying")      // son ouvert seulement sur une station
    private val SIGNAL_MODES = setOf("AM", "FM", "LSB", "USB")
    val REASONS = setOf("user", "stop", "ptt", "qsy", "owner_left", "local", "rig", "cut", "tx", "found", "error",
                        "station_stop")
    /** Pas proposés (Hz) ; 0 = celui de la station. */
    val STEPS = listOf(0, 500, 1_000, 2_500, 5_000, 10_000, 12_500, 25_000)
    val DWELLS = listOf(1_000, 2_000, 3_000)          // écoute par canal (demande du 2026-12-02 : 1 s par défaut)
    val HANGS = listOf(0.0, 2.0, 5.0, 10.0, 20.0)

    /** Zones proposées quand le poste est dans leur plage (« Zone DX » sur le 27 MHz). */
    fun zones(offered: List<ScanZone>, freqHz: Long?): List<ScanZone> =
        if (freqHz == null) emptyList() else offered.filter { freqHz in it.rangeLowHz..it.rangeHighHz && it.lowHz < it.highHz }

    /** Libellé d'une zone : texte `scan.zone_<id>` s'il existe, sinon l'identifiant. */
    fun zoneText(z: ScanZone): String = Tr.t("scan.zone_${z.id}", "low" to Format.decimal(z.lowHz / 1e6, 3),
                                             "high" to Format.decimal(z.highHz / 1e6, 3))

    val MODES = listOf("USB", "LSB", "AM", "FM")

    /** Modèle chargé dans la fenêtre de lancement (scan guidé de toute la bande ou d'une plage). */
    fun fromTemplate(t: ScanTemplate, base: ScanChoice): ScanChoice = base.copy(
        source = "range", spectrum = true, zone = "",                                       // i18n-ok
        lowKhz = t.lowHz?.let { it / 1000 }, highKhz = t.highHz?.let { it / 1000 },
        modes = t.modes.filter { it in MODES }.toSet().ifEmpty { MODES.toSet() },
        acquireS = t.acquireS, presentS = t.presentS, resume = t.resume, silence = t.silence,
    )

    fun toTemplate(name: String, c: ScanChoice): ScanTemplate = ScanTemplate(
        name = name.trim().take(40), lowHz = c.lowKhz?.takeIf { c.highKhz != null }?.let { it * 1000 },
        highHz = c.highKhz?.takeIf { c.lowKhz != null }?.let { it * 1000 },
        modes = MODES.filter { it in c.modes }.ifEmpty { MODES }, acquireS = c.acquireS, presentS = c.presentS,
        resume = if (c.resume == "stop") "stop" else "resume", silence = c.silence,                       // i18n-ok
    )

    /** Plage saisie valable : basse < haute, 5 kHz au moins (la station vérifie la bande et le segment). */
    fun rangeOk(c: ScanChoice): Boolean =
        (c.lowKhz == null && c.highKhz == null) || (c.lowKhz != null && c.highKhz != null && c.highKhz - c.lowKhz >= 5)

    /** Même règle que la station : à moins de 1 kHz et du même mode. */
    fun excluded(list: List<ScanExclude>, hz: Long, mode: String?): Boolean =
        mode != null && list.any { kotlin.math.abs(it.hz - hz) < 1_000 && it.mode == mode }

    fun excludeText(e: ScanExclude): String = Radio.formatIcom(e.hz) + "  " + e.mode

    /** « Liste commencée il y a 3 min » ; vide sans liste. */
    fun heardAge(since: Long?, now: Long): String =
        if (since == null) "" else Tr.t("scan.heard_age", "min" to maxOf(0L, (now - since) / 60_000).toString())

    /** « S7 » ou « S9+10 » d'après le S-mètre en dB par rapport à S9 ; vide sans mesure. */
    fun sLabel(db: Double?): String = when {
        db == null -> ""
        db <= 0 -> "S" + Math.round(9 + db / 6).coerceIn(0, 9)                           // i18n-ok
        else -> "S9+" + Math.round(db)                                                       // i18n-ok
    }

    fun heardRow(h: ScanHeard): HeardRow {
        val mode = h.mode?.takeIf { it in SIGNAL_MODES }
        val text = listOf(Radio.formatIcom(h.hz), mode.orEmpty(), sLabel(h.sDb)).filter { it.isNotEmpty() }.joinToString("  ")
        return HeardRow(h.hz, mode, text, "★".repeat(h.stars.coerceIn(0, 3)), h.fresh)
    }

    fun reasonText(reason: String?): String = when (reason) {
        null, "" -> ""
        in REASONS -> Tr.t("scan.reason_$reason")
        else -> Texts.refusal(reason, "")                             // motif de refus de la station (scan_tuner...)
    }

    /** Vue du dernier message `scan` ; `silence` = choix de l'opérateur au lancement (vrai par défaut). */
    fun view(msg: ScanMessage?, me: String?, silence: Boolean = true): ScanView? {
        if (msg == null) return null
        val phase = if (msg.phase in PHASES) msg.phase else "searching"
        val mine = msg.owner != null && msg.owner == me
        val range = msg.range?.name?.take(24).orEmpty()
        val freq = msg.hz?.let { Radio.formatIcom(it) }.orEmpty()
        if (!msg.active) {
            val why = reasonText(msg.reason)
            val ended = if (why.isEmpty()) "" else Tr.t("scan.stopped", "reason" to why) +
                (if (msg.differences.isNotEmpty())
                    " · " + Tr.t("scan.not_restored", "list" to msg.differences.take(4).joinToString(", ") { it.take(60) })
                 else "")
            return ScanView(false, mine, "stopped", "", false, "", ended, false)
        }
        val owner = msg.owner
        val signal = msg.signalMode?.takeIf { it in SIGNAL_MODES && phase in setOf("listening", "pause") }   // i18n-ok
        val left = msg.presentLeft?.takeIf { phase == "listening" && msg.spectrum }?.let { " · $it s" }.orEmpty()
        val guided = when {
            signal != null -> " · $signal$left"
            phase == "acquiring" -> " · " + Tr.t("scan.acquiring", "s" to (msg.acquiredS ?: 0).toString(),
                                                   "t" to (msg.acquireS ?: 0).toString()) +
                ((msg.windows ?: 1).takeIf { it > 1 }?.let { " (${(msg.windowIndex ?: 0) + 1}/$it)" }.orEmpty())
            msg.spectrum -> " · " + Tr.t("scan.guided", "n" to (msg.candidates ?: 0).toString()) + left
            else -> left
        }
        val banner = (if (mine || owner == null)
            Tr.t("scan.banner", "range" to range, "freq" to freq, "phase" to Tr.t("scan.phase_$phase"))
        else Tr.t("scan.banner_other", "owner" to owner.take(24), "range" to range, "freq" to freq)) + guided
        val sideband = msg.sideband?.takeIf { it == "LSB" || it == "USB" }?.let {
            Tr.t("scan.sideband", "sideband" to it, "mode" to (if (it == "LSB") "USB" else "LSB"))
        }.orEmpty()
        return ScanView(
            active = true, mine = mine, phase = phase, banner = banner,
            mute = silence && phase in MUTED, sideband = sideband, ended = "",
            canSkip = phase == "listening" || phase == "pause" || phase == "identifying",
            presenting = msg.spectrum && phase == "listening",
            presentHz = msg.hz.takeIf { msg.spectrum && phase == "listening" && signal != null },
            presentMode = signal.takeIf { msg.spectrum && phase == "listening" },
            heard = msg.heard.filter { it.hz > 0 }.take(30).map { heardRow(it) },
        )
    }
}
