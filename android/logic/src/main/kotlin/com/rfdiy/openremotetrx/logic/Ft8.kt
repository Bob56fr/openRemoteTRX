// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.Command
import com.rfdiy.openremotetrx.protocol.Ft8Clock
import com.rfdiy.openremotetrx.protocol.Ft8Status
import com.rfdiy.openremotetrx.protocol.Ft8SystemClock
import com.rfdiy.openremotetrx.protocol.Hello
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.longOrNull
import java.time.Instant
import java.time.ZoneOffset
import kotlin.math.abs

/** Filtres de la liste FT8 (cahier FT8 § 12) ; « Nouveaux » arrive avec le lot W3. */
enum class Ft8Filter(val key: String) { ALL("ft8.filter_all"), CQ("ft8.filter_cq"), ME("ft8.filter_me"), NEW("ft8.filter_new") }

/** Voyant de l'horloge : vert, orange, rouge, gris (inconnue). */
enum class Ft8ClockLevel { OK, WARN, BAD, UNKNOWN }

/** Un message décodé par la station (message `ft8_decodes`, docs/protocole.md § 31). */
data class Ft8Row(
    val startMs: Long, val db: Int?, val dt: Double, val hz: Int, val msg: String, val from: String, val to: String,
    val grid: String, val cq: Boolean, val toMe: Boolean, val country: String, val km: Int?, val pass: Int,
    /** « Nouveaux » d'après le journal de la station (lot W3c) : "country", "call", "" (déjà contacté), null (inconnu). */
    val new: String? = null,
)

/** Ce que l'onglet FT8 affiche ; null dans RigState = station sans FT8. */
data class Ft8View(
    /** Mode FT8 de la station (state.ft8.on) : bouton FT8 allumé, onglet affiché. */
    val on: Boolean,
    val mode: String,
    /** Texte d'un moteur absent ou en panne ; vide sinon. */
    val engineText: String,
    val clockLevel: Ft8ClockLevel,
    val clockText: String,
    /** Heure de l'ordinateur de la station (synchronisée ou non) ; vide si inconnue. */
    val systemText: String,
    val systemBad: Boolean,
    val cycleStartMs: Long,
    val secondPassText: String,
    val rows: List<Ft8Row>,
    /** Pourquoi le mode a été quitté (poste sorti du mode numérique) ; vide sinon. */
    val leftText: String,
    /** Dernier refus de `ft8_set` (montré sous les modes) ; vide sinon. */
    val notice: String,
    /** Entrée demandée par CE téléphone, réponse pas encore reçue : onglet déjà affiché. */
    val requested: Boolean = false,
    /** Émission FT8 (lot W2b) ; null = pas offerte à ce téléphone. */
    val tx: Ft8TxView? = null,
)

/**
 * Mode FT8 dans l'application (lot W1c ; docs/ft8-cahier-des-charges.md § 4, § 12). Le décodage tourne SUR LA
 * STATION : l'application lit `state.ft8`, garde les messages des derniers créneaux et envoie `ft8_set`. Réception
 * seule dans ce lot (émission : W2).
 */
object Ft8s {
    const val SLOT_MS = 15_000L
    const val MAX_ROWS = 400

    /** « 142315 » : début UTC du créneau, comme WSJT-X. */
    fun utc(ms: Long): String {
        val t = Instant.ofEpochMilli(ms).atOffset(ZoneOffset.UTC)
        fun two(n: Int) = n.toString().padStart(2, '0')
        return two(t.hour) + two(t.minute) + two(t.second)
    }

    /** Secondes écoulées dans le créneau en cours (0 à 14), d'après l'heure du téléphone. */
    fun slotSecond(nowMs: Long): Int = ((nowMs % SLOT_MS) / 1000).toInt()

    fun level(clock: Ft8Clock?): Ft8ClockLevel = when (clock?.level) {
        "green" -> Ft8ClockLevel.OK
        "orange" -> Ft8ClockLevel.WARN
        "red" -> Ft8ClockLevel.BAD
        else -> Ft8ClockLevel.UNKNOWN
    }

