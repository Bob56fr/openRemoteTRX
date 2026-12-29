// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import androidx.compose.foundation.Canvas
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.logic.DigitalCalProgress
import com.rfdiy.openremotetrx.logic.DigitalCals
import com.rfdiy.openremotetrx.logic.DigitalCheckResult
import com.rfdiy.openremotetrx.logic.Radio
import com.rfdiy.openremotetrx.logic.Tr

private const val FIRST_DBFS = -30.0
private const val LAST_DBFS = -1.0

/**
 * Étalonnage du niveau d'émission numérique (lot N2b ; docs/numerique-etalonnage-cahier-des-charges.md § 5.2, § 8),
 * en tête des onglets FT8 et SSTV. Opérateurs seulement (absent pour un visiteur et en mode conduite, qui n'affiche pas
 * ces onglets). « Étalonner » ouvre l'AUTORISATION (fréquence, mode, puissance, durée, charge fictive) ; pendant
 * l'émission, la courbe Po / ALC se dessine palier par palier et STOP reste visible ; à la fin, résultat et avis.
 * Contrôle des réglages (lot N3b, § 6.1) : lancé à l'affichage du panneau (et par « Vérifier »), LECTURE seule à la
 * station ; un réglage qui diffère est nommé avec ses deux valeurs ; illisible = « Envoyer un rapport au développeur »
 * (le rapport complet est montré avant l'envoi, rien ne part sans l'opérateur).
 */
@Composable
internal fun RigScope.DigitalCalPanel() {
    val calState = rig.digitalCalState
    val p = rig.digitalCal
    if (calState == null && p == null) return
    var asking by remember { mutableStateOf(false) }
    var reporting by remember { mutableStateOf(false) }
    var askingMod by remember { mutableStateOf(false) }
    val ptt = rig.state?.ptt?.state ?: "RX"
    val check = rig.digitalCheck
    val canCheck = connected && ptt == "RX" && p?.running != true && calState?.running == null && calState?.state != "none"
    // contrôle à l'affichage, après un étalonnage et à chaque changement de mode du poste (lecture seule)
    LaunchedEffect(connected, calState?.date, rig.state?.rig?.mode) { if (canCheck && check?.checking != true) RigHub.digitalCheck() }

    Panel {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Column(Modifier.weight(1f)) {
                Text(Tr.t("digitalcal.title"), style = MaterialTheme.typography.titleSmall, fontWeight = FontWeight.Bold)
                val status = DigitalCals.statusText(calState)
                if (status.isNotEmpty()) Text(status, style = MaterialTheme.typography.bodySmall,
                                              color = if (calState?.state == "ok") Page.TEXTE_2 else Page.ALERTE)
            }
            if (p?.running != true) LightButton(onClick = { asking = true },
                enabled = connected && rig.armed && ptt == "RX" && calState?.running == null) { Text(Tr.t("digitalcal.button")) }
        }
        if (!rig.armed && p?.running != true) Text(Tr.t("digitalcal.arm_first"), style = MaterialTheme.typography.bodySmall,
                                                    color = Page.TEXTE_2)
        if (check != null && p?.running != true) CheckLines(check, canCheck) { reporting = true }
        if (p != null) Progress(p)
        // « Mettre USB MOD Level à 50 % » (étape 609) : seulement si le niveau est en cause, après confirmation
        val mod = rig.digitalModLevel
        val modSet = rig.modLevelSet
        if (mod != null && p?.running != true &&
            DigitalCals.offerModLevel(mod, rig.digitalModLevelOffered, calState, p, check)) {
            LightButton(onClick = { askingMod = true },
                        enabled = connected && ptt == "RX" && calState?.running == null && modSet?.sending != true) {
                Text(DigitalCals.modLevelButton(mod))
            }
        }
        if (mod != null && modSet != null) Text(DigitalCals.modLevelSetText(modSet, mod.label),
            style = MaterialTheme.typography.bodySmall, color = if (modSet.ok || modSet.sending) Page.TEXTE_2 else Page.ALERTE)
    }

    val askMod = rig.digitalModLevel
    if (askingMod && askMod != null) AlertDialog(
        onDismissRequest = { askingMod = false },
        title = { Text(DigitalCals.modLevelButton(askMod)) },
        text = { Text(DigitalCals.modLevelAsk(askMod)) },
        confirmButton = { TextButton(onClick = { askingMod = false; RigHub.digitalModLevelSet() }) { Text(Tr.t("digitalcal.mod_set_go")) } },
        dismissButton = { TextButton(onClick = { askingMod = false }) { Text(Tr.t("common.cancel")) } },
    )

    if (reporting && check != null) ProblemReportDialog(DigitalCals.reportDescription(check)) { reporting = false }

    if (asking) AlertDialog(
        onDismissRequest = { asking = false },
        title = { Text(Tr.t("digitalcal.ask_title")) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
                Text(Tr.t("digitalcal.ask_freq", "freq" to Radio.formatIcom(rig.state?.rig?.frequencyHz),
                          "mode" to Radio.modeLabel(rig.state?.rig?.mode.orEmpty())))
                Text(DigitalCals.powerText(50, rig.maxPowerW.toDouble()))
                Text(Tr.t("digitalcal.ask_duration"))
                Text(Tr.t("digitalcal.ask_load"), color = Page.ALERTE, fontWeight = FontWeight.Bold)
                Text(Tr.t("digitalcal.ask_stop"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
            }
        },
        confirmButton = { TextButton(onClick = { asking = false; RigHub.digitalCalibrate() }) { Text(Tr.t("digitalcal.ask_go")) } },
        dismissButton = { TextButton(onClick = { asking = false }) { Text(Tr.t("common.cancel")) } },
    )
}

