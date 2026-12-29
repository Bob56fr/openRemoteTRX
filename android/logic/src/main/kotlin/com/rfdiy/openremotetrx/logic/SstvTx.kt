// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.Command
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import java.util.Base64
import kotlin.math.roundToInt

/**
 * Émission SSTV depuis l'application (lot SS2b ; docs/sstv-cahier-des-charges.md § 6, § 17 ; docs/protocole.md
 * § 30.1). Le SON est fabriqué par la station : l'application n'envoie qu'une image PNG à la taille exacte du mode
 * (`sstv_upload`, morceaux base64), l'autorisation du TOT réservé (`sstv_tot_ack`, une fois au passage en mode SSTV),
 * puis « Émettre » (`sstv_send`, UNE prise d'émission normale vérifiée par la station) et STOP (`sstv_stop`).
 * Rien ici ne décide d'une émission : la station refuse ou accepte, l'état affiché est celui qu'elle renvoie.
 */
object SstvTxs {
    /** Morceau de `sstv_upload` (caractères base64) et nombre de morceaux au plus : limites de la station. */
    const val CHUNK = 48_000
    const val PARTS_MAX = 12
    /** PNG le plus lourd que la station accepte (12 morceaux de 48 000 caractères base64). */
    const val PNG_MAX = CHUNK / 4 * 3 * PARTS_MAX

    /** Morceaux base64 d'un PNG ; null s'il est vide ou trop lourd. */
    fun chunks(png: ByteArray): List<String>? {
        if (png.isEmpty() || png.size > PNG_MAX) return null
        val b64 = Base64.getEncoder().encodeToString(png)
        return b64.chunked(CHUNK).takeIf { it.size in 1..PARTS_MAX }
    }

    /**
     * Rectangle de la photo (gauche, haut, largeur, hauteur) recadrée AU CENTRE au format du mode (5:4 ou 4:3) :
     * rien n'est déformé, la plus grande zone possible est gardée.
     */
    fun centerCrop(srcW: Int, srcH: Int, dstW: Int, dstH: Int): IntArray {
        if (srcW <= 0 || srcH <= 0 || dstW <= 0 || dstH <= 0) return intArrayOf(0, 0, maxOf(srcW, 0), maxOf(srcH, 0))
        return if (srcW.toLong() * dstH > srcH.toLong() * dstW) {           // photo plus large que le cadre
            val w = (srcH.toLong() * dstW / dstH).toInt().coerceIn(1, srcW)
            intArrayOf((srcW - w) / 2, 0, w, srcH)
        } else {
            val h = (srcW.toLong() * dstH / dstW).toInt().coerceIn(1, srcH)
            intArrayOf(0, (srcH - h) / 2, srcW, h)
        }
    }
}

/**
 * Cadrage choisi au doigt (lot SS4, cahier § 7.3) : agrandissement (1 = la plus grande zone au format du mode, 8 au
 * plus) et centre de la zone dans la photo (points de la photo). La zone reste toujours DANS la photo.
 */
data class SstvCrop(val zoom: Float = 1f, val cx: Float = Float.NaN, val cy: Float = Float.NaN)

object SstvCrops {
    const val ZOOM_MAX = 8f

    /** Rectangle (gauche, haut, largeur, hauteur) de la photo gardé pour ce cadrage, au format dstW × dstH. */
    fun rect(srcW: Int, srcH: Int, dstW: Int, dstH: Int, c: SstvCrop): IntArray {
        val base = SstvTxs.centerCrop(srcW, srcH, dstW, dstH)
        val z = c.zoom.coerceIn(1f, ZOOM_MAX)
        val w = (base[2] / z).toInt().coerceIn(1, maxOf(1, srcW))
        val h = (base[3] / z).toInt().coerceIn(1, maxOf(1, srcH))
        val cx = if (c.cx.isNaN()) srcW / 2f else c.cx
        val cy = if (c.cy.isNaN()) srcH / 2f else c.cy
        val left = (cx - w / 2f).toInt().coerceIn(0, maxOf(0, srcW - w))
        val top = (cy - h / 2f).toInt().coerceIn(0, maxOf(0, srcH - h))
        return intArrayOf(left, top, w, h)
    }

