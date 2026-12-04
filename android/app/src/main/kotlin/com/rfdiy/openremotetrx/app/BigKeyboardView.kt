// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import android.content.Context
import android.content.res.Configuration
import android.view.HapticFeedbackConstants
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.gestures.detectDragGestures
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberUpdatedState
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.runtime.MutableFloatState
import androidx.compose.runtime.mutableFloatStateOf
import androidx.compose.runtime.staticCompositionLocalOf
import androidx.compose.ui.input.pointer.pointerInput
import androidx.compose.ui.layout.onGloballyPositioned
import androidx.compose.ui.layout.positionInRoot
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalDensity
import androidx.compose.ui.platform.LocalView
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.rfdiy.openremotetrx.logic.BigKeyboards
import com.rfdiy.openremotetrx.logic.Journals
import com.rfdiy.openremotetrx.logic.KeyHint
import com.rfdiy.openremotetrx.logic.KeyLayout
import com.rfdiy.openremotetrx.logic.Tr
import kotlin.math.abs

/** Réglages du grand clavier (Réglages > Journal de trafic), mémorisés sur l'appareil. */
internal object BigKeyboardPrefs {
    const val ON = "journal_big_kbd"
    const val LAYOUT = "journal_kbd_layout"
    const val LEFT = "journal_kbd_left"

    fun prefs(context: Context) = context.getSharedPreferences("ui", Context.MODE_PRIVATE)

    /**
     * Grand clavier proposé : réglage en service ET pas de clavier physique branché (cahier § 13 : avec un clavier
     * physique, le grand clavier n'est pas proposé).
     */
    fun active(context: Context, config: Configuration): Boolean =
        prefs(context).getBoolean(ON, true) &&
            !(config.keyboard == Configuration.KEYBOARD_QWERTY && config.hardKeyboardHidden == Configuration.HARDKEYBOARDHIDDEN_NO)
}

/**
 * Bas de la zone visible de l'onglet (en pixels, repère de la racine), au-dessus du bandeau PTT / STOP / onglets :
 * le grand clavier y ajuste la hauteur de ses touches pour tenir en entier (essai de l'utilisateur, 2026-12-04).
 */
internal val LocalViewportBottom = staticCompositionLocalOf<MutableFloatState> { mutableFloatStateOf(Float.NaN) }

/** Suggestion en gros bouton : indicatif et d'où il vient (cluster sur la fréquence, journal). */
internal data class KeySuggestion(val call: String, val cluster: Boolean)

/**
 * Grand clavier plein largeur (lot J3, cahier § 6, maquette 2 sans mots phonétiques) : valeur en très grand, pays,
 * suggestions, touches probables mises en avant (jamais bloquées, sauf le masque du locator), suffixes en un appui.
 * Glisser vers le bas : fermer ; vers la gauche : effacer. Pris dans l'onglet Log : le bandeau PTT reste accessible.
 */