    /** « +0,1 s » (signe moins typographique). */
    fun seconds(v: Double): String = (if (v > 0) "+" else if (v < 0) "−" else "") + Format.decimal(abs(v), 1) + " s"   // i18n-ok

    fun clockText(clock: Ft8Clock?): String {
        val off = clock?.offsetS ?: return Tr.t("ft8.clock_unknown")
        return when (level(clock)) {
            Ft8ClockLevel.BAD -> Tr.t("ft8.clock_bad", "offset" to seconds(off))
            else -> Tr.t("ft8.clock", "offset" to seconds(off))
        }
    }

    fun systemText(sys: Ft8SystemClock?): String = when (sys?.synced) {
        true -> Tr.t("ft8.system_synced")
        false -> Tr.t("ft8.system_unsynced")
        else -> ""
    }

    fun engineText(engine: String): String = when (engine) {
        "absent" -> Tr.t("ft8.engine_absent")
        "panne" -> Tr.t("ft8.engine_fault")
        else -> ""
    }

    fun secondPassText(state: String?): String = when (state) {
        "on" -> Tr.t("ft8.pass2_on")
        "panne" -> Tr.t("ft8.pass2_fault")
        else -> ""
    }

    /** Ligne d'un message : « 142315  -10  0,1  1200  CQ K1ABC FN42 ». */
    fun rowText(r: Ft8Row): String =
        utc(r.startMs) + "  " + (r.db?.let { (if (it > 0) "+" else "") + it }?.padStart(3) ?: "  ?") +       // i18n-ok
            "  " + Format.decimal(r.dt, 1).padStart(4) + "  " + r.hz.toString().padStart(4) + "  " + r.msg  // i18n-ok

    /** Seconde ligne : pays et distance ; vide si inconnus. */
    fun whereText(r: Ft8Row): String = listOfNotNull(newText(r).takeIf { it.isNotEmpty() },
        r.country.takeIf { it.isNotEmpty() }, r.km?.let { Tr.t("ft8.km", "km" to it) }).joinToString(" · ")   // i18n-ok

    /** « Nouveau pays » / « Nouvel indicatif » ; "" sinon. */
    fun newText(r: Ft8Row): String = when (r.new) {
        "country" -> Tr.t("ft8.new_country")
        "call" -> Tr.t("ft8.new_call")
        else -> ""
    }

    fun isNew(r: Ft8Row): Boolean = r.new == "country" || r.new == "call"

    /** La station sait dire « Nouveaux » (journal lisible) : au moins un message porte l'information. */
    fun newKnown(rows: List<Ft8Row>): Boolean = rows.any { it.new != null }

    fun filter(rows: List<Ft8Row>, f: Ft8Filter): List<Ft8Row> = when (f) {
        Ft8Filter.ALL -> rows
        Ft8Filter.CQ -> rows.filter { it.cq }
        Ft8Filter.ME -> rows.filter { it.toMe }
        Ft8Filter.NEW -> rows.filter { isNew(it) }
    }

    /** Une entrée de `items` ; null si illisible (le reste du créneau est gardé). */
    fun row(o: JsonObject?, startMs: Long, pass: Int): Ft8Row? {
        o ?: return null
        fun s(k: String) = (o[k] as? JsonPrimitive)?.takeIf { it.isString }?.contentOrNull
        fun d(k: String) = (o[k] as? JsonPrimitive)?.doubleOrNull
        val msg = s("msg")?.trim()?.take(40)?.takeIf { it.isNotEmpty() } ?: return null
        val hz = d("hz") ?: return null
        return Ft8Row(startMs, d("db")?.let { Math.round(it).toInt() }, d("dt") ?: 0.0, Math.round(hz).toInt(), msg,
            s("from").orEmpty().take(16), s("to").orEmpty().take(16), s("grid").orEmpty().take(6),
            o["cq"] is JsonPrimitive && (o["cq"] as JsonPrimitive).isString,
            (o["to_me"] as? JsonPrimitive)?.booleanOrNull == true, s("country").orEmpty().take(40),
            d("km")?.let { Math.round(it).toInt() }, (o["pass"] as? JsonPrimitive)?.intOrNull ?: pass,
            newOf(o["new"]))
    }

