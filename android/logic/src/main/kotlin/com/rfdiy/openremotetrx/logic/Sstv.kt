// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.Command
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.longOrNull
import java.time.Instant
import java.time.ZoneOffset
import java.util.Base64

/**
 * Réception SSTV dans l'application (lot SS1c ; docs/sstv-cahier-des-charges.md § 5.4, docs/protocole.md § 30).
 * Le décodeur tourne SUR LA STATION : l'application ouvre le mode SSTV (onglet affiché), dessine l'aperçu ligne par
 * ligne, lit la galerie de la station et télécharge les images par morceaux. Les images COMPLÈTES qui manquent au
 * téléphone sont téléchargées puis remises à `onSave` (rangées dans Photos par la couche Android). Réception seule.
 */
object Sstvs {
    private val REASONS = listOf("signal_perdu", "nouvelle_image", "trou", "emission", "trop_courte")
    private val SAFE_MODE = Regex("[^a-z0-9_]")

    data class Utc(val date: String, val time: String, val compact: String)

    fun utc(ms: Long?): Utc {
        val t = Instant.ofEpochMilli(ms ?: 0).atOffset(ZoneOffset.UTC)
        fun two(n: Int) = n.toString().padStart(2, '0')
        return Utc("${t.year}-${two(t.monthValue)}-${two(t.dayOfMonth)}",
                   "${two(t.hour)}:${two(t.minute)}:${two(t.second)}", two(t.hour) + two(t.minute) + two(t.second))
    }

    /** Nom de fichier du cahier § 5.4 : AAAA-MM-JJ_HHMMSS_<fréquence>kHz_<mode>[_SDR].png (comme la page). */
    fun fileName(e: SstvImage): String {
        val u = utc(e.utcMs)
        val khz = e.freqHz?.let { "_" + Math.round(it / 1000.0) + "kHz" }.orEmpty()     // i18n-ok
        val mode = e.mode.replace(SAFE_MODE, "").take(16).ifEmpty { "sstv" }       // i18n-ok
        return u.date + "_" + u.compact + khz + "_" + mode + (if (e.source == "sdr") "_SDR" else "") + ".png"   // i18n-ok
    }

    fun freqText(hz: Long?): String = hz?.let { Format.decimal(it / 1e6, 3) + " MHz" }.orEmpty()   // i18n-ok

    /** Ligne d'une image de la galerie (texte commun avec la page). */
    fun entryText(e: SstvImage): String {
        val u = utc(e.utcMs)
        var text = Tr.t("sstv.entry", "date" to u.date, "time" to u.time, "mode" to e.label.take(24),
                        "freq" to freqText(e.freqHz).ifEmpty { Tr.t("sstv.freq_unknown") })
        if (e.source == "sdr") text += " · SDR"                                    // i18n-ok
        if (e.status == "incomplete") {
            val pct = if (e.height > 0) Math.round(100.0 * e.lines / e.height) else 0
            text += " · " + Tr.t("sstv.incomplete", "pct" to pct)                    // i18n-ok
        }
        return text
    }

    /** Fin d'une image (message `sstv_rx` « end »), texte commun avec la page. */
    private val WAITS = listOf("hors_plage", "source_absente", "charge", "source_reservee")

    /** Canal qui n'est pas actif (lot SS6) : sa source et pourquoi il attend (texte commun avec la page). */
    fun waitText(w: SstvWait): String {
        val source = when (w.source) { "sdr" -> Tr.t("sstv.src_sdr"); "rig" -> Tr.t("sstv.src_rig"); else -> w.source }
        val freq = freqText(w.freqHz)
        return if (w.reason in WAITS) Tr.t("sstv.wait_${w.reason}", "source" to source, "freq" to freq)
        else Tr.t("sstv.wait_other", "source" to source, "freq" to freq)
    }

