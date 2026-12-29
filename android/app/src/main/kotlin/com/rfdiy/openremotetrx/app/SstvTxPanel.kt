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
import androidx.compose.material3.OutlinedTextField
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
import androidx.compose.foundation.gestures.detectTransformGestures
import androidx.compose.foundation.layout.aspectRatio
import androidx.compose.foundation.layout.widthIn
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.ui.draw.clipToBounds
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import com.rfdiy.openremotetrx.logic.SstvCrop
import com.rfdiy.openremotetrx.logic.SstvCrops
import com.rfdiy.openremotetrx.logic.SstvTemplate
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.logic.SstvTxMode
import com.rfdiy.openremotetrx.logic.SstvTxState
import com.rfdiy.openremotetrx.logic.SstvZone
import com.rfdiy.openremotetrx.logic.SstvZones
import com.rfdiy.openremotetrx.logic.Tr
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import java.io.ByteArrayOutputStream
import kotlin.math.roundToInt

/** Plus grand côté décodé d'une photo : assez pour agrandir ×4 une image de 320 pixels, sans 50 Mpx en mémoire. */
private const val PHOTO_MAX = 1600

/** Photo du téléphone décodée (réduite à PHOTO_MAX), orientation de l'appareil photo appliquée ; null si illisible. */
internal fun sstvLoad(context: Context, uri: Uri): Bitmap? = runCatching {
    ImageDecoder.decodeBitmap(ImageDecoder.createSource(context.contentResolver, uri)) { decoder, info, _ ->
        decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE
        val big = maxOf(info.size.width, info.size.height)
        if (big > PHOTO_MAX) {
            val k = PHOTO_MAX.toFloat() / big
            decoder.setTargetSize((info.size.width * k).toInt().coerceAtLeast(1), (info.size.height * k).toInt().coerceAtLeast(1))
        }
    }
}.getOrNull()

/**
 * Calque posé sur la photo (lots SS4, SS5) : gabarit [template] (PNG avec transparence) à la taille du mode, ses zones
 * de texte dessinées dessus avec les [values] du moment, selon les règles de SstvZones (les mêmes que la page) ;
 * null sans gabarit.
 */
internal fun sstvOverlay(template: ByteArray?, zones: List<SstvZone>, values: Map<String, String>, width: Int, height: Int): Bitmap? = runCatching {
    val t = template?.let { BitmapFactory.decodeByteArray(it, 0, it.size) } ?: return null
    val out = Bitmap.createBitmap(width, height, Bitmap.Config.ARGB_8888)
    val canvas = android.graphics.Canvas(out)
    canvas.drawBitmap(t, android.graphics.Rect(0, 0, t.width, t.height), android.graphics.Rect(0, 0, width, height),
                      android.graphics.Paint(android.graphics.Paint.FILTER_BITMAP_FLAG))
    for (z in zones) {
        val text = SstvZones.fill(z.text, values)
        if (text.isEmpty()) continue
        val paint = android.graphics.Paint(android.graphics.Paint.ANTI_ALIAS_FLAG).apply {
            typeface = if (z.bold) android.graphics.Typeface.DEFAULT_BOLD else android.graphics.Typeface.DEFAULT
            textAlign = when (z.align) { "left" -> android.graphics.Paint.Align.LEFT; "right" -> android.graphics.Paint.Align.RIGHT
                                         else -> android.graphics.Paint.Align.CENTER }
        }
        val size = SstvZones.fitSize(z, text) { str, px -> paint.textSize = px.toFloat(); paint.measureText(str) }
        paint.textSize = size.toFloat()
        val (x, mid) = SstvZones.anchor(z)
        val y = mid - (paint.descent() + paint.ascent()) / 2f          // texte centré sur le milieu de la zone
        if (z.outline) {
            val stroke = android.graphics.Paint(paint).apply {
                style = android.graphics.Paint.Style.STROKE; strokeWidth = SstvZones.outlineWidth(size)
                strokeJoin = android.graphics.Paint.Join.ROUND; color = android.graphics.Color.BLACK
            }
            canvas.drawText(text, x, y, stroke)
        }
        paint.style = android.graphics.Paint.Style.FILL
        paint.color = z.color
        canvas.drawText(text, x, y, paint)
    }
    out
}.getOrNull()

/**
 * Image à émettre (cahier § 7) : zone [crop] de la photo réduite à la taille EXACTE du mode, calque [overlay]
 * (gabarit et ses textes, même taille) posé par-dessus, en PNG (seul format accepté par la station) ; null en cas
 * d'échec.
 */