    private fun newOf(v: kotlinx.serialization.json.JsonElement?): String? {
        val p = v as? JsonPrimitive ?: return null
        if (p is kotlinx.serialization.json.JsonNull) return null
        if (p.isString) return p.content.takeIf { it == "country" || it == "call" }
        return if (p.booleanOrNull == false) "" else null
    }
}

/**
 * Messages des derniers créneaux, le plus récent en tête. Passe 1 = liste du créneau (remplace celle déjà reçue pour
 * ce créneau : renvoi à la reconnexion) ; passe 2 = AJOUTS de jt9 et nouveaux SNR (`updates`).
 */
class Ft8Book {
    private var rows: List<Ft8Row> = emptyList()

    val all: List<Ft8Row> get() = rows

    fun clear() { rows = emptyList() }

    /** Message `ft8_decodes` ; false s'il est illisible. */
    fun add(raw: JsonObject): Boolean {
        val cycle = raw["cycle"] as? JsonObject ?: return false
        val start = (cycle["start_ms"] as? JsonPrimitive)?.longOrNull ?: return false
        val pass = (raw["pass"] as? JsonPrimitive)?.intOrNull ?: 1
        val items = (raw["items"] as? JsonArray).orEmpty().mapNotNull { Ft8s.row(it as? JsonObject, start, pass) }
        val others = rows.filter { it.startMs != start }
        var slot = rows.filter { it.startMs == start }
        if (pass <= 1) {
            slot = items
        } else {
            val known = slot.map { it.msg }.toMutableSet()
            slot = slot + items.filter { known.add(it.msg) }
            val updates = (raw["updates"] as? JsonArray).orEmpty().mapNotNull { u ->
                val o = u as? JsonObject ?: return@mapNotNull null
                val m = (o["msg"] as? JsonPrimitive)?.contentOrNull ?: return@mapNotNull null
                val db = (o["db"] as? JsonPrimitive)?.doubleOrNull ?: return@mapNotNull null
                m to Math.round(db).toInt()
            }.toMap()
            if (updates.isNotEmpty()) slot = slot.map { r -> updates[r.msg]?.let { r.copy(db = it) } ?: r }
        }
        rows = (slot.sortedByDescending { it.db ?: -99 } + others).sortedByDescending { it.startMs }.take(Ft8s.MAX_ROWS)
        return true
    }
}

/** Côté session : `ft8_set`, `ft8_decodes`, vue de l'onglet. Appelé par RigSession (même fil). */
class Ft8Client {
    private val book = Ft8Book()
    private var offered = false
    private var notice = ""
    private var requested = false

    val isOffered: Boolean get() = offered

    /** Nouvelle connexion : la station renvoie les derniers créneaux si le mode FT8 est en cours. */
    fun reset(offeredNow: Boolean) { offered = offeredNow; book.clear(); notice = ""; requested = false }

    fun onDecodes(raw: JsonObject) { if (offered) book.add(raw) }

    fun command(on: Boolean): Command { notice = ""; requested = on; return Command.Ft8Set(on) }

    fun onResult(ok: Boolean, refusal: () -> String) { requested = false; notice = if (ok) "" else refusal() }

    fun view(status: Ft8Status?): Ft8View? {
        if (!offered) return null
        val on = status?.on == true
        return Ft8View(
            on = on, mode = status?.mode.orEmpty(), engineText = Ft8s.engineText(status?.engine.orEmpty()),
            clockLevel = Ft8s.level(status?.clock), clockText = Ft8s.clockText(status?.clock),
            systemText = Ft8s.systemText(status?.clock?.system), systemBad = status?.clock?.system?.synced == false,
            cycleStartMs = status?.cycle?.startMs ?: 0, secondPassText = Ft8s.secondPassText(status?.secondPass?.state),
            rows = book.all,
            leftText = if (!on && status?.reason == "mode_left") Tr.t("ft8.mode_left", "mode" to status.mode) else "",
            notice = notice, requested = requested,
        )
    }
}

