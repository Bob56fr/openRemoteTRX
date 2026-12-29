// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.BitmapFactory
import android.graphics.ImageDecoder
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.logic.SstvTxMode
import com.rfdiy.openremotetrx.logic.SstvTxState
import com.rfdiy.openremotetrx.logic.SstvTxs
import com.rfdiy.openremotetrx.logic.Tr
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import kotlin.math.roundToInt

/** Plus grand côté décodé d'une photo avant recadrage : assez pour 320 pixels, sans charger 50 Mpx en mémoire. */
private const val PHOTO_MAX = 1280

/**
 * Photo du téléphone recadrée AU CENTRE au format du mode, réduite à sa taille exacte (320 × 256 ou 320 × 240), en
 * PNG (seul format accepté par la station). null si la photo est illisible.
 */
internal fun sstvFit(context: Context, uri: Uri, mode: SstvTxMode): ByteArray? = runCatching {
    val src = ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { decoder, info, _ ->
        decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
        val big = maxOf(info.size.width, info.size.height)
        if (big > PHOTO_MAX) {
            val k = PHOTO_MAX.toFloat() / big
            decoder.setTargetSize((info.size.width * k).toInt().coerceAtLeast(1), (info.size.height * k).toInt().coerceAtLeast(1))
        }
    }
    val r = SstvTxs.centerCrop(src.width, src.height, mode.width, mode.height)
    val cropped = Bitmap.createBitmap(src, r[0], r[1], r[2], r[3])
    val scaled = Bitmap.createScaledBitmap(cropped, mode.width, mode.height, true)
    val rgb = if (scaled.config == Bitmap.Config.ARGB_8888) scaled else scaled.copy(Bitmap.Config.ARGB_8888, false)
    ByteArrayOutputStream().use { out -> rgb.compress(Bitmap.CompressFormat.PNG, 100, out); out.toByteArray() }
}.getOrNull()

/**
 * Cadre « Émission SSTV » de l'onglet SSTV (lot SS2b ; docs/sstv-cahier-des-charges.md § 6, § 7, § 17). Fenêtre du
 * TOT réservé une fois au passage en mode SSTV ; mode choisi AVANT la photo (il fixe le cadre) ; photo de la galerie
 * recadrée au centre ; aperçu à la taille réelle ; « Émettre l'image » = une prise d'émission vérifiée par la
 * station ; progression et STOP pendant l'image. Écran tactile seulement (pas d'Android Auto ni de mode conduite).
 */
