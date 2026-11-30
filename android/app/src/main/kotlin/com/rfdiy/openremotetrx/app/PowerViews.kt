// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.awaitEachGesture
import androidx.compose.foundation.gestures.awaitFirstDown
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.ButtonDefaults
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.hapticfeedback.HapticFeedbackType
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalHapticFeedback
import androidx.compose.ui.semantics.Role
import androidx.compose.ui.semantics.onClick
import androidx.compose.ui.semantics.role
import androidx.compose.ui.semantics.semantics
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.Dp
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntRect
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.LayoutDirection
import androidx.compose.ui.window.Popup
import androidx.compose.ui.window.PopupPositionProvider
import androidx.compose.ui.window.PopupProperties
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.core.WolStore
import com.rfdiy.openremotetrx.logic.Power
import com.rfdiy.openremotetrx.logic.Tr
import com.rfdiy.openremotetrx.logic.Wol
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch

/**
 * Allumage et extinction du poste à distance (fonction « power », lot P3) : même fonctionnement que la page.
 * STOP coupe dès l'APPUI ; maintenu 3 s, il ouvre la fenêtre « Se déconnecter » / « Arrêter le TRX à distance ».
 * Jamais en mode conduite ni dans Android Auto (l'écran de conduite a son propre STOP simple).
 */
internal object PowerUi {
    /** Fenêtre de STOP maintenu ouverte (partagée entre le bouton et l'hôte des fenêtres). */
    val stopHoldOpen = mutableStateOf(false)
}

/** Bouton STOP : retour en réception à l'APPUI (jamais retardé), maintien 3 s = fenêtre à deux choix. */
@Composable
internal fun RigScope.StopButton(modifier: Modifier, height: Dp, onStopped: () -> Unit) {
    val enabled = connected && !listener                                   // un visiteur ne coupe pas l'opérateur
    val haptic = LocalHapticFeedback.current
    val scope = rememberCoroutineScope()
    var holdLeft by remember { mutableStateOf<Int?>(null) }
    val sub = holdLeft?.let { Tr.t("powerviews.hold_left", "seconds" to it) }
        ?: if (rig.stopHold.powerOff || hello?.offers("power") == true) Tr.t("powerviews.hold_power") else Tr.t("powerviews.hold_disconnect")
    Surface(
        shape = RoundedCornerShape(16.dp),
        color = if (enabled) TX_COLOR else TX_COLOR.copy(alpha = 0.35f),
        contentColor = Color.White,
        modifier = modifier.padding(0.dp)
            .semantics {
                role = Role.Button
                onClick(label = "STOP") { if (enabled) { RigHub.stop(); onStopped() }; enabled }
            }
            .pointerInput(enabled) {
                if (!enabled) return@pointerInput
                awaitEachGesture {
                    awaitFirstDown(requireUnconsumed = false)
                    RigHub.stop()                                          // STOP tout de suite, à l'appui
                    onStopped()
                    val job = scope.launch {
                        for (left in (Power.STOP_HOLD_MS / 1000).toInt() downTo 1) { holdLeft = left; delay(1000) }
                        holdLeft = null
                        haptic.performHapticFeedback(HapticFeedbackType.LongPress)
                        PowerUi.stopHoldOpen.value = true
                    }
                    // Jusqu'au relâchement du doigt, MÊME s'il « sort » du bouton parce que l'écran bouge (voyants qui
                    // arrivent après l'allumage du poste : défaut vu sur la page le 2026-11-20)
                    do {
                        val event = awaitPointerEvent()
                    } while (event.changes.any { it.pressed })
                    job.cancel()
                    holdLeft = null
                }
            },
    ) {
        // Compte à rebours en GRAND au milieu de l'écran (étape 392) : sous le doigt, le petit texte du bouton ne se lit
        // pas. Fenêtre sans focus : le doigt reste sur STOP (relâcher annule toujours), rien n'est touchable dessous.
        holdLeft?.let { left -> StopHoldCountdown(left, sub = if (rig.stopHold.powerOff || hello?.offers("power") == true)
            Tr.t("powerviews.hold_power") else Tr.t("powerviews.hold_disconnect")) }
        Box(Modifier.padding(vertical = 4.dp).then(Modifier), contentAlignment = Alignment.Center) {
            Column(horizontalAlignment = Alignment.CenterHorizontally) {
                Text("STOP", fontSize = 18.sp, fontWeight = FontWeight.Bold)
                // Deux lignes serrées au plus (langues plus longues : « … » plutôt qu'un texte coupé net en bas)
                Text(sub, fontSize = 10.sp, lineHeight = 11.sp, textAlign = TextAlign.Center, maxLines = 2,
                    overflow = androidx.compose.ui.text.style.TextOverflow.Ellipsis)
            }
        }
    }
}

/** Place une fenêtre au centre de l'écran, quel que soit l'endroit du bouton qui l'ouvre. */
private object CenterOfWindow : PopupPositionProvider {
    override fun calculatePosition(anchorBounds: IntRect, windowSize: IntSize, layoutDirection: LayoutDirection,
                                   popupContentSize: IntSize): IntOffset =
        IntOffset((windowSize.width - popupContentSize.width) / 2, (windowSize.height - popupContentSize.height) / 2)
}