/**
 * Boutons des modes numériques de la rangée des modes (décision 21 du cahier FT8) : « FT8 » et « SSTV », fonctions
 * annoncées par la station, OPÉRATEURS seulement. Ce ne sont pas des modes Hamlib : ce sont des modes de la station.
 */
object DigitalModes {
    const val FT8 = "FT8"            // i18n-ok
    const val SSTV = "SSTV"          // i18n-ok

    fun chips(hello: Hello?): List<String> {
        if (hello == null || hello.listener) return emptyList()
        return buildList {
            if (hello.offers("ft8") && hello.ft8 != null) add(FT8)                    // i18n-ok
            if (hello.offers("sstv")) add(SSTV)                                       // i18n-ok
        }
    }

    /** Mode du poste en numérique : `hello.digital`, sinon celui de FT8, de la CW, de la fiche du poste ; "" inconnu. */
    fun rigMode(hello: Hello?): String =
        hello?.digital?.mode?.takeIf { it.isNotEmpty() } ?: hello?.ft8?.mode?.takeIf { it.isNotEmpty() }
            ?: hello?.cw?.mode?.takeIf { it.isNotEmpty() } ?: hello?.rigSpec?.digital?.mode.orEmpty()
}

/** Un événement de l'émission FT8 montré dans l'onglet (le plus récent en tête). */
data class Ft8TxEvent(val text: String, val bad: Boolean)

/** Ce que l'onglet montre de l'émission FT8 (lot W2b, docs/protocole.md § 33) ; null = émission non offerte. */
data class Ft8TxView(
    /** Indicatif et locator sous lesquels la station émet (`hello.ft8`) ; indicatif vide = armement impossible. */
    val callsign: String,
    val locator: String,
    /** Armé par CE téléphone (`state.ft8.tx.owner` = `hello.client_id`). */
    val armed: Boolean,
    /** Armé par un autre opérateur : son identifiant ; "" sinon. */
    val otherOwner: String,
    /** « Armer FT8 » envoyé, réponse pas encore reçue. */
    val arming: Boolean,
    val txHz: Int,
    /** Message en attente du prochain créneau de sa parité ; "" sinon. */
    val next: String,
    val nextParity: Int?,
    /** Message en cours d'émission ; "" sinon. */
    val sending: String,
    val stopAfter: Boolean,
    val sent: Int,
    val skipped: Int,
    val levelDbfs: Double?,
    /** Dernier refus, désarmement ou alerte ; "" sinon. */
    val notice: String,
    val noticeBad: Boolean,
    val events: List<Ft8TxEvent>,
    /** QSO enchaîné offert par la station (`hello.features` : `ft8_qso`, 0.468.0+). */
    val qsoOffered: Boolean = false,
    /** QSO enchaîné en cours (lot W3b) ; null sinon. */
    val qso: Ft8QsoView? = null,
    /** Fin du dernier QSO enchaîné (terminé ou arrêté) et sa fiche ; "" sinon. */
    val qsoEnd: String = "",
    val qsoEndBad: Boolean = false,
    val qsoRecord: String = "",
)

/** Ce que l'onglet montre d'un QSO enchaîné par la station (lot W3b, docs/protocole.md § 33.1). */
data class Ft8QsoView(
    /** « Appel CQ (1 sur 4)… » ou « QSO avec EA3XYZ (JN11) ». */
    val title: String,
    /** Reports échangés ; "" avant le premier. */
    val reports: String,
    /** Prochain message ; "" à la fin. */
    val next: String,
    /** Émissions faites et limites. */
    val counts: String,
    /** Autres stations qui ont répondu au CQ ; "" sinon. */
    val others: String,
)

/**
 * Messages FT8 PROPOSÉS par l'application (lot W2b, émission manuelle : cahier FT8 § 7). La station revérifie tout
 * message reçu (`ft8_send` : émetteur = son indicatif, message transmissible) ; ici, seulement l'aide à la saisie.
 */
