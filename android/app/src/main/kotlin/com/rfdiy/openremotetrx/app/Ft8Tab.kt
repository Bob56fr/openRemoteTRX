// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableLongStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.logic.Format
import com.rfdiy.openremotetrx.logic.Ft8ClockLevel
import com.rfdiy.openremotetrx.logic.Ft8Msgs
import com.rfdiy.openremotetrx.logic.Ft8TxView
import com.rfdiy.openremotetrx.logic.Ft8View
import com.rfdiy.openremotetrx.logic.Ft8Filter
import com.rfdiy.openremotetrx.logic.Ft8Row
import com.rfdiy.openremotetrx.logic.Ft8s
import com.rfdiy.openremotetrx.logic.Radio
import com.rfdiy.openremotetrx.logic.Tr
import kotlinx.coroutines.delay

private const val SHOWN_MAX = 120                 // lignes dessinées au plus (la liste garde les derniers créneaux)

/**
 * Onglet « FT8 » (lot W1c ; docs/ft8-cahier-des-charges.md § 4, § 12). Affiché par le mode FT8 de la station (bouton
 * FT8 de la rangée des modes) à la place d'« Audio ». La STATION décode ; l'onglet montre l'horloge, le créneau en
 * cours et les messages des derniers créneaux ; lecture seule pour un visiteur.
 * Émission manuelle (lot W2b, docs/protocole.md § 33) quand la station la permet : « Armer FT8 » n'émet rien ; chaque
 * appui sur Envoyer (CQ, réponse proposée, texte saisi) = UNE émission au prochain créneau de la parité choisie ; STOP
 * toujours visible pendant l'armement. QSO automatique (lot W3b, § 33.1) : « QSO auto » (CQ, ou réponse au message
 * touché) = la station enchaîne les messages jusqu'au 73, note le QSO au journal puis désarme. Quitter l'onglet (autre onglet, mode conduite) DÉSARME, comme la CW.
 */
