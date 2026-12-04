// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.Command
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.longOrNull
import kotlin.math.acos
import kotlin.math.atan2
import kotlin.math.cos
import kotlin.math.sin

/**
 * Journal de trafic dans l'application (lot J2 ; contrat docs/protocole-journal.md, station : trxstation/journal/).
 * Calculs identiques à ceux de la station (geo.py, model.py), vérifiés contre tests/protocol/journal_vectors.json.
 * Le journal est TENU PAR LA STATION : l'application affiche, complète et valide ; elle ne garde rien.
 */
object Journals {
    const val RA = "ra"
    const val CB = "cb"
    private const val RA_MAX = 20
    private const val CB_MAX = 64
    private val RA_CHARS = Regex("^[A-Z0-9/]+$")
    private val CB_CHARS = Regex("^[A-Za-z0-9/\\- ]+$")
    private val RA_SHAPE = Regex("^(?:[A-Z0-9]{1,4}/)?[A-Z0-9]{1,3}[0-9][A-Z0-9]{0,4}[A-Z](?:/[A-Z0-9]{1,4})?$")
    private val GRID = Regex("^[A-R]{2}[0-9]{2}([A-X]{2}([0-9]{2})?)?$")
    val QUICK_SUFFIXES = listOf("/P", "/M", "/MM", "/QRP")

    /** Bandes amateur par défaut (plan IARU Région 1 du Cluster DX, sans le 11 m), en kHz : ailleurs = CB. */
    private val AMATEUR_KHZ = listOf(
        135.7 to 137.8, 472.0 to 479.0, 1810.0 to 2000.0, 3500.0 to 3800.0, 5351.5 to 5366.5, 7000.0 to 7200.0,
        10100.0 to 10150.0, 14000.0 to 14350.0, 18068.0 to 18168.0, 21000.0 to 21450.0, 24890.0 to 24990.0,
        28000.0 to 29700.0, 50000.0 to 52000.0, 70000.0 to 70500.0, 144000.0 to 146000.0, 430000.0 to 440000.0,
        1240000.0 to 1300000.0,
    )

    fun activityOf(freqHz: Long): String {
        val khz = freqHz / 1000.0
        return if (AMATEUR_KHZ.any { khz >= it.first && khz <= it.second }) RA else CB
    }

    /** Indicatif tel qu'enregistré par la station ; null s'il serait refusé (model.normalize_call). */
    fun normalizeCall(text: String, activity: String): String? {
        if (activity == RA) {
            val t = text.replace(Regex("\\s+"), "").uppercase()
            return t.takeIf { it.isNotEmpty() && it.length <= RA_MAX && RA_CHARS.matches(it) }
        }
        val t = text.replace(Regex("\\s+"), " ").trim().uppercase()
        return t.takeIf { it.isNotEmpty() && it.length <= CB_MAX && CB_CHARS.matches(it) }
    }

    /** Forme d'un indicatif radioamateur (aide à la saisie, jamais un refus ; coupée par « Indicatif spécial »). */
    fun raLooksValid(call: String): Boolean = RA_SHAPE.matches(call)

    /** Correspondant d'un indicatif (F/EA8XYZ/P -> EA8XYZ ; CB : sans espace). */
    fun baseCall(call: String, activity: String): String {
        if (activity == CB) return call.replace(" ", "")
        val parts = call.split("/").filter { it.isNotEmpty() }
        val withDigit = parts.filter { p -> p.any { it.isDigit() } && p.any { it.isLetter() } }
        val pool = withDigit.ifEmpty { parts.ifEmpty { listOf(call) } }
        return pool.maxByOrNull { it.length } ?: call
    }

    private val HAMLIB = mapOf(
        "USB" to ("SSB" to "USB"), "LSB" to ("SSB" to "LSB"), "PKTUSB" to ("SSB" to "USB"), "PKTLSB" to ("SSB" to "LSB"),
        "AM" to ("AM" to null), "AMS" to ("AM" to null), "PKTAM" to ("AM" to null), "SAM" to ("AM" to null),
        "FM" to ("FM" to null), "WFM" to ("FM" to null), "PKTFM" to ("FM" to null), "FMN" to ("FM" to null),
        "CW" to ("CW" to null), "CWR" to ("CW" to null), "RTTY" to ("RTTY" to null), "RTTYR" to ("RTTY" to null),
    )
    private val DIGITAL = mapOf(
        "FT8" to ("FT8" to null), "FT4" to ("MFSK" to "FT4"), "JS8" to ("MFSK" to "JS8"), "PSK31" to ("PSK" to "PSK31"),
        "PSK63" to ("PSK" to "PSK63"), "RTTY" to ("RTTY" to null), "OLIVIA" to ("OLIVIA" to null),
        "FREEDV" to ("DIGITALVOICE" to "FREEDV"),
    )

