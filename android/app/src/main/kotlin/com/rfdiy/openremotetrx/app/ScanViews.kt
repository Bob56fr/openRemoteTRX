// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.OutlinedTextField
import com.rfdiy.openremotetrx.protocol.ScanTemplate
import androidx.compose.foundation.layout.height
import com.rfdiy.openremotetrx.protocol.ScanZone
import android.content.SharedPreferences
import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.FlowRow
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.logic.Scan
import com.rfdiy.openremotetrx.logic.ScanChoice
import com.rfdiy.openremotetrx.logic.Tr

/** Bandeau du scan de fréquences (docs/scan-cahier-des-charges.md, lot SC4) : toujours visible pendant le scan (le
 *  silence de la recherche ne doit jamais faire croire à une panne), avec Passer et Arrêter ; après l'arrêt, la raison
 *  et « Retour » (fréquence du lancement). Le scan est piloté par la STATION ; aucun bouton ici n'émet. */
@Composable
internal fun RigScope.ScanBanner() {
    val view = rig.scan
    var closed by remember { mutableStateOf("") }
    if (view != null && view.active) {
        Column(
            Modifier.fillMaxWidth().background(Page.SELECTION, RoundedCornerShape(8.dp)).padding(horizontal = 10.dp, vertical = 6.dp),
            verticalArrangement = Arrangement.spacedBy(4.dp),
        ) {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(view.banner, Modifier.weight(1f), color = Page.TEXTE, fontWeight = FontWeight.Bold, fontSize = 14.sp)
                // Exclure : la station présentée ne le sera plus jamais (liste de la station), puis station suivante
                val exHz = view.presentHz
                val exMode = view.presentMode
                if (!listener && rig.scanExcludeOffered && exHz != null && exMode != null)
                    TextButton(onClick = { RigHub.scanExclude(exHz, exMode, skip = true) }) { Text(Tr.t("scan.exclude")) }
                if (view.canSkip && !listener) TextButton(onClick = { RigHub.scanSkip() }) { Text(Tr.t("scan.skip")) }
                if (!listener) Button(onClick = { RigHub.scanStop() }) {
                    Text(if (view.presenting) Tr.t("scan.keep") else Tr.t("scan.stop"))   // Rester = arrêt sur la station
                }
            }
            if (view.sideband.isNotEmpty() && view.mine) Text(view.sideband, color = Page.ALERTE, fontSize = 12.sp)
        }
    } else if (view != null && view.ended.isNotEmpty() && view.ended != closed) {
        Row(
            Modifier.fillMaxWidth().background(Page.SELECTION, RoundedCornerShape(8.dp)).padding(horizontal = 10.dp, vertical = 2.dp),
            verticalAlignment = Alignment.CenterVertically,
        ) {
            Text(view.ended, Modifier.weight(1f), color = Page.TEXTE, fontSize = 13.sp)
            if (view.mine && canSet) TextButton(onClick = { RigHub.scanReturn(); closed = view.ended }) { Text(Tr.t("scan.back")) }
            TextButton(onClick = { closed = view.ended }) { Text("✕") }      // i18n-ok
        }
    }
    if (rig.scanNotice.isNotEmpty() && view?.active != true) Banner(rig.scanNotice, Page.ALERTE)
}

/** « Enregistrer sous » : nom du modèle (refusé par la station s'il existe déjà : « Mettre à jour » à la place). */
@Composable
internal fun ScanSaveAsDialog(initial: String, onSave: (String) -> Unit, onClose: () -> Unit) {
    var name by remember { mutableStateOf(initial) }
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(Tr.t("scan.save_as_title")) },
        text = {
            OutlinedTextField(name, { name = it.take(40) }, label = { Text(Tr.t("scan.template_name")) }, singleLine = true)
        },
        confirmButton = { Button(onClick = { onSave(name.trim()); onClose() }, enabled = name.isNotBlank()) { Text(Tr.t("common.save")) } },
        dismissButton = { LightButton(onClick = onClose) { Text(Tr.t("common.cancel")) } },
    )
}