@Composable
internal fun RigScope.Ft8Tab() {
    val f = rig.ft8 ?: return
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { now = System.currentTimeMillis(); delay(250) } }
    var filter by rememberSaveable { mutableStateOf(Ft8Filter.ALL) }
    var waterfall by remember { mutableStateOf(prefs.getBoolean("ft8_wf", false)) }
    var selected by remember { mutableStateOf<Ft8Row?>(null) }
    DisposableEffect(Unit) { onDispose { RigHub.ft8Stop() } }               // quitter l'onglet = désarmer, toujours

    DigitalCalPanel()                         // étalonnage de l'émission numérique (lot N2b)

    Panel {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(Tr.t("ft8.title"), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            Text(Radio.formatIcom(rig.state?.rig?.frequencyHz), fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold)
            Text(f.mode.ifEmpty { rig.state?.rig?.mode.orEmpty() }.let { Radio.modeLabel(it) }, color = Page.TEXTE_2)
            androidx.compose.foundation.layout.Spacer(Modifier.weight(1f))
            Text(Tr.t("ft8.utc", "time" to Ft8s.utc(now).let { it.substring(0, 2) + ":" + it.substring(2, 4) + ":" + it.substring(4) }),   // i18n-ok
                fontFamily = FontFamily.Monospace, color = Page.TEXTE_2)
        }
        // Horloge de la station (§ 8) : voyant d'après state.ft8.clock ; heure de l'ordinateur de la station
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(f.clockText, color = Color.Black, fontSize = 13.sp, fontWeight = FontWeight.Bold,
                modifier = Modifier.background(clockColor(f.clockLevel), RoundedCornerShape(6.dp)).padding(horizontal = 8.dp, vertical = 2.dp))
            if (f.systemText.isNotEmpty()) Text(f.systemText, style = MaterialTheme.typography.bodySmall,
                                                color = if (f.systemBad) Page.ALERTE else Page.TEXTE_2)
        }
        // Créneau en cours (15 s, heure du téléphone)
        val second = Ft8s.slotSecond(now)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            LinearProgressIndicator(progress = { (now % Ft8s.SLOT_MS) / Ft8s.SLOT_MS.toFloat() },
                modifier = Modifier.weight(1f).height(6.dp), color = Page.MESURE, trackColor = Page.LIGNE)
            Text(Tr.t("ft8.slot", "s" to second.toString().padStart(2, '0')), fontFamily = FontFamily.Monospace,
                style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        }
        if (f.engineText.isNotEmpty()) Text(f.engineText, style = MaterialTheme.typography.bodySmall, color = Page.TX)
        if (f.leftText.isNotEmpty()) Text(f.leftText, style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
        if (!f.on && f.requested) Text(Tr.t("ft8.entering"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        if (f.secondPassText.isNotEmpty()) Text(f.secondPassText, style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        if (f.tx == null) Text(Tr.t("ft8.rx_only"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
    }

    f.tx?.let { tx -> Ft8TxPanel(f, tx, now, selected) { selected = null } }

    if (waterfall) Panel { AudioWaterfallView(onClose = { waterfall = false; prefs.edit().putBoolean("ft8_wf", false).apply() }, plotHeight = 140.dp) }

    Panel {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            val newKnown = Ft8s.newKnown(f.rows)                 // « Nouveaux » : seulement si la station sait le dire (W3c)
            for (choice in Ft8Filter.entries) if (choice != Ft8Filter.NEW || newKnown || filter == Ft8Filter.NEW)
                CompactChip(Tr.t(choice.key), onClick = { filter = choice }, selected = filter == choice)
            if (!waterfall) CompactChip(Tr.t("ft8.waterfall"), onClick = { waterfall = true; prefs.edit().putBoolean("ft8_wf", true).apply() })
        }
        if (filter == Ft8Filter.NEW) Text(Tr.t("ft8.new_hint"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        val rows = Ft8s.filter(f.rows, filter)
        if (rows.isEmpty()) {
            Text(Tr.t(if (f.rows.isEmpty()) "ft8.empty" else "ft8.empty_filter"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        }
        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
            var last = -1L
            for (r in rows.take(SHOWN_MAX)) {
                if (last != -1L && r.startMs != last) androidx.compose.material3.HorizontalDivider(color = Page.LIGNE)
                last = r.startMs
                Ft8Line(r, chosen = r == selected, onClick = if (f.tx?.armed == true) ({ selected = r }) else null)
            }
        }
    }
}

/** Émission manuelle : armement, message proposé ou saisi, parité, STOP, arrêt après ce créneau, événements. */
@Composable
private fun RigScope.Ft8TxPanel(f: Ft8View, tx: Ft8TxView, now: Long, selected: Ft8Row?, onSent: () -> Unit) {
    var txHz by remember { mutableIntStateOf(prefs.getInt("ft8_tx_hz", 1500).coerceIn(200, 2900)) }
    var parity by remember { mutableIntStateOf(Ft8Msgs.nextParity(now)) }
    var text by rememberSaveable { mutableStateOf("") }
    fun setHz(hz: Int) { txHz = hz.coerceIn(200, 2900); prefs.edit().putInt("ft8_tx_hz", txHz).apply() }
    fun send(message: String, p: Int) { parity = p; RigHub.ft8Send(message, p); onSent() }

    Panel {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
            Text(Tr.t("ft8.tx_title"), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
            if (tx.armed) Text(Tr.t("ft8.tx_counts", "sent" to tx.sent, "skipped" to tx.skipped,
                "level" to (tx.levelDbfs?.let { Format.decimal(it, 1) } ?: "?")),                       // i18n-ok
                style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        }
        if (tx.callsign.isEmpty()) {
            Text(Tr.t("ft8.tx_no_call"), style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
            return@Panel
        }
        if (tx.otherOwner.isNotEmpty()) Text(Tr.t("ft8.tx_other", "owner" to tx.otherOwner),
                                             style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
        if (!tx.armed) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                CompactChip("−", onClick = { setHz(txHz - 50) }, enabled = !tx.arming)                     // i18n-ok
                Text(Tr.t("ft8.tx_offset", "hz" to txHz), fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
                CompactChip("+", onClick = { setHz(txHz + 50) }, enabled = !tx.arming)                     // i18n-ok
            }
            androidx.compose.material3.Button(onClick = { RigHub.ft8Arm(txHz) }, enabled = f.on && !tx.arming && tx.otherOwner.isEmpty(),
                modifier = Modifier.fillMaxWidth()) { Text(Tr.t("ft8.tx_arm"), fontWeight = FontWeight.Bold) }
            if (tx.arming) Text(Tr.t("ft8.tx_arming"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        } else {
            if (tx.sending.isNotEmpty()) {
                Text(Tr.t("ft8.tx_sending", "message" to tx.sending), color = Color.White, fontWeight = FontWeight.Bold,
                    modifier = Modifier.fillMaxWidth().background(Page.TX, RoundedCornerShape(6.dp)).padding(horizontal = 8.dp, vertical = 4.dp))
            } else {
                Text(Tr.t("ft8.tx_armed"), style = MaterialTheme.typography.bodySmall, color = Page.SUCCES)
            }
            val qso = tx.qso
            if (qso != null) {
                // QSO enchaîné par la station (lot W3b) : étapes montrées ; seuls STOP et « Arrêter après ce créneau »
                Column(Modifier.fillMaxWidth().border(1.dp, Page.MESURE, RoundedCornerShape(6.dp)).padding(8.dp),
                       verticalArrangement = Arrangement.spacedBy(2.dp)) {
                    Text(qso.title, fontWeight = FontWeight.Bold)
                    if (qso.reports.isNotEmpty()) Text(qso.reports, style = MaterialTheme.typography.bodySmall)
                    if (qso.next.isNotEmpty()) Text(qso.next, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
                    Text(qso.counts, style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                    if (qso.others.isNotEmpty()) Text(qso.others, style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                }
            } else {
            if (tx.next.isNotEmpty()) Text(Tr.t("ft8.tx_next", "parity" to Tr.t("ft8.tx_parity_" + (tx.nextParity ?: 0)), "message" to tx.next),
                fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                for (p in 0..1) CompactChip(Tr.t("ft8.tx_parity_$p"), onClick = { parity = p }, selected = parity == p)
                CompactChip(Tr.t("ft8.tx_cq"), onClick = { send(Ft8Msgs.cq(tx.callsign, tx.locator), parity) })
                if (tx.qsoOffered) CompactChip(Tr.t("ft8.qso_cq_button"), onClick = { RigHub.ft8QsoCq(parity); onSent() })
            }
            if (tx.qsoOffered) selected?.let { r -> Ft8Msgs.qsoWith(r, tx.callsign, tx.locator)?.let { call ->
                androidx.compose.material3.Button(onClick = { RigHub.ft8QsoReply(r); onSent() }, modifier = Modifier.fillMaxWidth()) {
                    Text(Tr.t("ft8.qso_reply_button", "call" to call), fontWeight = FontWeight.Bold, maxLines = 1)
                }
            } }
            selected?.let { r -> Ft8Msgs.reply(r, tx.callsign, tx.locator)?.let { reply ->
                androidx.compose.material3.Button(onClick = { send(reply, Ft8Msgs.replyParity(r)) }, modifier = Modifier.fillMaxWidth()) {
                    Text(Tr.t("ft8.tx_reply", "message" to reply), fontFamily = FontFamily.Monospace, maxLines = 1)
                }
            } }
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                OutlinedTextField(text, { text = it.uppercase().take(40) }, singleLine = true, label = { Text(Tr.t("ft8.tx_free")) },
                    isError = text.isNotBlank() && !Ft8Msgs.sendable(text, tx.callsign), modifier = Modifier.weight(1f))
                LightButton(onClick = { send(text, parity); text = "" }, enabled = Ft8Msgs.sendable(text, tx.callsign)) { Text(Tr.t("ft8.tx_send")) }
            }
            if (text.isNotBlank() && !Ft8Msgs.sendable(text, tx.callsign))
                Text(Tr.t("ft8.tx_bad_message"), style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
            Text(Tr.t("ft8.tx_hint"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
            if (tx.qsoOffered) Text(Tr.t("ft8.qso_hint"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
            }
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                if (tx.stopAfter) Text(Tr.t("ft8.tx_stopping"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2, modifier = Modifier.weight(1f))
                else LightButton(onClick = { RigHub.ft8StopAfter() }) { Text(Tr.t("ft8.tx_stop_after")) }
                // STOP toujours visible pendant l'armement : émission en cours coupée net, désarmé (ft8_stop)
                Box(Modifier.weight(1f).height(48.dp).background(Page.TX_FOND, RoundedCornerShape(12.dp))
                    .border(1.dp, Page.TX, RoundedCornerShape(12.dp)).clickable { RigHub.ft8Stop() }, contentAlignment = Alignment.Center) {
                    Text(Tr.t("ft8.tx_stop"), color = Page.TX, fontSize = 18.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 2.sp)
                }
            }
        }
        if (tx.qsoEnd.isNotEmpty()) Text(tx.qsoEnd, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.bodySmall,
                                         color = if (tx.qsoEndBad) Page.ALERTE else Page.SUCCES)
        if (tx.qsoRecord.isNotEmpty()) Text(tx.qsoRecord, fontFamily = FontFamily.Monospace, style = MaterialTheme.typography.bodySmall)
        if (tx.notice.isNotEmpty()) Text(tx.notice, style = MaterialTheme.typography.bodySmall, color = if (tx.noticeBad) Page.ALERTE else Page.TEXTE_2)
        for (e in tx.events.take(5)) Text(e.text, style = MaterialTheme.typography.bodySmall, fontFamily = FontFamily.Monospace,
                                          color = if (e.bad) Page.ALERTE else Page.TEXTE_2, maxLines = 2)
    }
}

@Composable
private fun Ft8Line(r: Ft8Row, chosen: Boolean = false, onClick: (() -> Unit)? = null) {
    val color = when {
        r.toMe -> Page.TX
        r.cq -> Page.SUCCES
        else -> Page.TEXTE
    }
    val base = Modifier.fillMaxWidth().background(if (r.toMe) Page.TX_FOND else Color.Transparent, RoundedCornerShape(4.dp))
        .let { if (chosen) it.border(1.dp, Page.MESURE, RoundedCornerShape(4.dp)) else it }
        .let { if (onClick != null) it.clickable(onClick = onClick) else it }
    Column(base.padding(horizontal = 4.dp, vertical = 1.dp)) {
        Text(Ft8s.rowText(r), fontFamily = FontFamily.Monospace, fontSize = 13.sp, color = color,
             fontWeight = if (r.toMe) FontWeight.Bold else null, maxLines = 1)
        val where = Ft8s.whereText(r)
        if (where.isNotEmpty()) Text(where, fontSize = 11.sp, color = if (Ft8s.isNew(r)) Page.MESURE else Page.TEXTE_2, maxLines = 1,
                                     fontWeight = if (Ft8s.isNew(r)) FontWeight.Bold else null)
    }
}

private fun clockColor(level: Ft8ClockLevel): Color = when (level) {
    Ft8ClockLevel.OK -> Page.SUCCES
    Ft8ClockLevel.WARN -> Page.ALERTE
    Ft8ClockLevel.BAD -> Page.TX
    Ft8ClockLevel.UNKNOWN -> Page.TEXTE_2
}