object Ft8Msgs {
    const val FREE_MAX = 13
    private val GRID = Regex("^[A-R]{2}[0-9]{2}$")
    private val REPORT = Regex("^[+-][0-9]{2}$")
    private val R_REPORT = Regex("^R[+-][0-9]{2}$")
    private val FREE = Regex("^[0-9A-Z +\\-./?]*$")

    fun normalize(text: String): String = text.uppercase().trim().split(Regex("\\s+")).filter { it.isNotEmpty() }.joinToString(" ")

    /** Report FT8 d'après le SNR reçu : « -05 », « +03 » (borné à -30 … +49, comme l'encodeur de la station). */
    fun report(db: Int?): String {
        val v = (db ?: -10).coerceIn(-30, 49)
        return (if (v < 0) "-" else "+") + kotlin.math.abs(v).toString().padStart(2, '0')                  // i18n-ok
    }

    fun cq(call: String, grid: String): String = normalize("CQ $call $grid")                                // i18n-ok

    /** Parité de la RÉPONSE à un message reçu : l'autre moitié des créneaux. */
    fun replyParity(r: Ft8Row): Int = (((r.startMs / Ft8s.SLOT_MS) % 2 + 1) % 2).toInt()

    /** Parité du créneau qui suit l'instant [nowMs]. */
    fun nextParity(nowMs: Long): Int = (((nowMs / Ft8s.SLOT_MS) + 1) % 2).toInt()

    /**
     * Réponse proposée à [r] (enchaînement habituel : CQ → locator → report → R-report → RR73 → 73) ; null s'il n'y a
     * rien à répondre (73 reçu, message sans émetteur, ou c'est notre propre message).
     */
    fun reply(r: Ft8Row, call: String, grid: String): String? {
        if (call.isEmpty()) return null
        val their = r.from.uppercase()
        if (their.isEmpty() || their == call) return null
        if (!r.toMe) return normalize("$their $call $grid")                   // CQ ou trafic d'autres : appeler
        val last = normalize(r.msg).split(" ").lastOrNull().orEmpty()
        return when {
            last == "73" -> null
            last == "RR73" || last == "RRR" -> "$their $call 73"                                            // i18n-ok
            R_REPORT.matches(last) -> "$their $call RR73"                                                   // i18n-ok
            REPORT.matches(last) -> "$their $call R${report(r.db)}"                                         // i18n-ok
            else -> "$their $call ${report(r.db)}"                         // locator ou rien : envoyer le report
        }
    }

    /** QSO enchaîné possible avec [r] : il y a une réponse à lui faire (même règle que la réponse manuelle). */
    fun qsoWith(r: Ft8Row, call: String, grid: String): String? =
        if (reply(r, call, grid) != null) r.from.uppercase() else null

    /** Texte libre transmissible (13 caractères au plus, « 0-9 A-Z espace + - . / ? »). */
    fun freeOk(text: String): Boolean = normalize(text).let { it.isNotEmpty() && it.length <= FREE_MAX && FREE.matches(it) }

    /** Message saisi acceptable à l'envoi : un message standard de la station (commence par un indicatif, contient le
     *  nôtre) ou un texte libre ; la station a toujours le dernier mot. */
    fun sendable(text: String, call: String): Boolean {
        val m = normalize(text)
        if (m.isEmpty() || m.length > 40) return false
        val words = m.split(" ")
        return (call.isNotEmpty() && words.size in 2..4 && call in words) || freeOk(m)
    }
}

/** Côté session : émission FT8 (commandes `ft8_*`, messages `ft8_tx_*`). Appelé par RigSession (même fil). */
class Ft8TxClient {
    private var arming = false
    private var notice = ""
    private var noticeBad = false
    private val events = ArrayDeque<Ft8TxEvent>()
    private var qsoEnd = ""
    private var qsoEndBad = false
    private var qsoRecord = ""
    private var qsoReason = ""

    val isArming: Boolean get() = arming

