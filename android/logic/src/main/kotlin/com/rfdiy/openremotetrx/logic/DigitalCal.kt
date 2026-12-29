// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.DigitalCalibrationState
import com.rfdiy.openremotetrx.protocol.DigitalChanged
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.doubleOrNull
import kotlinx.serialization.json.intOrNull
import java.util.Locale

/** Un palier de la rampe : niveau du son (dBFS), puissance mesurée et ALC (0 à 1, null = illisible). */
data class DigitalCalStep(val dbfs: Double, val po: Double?, val alc: Double?)

/** Progression de l'étalonnage (message `digital_calibration`, docs/protocole.md § 32). */
data class DigitalCalProgress(
    /** preparing, ramp, restoring, done, cut, failed ; « sending » = demande envoyée, pas encore de réponse. */
    val state: String,
    val steps: List<DigitalCalStep> = emptyList(),
    val powerPct: Int = 50,
    val maxPowerW: Double = 0.0,
    val reason: String = "",
    val detail: String = "",
    val ok: Boolean = false,
    val levelDbfs: Double? = null,
    val kneeDbfs: Double? = null,
    val advice: String = "",
    val modLevelLabel: String = "",
    val modLevelPct: Int? = null,
    val modLevelPath: String = "",
    val modLevelAdvised: Int? = null,
    val calibration: DigitalCalibrationState? = null,
) {
    val running: Boolean get() = state in RUNNING
    val finished: Boolean get() = state in FINISHED

    companion object {
        val RUNNING = setOf("sending", "preparing", "ramp", "restoring")
        val FINISHED = setOf("done", "cut", "failed")
    }
}

/** Contrôle des réglages avant une émission numérique (`digital_check`, lot N3b) ; `checking` = demande envoyée. */
data class DigitalCheckResult(
    val checking: Boolean = false,
    val ok: Boolean = false,
    val reason: String = "",
    val detail: String = "",
    val changed: List<DigitalChanged> = emptyList(),
    val levelDbfs: Double? = null,
    val trimDb: Double? = null,
    val warnings: List<String> = emptyList(),
    /** Heure du téléphone (ms) à la réponse : « vérifié à … » (un contrôle identique au précédent se voit). */
    val atMs: Long = 0,
) {
    /** Réglage illisible : le téléphone propose d'envoyer un rapport au développeur (QN5). */
    val reportWanted: Boolean get() = reason == "digital_settings_unknown"
}

/** « Mettre USB MOD Level à 50 % » (`digital_mod_level_set`, étape 609) ; `sending` = demande envoyée. */
data class ModLevelSetResult(
    val sending: Boolean = false,
    val ok: Boolean = false,
    val beforePct: Int? = null,
    val afterPct: Int? = null,
    val changed: Boolean = false,
    /** Étalonnage effacé par l'écriture (`calibration.state == "none"`) : il faut le refaire (étape 611). */
    val recalibrate: Boolean = false,
    val reason: String = "",
    val detail: String = "",
)

/**
 * Étalonnage du niveau d'émission numérique dans l'application (lot N2b ;
 * docs/numerique-etalonnage-cahier-des-charges.md § 5, § 8). La STATION fait tout (puissance, tonalité, mesures,
 * remise en état) ; l'application demande l'autorisation, envoie `digital_calibrate`, montre la courbe et le résultat.
 * L'émission est celle de CE téléphone : battements comme pour le PTT, STOP toujours visible.
 */
object DigitalCals {
    /** Raisons d'échec connues (textes `digitalcal.reason_*`) ; un autre code = refus de prise (texte de la station). */
    val REASONS = listOf("cut", "cal_unreadable", "cal_no_power", "cal_incoherent", "cal_no_knee", "cal_too_strong",
                         "cal_settings_unknown", "cal_power_unknown", "cal_power_not_restored", "digital_cal_failed",
                         "digital_cal_storage")