    /** Canal actif (étape 628, texte commun avec la page) : le poste suit sa fréquence, le SDR une fréquence fixe. */
    fun activeText(w: SstvWait): String = when {
        w.source == "sdr" && w.freqHz != null -> Tr.t("sstv.active_sdr", "freq" to freqText(w.freqHz))
        w.source == "rig" -> Tr.t("sstv.active_rig")
        w.source == "sdr" -> Tr.t("sstv.src_sdr")
        else -> w.source
    }

    fun endText(status: String, label: String, reason: String): String {
        val r = if (reason in REASONS) Tr.t("sstv.reason_$reason") else ""
        return when (status) {
            "complete" -> Tr.t("sstv.end_complete", "mode" to label)
            "incomplete" -> Tr.t("sstv.end_incomplete", "mode" to label, "reason" to r)
            else -> Tr.t("sstv.end_discarded", "mode" to label, "reason" to r)
        }
    }

    /** Lignes RGB (base64, 3 octets par point) -> points ARGB ; null si le message est incohérent. */
    fun rowsArgb(rgb: String, width: Int, count: Int): IntArray? {
        if (width !in 1..1024 || count !in 1..64) return null
        val bytes = try { Base64.getDecoder().decode(rgb) } catch (e: IllegalArgumentException) { return null }
        if (bytes.size != width * count * 3) return null
        return IntArray(width * count) { i ->
            val j = i * 3
            (0xFF shl 24) or ((bytes[j].toInt() and 0xFF) shl 16) or ((bytes[j + 1].toInt() and 0xFF) shl 8) or (bytes[j + 2].toInt() and 0xFF)
        }
    }
}

/** Une image de la galerie de la station (action `gallery`). */
data class SstvImage(
    val id: String, val utcMs: Long?, val freqHz: Long?, val mode: String, val label: String, val source: String,
    val status: String, val lines: Int, val height: Int, val width: Int, val keep: Boolean,
) {
    companion object {
        private val ID = Regex("[0-9]{8}-[0-9]{6}-[a-z0-9_]{1,16}(-[0-9]{1,4})?")

        fun of(o: JsonObject?): SstvImage? {
            o ?: return null
            fun s(k: String) = (o[k] as? JsonPrimitive)?.contentOrNull
            fun i(k: String) = (o[k] as? JsonPrimitive)?.intOrNull
            val id = s("id")?.takeIf { ID.matches(it) } ?: return null
            return SstvImage(id, (o["utc_ms"] as? JsonPrimitive)?.longOrNull, (o["freq_hz"] as? JsonPrimitive)?.longOrNull,
                s("mode").orEmpty().take(16), (s("label") ?: s("mode")).orEmpty().take(24), s("source").orEmpty().take(8),
                s("status").orEmpty(), i("lines") ?: 0, i("height") ?: 0, i("width") ?: 0,
                (o["keep"] as? JsonPrimitive)?.booleanOrNull ?: false)
        }
    }
}

/** Un gabarit rangé sur la station (lot SS3/SS4, action `templates`) : PNG avec transparence posé sur la photo, et ses
 * zones de texte (lot SS5). */
data class SstvTemplate(val id: String, val name: String, val width: Int, val height: Int, val owner: String,
                        val zones: List<SstvZone> = emptyList()) {
    companion object {
        private val ID = Regex("[0-9a-f]{12}")

        fun of(o: JsonObject?): SstvTemplate? {
            o ?: return null
            fun s(k: String) = (o[k] as? JsonPrimitive)?.contentOrNull
            fun i(k: String) = (o[k] as? JsonPrimitive)?.intOrNull
            val id = s("id")?.takeIf { ID.matches(it) } ?: return null
            val w = i("width")?.takeIf { it in 1..1024 } ?: return null
            val h = i("height")?.takeIf { it in 1..1024 } ?: return null
            return SstvTemplate(id, s("name").orEmpty().take(40), w, h, s("owner").orEmpty().take(40), SstvZone.list(o["zones"], w, h))
        }
    }
}

