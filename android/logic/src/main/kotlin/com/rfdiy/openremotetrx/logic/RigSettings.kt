// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.RigSettingsMessage

/** Une ligne de la fenêtre « Régler le poste pour le distant » : « DATA MOD : MIC → USB », explication du rôle, note
 *  quand la station ne sait pas encore changer ce réglage. */
data class RigSettingLine(val id: String, val text: String, val why: String, val note: String, val changeable: Boolean)

/** Vue du message `rig_settings` (station 0.328.0+, docs/bascule-distant-cahier-des-charges.md, lot 4), À L'IDENTIQUE
 *  de `rigSettingsView` de la page (client.js) : fenêtre une fois par connexion, ligne d'état. Aucune marque ni aucun
 *  modèle ici : libellés de l'afficheur reçus de la station. */
data class RigSettingsView(
    val mode: String,
    val lines: List<RigSettingLine>,
    /** Identifiants que la station peut changer (bouton « Régler le poste pour le distant »). */
    val toChange: List<String>,
    /** Source de modulation LUE sur le micro du poste : l'émission sera refusée (avertissement rouge). */
    val micBlocked: Boolean,
    /** La fenêtre doit s'ouvrir (une fois par connexion). */
    val dialog: Boolean,
    val canApply: Boolean,
    val switched: Int,
    val failed: Int,
    val pending: Boolean,
    /** Ligne d'état (« Poste réglé pour le distant… ») ; vide = rien à montrer. */
    val statusText: String,
)

object RigSettings {
    private val STATES = setOf("ok", "to_change", "switched", "failed", "unknown", "read_only")
    private val MODES = setOf("auto", "ask", "never")
    private val ROLES = setOf("modulation_source", "tuner_auto", "tuner_ptt_start", "rig_tot", "auto_power_off",
                              "ptt_line_on_port")

    fun view(msg: RigSettingsMessage, asked: Boolean): RigSettingsView {
        val items = msg.items.filter { it.id.isNotEmpty() && it.state in STATES }.take(16)
        val mode = if (msg.mode in MODES) msg.mode else "never"
        val toChange = items.filter { it.state == "to_change" }
        val micBlocked = items.filter { it.verified && it.currentClass == "local_mic" && it.state != "switched" }
        val shown = toChange + micBlocked.filter { it !in toChange }
        val lines = shown.map { i ->
            val label = i.label.take(40).ifEmpty { i.id.take(32) }
            RigSettingLine(
                id = i.id.take(32),
                text = Tr.t("rigsettings.line", "label" to label,
                            "current" to (i.current?.take(40) ?: Tr.t("rigsettings.unknown")),
                            "remote" to (i.remote?.take(40) ?: "?")),
                why = Tr.t("rigsettings.role_" + (if (i.role in ROLES) i.role else "other")),
                note = if (i.state == "to_change") "" else Tr.t("rigsettings.read_only_note"),
                changeable = i.state == "to_change",
            )
        }
        val switched = items.count { it.state == "switched" }
        val status = when {
            switched > 0 -> Tr.t("rigsettings.status_switched", "n" to switched.toString())
            msg.pendingRestore -> Tr.t("rigsettings.status_pending")
            else -> ""
        }
        return RigSettingsView(
            mode = mode, lines = lines, toChange = toChange.map { it.id.take(32) }, micBlocked = micBlocked.isNotEmpty(),
            dialog = !asked && lines.isNotEmpty() && ((mode == "ask" && toChange.isNotEmpty()) || micBlocked.isNotEmpty()),
            canApply = mode != "never" && toChange.isNotEmpty(),
            switched = switched, failed = items.count { it.state == "failed" }, pending = msg.pendingRestore,
            statusText = status,
        )
    }
}