    private fun JsonObject.str(key: String): String = (this[key] as? JsonPrimitive)?.contentOrNull.orEmpty()
    private fun JsonObject.dbl(key: String): Double? = (this[key] as? JsonPrimitive)?.doubleOrNull
    private fun JsonObject.int(key: String): Int? = (this[key] as? JsonPrimitive)?.intOrNull

    fun state(raw: JsonObject?): DigitalCalibrationState? {
        if (raw == null) return null
        return DigitalCalibrationState(
            state = raw.str("state").ifEmpty { "none" },
            running = raw.str("running").ifEmpty { null },
            levelDbfs = raw.dbl("level_dbfs"), kneeDbfs = raw.dbl("knee_dbfs"),
            date = raw.str("date").ifEmpty { null }, advice = raw.str("advice"),
            powerPct = raw.int("power_pct"), trimDb = raw.dbl("trim_db"), changed = changed(raw["changed"]),
        )
    }

    fun changed(e: kotlinx.serialization.json.JsonElement?): List<DigitalChanged> =
        (e as? JsonArray).orEmpty().mapNotNull { item ->
            val o = item as? JsonObject ?: return@mapNotNull null
            DigitalChanged(o.str("role"), o.str("label"), o.str("value"), o.str("expected"), o.str("kind"))
        }

    /** Résultat de `digital_check` (réponse de la station, acceptée ou refusée). */
    fun check(raw: JsonObject, ok: Boolean, reason: String, detail: String): DigitalCheckResult = DigitalCheckResult(
        ok = ok, reason = reason, detail = detail, changed = changed(raw["changed"]),
        levelDbfs = raw.dbl("level_dbfs"), trimDb = raw.dbl("trim_db"),
        warnings = (raw["warnings"] as? JsonArray).orEmpty().mapNotNull { (it as? JsonPrimitive)?.contentOrNull },
    )

    /** « USB MOD Level : 60 % au lieu de 50 % » (libellés et valeurs de l'afficheur du poste). */
    fun changedText(c: DigitalChanged): String =
        Tr.t("digitalcal.changed_line", "label" to c.label, "value" to c.value, "expected" to c.expected)

    /** Ligne du contrôle sous l'état de l'étalonnage ; vide tant qu'aucun contrôle n'est revenu. */
    fun checkText(c: DigitalCheckResult?): String = when {
        c == null -> ""
        c.checking -> Tr.t("digitalcal.checking")
        c.ok && (c.trimDb ?: 0.0) < 0 -> Tr.t("digitalcal.check_ok_trim", "level" to db(c.levelDbfs), "trim" to db(-(c.trimDb ?: 0.0)))
        c.ok -> Tr.t("digitalcal.check_ok", "level" to db(c.levelDbfs))
        c.reason == "digital_settings_changed" -> Tr.t("digitalcal.check_changed")
        c.reason == "digital_recalibrate" -> Tr.t("digitalcal.check_recalibrate")
        c.reason == "digital_uncalibrated" -> Tr.t("digitalcal.check_uncalibrated")
        c.reason == "digital_settings_unknown" -> Tr.t("digitalcal.check_unknown", "detail" to c.detail)
        else -> Texts.refusal(c.reason, c.detail)
    }

    /** « Vérifié à 20:15:03 » (heure locale du téléphone) ; vide avant la première réponse. */
    fun checkedAtText(c: DigitalCheckResult?): String {
        if (c == null || c.checking || c.atMs <= 0) return ""
        val f = java.text.SimpleDateFormat("HH:mm:ss", java.util.Locale.ROOT)   // i18n-ok : motif d'heure
        return Tr.t("digitalcal.checked_at", "time" to f.format(java.util.Date(c.atMs)))
    }

    /** Description préremplie du rapport au développeur (réglage illisible) : réglage et réponse de la station. */
    fun reportDescription(c: DigitalCheckResult): String =
        Tr.t("digitalcal.report_description", "detail" to c.detail.ifEmpty { c.reason })

