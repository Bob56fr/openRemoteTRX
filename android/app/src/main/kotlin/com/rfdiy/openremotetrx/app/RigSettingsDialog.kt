// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.logic.Tr

/** Réglages de menu du poste pour le distant (docs/bascule-distant-cahier-des-charges.md, lot 4), comme la page :
 *  une fois par connexion ; « Régler le poste pour le distant » seulement si la station peut changer un réglage ;
 *  avertissement rouge si le micro du poste est la source de la modulation (émission refusée). Cette fenêtre vit dans
 *  l'écran normal : en mode conduite (écran réduit), elle attend le retour à l'écran du téléphone ; Android Auto
 *  n'affiche rien. Aucune marque ici : libellés de l'afficheur reçus de la station. */
@Composable
internal fun RigScope.RigSettingsDialog() {
    val view = rig.rigSettingsDialog ?: return
    AlertDialog(
        onDismissRequest = {},                                 // un choix explicite est demandé
        title = { Text(Tr.t("rigsettings.title")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(Tr.t("rigsettings.text"))
                for (line in view.lines) {
                    Text(line.text, fontWeight = FontWeight.Bold)
                    Text(if (line.note.isEmpty()) line.why else line.why + " " + line.note,
                         style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                }
                if (view.micBlocked) Text(Tr.t("rigsettings.mic_warning"), color = Page.TX)
                if (view.canApply) Text(Tr.t("rigsettings.restore_note"), style = MaterialTheme.typography.bodySmall)
            }
        },
        confirmButton = {
            if (view.canApply) Button(onClick = { RigHub.applyRigSettings() }) { Text(Tr.t("rigsettings.apply")) }
            else Button(onClick = { RigHub.dismissRigSettings() }) { Text(Tr.t("rigsettings.skip")) }
        },
        dismissButton = {
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                OutlinedButton(onClick = { RigHub.dismissRigSettings(); onDisconnect() }) { Text(Tr.t("rigsettings.quit")) }
                if (view.canApply) OutlinedButton(onClick = { RigHub.dismissRigSettings() }) { Text(Tr.t("rigsettings.skip")) }
            }
        },
    )
}

/** Ligne d'état « Poste réglé pour le distant… » (ou « réglages à remettre ») sous les avis de la station. */
@Composable
internal fun RigScope.RigSettingsStatusLine() {
    rig.rigSettingsStatus.takeIf { it.isNotEmpty() }?.let { Banner(it, Page.SELECTION, textColor = Page.TEXTE) }
}