@Composable
internal fun RigScope.SstvTxPanel(tx: SstvTxState) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var modeName by rememberSaveable { mutableStateOf("") }
    var photo by remember { mutableStateOf<Uri?>(null) }
    var reading by remember { mutableStateOf(false) }
    var readFailed by remember { mutableStateOf(false) }
    val mode = tx.modes.firstOrNull { it.name == modeName } ?: tx.modes.firstOrNull()

    fun fit(uri: Uri, m: SstvTxMode) {
        reading = true; readFailed = false
        scope.launch {
            val png = withContext(Dispatchers.Default) { sstvFit(context, uri, m) }
            reading = false
            if (png == null) readFailed = true else RigHub.sstvTxPrepare(m, png)
        }
    }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri != null && mode != null) { photo = uri; fit(uri, mode) }
    }

    if (tx.askAck) AlertDialog(
        onDismissRequest = { RigHub.sstvTxDecline() },
        title = { Text(Tr.t("sstvtab.tx_ack_title")) },
        text = { Text(tx.ackText) },
        confirmButton = { TextButton(onClick = { RigHub.sstvTxAck() }) { Text(Tr.t("sstvtab.tx_ack_yes")) } },
        dismissButton = { TextButton(onClick = { RigHub.sstvTxDecline() }) { Text(Tr.t("sstvtab.tx_ack_no")) } },
    )

    Panel {
        Text(Tr.t("sstvtab.tx_title"), style = MaterialTheme.typography.titleMedium, fontWeight = FontWeight.Bold)
        if (tx.otherOwner.isNotEmpty()) Text(Tr.t("sstvtab.tx_other", "owner" to tx.otherOwner),
                                             style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
        if (tx.sending || tx.starting) {
            Text(if (tx.sending) Tr.t("sstvtab.tx_sending", "mode" to tx.sendingLabel, "left" to tx.leftS.roundToInt())
                 else Tr.t("sstvtab.tx_starting"),
                 color = Color.White, fontWeight = FontWeight.Bold,
                 modifier = Modifier.fillMaxWidth().background(Page.TX, RoundedCornerShape(6.dp)).padding(horizontal = 8.dp, vertical = 4.dp))
            if (tx.sending && tx.seconds > 0) LinearProgressIndicator(
                progress = { (tx.elapsedS / tx.seconds).toFloat().coerceIn(0f, 1f) }, modifier = Modifier.fillMaxWidth())
            // STOP toujours visible pendant l'image : son coupé net, retour en réception (sstv_stop)
            Box(Modifier.fillMaxWidth().height(52.dp).background(Page.TX_FOND, RoundedCornerShape(12.dp))
                .border(1.dp, Page.TX, RoundedCornerShape(12.dp)).clickable { RigHub.sstvTxStop() }, contentAlignment = Alignment.Center) {
                Text(Tr.t("sstvtab.tx_stop"), color = Page.TX, fontSize = 20.sp, fontWeight = FontWeight.ExtraBold, letterSpacing = 2.sp)
            }
        } else if (tx.modes.isEmpty()) {
            Text(Tr.t("sstvtab.tx_no_mode", "tot" to tx.userTotS, "ceiling" to tx.ceilingS),
                 style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
        } else {
            Text(Tr.t("sstvtab.tx_mode"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
            FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                for (m in tx.modes) CompactChip(Tr.t("sstvtab.tx_mode_chip", "mode" to m.label, "seconds" to m.seconds.roundToInt()),
                    selected = m.name == mode?.name, enabled = !reading && tx.uploadPct == null,
                    onClick = { modeName = m.name; photo?.let { fit(it, m) } })
            }
            LightButton(onClick = { pick.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                        enabled = connected && mode != null && !reading && tx.uploadPct == null) {
                Text(Tr.t(if (photo == null) "sstvtab.tx_pick" else "sstvtab.tx_pick_other"))
            }
        }
        if (tx.longModes.isNotEmpty() && !tx.sending && !tx.starting)
            CompactChip(Tr.t("sstvtab.tx_ack_again"), onClick = { RigHub.sstvTxAskAgain() })
        if (reading) Text(Tr.t("sstvtab.tx_reading"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        if (readFailed) Text(Tr.t("sstvtab.tx_read_failed"), style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)

        val png = tx.preview
        if (png != null && tx.previewMode == mode?.name) {
            val bmp = remember(png) { BitmapFactory.decodeByteArray(png, 0, png.size)?.asImageBitmap() }
            if (bmp != null) {
                // Aperçu à la taille RÉELLE (320 pixels) : un texte fin illisible ici le sera aussi chez le correspondant
                val w = with(LocalDensity.current) { bmp.width.toDp() }
                Image(bmp, contentDescription = Tr.t("sstvtab.tx_preview"), contentScale = ContentScale.Fit,
                      filterQuality = FilterQuality.None, modifier = Modifier.width(w))
            }
            tx.uploadPct?.let { pct ->
                Text(Tr.t("sstvtab.tx_uploading", "pct" to pct), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
            }
            if (!tx.sending && !tx.starting && mode != null) {
                androidx.compose.material3.Button(onClick = { RigHub.sstvTxSend(mode.name) },
                    enabled = connected && tx.ready == mode.name && tx.otherOwner.isEmpty(), modifier = Modifier.fillMaxWidth()) {
                    Text(Tr.t("sstvtab.tx_send", "mode" to mode.label, "seconds" to mode.seconds.roundToInt()), fontWeight = FontWeight.Bold)
                }
            }
        }
        if (tx.notice.isNotEmpty()) Text(tx.notice, style = MaterialTheme.typography.bodySmall,
                                         color = if (tx.noticeBad) Page.ALERTE else Page.SUCCES)
        if (tx.endText.isNotEmpty()) Text(tx.endText, fontWeight = FontWeight.Bold, style = MaterialTheme.typography.bodySmall,
                                          color = if (tx.endBad) Page.ALERTE else Page.SUCCES)
        Text(Tr.t("sstvtab.tx_hint"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        Text(Tr.t("sstvtab.tx_power"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        if (tx.ack) Text(Tr.t("sstvtab.tx_tot_reserved", "tot" to tx.userTotS, "ceiling" to tx.ceilingS),
                         style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
    }
}