    fun progress(raw: JsonObject): DigitalCalProgress {
        val steps = (raw["steps"] as? JsonArray).orEmpty().mapNotNull { e ->
            val o = e as? JsonObject ?: return@mapNotNull null
            val dbfs = o.dbl("dbfs") ?: return@mapNotNull null
            DigitalCalStep(dbfs, o.dbl("po"), o.dbl("alc"))
        }
        val result = raw["result"] as? JsonObject
        val mod = raw["mod_level"] as? JsonObject
        return DigitalCalProgress(
            state = raw.str("state"), steps = steps, powerPct = raw.int("power_pct") ?: 50,
            maxPowerW = raw.dbl("max_power_w") ?: 0.0, reason = raw.str("reason"), detail = raw.str("detail"),
            ok = (result?.get("ok") as? JsonPrimitive)?.booleanOrNull == true,
            levelDbfs = result?.dbl("level_dbfs"), kneeDbfs = result?.dbl("knee_dbfs"),
            advice = result?.str("advice").orEmpty(),
            modLevelLabel = mod?.str("label").orEmpty(), modLevelPct = mod?.int("pct"),
            modLevelPath = raw.str("mod_level_path"), modLevelAdvised = raw.int("mod_level_advised"),
            calibration = state(raw["calibration"] as? JsonObject),
        )
    }

    fun db(v: Double?): String = if (v == null) "?" else String.format(Locale.ROOT, "%.0f", v)

    /** Ligne d'état de l'onglet FT8 / SSTV : « Émission : étalonnée le … » ou « étalonnage à faire ». */
    fun statusText(s: DigitalCalibrationState?): String = when {
        s == null -> ""
        s.running != null -> Tr.t("digitalcal.status_running", "account" to s.running)
        s.state == "recalibrate" -> Tr.t("digitalcal.status_recalibrate", "date" to (s.date ?: "?").take(16).replace('T', ' '))
        s.state == "ok" -> Tr.t("digitalcal.status_ok", "date" to (s.date ?: "?").take(16).replace('T', ' '),
                                "level" to db(s.levelDbfs))
        else -> Tr.t("digitalcal.status_none")
    }

    /** Puissance pendant l'essai, en watts si la station connaît la puissance maximale du poste. */
    fun powerText(powerPct: Int, maxPowerW: Double): String =
        if (maxPowerW > 0) Tr.t("digitalcal.power_w", "pct" to powerPct, "w" to String.format(Locale.ROOT, "%.0f", maxPowerW * powerPct / 100))
        else Tr.t("digitalcal.power_pct", "pct" to powerPct)

    fun stateText(p: DigitalCalProgress): String = when (p.state) {
        "sending", "preparing" -> Tr.t("digitalcal.preparing")
        "ramp" -> Tr.t("digitalcal.ramp", "level" to db(p.steps.lastOrNull()?.dbfs))
        "restoring" -> Tr.t("digitalcal.restoring")
        "done" -> Tr.t("digitalcal.done", "level" to db(p.levelDbfs), "knee" to db(p.kneeDbfs))
        else -> reasonText(p)
    }

    /** Pourquoi l'étalonnage n'a rien donné (texte des raisons connues, sinon le refus de la station). */
    fun reasonText(p: DigitalCalProgress): String = when (p.reason) {
        "cut" -> Tr.t("digitalcal.reason_cut")
        "cal_unreadable" -> Tr.t("digitalcal.reason_cal_unreadable")
        "cal_no_power" -> Tr.t("digitalcal.reason_cal_no_power")
        "cal_incoherent" -> Tr.t("digitalcal.reason_cal_incoherent")
        "cal_no_knee" -> Tr.t("digitalcal.reason_cal_no_knee")
        "cal_too_strong" -> Tr.t("digitalcal.reason_cal_too_strong")
        "cal_settings_unknown" -> Tr.t("digitalcal.reason_cal_settings_unknown", "detail" to p.detail)
        "cal_power_unknown" -> Tr.t("digitalcal.reason_cal_power_unknown")
        "cal_power_not_restored" -> Tr.t("digitalcal.reason_cal_power_not_restored")
        "digital_cal_storage" -> Tr.t("digitalcal.reason_digital_cal_storage")
        "digital_cal_failed" -> Tr.t("digitalcal.reason_digital_cal_failed")
        else -> Texts.refusal(p.reason, p.detail)
    }