/** Image en cours de réception : points ARGB partagés (l'écran redessine quand `rev` change). */
class SstvLive(val source: String, val mode: String, val label: String, val width: Int, val height: Int, val freqHz: Long?) {
    val pixels = IntArray(width * height) { 0xFF000000.toInt() }
    var lines = 0
        internal set
}

/** Canal de réception qui n'est pas actif (lot SS6) : source, motif du bus, fréquence demandée (SDR). */
data class SstvWait(val source: String, val reason: String, val freqHz: Long?)

/** Ce que l'onglet SSTV affiche ; null dans RigState = station sans SSTV, ou visiteur. */
data class SstvState(
    val viewing: Boolean,
    val watch: Boolean,
    val waiting: List<SstvWait>,
    val noSource: Boolean,
    val live: SstvLive?,
    val liveRev: Int,
    val lastEnd: String,
    val images: List<SstvImage>,
    val max: Int,
    /** Image ouverte (PNG) : id et octets. */
    val shown: Pair<SstvImage, ByteArray>?,
    val busy: String?,
    val notice: String,
    val noticeBad: Boolean,
    /** Mode SSTV choisi par l'opérateur (bouton SSTV) : onglet affiché ; `viewing` = confirmé par la station. */
    val wanted: Boolean = false,
    /** Gabarits de la station (lot SS4) et PNG déjà téléchargés (par identifiant). */
    val templates: List<SstvTemplate> = emptyList(),
    val templatePngs: Map<String, ByteArray> = emptyMap(),
    /** Émission SSTV (lot SS2b) ; null = non offerte, ou mode SSTV pas encore confirmé. */
    val tx: SstvTxState? = null,
    /** Canaux actifs (étape 628) : source et fréquence (SDR) ; `reason` vide. */
    val active: List<SstvWait> = emptyList(),
)

/**
 * Côté session : commande `sstv` et messages `sstv_rx`. Appelé par RigSession (même fil). `wantSave` dit si une image
 * complète manque au téléphone ; `onSave` reçoit une image téléchargée pour Photos.
 */
class SstvClient {
    private var offered = false
    private var wanted = false
    private var viewing = false
    private var watch = false
    private var waiting: List<SstvWait> = emptyList()
    private var active: List<SstvWait> = emptyList()
    private var noSource = false
    private var live: SstvLive? = null
    private var liveRev = 0
    private var lastEnd = ""
    private var images: List<SstvImage> = emptyList()
    private var max = 0
    private var shown: Pair<SstvImage, ByteArray>? = null
    private var notice = ""
    private var noticeBad = false
    /** Téléchargements en file : un à la fois, morceau par morceau. */
    private val queue = ArrayDeque<Pair<SstvImage, Boolean>>()          // image, pour Photos (sinon : affichage)
    private var current: Pair<SstvImage, Boolean>? = null
    private val parts = mutableListOf<ByteArray>()
    private val queuedSave = mutableSetOf<String>()
    // gabarits (lot SS4) : liste, téléchargement d'un gabarit à la fois, gardés en mémoire (8 au plus)
    private var templatesOffered = false
    private var templates: List<SstvTemplate> = emptyList()
    private val templatePngs = LinkedHashMap<String, ByteArray>()
    private var tplJob: String? = null
    private val tplParts = mutableListOf<ByteArray>()

    var wantSave: (SstvImage) -> Boolean = { false }
    var onSave: ((SstvImage, ByteArray) -> Unit)? = null

    val isOffered: Boolean get() = offered
    /** Mode SSTV choisi par l'opérateur (bouton SSTV de la rangée des modes, lot W1c). */
    val isWanted: Boolean get() = wanted

