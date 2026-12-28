// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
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
import com.rfdiy.openremotetrx.logic.Ft8ClockLevel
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
 * cours et les messages des derniers créneaux. Réception seule (émission : lot W2) ; lecture seule pour un visiteur.
 */
@Composable
internal fun RigScope.Ft8Tab() {
    val f = rig.ft8 ?: return
    var now by remember { mutableLongStateOf(System.currentTimeMillis()) }
    LaunchedEffect(Unit) { while (true) { now = System.currentTimeMillis(); delay(250) } }
    var filter by rememberSaveable { mutableStateOf(Ft8Filter.ALL) }
    var waterfall by remember { mutableStateOf(prefs.getBoolean("ft8_wf", false)) }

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
        Text(Tr.t("ft8.rx_only"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
    }

    if (waterfall) Panel { AudioWaterfallView(onClose = { waterfall = false; prefs.edit().putBoolean("ft8_wf", false).apply() }, plotHeight = 140.dp) }

    Panel {
        FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
            for (choice in Ft8Filter.entries) CompactChip(Tr.t(choice.key), onClick = { filter = choice }, selected = filter == choice)
            if (!waterfall) CompactChip(Tr.t("ft8.waterfall"), onClick = { waterfall = true; prefs.edit().putBoolean("ft8_wf", true).apply() })
        }
        val rows = Ft8s.filter(f.rows, filter)
        if (rows.isEmpty()) {
            Text(Tr.t(if (f.rows.isEmpty()) "ft8.empty" else "ft8.empty_filter"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        }
        Column(verticalArrangement = Arrangement.spacedBy(2.dp)) {
            var last = -1L
            for (r in rows.take(SHOWN_MAX)) {
                if (last != -1L && r.startMs != last) androidx.compose.material3.HorizontalDivider(color = Page.LIGNE)
                last = r.startMs
                Ft8Line(r)
            }
        }
    }
}

@Composable
private fun Ft8Line(r: Ft8Row) {
    val color = when {
        r.toMe -> Page.TX
        r.cq -> Page.SUCCES
        else -> Page.TEXTE
    }
    Column(Modifier.fillMaxWidth().background(if (r.toMe) Page.TX_FOND else Color.Transparent, RoundedCornerShape(4.dp))
        .padding(horizontal = 4.dp, vertical = 1.dp)) {
        Text(Ft8s.rowText(r), fontFamily = FontFamily.Monospace, fontSize = 13.sp, color = color,
             fontWeight = if (r.toMe) FontWeight.Bold else null, maxLines = 1)
        val where = Ft8s.whereText(r)
        if (where.isNotEmpty()) Text(where, fontSize = 11.sp, color = Page.TEXTE_2, maxLines = 1)
    }
}

private fun clockColor(level: Ft8ClockLevel): Color = when (level) {
    Ft8ClockLevel.OK -> Page.SUCCES
    Ft8ClockLevel.WARN -> Page.ALERTE
    Ft8ClockLevel.BAD -> Page.TX
    Ft8ClockLevel.UNKNOWN -> Page.TEXTE_2
}