    /** (MODE, SUBMODE) ADIF du mode du poste ; un mode décodé l'emporte ; null si inconnu (model.adif_mode). */
    fun adifMode(rigMode: String?, digital: String? = null): Pair<String, String?>? =
        if (!digital.isNullOrEmpty()) DIGITAL[digital.trim().uppercase()] else HAMLIB[rigMode.orEmpty().trim().uppercase()]

    /** Report par défaut selon le MODE ADIF ; null = report en dB ou rempli par le décodeur. */
    fun defaultRst(mode: String?): String? = when (mode) {
        "SSB", "AM", "FM" -> "59"
        "CW", "RTTY", "PSK", "OLIVIA" -> "599"
        else -> null
    }

    /**
     * Report changé d'un cran par − / + : la force S (chiffre des S) entre 1 et 9 en phonie (« 59 ») et en télégraphie
     * (« 599 », tonalité gardée) ; en dB (FT8…) de −30 à +30.
     */
    fun rstStep(rst: String?, mode: String?, delta: Int): String {
        val base = rst?.takeIf { it.isNotBlank() } ?: defaultRst(mode) ?: "0"
        if (base.length in 2..3 && base.all { it.isDigit() } && defaultRst(mode) != null) {
            val s = (base[1].digitToInt() + delta).coerceIn(1, 9)
            return base.substring(0, 1) + s + base.substring(2)
        }
        val n = base.toIntOrNull() ?: 0
        val v = (n + delta).coerceIn(-30, 30)
        return if (v > 0) "+$v" else v.toString()
    }

    fun normalizeLocator(grid: String?): String {
        val g = grid?.trim().orEmpty()
        if (!GRID.matches(g.uppercase())) return ""
        val u = g.uppercase()
        return u.take(4) + u.drop(4).take(2).lowercase() + u.drop(6).take(2)
    }

    private fun latLon(grid: String?): Pair<Double, Double>? {
        val g = normalizeLocator(grid).uppercase().take(6)
        if (g.isEmpty()) return null
        var lon = (g[0] - 'A') * 20 - 180 + g[2].digitToInt() * 2 + 1.0
        var lat = (g[1] - 'A') * 10 - 90 + g[3].digitToInt() + 0.5
        if (g.length == 6) {
            lon += (g[4] - 'A') / 12.0 - 1 + 1 / 24.0
            lat += (g[5] - 'A') / 24.0 - 0.5 + 1 / 48.0
        }
        return lat to lon
    }

    fun distanceKm(from: String?, to: String?): Int? {
        val a = latLon(from) ?: return null
        val b = latLon(to) ?: return null
        val p1 = Math.toRadians(a.first); val p2 = Math.toRadians(b.first); val dl = Math.toRadians(b.second - a.second)
        val c = sin(p1) * sin(p2) + cos(p1) * cos(p2) * cos(dl)
        return Math.round(6371.0 * acos(c.coerceIn(-1.0, 1.0))).toInt()
    }

    fun azimuthDeg(from: String?, to: String?): Int? {
        val a = latLon(from) ?: return null
        val b = latLon(to) ?: return null
        if (a == b) return null
        val p1 = Math.toRadians(a.first); val p2 = Math.toRadians(b.first); val dl = Math.toRadians(b.second - a.second)
        val y = sin(dl) * cos(p2)
        val x = cos(p1) * sin(p2) - sin(p1) * cos(p2) * cos(dl)
        return ((Math.round(Math.toDegrees(atan2(y, x))).toInt() % 360) + 360) % 360
    }