/** Grand « 3 … 2 … 1 » de STOP maintenu, avec ce qui arrivera au bout et « Relâchez pour annuler ». */
@Composable
private fun StopHoldCountdown(left: Int, sub: String) {
    Popup(popupPositionProvider = CenterOfWindow, properties = PopupProperties(focusable = false)) {
        Surface(shape = RoundedCornerShape(24.dp), color = TX_COLOR.copy(alpha = 0.92f), contentColor = Color.White,
                shadowElevation = 12.dp) {
            Column(Modifier.padding(horizontal = 36.dp, vertical = 20.dp), horizontalAlignment = Alignment.CenterHorizontally) {
                Text("$left", fontSize = 96.sp, lineHeight = 100.sp, fontWeight = FontWeight.Bold)   // i18n-ok
                Text(sub, fontSize = 18.sp, textAlign = TextAlign.Center, fontWeight = FontWeight.SemiBold)
                Text(Tr.t("powerviews.hold_release"), fontSize = 14.sp, textAlign = TextAlign.Center)
            }
        }
    }
}

/** Bandeau « POSTE ÉTEINT » et bouton « Allumer le poste » (visiteur : texte seul). */
@Composable
internal fun RigScope.PowerBannerRow() {
    val banner = rig.powerBanner ?: return
    Surface(color = TX_COLOR, contentColor = Color.White, shape = RoundedCornerShape(8.dp), modifier = Modifier.fillMaxWidth()) {
        Row(Modifier.padding(horizontal = 10.dp, vertical = 6.dp), verticalAlignment = Alignment.CenterVertically) {
            Text(banner.text, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
            if (banner.canPowerOn || banner.text == Tr.t("power.banner_running")) {
                OutlinedButton(onClick = { RigHub.powerOn() }, enabled = banner.canPowerOn) {
                    Text(Tr.t("powerviews.power_on"), color = Color.White)
                }
            }
        }
    }
}

/** Fenêtres de l'alimentation : STOP maintenu (deux choix puis confirmation) et « Allumage du TRX ». */
@Composable
internal fun RigScope.PowerDialogs() {
    var stopHoldOpen by PowerUi.stopHoldOpen
    if (stopHoldOpen) StopHoldDialog { stopHoldOpen = false; RigHub.clearPowerOffNotice() }
    rig.powerDialog?.let { view ->
        if (view.autoCloseMs > 0) LaunchedEffect(view.text) { delay(view.autoCloseMs); RigHub.powerHide() }
        AlertDialog(
            onDismissRequest = { if (view.canHide) RigHub.powerHide() },
            title = { Text(view.title) },
            text = {
                Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                    for (line in view.lines) {
                        val (mark, color) = when (line.status) {
                            "ok" -> "✓" to Page.SUCCES
                            "error" -> "✗" to Page.TX
                            "running" -> "…" to MaterialTheme.colorScheme.onSurface
                            else -> "·" to Page.TEXTE_2
                        }
                        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                            Text(mark, color = color, fontWeight = FontWeight.Bold)
                            Column(Modifier.weight(1f)) {
                                Text(line.label, color = if (line.status == "pending") Page.TEXTE_2 else color,
                                     fontWeight = if (line.status == "error") FontWeight.Bold else FontWeight.Normal)
                                if (line.detail.isNotEmpty()) Text(line.detail, style = MaterialTheme.typography.bodySmall, color = color)
                            }
                        }
                    }
                    Text(view.text, style = MaterialTheme.typography.bodySmall)
                }
            },
            confirmButton = {
                when {
                    view.canRetry -> Button(onClick = { RigHub.powerOn() }) { Text(Tr.t("common.retry")) }
                    view.canHide -> Button(onClick = { RigHub.powerHide() }) { Text(Tr.t("common.hide")) }
                    else -> Button(onClick = { RigHub.powerHide() }) { Text(Tr.t("common.close")) }
                }
            },
            dismissButton = { if (view.canContinue) TextButton(onClick = { RigHub.powerHide() }) { Text(Tr.t("powerviews.continue_without")) } },
        )
    }
}