    /**
     * Geste sur l'éditeur : déplacement [panX], [panY] (points de l'écran), agrandissement [zoomBy], cadre affiché de
     * [boxW] points de large. Le centre revient dans la photo (jamais de bord vide).
     */
    fun gesture(srcW: Int, srcH: Int, dstW: Int, dstH: Int, c: SstvCrop, panX: Float, panY: Float, zoomBy: Float, boxW: Float): SstvCrop {
        val before = rect(srcW, srcH, dstW, dstH, c)
        val k = if (boxW > 0f) before[2] / boxW else 0f              // points de la photo par point de l'écran
        val moved = SstvCrop((c.zoom * zoomBy).coerceIn(1f, ZOOM_MAX),
            before[0] + before[2] / 2f - panX * k, before[1] + before[3] / 2f - panY * k)
        val r = rect(srcW, srcH, dstW, dstH, moved)
        return moved.copy(cx = r[0] + r[2] / 2f, cy = r[1] + r[3] / 2f)
    }
}

/** Un mode proposé à l'émission (champ `tx.modes` de la station). */
data class SstvTxMode(
    val name: String, val label: String, val seconds: Double, val width: Int, val height: Int,
    val totS: Int, val allowed: Boolean, val needsAck: Boolean,
) {
    companion object {
        private val NAME = Regex("[a-z0-9_]{1,16}")

        fun of(o: JsonObject?): SstvTxMode? {
            o ?: return null
            fun s(k: String) = (o[k] as? JsonPrimitive)?.contentOrNull
            fun i(k: String) = (o[k] as? JsonPrimitive)?.intOrNull
            val name = s("name")?.takeIf { NAME.matches(it) } ?: return null
            val w = i("width")?.takeIf { it in 1..1024 } ?: return null
            val h = i("height")?.takeIf { it in 1..1024 } ?: return null
            return SstvTxMode(name, (s("label") ?: name).take(24), (o["seconds"] as? JsonPrimitive)?.doubleOrNull ?: 0.0,
                w, h, i("tot_s") ?: 0, (o["allowed"] as? JsonPrimitive)?.booleanOrNull == true,
                (o["needs_ack"] as? JsonPrimitive)?.booleanOrNull != false)
        }
    }
}

/** Ce que le cadre « Émission SSTV » de l'onglet affiche ; null = émission SSTV non offerte par la station. */
data class SstvTxState(
    /** Modes que l'opérateur peut choisir maintenant (permis, et autorisés si au-delà de son TOT). */
    val modes: List<SstvTxMode>,
    /** Modes refusés faute d'autorisation du TOT (proposés de nouveau par « Autoriser les modes longs »). */
    val longModes: List<SstvTxMode>,
    val userTotS: Int,
    val ceilingS: Int,
    /** Fenêtre d'autorisation du TOT à montrer (une fois au passage en mode SSTV) et sa question. */
    val askAck: Boolean,
    val ackText: String,
    val ack: Boolean,
    /** Mode de l'image prête SUR LA STATION, ou null. */
    val ready: String?,
    /** Envoi de l'image en cours : pourcentage, ou null. */
    val uploadPct: Int?,
    /** PNG préparé par le téléphone (aperçu à la taille réelle) et son mode. */
    val preview: ByteArray?,
    val previewMode: String?,
    /** `sstv_send` envoyé, réponse attendue. */
    val starting: Boolean,
    /** Image en cours d'émission par CE téléphone : libellé, secondes écoulées, durée, reste. */
    val sendingLabel: String,
    val elapsedS: Double,
    val seconds: Double,
    val leftS: Double,
    /** Image émise par un autre opérateur (indicatif ou compte), ou vide. */
    val otherOwner: String,
    val notice: String,
    val noticeBad: Boolean,
    val endText: String,
    val endBad: Boolean,
    /** Indicatif et locator de la station (`[journal]`), pour les zones `{CALL}` et `{LOC}` des gabarits (lot SS5). */
    val callsign: String = "",
    val locator: String = "",
) {
    val sending: Boolean get() = sendingLabel.isNotEmpty()

    override fun equals(other: Any?): Boolean = other is SstvTxState && toString() == other.toString() &&
        (preview?.contentEquals(other.preview ?: ByteArray(0)) ?: (other.preview == null))
    override fun hashCode(): Int = toString().hashCode()
}

/** Côté session : commandes de l'émission SSTV et message `sstv_tx`. Appelé par RigSession (même fil). */
class SstvTxClient {
    private var offered = false
    private var modes: List<SstvTxMode> = emptyList()
    private var userTotS = 0
    private var ceilingS = 0
    private var neededS = 0
    private var ack = false
    private var ready: String? = null
    private var asked = false
    private var otherOwner = ""
    // envoi de l'image (un morceau à la fois)
    private var upMode: String? = null
    private var upChunks: List<String> = emptyList()
    private var preview: ByteArray? = null
    private var previewMode: String? = null
    // émission
    private var starting = false
    private var sendingLabel = ""
    private var elapsedS = 0.0
    private var seconds = 0.0
    private var leftS = 0.0
    private var notice = ""
    private var noticeBad = false
    private var endText = ""
    private var endBad = false
    private var callsign = ""
    private var locator = ""