    fun reset(offeredNow: Boolean, send: (Command, String) -> Unit) {
        offered = offeredNow
        viewing = false; watch = false; waiting = emptyList(); active = emptyList(); noSource = false; live = null; lastEnd = ""; images = emptyList()
        shown = null; notice = ""; noticeBad = false; queue.clear(); current = null; parts.clear(); queuedSave.clear()
        templates = emptyList(); templatePngs.clear(); tplJob = null; tplParts.clear()
        if (!offered) return
        send(Command.Sstv("gallery"), "gallery")                          // images reçues en mon absence : Photos
        if (wanted) send(Command.Sstv("set", args("on" to true)), "set")  // la station a oublié le mode SSTV
    }

    private fun args(vararg pairs: Pair<String, Any>): JsonObject = JsonObject(pairs.associate { (k, v) ->
        k to when (v) {
            is Boolean -> JsonPrimitive(v)
            is Number -> JsonPrimitive(v)
            else -> JsonPrimitive(v.toString())
        }
    })

    /** Onglet SSTV affiché (mode SSTV) ou quitté. */
    fun setView(on: Boolean, send: (Command, String) -> Unit) {
        if (on == wanted) return
        wanted = on
        if (!offered) return
        if (!on) { viewing = false; live = null }
        send(Command.Sstv("set", args("on" to on)), "set")
    }

    fun refresh(send: (Command, String) -> Unit) { if (offered) send(Command.Sstv("gallery"), "gallery") }

    /** Gabarits proposés par la station (fonction `sstv_templates`, station 0.475.0+). */
    fun setTemplatesOffered(on: Boolean) { templatesOffered = on }

    fun loadTemplates(send: (Command, String) -> Unit) {
        if (offered && templatesOffered) send(Command.Sstv("templates"), "templates")
    }

    /** Gabarit téléchargé par morceaux (un à la fois) ; déjà en mémoire : rien. */
    fun fetchTemplate(t: SstvTemplate, send: (Command, String) -> Unit) {
        if (!offered || !templatesOffered || templatePngs.containsKey(t.id) || tplJob != null) return
        tplJob = t.id; tplParts.clear()
        send(Command.Sstv("template", args("template" to t.id, "part" to 0)), "template:0")
    }

    fun open(e: SstvImage, send: (Command, String) -> Unit) { enqueue(e, false, send) }

    fun save(e: SstvImage, send: (Command, String) -> Unit) { enqueue(e, true, send) }

    fun closeShown() { shown = null }

    /** Résultat du rangement dans Photos (couche Android). */
    fun saved(e: SstvImage, ok: Boolean) {
        notice = Tr.t(if (ok) "sstv.photos_saved" else "sstv.photos_failed", "name" to Sstvs.fileName(e))
        noticeBad = !ok
    }

    fun keep(e: SstvImage, send: (Command, String) -> Unit) {
        if (offered) send(Command.Sstv("keep", args("image" to e.id, "keep" to !e.keep)), "keep")
    }

    fun delete(e: SstvImage, send: (Command, String) -> Unit) {
        if (!offered) return
        if (shown?.first?.id == e.id) shown = null
        send(Command.Sstv("delete", args("image" to e.id)), "delete")
    }

    private fun enqueue(e: SstvImage, forPhotos: Boolean, send: (Command, String) -> Unit) {
        if (!offered) return
        if (forPhotos && !queuedSave.add(e.id)) return
        if (forPhotos) queue.addLast(e to true)
        else { queue.removeAll { !it.second }; queue.addFirst(e to false) }   // « Voir » passe avant les images pour Photos
        next(send)
    }

    /**
     * Demande d'image ou de gabarit restée sans réponse (étape 638) : file débloquée et avis ; avant, le
     * téléchargement en cours restait pris et tous les « Voir » suivants attendaient sans rien dire jusqu'à la
     * reconnexion. Une image pour Photos sera redemandée à la prochaine lecture de la galerie.
     */
    fun onTimeout(tag: String, send: (Command, String) -> Unit) {
        if (tag.startsWith("image:")) {
            current?.let { if (it.second) queuedSave.remove(it.first.id) }
            current = null; parts.clear()
            notice = Tr.t("sstv.image_no_response"); noticeBad = true
            next(send)
        } else if (tag.startsWith("template:")) {
            tplJob = null; tplParts.clear()
        }
    }