/** Fenêtre « Fréquences sautées » : liste de la station, ✕ = la rendre au scan. */
@Composable
internal fun ScanExcludesDialog(items: List<com.rfdiy.openremotetrx.protocol.ScanExclude>, canSet: Boolean, onClose: () -> Unit) {
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(Tr.t("scan.excludes_title")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(2.dp)) {
                Text(Tr.t("scan.excludes_hint"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                if (items.isEmpty()) Text(Tr.t("scan.excludes_empty"), color = Page.TEXTE_2)
                for (e in items) Row(Modifier.fillMaxWidth().height(34.dp), verticalAlignment = Alignment.CenterVertically) {
                    Text(Scan.excludeText(e), Modifier.weight(1f), fontFamily = androidx.compose.ui.text.font.FontFamily.Monospace)
                    TextButton(onClick = { RigHub.scanUnexclude(e.hz, e.mode) }, enabled = canSet) { Text("✕") }   // i18n-ok
                }
            }
        },
        confirmButton = { LightButton(onClick = onClose) { Text(Tr.t("common.close")) } },
    )
}

private const val PREF = "scan_choice_"

internal fun loadScanChoice(prefs: SharedPreferences) = ScanChoice(
    source = prefs.getString(PREF + "source", "memories") ?: "memories",       // i18n-ok
    favoritesOnly = prefs.getBoolean(PREF + "favorites", false),
    stepHz = prefs.getInt(PREF + "step", 0).takeIf { it in Scan.STEPS } ?: 0,
    dwellMs = prefs.getInt(PREF + "dwell", 1_000).takeIf { it in Scan.DWELLS } ?: 1_000,
    hangS = prefs.getFloat(PREF + "hang", 5f).toDouble().takeIf { it in Scan.HANGS } ?: 5.0,
    resume = prefs.getString(PREF + "resume", "resume") ?: "resume",           // i18n-ok
    silence = prefs.getBoolean(PREF + "silence", true),
    spectrum = prefs.getBoolean(PREF + "spectrum", true),
    acquireS = prefs.getInt(PREF + "acquire", 20).takeIf { it in Scan.ACQUIRES } ?: 20,
    presentS = prefs.getInt(PREF + "present", 10).takeIf { it in Scan.PRESENTS } ?: 10,
    zone = prefs.getString(PREF + "zone", "") ?: "",
)

private fun saveScanChoice(prefs: SharedPreferences, c: ScanChoice) {
    prefs.edit().putString(PREF + "source", c.source).putBoolean(PREF + "favorites", c.favoritesOnly)
        .putInt(PREF + "step", c.stepHz).putInt(PREF + "dwell", c.dwellMs).putFloat(PREF + "hang", c.hangS.toFloat())
        .putString(PREF + "resume", c.resume).putBoolean(PREF + "silence", c.silence)
        .putBoolean(PREF + "spectrum", c.spectrum).putInt(PREF + "acquire", c.acquireS)
        .putInt(PREF + "present", c.presentS).putString(PREF + "zone", c.zone).apply()
}

