// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.Paint
import androidx.compose.foundation.Canvas
import androidx.compose.foundation.gestures.detectTapGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Slider
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.DisposableEffect
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.geometry.Offset
import androidx.compose.ui.geometry.Size
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.graphics.FilterQuality
import androidx.compose.ui.graphics.PathEffect
import androidx.compose.ui.graphics.asImageBitmap
import androidx.compose.ui.graphics.drawscope.Stroke
import androidx.compose.ui.graphics.nativeCanvas
import androidx.compose.ui.graphics.toArgb
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.unit.IntOffset
import androidx.compose.ui.unit.IntSize
import androidx.compose.ui.unit.dp
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.core.RigUi
import com.rfdiy.openremotetrx.logic.HfScope
import com.rfdiy.openremotetrx.logic.Palette
import com.rfdiy.openremotetrx.logic.SdrLine
import com.rfdiy.openremotetrx.logic.Sdrs
import com.rfdiy.openremotetrx.logic.Tr
import kotlin.math.roundToInt

private const val SDR_ROWS = 150                  // lignes d'historique

/** Historique du waterfall du SDR : un pixel par case ; remis à zéro quand la fenêtre (centre, largeur, cases) change. */
private class SdrBuffer {
    var bitmap: Bitmap? = null
    private var pixels = IntArray(0)
    private var width = 0
    private var key: Triple<Long, Long, Int>? = null
    var line = FloatArray(0)

    fun push(l: SdrLine, rangeDb: Int) {
        val k = Triple(l.centerHz, l.spanHz, l.size)
        if (k != key || bitmap == null) {
            key = k
            width = l.size
            pixels = IntArray(width * SDR_ROWS) { Palette.LUT[0] }
            bitmap = Bitmap.createBitmap(width, SDR_ROWS, Bitmap.Config.ARGB_8888)
            line = FloatArray(width)
        }
        val floor = Sdrs.floorDb(l)
        System.arraycopy(pixels, 0, pixels, width, width * (SDR_ROWS - 1))
        for (x in 0 until width) {
            val t = Sdrs.colorT(l.value(x), floor, rangeDb)
            line[x] = t
            pixels[x] = Palette.color(t)
        }
        bitmap!!.setPixels(pixels, 0, width, 0, 0, width, SDR_ROWS)
    }
}

/**
 * Waterfall du module SDR (lot S1c-1) : courbe, waterfall, graduations, fréquence ÉCOUTÉE (jaune), fréquence du poste
 * (rouge), canaux de fond (bandes, lot MC2d). Toucher = le SDR écoute cette fréquence (le centre suit si elle sort de
 * la fenêtre). « SDR -> TRX » envoie la fréquence écoutée au poste par la commande ordinaire de l'opérateur (refusée
 * pendant l'émission) ; aucun réglage du SDR n'agit sur le poste. Abonnement aux lignes tant que la vue est ouverte.
 * Son du SDR : lot S1c-2 (écoute, balance).
 */