    private fun next(send: (Command, String) -> Unit) {
        if (current != null) return
        val job = queue.removeFirstOrNull() ?: return
        current = job; parts.clear()
        send(Command.Sstv("image", args("image" to job.first.id, "part" to 0)), "image:0")
    }

    private fun autoSave(list: List<SstvImage>, send: (Command, String) -> Unit) {
        for (e in list.sortedBy { it.utcMs ?: 0 }) if (e.status == "complete" && wantSave(e)) enqueue(e, true, send)
    }

    /** Message `sstv_rx` (début, lignes, fin d'une image). */
    /** Canaux de la réception (réponse de « set » ou message `sstv_rx` « state », lot SS6). */
    private fun channels(st: JsonObject?) {
        val ch = (st?.get("channels") as? JsonArray)?.mapNotNull { it as? JsonObject }.orEmpty()
        noSource = ch.isEmpty()
        fun entry(it: JsonObject): SstvWait? {
            val src = (it["source"] as? JsonPrimitive)?.contentOrNull ?: return null
            return SstvWait(src, (it["reason"] as? JsonPrimitive)?.contentOrNull.orEmpty(),
                            (it["freq_hz"] as? JsonPrimitive)?.longOrNull)
        }
        val isActive = { it: JsonObject -> (it["state"] as? JsonPrimitive)?.contentOrNull == "actif" }
        waiting = ch.filterNot(isActive).mapNotNull(::entry)
        active = ch.filter(isActive).mapNotNull(::entry)
    }

    fun onRx(o: JsonObject, send: (Command, String) -> Unit) {
        if (!offered || !viewing) return
        fun s(k: String) = (o[k] as? JsonPrimitive)?.contentOrNull.orEmpty()
        fun i(k: String) = (o[k] as? JsonPrimitive)?.intOrNull
        when (s("event")) {
            "state" -> channels(o["sstv"] as? JsonObject)
            "start" -> {
                val w = i("width") ?: return
                val h = i("height") ?: return
                if (w !in 1..1024 || h !in 1..1024) return
                live = SstvLive(s("source"), s("mode"), s("label").take(24), w, h, (o["freq_hz"] as? JsonPrimitive)?.longOrNull)
                liveRev++
                lastEnd = Tr.t("sstv.live_start", "mode" to s("label").take(24), "freq" to Sstvs.freqText(live?.freqHz))
            }
            "rows" -> {
                val l = live ?: return
                val first = i("first") ?: return
                val count = i("count") ?: return
                if (s("source") != l.source || i("width") != l.width || first < 0 || first + count > l.height) return
                val argb = Sstvs.rowsArgb(s("rgb"), l.width, count) ?: return
                argb.copyInto(l.pixels, first * l.width)
                l.lines = maxOf(l.lines, first + count)
                liveRev++
                lastEnd = Tr.t("sstv.live_rows", "pct" to Math.round(100.0 * l.lines / l.height))
            }
            "end" -> {
                lastEnd = Sstvs.endText(s("status"), s("label").ifEmpty { s("mode") }.take(24), s("reason"))
                if (live?.source == s("source")) live = null
                liveRev++
                if (s("image").isNotEmpty()) refresh(send)                  // la galerie dira si Photos la veut
            }
        }
    }

