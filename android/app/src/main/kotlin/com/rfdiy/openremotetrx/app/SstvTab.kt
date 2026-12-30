// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import android.graphics.Bitmap
import android.graphics.BitmapFactory
import androidx.compose.foundation.Image
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.widthIn
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.logic.SstvImage
import com.rfdiy.openremotetrx.logic.SstvState
import com.rfdiy.openremotetrx.logic.Sstvs
import com.rfdiy.openremotetrx.logic.Tr

/**
 * Onglet « SSTV » (lot SS1c ; docs/sstv-cahier-des-charges.md § 5.4). Mode SSTV choisi par le bouton SSTV de la
 * rangée des modes (lot W1c) : la STATION décode et pousse les lignes, l'image se dessine ici ; un mode de phonie
 * choisi = sortie (l'image en cours est finie
 * sur la station). Les images complètes reçues arrivent dans Photos (album « openRemoteTRX SSTV »), y compris celles
 * reçues pendant l'absence du téléphone. Galerie de la station : voir, ranger dans Photos, garder, effacer.
 * Émission (lot SS2b) : cadre « Émission SSTV » (SstvTxPanel.kt), si la station l'offre.
 */
@Composable
internal fun RigScope.SstvTab() {
    val s = rig.sstv ?: return
    LaunchedEffect(connected) { if (connected) RigHub.sstvRefresh() }

    DigitalCalPanel()                         // étalonnage de l'émission numérique (lot N2b)

    Panel {
        Text(Tr.t("sstv.title"), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        Text(stateText(s), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        val live = s.live
        if (live != null) {
            val bmp = remember(live, s.liveRev) {
                Bitmap.createBitmap(live.pixels, live.width, live.height, Bitmap.Config.ARGB_8888).asImageBitmap()
            }
            Image(bmp, contentDescription = Tr.t("sstvtab.live"), contentScale = ContentScale.FillWidth,
                filterQuality = FilterQuality.None, modifier = Modifier.fillMaxWidth().widthIn(max = 640.dp))
        }
        if (s.lastEnd.isNotEmpty()) Text(s.lastEnd, style = MaterialTheme.typography.bodyMedium)
        if (s.notice.isNotEmpty()) Text(s.notice, style = MaterialTheme.typography.bodySmall,
                                        color = if (s.noticeBad) Page.ALERTE else Page.SUCCES)
        Text(Tr.t("sstvtab.photos_note"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
    }

    s.tx?.let { SstvTxPanel(it, s.templates, s.templatePngs) }             // émission d'une image (lot SS2b), si la station l'offre

    s.shown?.let { (e, png) ->
        Panel {
            val bmp = remember(png) { BitmapFactory.decodeByteArray(png, 0, png.size)?.asImageBitmap() }
            if (bmp != null) Image(bmp, contentDescription = Sstvs.entryText(e), contentScale = ContentScale.FillWidth,
                                   filterQuality = FilterQuality.None, modifier = Modifier.fillMaxWidth())
            Text(Sstvs.entryText(e), style = MaterialTheme.typography.bodySmall)
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                LightButton(onClick = { RigHub.sstvSave(e) }, enabled = connected) { Text(Tr.t("sstvtab.to_photos")) }
                LightButton(onClick = { RigHub.sstvClose() }) { Text(Tr.t("sstvtab.close")) }
            }
        }
    }

    Panel {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(Tr.t("sstvtab.gallery") + "  " + Tr.t("sstv.count", "count" to s.images.size, "max" to s.max),   // i18n-ok
                 style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            LightButton(onClick = { RigHub.sstvRefresh() }, enabled = connected) { Text(Tr.t("sstvtab.refresh")) }
        }
        if (s.images.isEmpty()) Text(Tr.t("sstv.empty"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        var armed by remember { mutableStateOf<String?>(null) }
        for (e in s.images) GalleryRow(e, connected, s.busy == e.id, armed == e.id) { armed = it }
    }
}

private fun stateText(s: SstvState): String = when {
    !s.viewing -> Tr.t("sstvtab.connecting")
    s.noSource -> Tr.t("sstv.state_none")
    else -> (if (s.watch) Tr.t("sstv.state_watch") else Tr.t("sstvtab.listening")) +
        (if (s.active.isNotEmpty()) " " + Tr.t("sstv.state_active", "list" to s.active.joinToString(", ") { Sstvs.activeText(it) }) else "") +   // i18n-ok
        (if (s.waiting.isNotEmpty()) " " + Tr.t("sstv.state_waiting", "sources" to s.waiting.joinToString(", ") { Sstvs.waitText(it) }) else "")   // i18n-ok
}

@Composable
private fun GalleryRow(e: SstvImage, connected: Boolean, busy: Boolean, armed: Boolean, arm: (String?) -> Unit) {
    Text(Sstvs.entryText(e) + (if (busy) " …" else ""), style = MaterialTheme.typography.bodyMedium,   // i18n-ok
         fontWeight = if (e.keep) FontWeight.Bold else FontWeight.Normal)
    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(4.dp)) {
        LightButton(onClick = { RigHub.sstvOpen(e) }, enabled = connected) { Text(Tr.t("sstv.view")) }
        LightButton(onClick = { RigHub.sstvSave(e) }, enabled = connected) { Text(Tr.t("sstvtab.photos")) }
        LightButton(onClick = { RigHub.sstvKeep(e) }, enabled = connected) { Text(Tr.t(if (e.keep) "sstv.unkeep" else "sstv.keep")) }
        LightButton(onClick = { if (armed) { arm(null); RigHub.sstvDelete(e) } else arm(e.id) }, enabled = connected) {
            Text(Tr.t(if (armed) "sstv.delete_confirm" else "sstv.delete"), color = if (armed) Page.ALERTE else Page.TEXTE)
        }
    }
}