    fun reset() { arming = false; notice = ""; noticeBad = false; events.clear(); qsoEnd = ""; qsoEndBad = false; qsoRecord = ""; qsoReason = "" }

    /** `ft8_qso` envoyé : la fin du QSO précédent n'est plus montrée. */
    fun qsoSent() { notice = ""; qsoEnd = ""; qsoEndBad = false; qsoRecord = ""; qsoReason = "" }

    /** Texte d'un désarmement : les motifs FT8 disent déjà « FT8 désarmé » (pas de « FT8 désarmé : FT8 désarmé »). */
    private fun disarmText(reason: String): String =
        if (reason.startsWith("ft8_")) Texts.cut(reason) else Tr.t("ft8.tx_disarmed", "reason" to Texts.cut(reason))

    fun armSent() { arming = true; notice = "" }

    fun commandSent() { notice = "" }

    /** Réponse à `ft8_arm`, `ft8_send`, `ft8_stop`, `ft8_stop_after`. */
    fun onResult(cmd: String, ok: Boolean, refusal: () -> String) {
        if (cmd == "ft8_arm") arming = false
        if (!ok) { notice = refusal(); noticeBad = true }
    }

    private fun event(text: String, bad: Boolean) {
        events.addFirst(Ft8TxEvent(text, bad))
        while (events.size > 20) events.removeLast()
    }

    /** Message `ft8_tx_*` (au seul client armé). */
    fun onMessage(type: String, raw: JsonObject, refusal: (String, String) -> String) {
        fun s(k: String) = (raw[k] as? JsonPrimitive)?.takeIf { it.isString }?.contentOrNull.orEmpty()
        when (type) {
            "ft8_tx_sent" -> {
                val start = (raw["start_ms"] as? JsonPrimitive)?.longOrNull
                event(Tr.t("ft8.tx_sent", "time" to (start?.let { Ft8s.utc(it) } ?: "?"), "message" to s("message").take(40)), false)
            }
            "ft8_tx_skipped" -> event(Tr.t("ft8.tx_skipped", "message" to s("message").take(40)), true)
            "ft8_tx_refused" -> { notice = refusal(s("reason"), s("detail").take(300)); noticeBad = true; event(notice, true) }
            "ft8_tx_alert" -> { notice = s("alert").take(300); noticeBad = true; event(notice, true) }
            "ft8_qso" -> {
                val q = raw["qso"] as? JsonObject
                val call = (q?.get("call") as? JsonPrimitive)?.contentOrNull.orEmpty().take(20)
                val done = s("state") == "done"
                val why = s("reason")
                qsoReason = why
                qsoEnd = when {
                    done -> Tr.t("ft8.qso_done", "call" to call.ifEmpty { "?" })
                    why == "ft8_stop" -> Tr.t("ft8.qso_stopped_stop")
                    why.startsWith("ft8_") -> Texts.cut(why)          // « pas de réponse : QSO FT8 arrêté… »
                    else -> Tr.t("ft8.qso_stopped", "reason" to Texts.cut(why))
                }
                qsoEndBad = !done && s("reason") !in setOf("ft8_stop", "ft8_stop_after", "ft8_qso_manual")
                qsoRecord = (raw["record"] as? JsonObject)?.let { Ft8Qsos.recordText(it) }.orEmpty()
                event(qsoEnd, qsoEndBad)
            }
            "ft8_tx_state" -> if ((raw["armed"] as? JsonPrimitive)?.booleanOrNull == false) {
                arming = false
                // désarmement qui suit la fin d'un QSO déjà montrée : pas répété
                notice = if (qsoEnd.isNotEmpty() && s("reason") == qsoReason && qsoReason != "ft8_stop") "" else disarmText(s("reason"))
                noticeBad = s("reason") !in setOf("ft8_stop", "ft8_stop_after", "ft8_off")
            }
        }
    }

    /** Armé par CE téléphone : battements à envoyer (aussi entre deux émissions). */
    fun armedByMe(status: Ft8Status?, me: String?): Boolean {
        val tx = status?.tx ?: return false
        return tx.armed && me != null && tx.owner == me
    }