    /** Avis sur le niveau d'entrée du poste (QN1) ; vide sans avis. */
    fun adviceText(p: DigitalCalProgress): String {
        val label = p.modLevelLabel.ifEmpty { "USB MOD Level" }            // i18n-ok : nom du menu du poste
        val fields = arrayOf("label" to label, "path" to p.modLevelPath.ifEmpty { "-" },
                             "advised" to (p.modLevelAdvised ?: 50))
        return when {
            p.advice == "mod_level_high" -> Tr.t("digitalcal.advice_high", *fields)
            p.advice == "mod_level_low" -> Tr.t("digitalcal.advice_low", *fields)
            else -> ""
        }
    }

    /** Bouton « Mettre … à 50 % » offert : station qui sait l'écrire, et avis de l'étalonnage (trop fort / trop
     *  faible) ou niveau du poste différent de celui de l'étalonnage au dernier contrôle. */
    fun offerModLevel(info: com.rfdiy.openremotetrx.protocol.DigitalModLevel?, offered: Boolean,
                      cal: DigitalCalibrationState?, p: DigitalCalProgress?, check: DigitalCheckResult?): Boolean {
        if (info == null || !info.writable || !offered) return false
        val advice = (p?.advice ?: "").ifEmpty { cal?.advice ?: "" }
        return advice.startsWith("mod_level_") || check?.changed?.any { it.role == "mod_level" } == true ||
            cal?.changed?.any { it.role == "mod_level" } == true
    }

    fun modLevelButton(info: com.rfdiy.openremotetrx.protocol.DigitalModLevel): String =
        Tr.t("digitalcal.mod_set_button", "label" to info.label, "pct" to info.advisedPct)

    fun modLevelAsk(info: com.rfdiy.openremotetrx.protocol.DigitalModLevel): String =
        Tr.t("digitalcal.mod_set_ask", "label" to info.label, "pct" to info.advisedPct)

    fun modLevelSetText(r: ModLevelSetResult, label: String): String = when {
        r.sending -> Tr.t("digitalcal.mod_set_sending", "label" to label)
        r.ok && r.changed -> Tr.t("digitalcal.mod_set_done", "label" to label, "before" to (r.beforePct ?: "?"),
                                  "after" to (r.afterPct ?: "?")) +
            (if (r.recalibrate) " " + Tr.t("digitalcal.mod_set_recal") else "")
        r.ok -> Tr.t("digitalcal.mod_set_same", "label" to label, "after" to (r.afterPct ?: "?"))
        else -> Texts.refusal(r.reason, r.detail)
    }

    /** Réponse de la station à `digital_mod_level_set`. */
    fun modLevelSet(raw: JsonObject, ok: Boolean, reason: String, detail: String): ModLevelSetResult =
        ModLevelSetResult(ok = ok, beforePct = raw.int("before_pct"), afterPct = raw.int("after_pct"),
                          changed = (raw["changed"] as? JsonPrimitive)?.booleanOrNull == true,
                          recalibrate = ((raw["calibration"] as? JsonObject)?.get("state") as? JsonPrimitive)
                              ?.contentOrNull == "none",
                          reason = reason, detail = detail)

    fun modLevelText(p: DigitalCalProgress): String =
        if (p.modLevelPct == null) "" else Tr.t("digitalcal.mod_level", "label" to p.modLevelLabel, "pct" to p.modLevelPct)
}