internal fun sstvCompose(photo: Bitmap, crop: IntArray, mode: SstvTxMode, overlay: Bitmap?): ByteArray? = runCatching {
    val out = Bitmap.createBitmap(mode.width, mode.height, Bitmap.Config.ARGB_8888)
    val canvas = android.graphics.Canvas(out)
    val paint = android.graphics.Paint(android.graphics.Paint.FILTER_BITMAP_FLAG)
    canvas.drawBitmap(photo, android.graphics.Rect(crop[0], crop[1], crop[0] + crop[2], crop[1] + crop[3]),
                      android.graphics.Rect(0, 0, mode.width, mode.height), paint)
    overlay?.let { t ->
        canvas.drawBitmap(t, android.graphics.Rect(0, 0, t.width, t.height), android.graphics.Rect(0, 0, mode.width, mode.height), paint)
    }
    ByteArrayOutputStream().use { o -> out.compress(Bitmap.CompressFormat.PNG, 100, o); o.toByteArray() }
}.getOrNull()

/** Fichier de l'appareil photo (cache « sstv/ », partagé par FileProvider le temps de la prise de vue). */
private fun cameraUri(context: Context): Uri {
    val dir = java.io.File(context.cacheDir, "sstv").apply { mkdirs() }
    return androidx.core.content.FileProvider.getUriForFile(context, context.packageName + ".files", java.io.File(dir, "photo.jpg"))
}

/**
 * Éditeur de cadrage (cahier § 7.3) : la photo au format du mode, glisser pour déplacer, pincer pour agrandir ; le
 * gabarit choisi est dessiné par-dessus, tel qu'il sera émis.
 */
@Composable
private fun CropEditor(photo: Bitmap, mode: SstvTxMode, crop: SstvCrop, overlay: Bitmap?, onCrop: (SstvCrop) -> Unit) {
    val img = remember(photo) { photo.asImageBitmap() }
    val tpl = remember(overlay) { overlay?.asImageBitmap() }
    val current by rememberUpdatedState(crop)
    val r = SstvCrops.rect(photo.width, photo.height, mode.width, mode.height, crop)
    androidx.compose.foundation.Canvas(
        Modifier.fillMaxWidth().widthIn(max = 640.dp).aspectRatio(mode.width.toFloat() / mode.height)
            .clipToBounds().border(1.dp, Page.MESURE)
            .pointerInput(photo, mode.name) {
                detectTransformGestures { _, pan, zoom, _ ->
                    onCrop(SstvCrops.gesture(photo.width, photo.height, mode.width, mode.height, current,
                                             pan.x, pan.y, zoom, size.width.toFloat()))
                }
            }) {
        val dst = IntSize(size.width.toInt(), size.height.toInt())
        drawImage(img, srcOffset = IntOffset(r[0], r[1]), srcSize = IntSize(r[2], r[3]), dstSize = dst,
                  filterQuality = FilterQuality.Medium)
        if (tpl != null) drawImage(tpl, dstSize = dst, filterQuality = FilterQuality.None)
    }
}

/**
 * Cadre « Émission SSTV » de l'onglet SSTV (lots SS2b, SS4 ; docs/sstv-cahier-des-charges.md § 6, § 7, § 17, § 20).
 * Fenêtre du TOT réservé une fois au passage en mode SSTV ; mode choisi AVANT la photo (il fixe le cadre) ; photo de
 * la galerie ou de l'appareil photo, cadrée au doigt ; gabarit de la station posé par-dessus ; aperçu à la taille
 * réelle ; « Émettre l'image » = une prise d'émission vérifiée par la station ; progression et STOP pendant
 * l'image. Écran tactile seulement (pas d'Android Auto ni de mode conduite).
 */