    fun view(hello: Hello?, status: Ft8Status?): Ft8TxView? {
        val h = hello?.ft8 ?: return null
        if (hello.listener || !h.tx || !hello.offers("ft8_tx")) return null
        val tx = status?.tx
        val mine = armedByMe(status, hello.clientId)
        if (mine || tx?.armed == true) arming = false
        return Ft8TxView(
            callsign = h.callsign, locator = h.locator, armed = mine,
            otherOwner = if (tx?.armed == true && !mine) tx.owner.orEmpty().ifEmpty { "?" } else "",
            arming = arming, txHz = tx?.txHz ?: 1500,
            next = if (mine) tx?.next?.message.orEmpty() else "", nextParity = if (mine) tx?.next?.parity else null,
            sending = if (mine) tx?.sending?.message.orEmpty() else "", stopAfter = mine && tx?.stopAfter == true,
            sent = if (mine) tx?.sent ?: 0 else 0, skipped = if (mine) tx?.skipped ?: 0 else 0,
            levelDbfs = tx?.levelDbfs, notice = notice, noticeBad = noticeBad, events = events.toList(),
            qsoOffered = hello.offers("ft8_qso"),
            qso = if (mine) tx?.qso?.takeIf { !it.done }?.let { Ft8Qsos.view(it) } else null,
            qsoEnd = qsoEnd, qsoEndBad = qsoEndBad, qsoRecord = qsoRecord,
        )
    }
}

/** Textes d'un QSO enchaîné (lot W3b). */
object Ft8Qsos {
    fun view(q: com.rfdiy.openremotetrx.protocol.Ft8QsoStatus): Ft8QsoView {
        val who = q.call.take(20) + (if (q.grid.isNotEmpty()) " (${q.grid.take(6)})" else "")              // i18n-ok
        val title = if (q.call.isEmpty()) Tr.t("ft8.qso_title_cq", "count" to q.cqCount, "max" to q.limits.cqMax)
                    else Tr.t("ft8.qso_title_with", "who" to who)
        val reports = if (q.rstSent.isEmpty() && q.rstRcvd.isEmpty()) ""
                      else Tr.t("ft8.qso_reports", "sent" to q.rstSent.ifEmpty { "…" }, "rcvd" to q.rstRcvd.ifEmpty { "…" })  // i18n-ok
        return Ft8QsoView(
            title = title, reports = reports,
            next = if (q.next.isEmpty()) "" else Tr.t("ft8.qso_next", "message" to q.next.take(40)),
            counts = Tr.t("ft8.qso_counts", "tx" to q.txCount, "max" to q.limits.maxTx, "repeats" to q.repeats,
                          "retries" to q.limits.retries),
            others = if (q.others.isEmpty()) "" else Tr.t("ft8.qso_others", "calls" to q.others.take(5).joinToString(", ") { it.take(20) }),
        )
    }

    /** Fiche envoyée au journal par la station : « EA3XYZ, 14.0755 MHz, envoyé -12, reçu -08, 10:35–10:36 UTC ». */
    fun recordText(r: JsonObject): String {
        fun s(k: String) = (r[k] as? JsonPrimitive)?.takeIf { it.isString }?.contentOrNull.orEmpty()
        fun l(k: String) = (r[k] as? JsonPrimitive)?.longOrNull
        val call = s("call").take(20)
        if (call.isEmpty()) return ""
        fun hm(ms: Long?) = ms?.let { Ft8s.utc(it).let { u -> u.substring(0, 2) + ":" + u.substring(2, 4) } } ?: "?"   // i18n-ok
        return Tr.t("ft8.qso_record", "call" to call, "freq" to (l("freq_hz")?.let { Journals.mhz(it) } ?: "?"),
                    "sent" to s("rst_sent").take(4), "rcvd" to s("rst_rcvd").take(4),
                    "on" to hm(l("time_on_ms")), "off" to hm(l("time_off_ms")))
    }
}