/** Fenêtre « Scan de fréquences » : ce qu'il faut balayer, pas, écoute, attente, reprise ; derniers choix gardés. */
@Composable
internal fun ScanDialog(prefs: SharedPreferences, spectrumOffered: Boolean = false, zones: List<ScanZone> = emptyList(),
                        templates: List<ScanTemplate> = emptyList(), templatesOffered: Boolean = false,
                        onClose: () -> Unit) {
    var loaded by remember { mutableStateOf("") }               // modèle chargé (« Mettre à jour », « Supprimer »)
    var saveAs by remember { mutableStateOf<String?>(null) }   // fenêtre « Enregistrer sous »
    var deleting by remember { mutableStateOf(false) }
    // Sans waterfall du poste (scan guidé non annoncé) : mémoires seulement (demande de l'utilisateur du 2026-12-02)
    var c by remember { mutableStateOf(loadScanChoice(prefs).let { s -> if (zones.any { it.id == s.zone }) s else s.copy(zone = "") }
        .let { s -> if (spectrumOffered) s else s.copy(source = "memories") }) }
    saveAs?.let { initial ->
        ScanSaveAsDialog(initial, onSave = { n -> RigHub.scanTemplateSave(Scan.toTemplate(n, c), replace = false); loaded = n }) { saveAs = null }
    }
    if (deleting) AlertDialog(
        onDismissRequest = { deleting = false },
        title = { Text(Tr.t("scan.delete_title")) },
        text = { Text(Tr.t("scan.delete_confirm", "name" to loaded)) },
        confirmButton = { Button(onClick = { RigHub.scanTemplateDelete(loaded); loaded = ""; deleting = false }) { Text(Tr.t("common.delete")) } },
        dismissButton = { LightButton(onClick = { deleting = false }) { Text(Tr.t("common.cancel")) } },
    )
    AlertDialog(
        onDismissRequest = onClose,
        title = { Text(Tr.t("scan.title")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Text(Tr.t("scan.intro"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                // Modèles de scan de la station (étape 466) : un toucher remplit la fenêtre
                if (templatesOffered && spectrumOffered && templates.isNotEmpty()) {
                    Text(Tr.t("scan.templates"), fontWeight = FontWeight.Bold)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        for (t in templates) FilterChip(loaded == t.name, { c = Scan.fromTemplate(t, c); loaded = t.name }, { Text(t.name) })
                    }
                }
                Text(Tr.t("scan.source"), fontWeight = FontWeight.Bold)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    FilterChip(c.source == "memories", { c = c.copy(source = "memories") }, { Text(Tr.t("scan.source_memories")) })   // i18n-ok
                    if (spectrumOffered)
                        FilterChip(c.source == "range", { c = c.copy(source = "range") }, { Text(Tr.t("scan.source_range")) })        // i18n-ok
                }
                if (c.source == "memories") Row(verticalAlignment = Alignment.CenterVertically) {   // i18n-ok
                    Checkbox(c.favoritesOnly, { c = c.copy(favoritesOnly = it) })
                    Text(Tr.t("scan.favorites"))
                } else {
                    if (spectrumOffered) {                          // toute la bande : toujours guidée par le waterfall
                        Text(Tr.t("scan.spectrum_hint"), style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                        if (templatesOffered) {                     // plage choisie et modes cherchés
                            Text(Tr.t("scan.range"), fontWeight = FontWeight.Bold)
                            Row(horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                                OutlinedTextField(c.lowKhz?.toString().orEmpty(), { v -> c = c.copy(lowKhz = v.filter(Char::isDigit).take(8).toLongOrNull()) },
                                    label = { Text(Tr.t("scan.from_khz")) }, singleLine = true, modifier = Modifier.weight(1f),
                                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                                OutlinedTextField(c.highKhz?.toString().orEmpty(), { v -> c = c.copy(highKhz = v.filter(Char::isDigit).take(8).toLongOrNull()) },
                                    label = { Text(Tr.t("scan.to_khz")) }, singleLine = true, modifier = Modifier.weight(1f),
                                    keyboardOptions = KeyboardOptions(keyboardType = KeyboardType.Number))
                            }
                            Text(if (Scan.rangeOk(c)) Tr.t("scan.range_hint") else Tr.t("scan.range_bad"),
                                style = MaterialTheme.typography.bodySmall, color = if (Scan.rangeOk(c)) Page.TEXTE_2 else Page.ALERTE)
                            Text(Tr.t("scan.modes"), fontWeight = FontWeight.Bold)
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                for (m in Scan.MODES) FilterChip(m in c.modes, {
                                    val next = if (m in c.modes) c.modes - m else c.modes + m
                                    if (next.isNotEmpty()) c = c.copy(modes = next)                 // au moins un mode
                                }, { Text(m) })
                            }
                        }
                        run {
                            Text(Tr.t("scan.acquire", "s" to c.acquireS.toString()))
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                for (a in Scan.ACQUIRES) FilterChip(c.acquireS == a, { c = c.copy(acquireS = a) }, { Text(a.toString()) })
                            }
                            Text(Tr.t("scan.present", "s" to c.presentS.toString()))
                            FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                                for (s in Scan.PRESENTS) FilterChip(c.presentS == s, { c = c.copy(presentS = s) }, { Text(s.toString()) })
                            }
                        }
                    }
                    Text(Tr.t("scan.step", "step" to if (c.stepHz == 0) "auto" else (c.stepHz / 1000.0).toString()))   // i18n-ok
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        for (s in Scan.STEPS) FilterChip(c.stepHz == s, { c = c.copy(stepHz = s) },
                            { Text(if (s == 0) "auto" else (s / 1000.0).toString().removeSuffix(".0")) })   // i18n-ok
                    }
                }
                if (zones.isNotEmpty()) {                       // « Zone DX » sur le 27 MHz (hello.scan_zones)
                    Text(Tr.t("scan.zone"), fontWeight = FontWeight.Bold)
                    FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                        FilterChip(c.zone.isEmpty(), { c = c.copy(zone = "") }, { Text(Tr.t("scan.zone_all")) })
                        for (z in zones) FilterChip(c.zone == z.id, { c = c.copy(zone = z.id) }, { Text(Scan.zoneText(z)) })
                    }
                }
                Text(Tr.t("scan.dwell", "s" to (c.dwellMs / 1000).toString()))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    for (d in Scan.DWELLS) FilterChip(c.dwellMs == d, { c = c.copy(dwellMs = d) }, { Text("${d / 1000} s") })   // i18n-ok
                }
                Text(Tr.t("scan.after"), fontWeight = FontWeight.Bold)
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    FilterChip(c.resume == "resume", { c = c.copy(resume = "resume") }, { Text(Tr.t("scan.resume_resume")) })   // i18n-ok
                    FilterChip(c.resume == "stop", { c = c.copy(resume = "stop") }, { Text(Tr.t("scan.resume_stop")) })         // i18n-ok
                }
                Text(Tr.t("scan.hang", "s" to c.hangS.toInt().toString()))
                FlowRow(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                    for (h in Scan.HANGS) FilterChip(c.hangS == h, { c = c.copy(hangS = h) }, { Text(h.toInt().toString()) })
                }
                Row(verticalAlignment = Alignment.CenterVertically) {
                    Checkbox(c.silence, { c = c.copy(silence = it) })
                    Text(Tr.t("scan.silence"))
                }
            }
        },
        confirmButton = {
            Column(horizontalAlignment = Alignment.End, verticalArrangement = Arrangement.spacedBy(4.dp)) {
                if (templatesOffered && spectrumOffered && c.source == "range") Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {   // i18n-ok
                    if (loaded.isNotEmpty()) LightButton(onClick = { RigHub.scanTemplateSave(Scan.toTemplate(loaded, c), replace = true) },
                        enabled = Scan.rangeOk(c)) { Text(Tr.t("scan.update")) }
                    LightButton(onClick = { saveAs = loaded }, enabled = Scan.rangeOk(c)) { Text(Tr.t("scan.save_as")) }
                    if (loaded.isNotEmpty()) LightButton(onClick = { deleting = true }) { Text(Tr.t("common.delete")) }
                }
                Button(onClick = { saveScanChoice(prefs, c); RigHub.scanStart(c); onClose() }, enabled = Scan.rangeOk(c)) { Text(Tr.t("scan.start")) }
            }
        },
        dismissButton = { LightButton(onClick = onClose) { Text(Tr.t("common.cancel")) } },
    )
}