@Composable
internal fun RigScope.SstvTxPanel(tx: SstvTxState, templates: List<SstvTemplate>, templatePngs: Map<String, ByteArray>) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    var modeName by rememberSaveable { mutableStateOf("") }
    var photo by remember { mutableStateOf<Bitmap?>(null) }
    var crop by remember { mutableStateOf(SstvCrop()) }
    var tplId by rememberSaveable { mutableStateOf("") }
    var reading by remember { mutableStateOf(false) }
    var readFailed by remember { mutableStateOf(false) }
    var composing by remember { mutableStateOf(false) }
    val mode = tx.modes.firstOrNull { it.name == modeName } ?: tx.modes.firstOrNull()
    val fitting = if (mode == null) emptyList() else templates.filter { it.width == mode.width && it.height == mode.height }
    val template = fitting.firstOrNull { it.id == tplId }
    val templatePng = template?.let { templatePngs[it.id] }
    LaunchedEffect(Unit) { RigHub.sstvTemplates() }
    // Zones de texte (lot SS5) : correspondant pris dans le dernier QSO du journal (modifiable), report 595 par défaut
    val lastCall = rig.journal?.recent?.firstOrNull()?.call.orEmpty()
    var toCall by rememberSaveable(lastCall) { mutableStateOf(lastCall) }
    var rst by rememberSaveable { mutableStateOf("595") }
    val zones = template?.zones.orEmpty()
    val minute = System.currentTimeMillis() / 60_000
    val values = SstvZones.values(tx.callsign, toCall, rst, radio?.frequencyHz, mode?.label.orEmpty(), tx.locator, minute * 60_000)
    val overlay = remember(templatePng, zones, values, mode?.name) {
        if (mode == null) null else sstvOverlay(templatePng, zones, values, mode.width, mode.height)
    }

    fun load(uri: Uri) {
        reading = true; readFailed = false
        scope.launch {
            val bmp = withContext(Dispatchers.Default) { sstvLoad(context, uri) }
            reading = false
            if (bmp == null) readFailed = true else { photo = bmp; crop = SstvCrop() }
        }
    }
    val pick = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri -> if (uri != null) load(uri) }
    var shot by remember { mutableStateOf<Uri?>(null) }
    val camera = rememberLauncherForActivityResult(ActivityResultContracts.TakePicture()) { ok -> if (ok) shot?.let { load(it) } }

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
        val busy = reading || composing || tx.uploadPct != null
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
                    selected = m.name == mode?.name, enabled = !busy, onClick = { modeName = m.name })
            }
            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                LightButton(onClick = { pick.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly)) },
                            enabled = connected && mode != null && !busy) { Text(Tr.t("sstvtab.tx_pick")) }
                LightButton(onClick = { runCatching { cameraUri(context) }.getOrNull()?.let { shot = it; camera.launch(it) } },
                            enabled = connected && mode != null && !busy) { Text(Tr.t("sstvtab.tx_camera")) }
            }
            val p = photo
            if (p != null && mode != null) {
                CropEditor(p, mode, crop, overlay) { crop = it }
                Text(Tr.t("sstvtab.tx_crop_hint"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                Text(Tr.t("sstvtab.tx_template"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(5.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                    CompactChip(Tr.t("sstvtab.tx_no_template"), selected = template == null, enabled = !busy, onClick = { tplId = "" })
                    for (t in fitting) CompactChip(t.name.ifEmpty { t.id }, selected = t.id == template?.id, enabled = !busy,
                        onClick = { tplId = t.id; if (templatePngs[t.id] == null) RigHub.sstvTemplateFetch(t) })
                }
                if (template != null && templatePng == null)
                    Text(Tr.t("sstvtab.tx_template_loading"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                if (fitting.isEmpty()) Text(Tr.t("sstvtab.tx_template_none", "width" to mode.width, "height" to mode.height),
                                            style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                if (zones.isNotEmpty()) {
                    Text(Tr.t("sstvtab.tx_zones"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalArrangement = Arrangement.spacedBy(5.dp)) {
                        if (SstvZones.uses(zones, "TO")) OutlinedTextField(toCall, { v -> toCall = v.uppercase().filter { it.isLetterOrDigit() || it == '/' }.take(16) },
                            label = { Text(Tr.t("sstvtab.tx_to")) }, singleLine = true, enabled = !busy, modifier = Modifier.width(160.dp))
                        if (SstvZones.uses(zones, "RST")) OutlinedTextField(rst, { v -> rst = v.filter { it.isLetterOrDigit() || it == '+' || it == '-' }.take(8) },
                            label = { Text(Tr.t("sstvtab.tx_rst")) }, singleLine = true, enabled = !busy, modifier = Modifier.width(110.dp))
                    }
                    if (SstvZones.uses(zones, "CALL") && tx.callsign.isEmpty())
                        Text(Tr.t("sstvtab.tx_no_call"), style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
                }
                LightButton(onClick = {
                    composing = true
                    val r = SstvCrops.rect(p.width, p.height, mode.width, mode.height, crop)
                    scope.launch {
                        val png = withContext(Dispatchers.Default) { sstvCompose(p, r, mode, overlay) }
                        composing = false
                        if (png == null) readFailed = true else RigHub.sstvTxPrepare(mode, png)
                    }
                }, enabled = connected && !busy && (template == null || templatePng != null)) { Text(Tr.t("sstvtab.tx_use")) }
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
