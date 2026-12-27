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
enum class Ft8Filter(val key: String) { ALL("ft8.filter_all"), CQ("ft8.filter_cq"), ME("ft8.filter_me") }

/** Voyant de l'horloge : vert, orange, rouge, gris (inconnue). */
enum class Ft8ClockLevel { OK, WARN, BAD, UNKNOWN }

/** Un message décodé par la station (message `ft8_decodes`, docs/protocole.md § 31). */
data class Ft8Row(
    val startMs: Long, val db: Int?, val dt: Double, val hz: Int, val msg: String, val from: String, val to: String,
    val grid: String, val cq: Boolean, val toMe: Boolean, val country: String, val km: Int?, val pass: Int,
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
    fun whereText(r: Ft8Row): String = listOfNotNull(r.country.takeIf { it.isNotEmpty() },
        r.km?.let { Tr.t("ft8.km", "km" to it) }).joinToString(" · ")                                       // i18n-ok

    fun filter(rows: List<Ft8Row>, f: Ft8Filter): List<Ft8Row> = when (f) {
        Ft8Filter.ALL -> rows
        Ft8Filter.CQ -> rows.filter { it.cq }
        Ft8Filter.ME -> rows.filter { it.toMe }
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
            d("km")?.let { Math.round(it).toInt() }, (o["pass"] as? JsonPrimitive)?.intOrNull ?: pass)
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