@Composable
private fun RigScope.StopHoldDialog(onClose: () -> Unit) {
    var confirming by remember { mutableStateOf(false) }
    var sent by remember { mutableStateOf(false) }
    var pcConfirming by remember { mutableStateOf(false) }
    var pcSent by remember { mutableStateOf(false) }
    val choices = rig.stopHold
    LaunchedEffect(confirming, sent, pcConfirming, pcSent) {                                         // Annuler après 15 s
        if (!sent && !pcSent) { delay(Power.STOP_HOLD_AUTO_CANCEL_MS); onClose() }
    }
    if (pcConfirming) {                     // arrêt du PC de la station (étape 429, administrateurs)
        HostShutdownConfirm(sent = pcSent, onSend = { pcSent = true; RigHub.hostShutdown() },
                            onClose = { RigHub.clearHostShutdownNotice(); onClose() })
        return
    }
    if (sent && rig.powerBanner != null && rig.powerOffNotice.isEmpty()) { LaunchedEffect(Unit) { onClose() }; return }
    val refused = sent && rig.powerOffNotice.isNotEmpty()
    // Grands caractères, liseré de la fenêtre et de chaque bouton (demande de l'utilisateur du 2026-11-30)
    AlertDialog(
        onDismissRequest = onClose,
        modifier = Modifier.framedDialog(),
        title = { Text(when { refused -> Tr.t("powerviews.off_refused"); confirming -> Power.CONFIRM_TITLE; else -> Tr.t("powerviews.hold_question") },
                       fontSize = 22.sp, fontWeight = FontWeight.Bold) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                when {
                    refused -> Text(rig.powerOffNotice, fontSize = 17.sp, lineHeight = 22.sp)
                    sent -> Text(Tr.t("powerviews.off_sent"), fontSize = 17.sp, lineHeight = 22.sp)
                    confirming -> Text(Power.CONFIRM_TEXT, fontSize = 17.sp, lineHeight = 22.sp)
                    else -> {
                        Text(Tr.t("powerviews.already_rx"), fontSize = 15.sp, lineHeight = 20.sp, color = Page.TEXTE_2)
                        HoldChoice(Tr.t("powerviews.disconnect")) { onClose(); RigHub.stop(); onDisconnect() }
                        HoldChoice(Tr.t("powerviews.power_off_remote"), enabled = choices.powerOff) { confirming = true }
                        if (choices.powerReason.isNotEmpty()) Text(choices.powerReason, fontSize = 14.sp, color = Page.TEXTE_2)
                        if (rig.hostShutdownOffered) {          // administrateurs seulement (hello.features)
                            val context = androidx.compose.ui.platform.LocalContext.current
                            val proven = remember(ui.station?.id) { ui.station?.let { WolStore(context).provenAt(it.id) } }
                            val block = Wol.shutdownBlock(rig.wol?.firstOrNull { it.station }, proven)
                            HoldChoice(Tr.t("wolviews.shutdown_button"), enabled = block == null) { pcConfirming = true }
                            if (block != null) Text(Tr.t(block), fontSize = 14.sp, lineHeight = 18.sp, color = Page.TEXTE_2)
                        }
                    }
                }
            }
        },
        confirmButton = {
            if (confirming && !sent) Button(onClick = { sent = true; RigHub.powerOff() }, border = Frames.BUTTON,
                colors = ButtonDefaults.buttonColors(containerColor = TX_COLOR, contentColor = Color.White)) { Text(Tr.t("powerviews.power_off"), fontSize = 17.sp) }
        },
        dismissButton = { Button(onClick = onClose, border = Frames.BUTTON) { Text(if (refused) Tr.t("common.close") else Tr.t("common.cancel"), fontSize = 17.sp) } },
    )
}

/** Confirmation de l'arrêt du PC : TRX éteint d'abord par la station, retour seulement par Wake-on-LAN (étape 429). */
@Composable
private fun RigScope.HostShutdownConfirm(sent: Boolean, onSend: () -> Unit, onClose: () -> Unit) {
    val refused = sent && rig.hostShutdownBad && rig.hostShutdownNotice.isNotEmpty()
    AlertDialog(
        onDismissRequest = onClose,
        modifier = Modifier.framedDialog(),
        title = { Text(Tr.t(if (refused) "wolviews.shutdown_refused" else "wolviews.shutdown_title"), fontSize = 22.sp,
                       fontWeight = FontWeight.Bold) },
        text = {
            Column(verticalArrangement = Arrangement.spacedBy(12.dp)) {
                when {
                    refused -> Text(rig.hostShutdownNotice, fontSize = 17.sp, lineHeight = 22.sp)
                    sent -> Text(rig.hostShutdownNotice.ifEmpty { Tr.t("wolviews.shutdown_sending") }, fontSize = 17.sp, lineHeight = 22.sp)
                    else -> Text(Tr.t("wolviews.shutdown_text"), fontSize = 17.sp, lineHeight = 22.sp)
                }
            }
        },
        confirmButton = {
            if (!sent) Button(onClick = onSend, border = Frames.BUTTON,
                              colors = ButtonDefaults.buttonColors(containerColor = TX_COLOR, contentColor = Color.White)) {
                Text(Tr.t("wolviews.shutdown_confirm"), fontSize = 17.sp)
            }
        },
        dismissButton = { Button(onClick = onClose, border = Frames.BUTTON) { Text(if (sent) Tr.t("common.close") else Tr.t("common.cancel"), fontSize = 17.sp) } },
    )
}

/** Choix de la fenêtre du STOP maintenu : toute la largeur, grand texte, liseré (gris quand il est grisé). */
@Composable
private fun HoldChoice(label: String, enabled: Boolean = true, onClick: () -> Unit) {
    OutlinedButton(onClick = onClick, enabled = enabled, modifier = Modifier.fillMaxWidth(), border = Frames.button(enabled),
                   contentPadding = PaddingValues(horizontal = 14.dp, vertical = 12.dp)) {
        Text(label, fontSize = 17.sp)
    }
}

private val TX_COLOR = Page.TX