@Composable
internal fun BigKeyboard(
    value: String, activity: String, special: Boolean, locator: Boolean, country: String?,
    suggestions: List<KeySuggestion>, clusterLine: String?,
    onChange: (String) -> Unit, onClose: () -> Unit,
) {
    val context = LocalView.current.context
    val view = LocalView.current
    val config = LocalConfiguration.current
    val landscape = config.orientation == Configuration.ORIENTATION_LANDSCAPE
    val prefs = remember { BigKeyboardPrefs.prefs(context) }
    val layout = KeyLayout.of(prefs.getString(BigKeyboardPrefs.LAYOUT, null))
    val left = prefs.getBoolean(BigKeyboardPrefs.LEFT, false)
    val rows = remember(layout, landscape, left, activity, locator) {
        BigKeyboards.rows(layout, landscape, left, cb = activity == Journals.CB && !locator)
    }
    val cur by rememberUpdatedState(value)
    val change by rememberUpdatedState(onChange)
    val close by rememberUpdatedState(onClose)
    val density = LocalDensity.current
    val swipe = with(density) { 90.dp.toPx() }
    val bottomPx = LocalViewportBottom.current.floatValue
    var topPx by remember { mutableFloatStateOf(Float.NaN) }
    val showSug = !locator && suggestions.isNotEmpty()
    val showCluster = !locator && clusterLine != null
    val showSuffix = !locator && activity == Journals.RA
    // Hauteur des touches : la place entre le haut du clavier et le bas de la zone visible, partagée entre les rangées
    // (bornée à 30..56 dp) ; sans mesure, la taille d'origine.
    val keyH = run {
        val default = if (landscape) 44f else if (rows[0].size <= 5) 56f else 52f
        if (bottomPx.isNaN() || topPx.isNaN()) return@run default
        val avail = with(density) { (bottomPx - topPx).toDp().value } - 20f          // marge du panneau
        val children = 2 + rows.size + listOf(showSug, showCluster, showSuffix).count { it }
        val fixed = 56f + (if (showSug) 40f else 0f) + (if (showCluster) 18f else 0f) + (if (showSuffix) 40f else 0f) + 16f +
            6f * (children - 1) + 5f * 0
        ((avail - fixed - 5f * (rows.size - 1)) / rows.size).coerceIn(30f, default)
    }.dp
    fun tap(code: String) {
        view.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
        if (code == BigKeyboards.OK) close() else change(BigKeyboards.type(cur, code, activity, locator))
    }

    Column(
        Modifier.fillMaxWidth().onGloballyPositioned { topPx = it.positionInRoot().y }.pointerInput(Unit) {
            var dx = 0f
            var dy = 0f
            detectDragGestures(
                onDragStart = { dx = 0f; dy = 0f },
                onDrag = { ch, d -> ch.consume(); dx += d.x; dy += d.y },
                onDragEnd = {
                    if (dy > swipe && abs(dy) > abs(dx)) close()
                    else if (dx < -swipe && abs(dx) > abs(dy)) {
                        view.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
                        change(BigKeyboards.type(cur, BigKeyboards.DEL, activity, locator))
                    }
                },
            )
        },
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        // Valeur en très grand, pays pendant la frappe
        Row(
            Modifier.fillMaxWidth().height(56.dp).border(2.dp, Page.ACCENT, RoundedCornerShape(12.dp)).padding(start = 14.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(value.ifEmpty { if (locator) "AA00aa" else "—" }, fontSize = if (landscape || keyH < 44.dp) 28.sp else 34.sp, // i18n-ok
                 fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace, maxLines = 1,
                 color = if (value.isEmpty()) Page.TEXTE_2 else Page.TEXTE, modifier = Modifier.weight(1f))
            if (!locator && country != null) Text(country, color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
            TextButton(onClick = onClose) { Text("✕") }
        }
        if (showSug) {
            Row(Modifier.fillMaxWidth().horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                for (s in suggestions) {
                    OutlinedButton(
                        onClick = { view.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP); change(s.call) },
                        border = BorderStroke(if (s.cluster) 2.dp else 1.dp, if (s.cluster) Page.ACCENT else Page.TEXTE_2),
                        modifier = Modifier.height(40.dp), contentPadding = PaddingValues(horizontal = 12.dp),
                    ) { Text(s.call, fontSize = 18.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace) }
                }
            }
        }
        if (showCluster && clusterLine != null) Text(clusterLine, color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)

        for (row in rows) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(5.dp)) {
                for (k in row) {
                    val hint = BigKeyboards.hint(value, k.code, activity, special, locator)
                    val ok = k.code == BigKeyboards.OK
                    val label = when (k.code) {
                        BigKeyboards.DEL -> "⌫"
                        BigKeyboards.OK -> Tr.t("journal.kbd_ok")
                        BigKeyboards.SPACE -> "␣"
                        else -> k.code
                    }
                    Box(
                        Modifier.weight(k.weight.toFloat()).height(keyH)
                            .background(if (ok) Page.ACCENT.copy(alpha = 0.30f) else Page.PANNEAU, RoundedCornerShape(10.dp))
                            .border(if (ok) 2.dp else 1.dp,
                                    if (ok) Page.ACCENT else Page.TEXTE_2.copy(alpha = if (hint == KeyHint.NORMAL) 0.6f else 0.2f),
                                    RoundedCornerShape(10.dp))
                            .clickable(enabled = hint != KeyHint.OFF) { tap(k.code) },
                        contentAlignment = Alignment.Center,
                    ) {
                        Text(label, fontSize = if (ok) 16.sp else if (keyH < 40.dp) 18.sp else 24.sp, fontWeight = FontWeight.Bold,
                             color = when (hint) {
                                 KeyHint.NORMAL -> Page.TEXTE
                                 KeyHint.DIM -> Page.TEXTE_2.copy(alpha = 0.55f)
                                 KeyHint.OFF -> Page.TEXTE_2.copy(alpha = 0.2f)
                             })
                    }
                }
            }
        }
        if (showSuffix) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                for (sfx in Journals.QUICK_SUFFIXES) {
                    OutlinedButton(
                        onClick = {
                            view.performHapticFeedback(HapticFeedbackConstants.KEYBOARD_TAP)
                            if (value.isNotEmpty() && !value.endsWith(sfx)) change((value + sfx).take(20))
                        },
                        modifier = Modifier.weight(1f).height(40.dp), contentPadding = PaddingValues(0.dp),
                    ) { Text(sfx, fontSize = 16.sp, fontWeight = FontWeight.Bold, maxLines = 1) }
                }
            }
        }
        Text(Tr.t("journal.kbd_gestures"), color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall, maxLines = 1,
             modifier = Modifier.align(Alignment.CenterHorizontally))
    }
}

/** Réglages du grand clavier (onglet Réglages, quand la station tient un journal). */
@Composable
internal fun BigKeyboardSettings() {
    val context = LocalView.current.context
    val prefs = remember { BigKeyboardPrefs.prefs(context) }
    var on by remember { mutableStateOf(prefs.getBoolean(BigKeyboardPrefs.ON, true)) }
    var layout by remember { mutableStateOf(KeyLayout.of(prefs.getString(BigKeyboardPrefs.LAYOUT, null))) }
    var left by remember { mutableStateOf(prefs.getBoolean(BigKeyboardPrefs.LEFT, false)) }
    Text(Tr.t("journal.title"), style = MaterialTheme.typography.titleSmall)
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(Tr.t("journal.kbd_setting"), style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
        AppSwitch(on, { on = it; prefs.edit().putBoolean(BigKeyboardPrefs.ON, it).apply() })
    }
    if (!on) return
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
        Text(Tr.t("journal.kbd_layout"), style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
        for (l in KeyLayout.entries) {
            val sel = l == layout
            Text(l.name, fontWeight = if (sel) FontWeight.Bold else FontWeight.Normal,
                 color = if (sel) Page.TEXTE else Page.TEXTE_2,
                 modifier = Modifier.background(if (sel) Page.ACCENT.copy(alpha = 0.35f) else Page.PANNEAU, RoundedCornerShape(14.dp))
                     .clickable { layout = l; prefs.edit().putString(BigKeyboardPrefs.LAYOUT, l.id).apply() }
                     .padding(horizontal = 10.dp, vertical = 6.dp))
        }
    }
    Row(verticalAlignment = Alignment.CenterVertically) {
        Text(Tr.t("journal.kbd_left"), style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
        AppSwitch(left, { left = it; prefs.edit().putBoolean(BigKeyboardPrefs.LEFT, it).apply() })
    }
}