@Composable
fun SdrScopeView(ui: RigUi, canSet: Boolean, onTune: (Long) -> Unit, onClose: () -> Unit) {
    DisposableEffect(Unit) {
        RigHub.watchSdr(true)
        onDispose { RigHub.watchSdr(false) }
    }
    val line by RigHub.sdrLine.collectAsStateWithLifecycle()
    val st = ui.rig.sdr
    val context = LocalContext.current
    val prefs = remember { context.getSharedPreferences("ui", Context.MODE_PRIVATE) }
    var range by remember { mutableIntStateOf(prefs.getInt("sdr_range", Sdrs.DEFAULT_RANGE_DB).takeIf { it in HfScope.RANGES_DB } ?: Sdrs.DEFAULT_RANGE_DB) }
    var balance by remember { mutableIntStateOf(prefs.getInt("sdr_balance", 0).coerceIn(-100, 100)) }
    LaunchedEffect(Unit) { RigHub.sdrBalance(balance) }
    var priority by remember { mutableStateOf(prefs.getBoolean("sdr_priority", false)) }   // priorité TRX (lot S1b-4)
    LaunchedEffect(Unit) { RigHub.sdrPriority(priority) }
    val buffer = remember { SdrBuffer() }
    var drawn by remember { mutableIntStateOf(0) }
    LaunchedEffect(line) { line?.let { buffer.push(it, range); drawn++ } }
    val rigHz = ui.rig.state?.rig?.frequencyHz
    val running = st?.state == "running"
    val labelPaint = remember { Paint().apply { color = android.graphics.Color.LTGRAY; isAntiAlias = true } }
    val curve = MaterialTheme.colorScheme.primary

    Column(verticalArrangement = Arrangement.spacedBy(4.dp)) {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text("SDR", style = MaterialTheme.typography.titleSmall)   // i18n-ok (nom)
            Text(Sdrs.listenText(st), style = MaterialTheme.typography.labelMedium)
            Spacer(Modifier.weight(1f))
            CompactChip(Tr.t("common.close"), onClick = onClose)
        }
        Box(Modifier.fillMaxWidth().height(230.dp)) {
            val l = line
            Canvas(
                Modifier.fillMaxWidth().fillMaxHeight().pointerInput(l?.centerHz, l?.spanHz, running) {
                    detectTapGestures { pos ->
                        val cur = line ?: return@detectTapGestures
                        if (!running) return@detectTapGestures
                        RigHub.sdrTune(Sdrs.frequencyAt(pos.x / size.width, cur), st?.centerHz, st?.fsHz)
                    }
                },
            ) {
                drawn.let { }                                   // redessin à chaque ligne
                val top = size.height * 0.35f
                drawRect(Color(Palette.LUT[0]))
                val bmp = buffer.bitmap
                if (l != null && bmp != null) {
                    drawImage(
                        bmp.asImageBitmap(), srcOffset = IntOffset.Zero, srcSize = IntSize(bmp.width, bmp.height),
                        dstOffset = IntOffset(0, top.toInt()), dstSize = IntSize(size.width.toInt(), (size.height - top).toInt()),
                        filterQuality = FilterQuality.Low,
                    )
                    val pts = buffer.line
                    if (pts.size > 1) {
                        val path = androidx.compose.ui.graphics.Path()
                        for (i in pts.indices) {
                            val x = i * size.width / (pts.size - 1)
                            val y = top - pts[i] * (top - 4f)
                            if (i == 0) path.moveTo(x, y) else path.lineTo(x, y)
                        }
                        drawPath(path, curve, style = Stroke(width = 2f))
                    }
                    // canaux de fond : bande pleine en service, en tirets en attente (lot MC2d)
                    for (m in Sdrs.channelMarks(st, l.centerHz, l.spanHz)) {
                        val x = m.left * size.width
                        val w = maxOf(m.width * size.width, 3f)
                        val color = if (m.active) Color(0xFF43A047) else Color(0xFF9E9E9E)
                        if (m.active) drawRect(color.copy(alpha = 0.18f), Offset(x, 0f), Size(w, size.height))
                        val dash = if (m.active) null else PathEffect.dashPathEffect(floatArrayOf(8f, 6f))
                        drawLine(color, Offset(x, 0f), Offset(x, size.height), strokeWidth = 1.5f, pathEffect = dash)
                        drawLine(color, Offset(x + w, 0f), Offset(x + w, size.height), strokeWidth = 1.5f, pathEffect = dash)
                        labelPaint.textSize = 11.dp.toPx()
                        labelPaint.color = color.toArgb()
                        drawContext.canvas.nativeCanvas.drawText(m.label, x + 3f, size.height - 6.dp.toPx(), labelPaint)
                        labelPaint.color = android.graphics.Color.LTGRAY
                    }
                    labelPaint.textSize = 11.dp.toPx()
                    for (tick in HfScope.ticks(l.lowHz, l.highHz, 6)) {
                        val x = tick.fraction * size.width
                        drawLine(Color(0x55FFFFFF), Offset(x, 0f), Offset(x, top), strokeWidth = 1f)
                        if (x + 3f + labelPaint.measureText(tick.label) <= size.width) {
                            drawContext.canvas.nativeCanvas.drawText(tick.label, x + 3f, 12.dp.toPx(), labelPaint)
                        }
                    }
                    HfScope.markerFraction(rigHz, l.lowHz, l.highHz)?.let { m ->      // fréquence du poste
                        drawLine(Color(0xFFE53935), Offset(m * size.width, 0f), Offset(m * size.width, size.height), strokeWidth = 2f)
                    }
                    HfScope.markerFraction(st?.dfreqHz, l.lowHz, l.highHz)?.let { m ->  // fréquence écoutée sur le SDR
                        drawLine(Color(0xFFFFD54F), Offset(m * size.width, 0f), Offset(m * size.width, size.height), strokeWidth = 2f)
                    }
                }
            }
            if (l == null) {
                Text(Sdrs.stateText(st), color = Color.White, style = MaterialTheme.typography.bodySmall,
                     modifier = Modifier.align(Alignment.Center).padding(16.dp))
            }
        }
        Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            CompactChip("SDR → TRX", onClick = { st?.dfreqHz?.let(onTune) }, enabled = canSet && st?.dfreqHz != null)   // i18n-ok
            CompactChip("TRX → SDR", onClick = { rigHz?.let { RigHub.sdrTune(it, st?.centerHz, st?.fsHz) } },   // i18n-ok
                        enabled = running && rigHz != null)
            CompactChip(st?.mode?.ifEmpty { "MODE" } ?: "MODE", onClick = { RigHub.sdrSet("mode", Sdrs.nextMode(st?.mode.orEmpty())) }, enabled = running)   // i18n-ok
            CompactChip("ZOOM −", onClick = { Sdrs.zoomStep(st?.zoom ?: 1, -1)?.let { RigHub.sdrSet("zoom", it) } }, enabled = running && (st?.zoom ?: 1) > 1)   // i18n-ok
            Text("×" + (st?.zoom ?: 1), style = MaterialTheme.typography.labelLarge, modifier = Modifier.align(Alignment.CenterVertically))   // i18n-ok
            CompactChip("ZOOM +", onClick = { Sdrs.zoomStep(st?.zoom ?: 1, 1)?.let { RigHub.sdrSet("zoom", it) } }, enabled = running && (st?.zoom ?: 1) < 64)   // i18n-ok
            CompactChip(HfScope.rangeLabel(range), onClick = { range = HfScope.nextRange(range); prefs.edit().putInt("sdr_range", range).apply() })
        }
        // Son du SDR (lot S1c-2) : écoute et balance TRX / SDR gardée sur le téléphone ; coupé par la station pendant
        // toute émission ; l'écoute continue quand cette vue est fermée (bouton de l'onglet Spectre).
        if (st?.audioOffered == true) {
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                CompactChip(Sdrs.listenLabel(st), selected = st.listening, onClick = { RigHub.sdrListen(!st.listening) })
                Text("TRX", style = MaterialTheme.typography.labelMedium)   // i18n-ok
                Slider(value = balance.toFloat(), onValueChange = { balance = it.roundToInt(); RigHub.sdrBalance(balance) },
                       onValueChangeFinished = { prefs.edit().putInt("sdr_balance", balance).apply() },
                       valueRange = -100f..100f, modifier = Modifier.weight(1f))
                Text("SDR", style = MaterialTheme.typography.labelMedium)   // i18n-ok
            }
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                CompactChip(Tr.t("sdr.prio_label"), selected = priority, onClick = {
                    priority = !priority
                    prefs.edit().putBoolean("sdr_priority", priority).apply()
                    RigHub.sdrPriority(priority)
                })
                val note = if (st.listening) Sdrs.priorityText(priority, ui.rig.state?.rig?.dcd) else ""
                if (note.isNotEmpty()) Text(note, style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2, modifier = Modifier.weight(1f))
            }
            Sdrs.audioNote(st).takeIf { it.isNotEmpty() }?.let { Text(it, style = MaterialTheme.typography.bodySmall, color = Page.ALERTE) }
        }
        Text(Sdrs.stateText(st), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
        Sdrs.channelsText(st).takeIf { it.isNotEmpty() }?.let { Text(it, style = MaterialTheme.typography.bodySmall) }
        st?.notice?.takeIf { it.isNotEmpty() }?.let {                 // refus d'un réglage, fermé par sa croix
            Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(it, style = MaterialTheme.typography.bodySmall, color = Page.ALERTE, modifier = Modifier.weight(1f))
                CompactChip("×", onClick = { RigHub.sdrClearNotice() })   // i18n-ok
            }
        }
        Text(Tr.t("sdrview.hint"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
    }
}