@Composable
private fun CheckLines(c: DigitalCheckResult, canCheck: Boolean, onReport: () -> Unit) {
    Text(DigitalCals.checkText(c), style = MaterialTheme.typography.bodySmall,
         color = if (c.ok || c.checking) Page.TEXTE_2 else Page.ALERTE)
    for (ch in c.changed) Text(DigitalCals.changedText(ch), style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
    for (w in c.warnings) Text(w, style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
    val at = DigitalCals.checkedAtText(c)
    if (at.isNotEmpty()) Text(at, style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
    Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        if (!c.checking) LightButton(onClick = { RigHub.digitalCheck() }, enabled = canCheck) { Text(Tr.t("digitalcal.check_again")) }
        if (c.reportWanted) LightButton(onClick = onReport) { Text(Tr.t("digitalcal.report")) }
    }
}

@Composable
private fun Progress(p: DigitalCalProgress) {
    Text(DigitalCals.stateText(p), style = MaterialTheme.typography.bodyMedium,
         color = when {
             p.running -> Page.TX
             p.state == "done" -> Page.SUCCES
             else -> Page.ALERTE
         })
    if (p.steps.isNotEmpty()) Chart(p)
    if (p.running) {
        // STOP toujours visible pendant l'émission : coupure immédiate par la station (commande stop)
        Button(onClick = { RigHub.stop() }, colors = ButtonDefaults.buttonColors(containerColor = Page.TX),
               modifier = Modifier.fillMaxWidth()) { Text(Tr.t("digitalcal.stop"), fontWeight = FontWeight.Bold) }
        return
    }
    val mod = DigitalCals.modLevelText(p)
    if (mod.isNotEmpty()) Text(mod, style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
    val advice = DigitalCals.adviceText(p)
    if (advice.isNotEmpty()) Text(advice, style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
    if (p.finished) LightButton(onClick = { RigHub.digitalCalDismiss() }) { Text(Tr.t("common.close")) }
}

/** Puissance (barres) et ALC (points) de chaque palier, de -30 à -1 dBFS. */
@Composable
private fun Chart(p: DigitalCalProgress) {
    Canvas(Modifier.fillMaxWidth().height(110.dp)) {
        val n = (LAST_DBFS - FIRST_DBFS + 1).toInt()
        val w = size.width / n
        drawRect(Page.LIGNE, Offset(0f, size.height - 1f), Size(size.width, 1f))
        for (s in p.steps) {
            val i = (s.dbfs - FIRST_DBFS).toInt().coerceIn(0, n - 1)
            val po = (s.po ?: 0.0).coerceIn(0.0, 1.0).toFloat()
            drawRect(Page.MESURE, Offset(i * w + 1f, size.height * (1 - po)), Size((w - 2f).coerceAtLeast(1f), size.height * po))
            val alc = s.alc
            if (alc != null && alc > 0) drawCircle(Page.TX, radius = 3.dp.toPx(),
                center = Offset(i * w + w / 2, size.height * (1 - alc.coerceIn(0.0, 1.0).toFloat())))
        }
    }
    Text(Tr.t("digitalcal.legend"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
}