    /** Fréquence en MHz, 3 décimales au moins (14 195 000 -> « 14.195 », 14 195 500 -> « 14.1955 »). */
    fun mhz(hz: Long): String {
        val s = "%.6f".format(java.util.Locale.ROOT, hz / 1e6).trimEnd('0')
        val dot = s.indexOf('.')
        return if (dot < 0) s else s.padEnd(dot + 4, '0')
    }

    private val FORM_TEXT = listOf("call", "rst_sent", "rst_rcvd", "name", "qth", "rig", "pota_ref", "sota_ref", "iota",
                                   "wwff_ref", "qsl_via", "comment")
    private val FORM_APP = listOf("AMP_W", "ANTENNA")

    /**
     * Champs du QSO (contrat § 3) d'après les valeurs texte de la fiche : texte vide = champ effacé (null), locator
     * normalisé, puissance en W, champs propres dans `app`. Les clés absentes de `form` ne sont pas envoyées.
     */
    fun formFields(form: Map<String, String>): JsonObject {
        val out = linkedMapOf<String, JsonElement>()
        for (k in FORM_TEXT) form[k]?.let { out[k] = journalField(it) }
        form["gridsquare"]?.let { g -> out["gridsquare"] = normalizeLocator(g).takeIf { it.isNotEmpty() }?.let { JsonPrimitive(it) } ?: JsonNull }
        form["rx_pwr_w"]?.let { out["rx_pwr_w"] = journalWatts(it)?.let { w -> JsonPrimitive(w) } ?: JsonNull }
        if (FORM_APP.any { it in form }) {
            out["app"] = JsonObject(FORM_APP.mapNotNull { k -> form[k]?.trim()?.takeIf { it.isNotEmpty() }?.let { k to JsonPrimitive(it) } }.toMap())
        }
        return JsonObject(out)
    }

    /** Heure UTC « HH:MM » d'un instant en millisecondes. */
    fun utc(ms: Long): String {
        val f = java.text.SimpleDateFormat("HH:mm", java.util.Locale.ROOT)
        f.timeZone = java.util.TimeZone.getTimeZone("UTC")
        return f.format(java.util.Date(ms)) + " UTC"
    }

    /** Date UTC « JJ/MM/AAAA » (format de la langue choisie). */
    fun utcDate(ms: Long): String {
        val f = java.text.DateFormat.getDateInstance(java.text.DateFormat.SHORT, Tr.locale)
        f.timeZone = java.util.TimeZone.getTimeZone("UTC")
        return f.format(java.util.Date(ms))
    }
}

/** Un QSO tel que la station l'envoie (champs du contrat § 3 ; le reste gardé dans [fields]). */
data class JournalQso(
    val id: String,
    val activity: String,
    val status: String,
    val origin: String,
    val call: String?,
    val timeOnMs: Long,
    val freqHz: Long,
    val mode: String,
    val submode: String?,
    val revision: Int,
    val fields: JsonObject,
) {
    fun text(key: String): String? = (fields[key] as? JsonPrimitive)?.contentOrNull?.takeIf { it.isNotEmpty() }
    fun number(key: String): Double? = (fields[key] as? JsonPrimitive)?.doubleOrNull
    fun app(key: String): String? = ((fields["app"] as? JsonObject)?.get(key) as? JsonPrimitive)?.contentOrNull

    companion object {
        fun of(e: JsonElement?, activity: String): JournalQso? {
            val o = e as? JsonObject ?: return null
            fun s(k: String) = (o[k] as? JsonPrimitive)?.contentOrNull
            val id = s("id")?.takeIf { it.length == 32 } ?: return null
            return JournalQso(
                id = id, activity = s("activity") ?: activity, status = s("status") ?: "draft",
                origin = s("origin") ?: "", call = s("call")?.takeIf { it.isNotEmpty() },
                timeOnMs = (o["time_on_ms"] as? JsonPrimitive)?.longOrNull ?: 0L,
                freqHz = (o["freq_hz"] as? JsonPrimitive)?.longOrNull ?: 0L,
                mode = s("mode") ?: "", submode = s("submode"),
                revision = (o["revision"] as? JsonPrimitive)?.intOrNull ?: 1, fields = o,
            )
        }

        fun list(e: JsonElement?, activity: String): List<JournalQso> =
            (e as? JsonArray)?.mapNotNull { of(it, activity) }.orEmpty()
    }
}