    fun onResult(tag: String, ok: Boolean, raw: JsonObject, refusal: () -> String, send: (Command, String) -> Unit) {
        if (tag.startsWith("template")) { onTemplateResult(tag, ok, raw, send); return }
        if (!ok) {
            if (tag.startsWith("image:")) { current = null; parts.clear(); notice = Tr.t("sstv.image_gone"); noticeBad = true; refresh(send); next(send); return }
            if (tag == "set") viewing = false
            notice = refusal(); noticeBad = true
            return
        }
        when {
            tag == "set" -> {
                val st = raw["sstv"] as? JsonObject
                viewing = wanted
                watch = (st?.get("watch") as? JsonPrimitive)?.booleanOrNull ?: false
                channels(st)
                val d = (st?.get("decoding") as? JsonArray)?.firstOrNull() as? JsonObject
                if (d != null && viewing) {
                    val lines = (d["lines"] as? JsonPrimitive)?.intOrNull ?: 0
                    val h = (d["height"] as? JsonPrimitive)?.intOrNull ?: 0
                    lastEnd = Tr.t("sstv.live_join", "mode" to ((d["label"] as? JsonPrimitive)?.contentOrNull.orEmpty()),
                                   "pct" to if (h > 0) Math.round(100.0 * lines / h) else 0)
                }
            }
            tag == "gallery" -> {
                images = (raw["images"] as? JsonArray)?.mapNotNull { SstvImage.of(it as? JsonObject) }?.take(1000).orEmpty()
                max = (raw["max"] as? JsonPrimitive)?.intOrNull ?: 0
                autoSave(images, send)
            }
            tag == "keep" || tag == "delete" -> refresh(send)
            tag.startsWith("image:") -> {
                val job = current ?: return
                val data = (raw["data"] as? JsonPrimitive)?.contentOrNull ?: ""
                val bytes = try { Base64.getDecoder().decode(data) } catch (e: IllegalArgumentException) { ByteArray(0) }
                parts.add(bytes)
                val total = ((raw["parts"] as? JsonPrimitive)?.intOrNull ?: 1).coerceIn(1, 100)
                val part = tag.removePrefix("image:").toIntOrNull() ?: 0
                if (part + 1 < total) {
                    send(Command.Sstv("image", args("image" to job.first.id, "part" to part + 1)), "image:${part + 1}")
                    return
                }
                val png = ByteArray(parts.sumOf { it.size })
                var at = 0
                for (p in parts) { p.copyInto(png, at); at += p.size }
                current = null; parts.clear()
                if (job.second) onSave?.invoke(job.first, png) else shown = job.first to png
                next(send)
            }
        }
    }

    private fun onTemplateResult(tag: String, ok: Boolean, raw: JsonObject, send: (Command, String) -> Unit) {
        if (tag == "templates") {
            if (ok) templates = (raw["templates"] as? JsonArray)?.mapNotNull { SstvTemplate.of(it as? JsonObject) }?.take(200).orEmpty()
            return
        }
        val id = tplJob ?: return
        if (!ok) { tplJob = null; tplParts.clear(); notice = Tr.t("sstvtx.template_gone"); noticeBad = true; loadTemplates(send); return }
        val bytes = try { Base64.getDecoder().decode((raw["data"] as? JsonPrimitive)?.contentOrNull ?: "") } catch (e: IllegalArgumentException) { ByteArray(0) }
        tplParts.add(bytes)
        val total = ((raw["parts"] as? JsonPrimitive)?.intOrNull ?: 1).coerceIn(1, 20)
        val part = tag.removePrefix("template:").toIntOrNull() ?: 0
        if (part + 1 < total) {
            send(Command.Sstv("template", args("template" to id, "part" to part + 1)), "template:${part + 1}")
            return
        }
        val png = ByteArray(tplParts.sumOf { it.size })
        var at = 0
        for (p in tplParts) { p.copyInto(png, at); at += p.size }
        tplJob = null; tplParts.clear()
        templatePngs[id] = png
        while (templatePngs.size > 8) templatePngs.remove(templatePngs.keys.first())
    }

    fun busy(): String? = current?.first?.id

    fun view(): SstvState? {
        if (!offered) return null
        return SstvState(viewing, watch, waiting, noSource, live, liveRev, lastEnd, images, max, shown, busy(), notice, noticeBad, wanted,
                         templates, templatePngs.toMap(), active = active)
    }
}