    val isOffered: Boolean get() = offered
    /** Battements à garder : `sstv_send` en route (l'image est fabriquée avant la prise) ou image de ce téléphone. */
    val wantsBeats: Boolean get() = starting || sendingLabel.isNotEmpty()
    val isSending: Boolean get() = sendingLabel.isNotEmpty() || starting

    fun reset(offeredNow: Boolean) {
        offered = offeredNow
        left()
        endText = ""; endBad = false
    }

    /** Sortie du mode SSTV ou nouvelle connexion : la station a tout oublié (autorisation, image) ; nous aussi. */
    fun left() {
        modes = emptyList(); userTotS = 0; ceilingS = 0; neededS = 0; ack = false; ready = null; asked = false
        callsign = ""; locator = ""
        otherOwner = ""; upMode = null; upChunks = emptyList(); preview = null; previewMode = null
        starting = false; sendingLabel = ""; elapsedS = 0.0; seconds = 0.0; leftS = 0.0; notice = ""; noticeBad = false
    }

    /** Champ `tx` d'une réponse de la station (action `set`, `sstv_upload`, `sstv_tot_ack`, `sstv_send`, `sstv_stop`). */
    fun onStatus(tx: JsonObject?, myId: String?) {
        tx ?: return
        if ((tx["enabled"] as? JsonPrimitive)?.booleanOrNull == false) { offered = false; return }
        fun i(k: String) = (tx[k] as? JsonPrimitive)?.intOrNull ?: 0
        modes = (tx["modes"] as? JsonArray)?.mapNotNull { SstvTxMode.of(it as? JsonObject) }?.take(16).orEmpty()
        userTotS = i("user_tot_s"); ceilingS = i("ceiling_s"); neededS = i("needed_s")
        (tx["callsign"] as? JsonPrimitive)?.contentOrNull?.let { c -> callsign = c.uppercase().filter { it.isLetterOrDigit() || it == '/' }.take(16) }
        (tx["locator"] as? JsonPrimitive)?.contentOrNull?.let { l -> locator = l.filter { it.isLetterOrDigit() }.take(6) }
        ack = (tx["ack"] as? JsonPrimitive)?.booleanOrNull == true
        ready = (tx["image"] as? JsonPrimitive)?.contentOrNull
        val s = tx["sending"] as? JsonObject
        val owner = (s?.get("owner") as? JsonPrimitive)?.contentOrNull.orEmpty()
        otherOwner = if (s != null && owner != myId) owner.take(40).ifEmpty { "?" } else ""
        if (s == null && !starting) { sendingLabel = "" }
    }

    fun view(): SstvTxState? {
        if (!offered || modes.isEmpty() && userTotS == 0) return null
        val usable = modes.filter { it.allowed && (!it.needsAck || ack) }
        val long = modes.filter { it.allowed && it.needsAck && !ack }
        val longest = modes.filter { it.allowed }.maxByOrNull { it.totS }
        val ackText = if (longest == null) "" else Tr.t("sstvtx.ack_question", "mode" to longest.label,
            "seconds" to longest.seconds.roundToInt(), "tot" to userTotS, "needed" to neededS)
        val pct = if (upMode != null && upChunks.isNotEmpty()) (100 * sentParts / upChunks.size) else null
        return SstvTxState(usable, long, userTotS, ceilingS, neededS > 0 && !ack && !asked && long.isNotEmpty(), ackText, ack,
            ready, pct, preview, previewMode, starting, sendingLabel, elapsedS, seconds, leftS, otherOwner,
            notice, noticeBad, endText, endBad, callsign, locator)
    }

    private var sentParts = 0

    /** « Non » dans la fenêtre du TOT : seuls les modes qui tiennent dans le TOT de l'opérateur restent proposés. */
    fun declineAck() { asked = true }

    /** « Autoriser les modes longs » : la fenêtre revient. */
    fun askAgain() { asked = false }

    fun ackSent() { asked = true; notice = "" }