/** Historique d'un correspondant (action `history`). */
data class JournalHistory(val call: String, val count: Int, val last: JournalQso?, val note: String)

/**
 * Fiche annuaire (action `lookup`, lot J4) : champs fusionnés (source la plus prioritaire), source de chaque champ,
 * recherche en cours, problèmes ({source, kind} : nokey, keyfile, auth, network, format).
 */
data class JournalCard(
    val call: String,
    val callKey: String,
    val found: Boolean,
    val fields: Map<String, String>,
    val sources: Map<String, String>,
    val pending: Boolean,
    val problems: List<Pair<String, String>>,
) {
    companion object {
        /** Noms des annuaires (noms propres, non traduits). */
        val SOURCE_NAMES = mapOf("hamqth" to "HamQTH", "qrz" to "QRZ.com") // i18n-ok
        val FIELDS = listOf("name", "qth", "gridsquare", "state", "country", "dxcc", "cqz", "ituz", "utc_offset", "qsl_via",
                            "lotw", "eqsl")

        fun of(e: JsonElement?): JournalCard? {
            val o = e as? JsonObject ?: return null
            fun s(k: String) = (o[k] as? JsonPrimitive)?.contentOrNull
            fun map(k: String) = (o[k] as? JsonObject)?.mapNotNull { (key, v) ->
                (v as? JsonPrimitive)?.contentOrNull?.take(100)?.let { key to it }
            }?.toMap().orEmpty()
            val call = s("call") ?: return null
            return JournalCard(
                call = call, callKey = s("call_key") ?: call,
                found = (o["found"] as? JsonPrimitive)?.booleanOrNull ?: false,
                fields = map("fields").filterKeys { it in FIELDS }, sources = map("sources"),
                pending = (o["pending"] as? JsonPrimitive)?.booleanOrNull ?: false,
                problems = (o["problems"] as? JsonArray)?.mapNotNull { p ->
                    val po = p as? JsonObject ?: return@mapNotNull null
                    val src = (po["source"] as? JsonPrimitive)?.contentOrNull ?: return@mapNotNull null
                    val kind = (po["kind"] as? JsonPrimitive)?.contentOrNull ?: return@mapNotNull null
                    src to kind
                }.orEmpty(),
            )
        }

        /** Heure locale du correspondant « HH:MM » d'après son décalage UTC en heures (« -5 », « 5.5 ») ; null sinon. */
        fun localTime(utcOffset: String?, nowMs: Long): String? {
            val h = utcOffset?.trim()?.replace(',', '.')?.toDoubleOrNull()?.takeIf { it in -12.0..14.0 } ?: return null
            val min = Math.floorMod((nowMs + (h * 3_600_000).toLong()) / 60_000, 1440L)
            return "%02d:%02d".format(min / 60, min % 60)
        }
    }
}

/** Suggestions du grand clavier (action `suggest`, lot J3) : indicatifs du journal, pays d'après le préfixe (RA). */
data class JournalSuggest(val text: String, val calls: List<String>, val country: String?)

/** Ce que l'écran du journal affiche ; null dans RigState = station sans journal, ou visiteur. */
data class JournalState(
    val enabled: Boolean,
    val activities: List<String>,
    val activity: String,
    val callsigns: Map<String, String>,
    val locator: String,
    val drafts: List<JournalQso>,
    val recent: List<JournalQso>,
    val editing: JournalQso?,
    val history: JournalHistory?,
    val suggest: JournalSuggest?,
    val card: JournalCard?,
    val notice: String,
    val noticeBad: Boolean,
    /** Nombre de QSO enregistrés depuis la connexion : l'écran ferme la fiche quand il augmente. */
    val saved: Int,
)

/**
 * Côté session : commandes `journal` et réponses. Appelé par RigSession (même fil) ; `send` envoie une commande
 * avec son étiquette, `refusal` donne le texte d'un refus.
 */
class JournalClient {
    private var offered = false
    private var info: JsonObject? = null
    private var activity = Journals.RA
    private val drafts = mutableMapOf<String, List<JournalQso>>()
    private var recent: List<JournalQso> = emptyList()
    private var editing: JournalQso? = null
    private var history: JournalHistory? = null
    private var suggest: JournalSuggest? = null
    private var card: JournalCard? = null
    private var notice = ""
    private var noticeBad = false
    private var saved = 0

    val isOffered: Boolean get() = offered

    private fun activities(): List<String> =
        (info?.get("activities") as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }
            ?.filter { it == Journals.RA || it == Journals.CB }?.ifEmpty { null } ?: listOf(Journals.RA)

    fun reset(offeredNow: Boolean, send: (Command, String) -> Unit) {
        offered = offeredNow
        info = null; activity = Journals.RA; drafts.clear(); recent = emptyList(); editing = null; history = null; suggest = null; card = null
        notice = ""; noticeBad = false; saved = 0
        if (offered) send(Command.Journal("info"), "info")
    }

    private fun args(vararg pairs: Pair<String, Any?>): JsonObject = JsonObject(pairs.filter { it.second != null }.associate { (k, v) ->
        k to when (v) {
            is JsonElement -> v
            is Boolean -> JsonPrimitive(v)
            is Number -> JsonPrimitive(v)
            else -> JsonPrimitive(v.toString())
        }
    })

    fun refresh(send: (Command, String) -> Unit) {
        if (!offered) return
        for (a in activities()) send(Command.Journal("list", args("activity" to a, "status" to "draft", "limit" to 30)), "drafts:$a")
        send(Command.Journal("list", args("activity" to activity, "status" to "valid", "limit" to 30)), "recent")
    }

    fun select(a: String, send: (Command, String) -> Unit) {
        if (a !in activities() || a == activity) return
        activity = a; recent = emptyList(); editing = null; history = null
        refresh(send)
    }

    fun open(id: String, activityOf: String, send: (Command, String) -> Unit) {
        send(Command.Journal("get", args("activity" to activityOf, "id" to id)), "open")
    }

    fun close() { editing = null; history = null; card = null; notice = ""; noticeBad = false }

    fun mark(send: (Command, String) -> Unit) { if (offered) send(Command.Journal("mark"), "mark") }

    /** Enregistrer (et valider si `validate`) : `id` null = nouveau QSO saisi à la main. */
    fun save(activityOf: String, id: String?, revision: Int?, fields: JsonObject, validate: Boolean,
             send: (Command, String) -> Unit) {
        if (!offered) return
        send(Command.Journal("save", args("activity" to activityOf, "id" to id, "revision" to revision, "fields" to fields,
                                          "validate" to validate)), if (validate) "validate" else "save")
    }

    fun delete(q: JournalQso, send: (Command, String) -> Unit) {
        send(Command.Journal("delete", args("activity" to q.activity, "id" to q.id, "revision" to q.revision)), "delete")
    }

    fun askHistory(activityOf: String, call: String, send: (Command, String) -> Unit) {
        if (!offered || call.isBlank()) return
        send(Command.Journal("history", args("activity" to activityOf, "call" to call)), "history:$call")
    }

    /** Grand clavier : indicatifs du journal qui contiennent `text` et pays (station 0.357.0 ; refus ignoré avant). */
    fun askSuggest(activityOf: String, text: String, send: (Command, String) -> Unit) {
        if (!offered || text.isBlank()) return
        send(Command.Journal("suggest", args("activity" to activityOf, "text" to text)), "suggest:$text")
    }

    /** Fiche annuaire (station 0.358.0 ; refus ignoré avant) : réponse du cache, la suite par le message `lookup`. */
    fun askLookup(activityOf: String, call: String, send: (Command, String) -> Unit) {
        if (!offered || call.isBlank()) return
        send(Command.Journal("lookup", args("activity" to activityOf, "call" to call)), "lookup:$call")
    }

    fun note(activityOf: String, call: String, note: String, send: (Command, String) -> Unit) {
        if (!offered || call.isBlank()) return
        send(Command.Journal("note", args("activity" to activityOf, "call" to call, "note" to note)), "note")
    }