    /** Photo préparée par le téléphone (PNG à la taille exacte du mode) : envoyée à la station morceau par morceau. */
    fun prepare(mode: SstvTxMode, png: ByteArray, send: (Command, String) -> Unit): Boolean {
        if (!offered || isSending) return false
        val chunks = SstvTxs.chunks(png)
        preview = png; previewMode = mode.name; ready = null; endText = ""
        if (chunks == null) {
            upMode = null; upChunks = emptyList()
            notice = Tr.t("sstvtx.too_big", "kb" to png.size / 1000, "max" to SstvTxs.PNG_MAX / 1000); noticeBad = true
            return false
        }
        upMode = mode.name; upChunks = chunks; sentParts = 0; notice = ""
        sendPart(0, send)
        return true
    }

    private fun sendPart(part: Int, send: (Command, String) -> Unit) {
        val mode = upMode ?: return
        send(Command.SstvUpload(mode, part, upChunks.size, upChunks[part]), "$mode:$part")
    }

    fun sendSent() { starting = true; notice = ""; endText = "" }

    /** Réponse à une commande de l'émission SSTV ; `tag` d'un morceau = « mode:numéro ». */
    fun onResult(cmd: String, tag: String, ok: Boolean, raw: JsonObject, myId: String?, refusal: () -> String,
                 send: (Command, String) -> Unit) {
        if (cmd == "sstv_send") starting = false
        if (!ok) {
            if (cmd == "sstv_upload") { upMode = null; upChunks = emptyList() }
            if (cmd == "sstv_tot_ack") asked = false
            notice = refusal(); noticeBad = true
            return
        }
        if (cmd == "sstv_upload") {
            val mode = tag.substringBefore(':')
            val part = tag.substringAfter(':').toIntOrNull() ?: return
            if (mode != upMode) return                                   // envoi remplacé par une autre photo
            sentParts = part + 1
            if ((raw["ready"] as? JsonPrimitive)?.booleanOrNull == true) {
                upMode = null; upChunks = emptyList()
                notice = Tr.t("sstvtx.ready", "mode" to (modes.firstOrNull { it.name == mode }?.label ?: mode)); noticeBad = false
            } else if (part + 1 < upChunks.size) sendPart(part + 1, send)
        }
        onStatus(raw["tx"] as? JsonObject, myId)
        if (cmd == "sstv_send") (raw["tx"] as? JsonObject)?.get("sending")?.let { s ->
            val o = s as? JsonObject ?: return@let
            sendingLabel = (o["label"] as? JsonPrimitive)?.contentOrNull.orEmpty().take(24).ifEmpty { "SSTV" }   // i18n-ok
            seconds = (o["seconds"] as? JsonPrimitive)?.doubleOrNull ?: 0.0
        }
    }

    /** Commande restée sans réponse : envoi abandonné (la photo peut être choisie de nouveau), « Émettre » débloqué. */
    fun onTimeout(cmd: String) {
        when (cmd) {
            "sstv_upload" -> { upMode = null; upChunks = emptyList(); notice = Tr.t("sstvtx.upload_no_response"); noticeBad = true }
            "sstv_send" -> { if (sendingLabel.isEmpty()) starting = false; notice = Tr.t("sstvtx.send_no_response"); noticeBad = true }
        }
    }

    /** Message `sstv_tx` (au seul propriétaire de l'image). */
    fun onMessage(raw: JsonObject) {
        fun s(k: String) = (raw[k] as? JsonPrimitive)?.contentOrNull.orEmpty()
        fun d(k: String) = (raw[k] as? JsonPrimitive)?.doubleOrNull ?: 0.0
        when (s("event")) {
            "start" -> { starting = false; sendingLabel = s("label").take(24).ifEmpty { s("mode") }; seconds = d("seconds")
                         elapsedS = 0.0; leftS = seconds; endText = "" }
            "progress" -> { if (sendingLabel.isEmpty()) sendingLabel = s("mode"); elapsedS = d("elapsed_s"); seconds = d("seconds"); leftS = d("left_s") }
            "alert" -> { notice = s("alert").take(300); noticeBad = true }
            "end" -> {
                val label = sendingLabel.ifEmpty { s("mode") }
                val sent = s("status") == "sent"
                endText = if (sent) Tr.t("sstvtx.end_sent", "mode" to label)
                          else Tr.t("sstvtx.end_cut", "mode" to label, "reason" to Texts.cut(s("reason")))
                endBad = !sent && s("reason") != "sstv_stop"
                starting = false; sendingLabel = ""; elapsedS = 0.0; leftS = 0.0
            }
        }
    }

    /** Dernier texte de fin, pour le journal de la session. */
    fun lastEnd(): String = endText
}