    /** Message du module : brouillons en attente d'une activité (poussés à chaque changement). */
    fun onModule(data: JsonObject, send: (Command, String) -> Unit) {
        if (!offered) return
        if ((data["kind"] as? JsonPrimitive)?.contentOrNull == "lookup") {   // fin d'une recherche sur Internet (lot J4)
            val c = JournalCard.of(data["card"]) ?: return
            if (card?.callKey == c.callKey) card = c
            return
        }
        if ((data["kind"] as? JsonPrimitive)?.contentOrNull != "journal") return
        val a = (data["activity"] as? JsonPrimitive)?.contentOrNull ?: return
        drafts[a] = JournalQso.list(data["drafts"], a)
        if (a == activity) send(Command.Journal("list", args("activity" to a, "status" to "valid", "limit" to 30)), "recent")
    }

    fun onResult(tag: String, ok: Boolean, data: JsonObject?, refusal: () -> String, send: (Command, String) -> Unit) {
        if (!ok) {
            if (tag.startsWith("suggest:") || tag.startsWith("lookup:")) return   // station plus ancienne : sans message
            notice = refusal(); noticeBad = true
            return
        }
        when {
            tag == "info" -> {
                info = data
                val a = (data?.get("activity") as? JsonPrimitive)?.contentOrNull
                if (a != null && a in activities()) activity = a
                refresh(send)
            }
            tag.startsWith("drafts:") -> drafts[tag.removePrefix("drafts:")] = JournalQso.list(data?.get("qsos"), tag.removePrefix("drafts:"))
            tag == "recent" -> recent = JournalQso.list(data?.get("qsos"), activity)
            tag == "open" -> { editing = JournalQso.of(data?.get("qso"), activity); history = null; notice = "" }
            tag == "mark" -> { notice = Tr.t("journal.marked"); noticeBad = false; editing = JournalQso.of(data?.get("qso"), activity) }
            tag == "save" -> { editing = JournalQso.of(data?.get("qso"), activity); notice = Tr.t("journal.saved_draft"); noticeBad = false }
            tag == "validate" -> { editing = null; history = null; saved++; notice = Tr.t("journal.saved"); noticeBad = false; refresh(send) }
            tag == "delete" -> { editing = null; history = null; notice = Tr.t("journal.deleted"); noticeBad = false; refresh(send) }
            tag == "note" -> { notice = Tr.t("journal.note_saved"); noticeBad = false }
            tag.startsWith("suggest:") -> {
                val o = data ?: return
                suggest = JournalSuggest(
                    text = tag.removePrefix("suggest:"),
                    calls = (o["calls"] as? JsonArray)?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }?.take(8).orEmpty(),
                    country = (o["country"] as? JsonPrimitive)?.contentOrNull?.take(60),
                )
            }
            tag.startsWith("lookup:") -> card = JournalCard.of(data)
            tag.startsWith("history:") -> {
                val o = data ?: return
                history = JournalHistory(
                    call = tag.removePrefix("history:"),
                    count = (o["count"] as? JsonPrimitive)?.intOrNull ?: 0,
                    last = JournalQso.of(o["last"], activity),
                    note = (o["note"] as? JsonPrimitive)?.contentOrNull.orEmpty(),
                )
            }
        }
    }

    fun view(): JournalState? {
        if (!offered) return null
        val i = info
        fun s(k: String) = (i?.get(k) as? JsonPrimitive)?.contentOrNull.orEmpty()
        val calls = (i?.get("callsigns") as? JsonObject)?.mapValues { (it.value as? JsonPrimitive)?.contentOrNull.orEmpty() }.orEmpty()
        return JournalState(
            enabled = (i?.get("enabled") as? JsonPrimitive)?.booleanOrNull ?: false,
            activities = activities(), activity = activity, callsigns = calls, locator = s("locator"),
            drafts = activities().flatMap { drafts[it].orEmpty() }.sortedByDescending { it.timeOnMs },
            recent = recent, editing = editing, history = history, suggest = suggest, card = card, notice = notice, noticeBad = noticeBad, saved = saved,
        )
    }
}

/** Valeur JSON d'un champ de la fiche : texte vide = null (champ effacé à la station). */
fun journalField(v: String?): JsonElement = v?.trim()?.takeIf { it.isNotEmpty() }?.let { JsonPrimitive(it) } ?: JsonNull

/** Puissance en W saisie (« 100 », « 0,5 ») : null si illisible. */
fun journalWatts(v: String?): Double? = v?.trim()?.replace(',', '.')?.toDoubleOrNull()?.takeIf { it in 0.0..100000.0 }

