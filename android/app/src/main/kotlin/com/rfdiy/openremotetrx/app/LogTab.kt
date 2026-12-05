// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.material3.Button
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextField
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardCapitalization
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.logic.JournalCard
import com.rfdiy.openremotetrx.logic.JournalQso
import com.rfdiy.openremotetrx.logic.JournalState
import com.rfdiy.openremotetrx.logic.Journals
import com.rfdiy.openremotetrx.logic.Spot
import com.rfdiy.openremotetrx.logic.Tr
import kotlinx.coroutines.delay

/**
 * Onglet « Log » (journal de trafic, lot J2 ; cahier docs/journal-trafic-cahier-des-charges.md § 5, maquette 1). Le
 * journal est TENU PAR LA STATION : l'écran montre les brouillons (QSO probables, « Marquer QSO »), la fiche d'un QSO
 * et les derniers QSO validés. Seul champ obligatoire : l'indicatif. N'agit jamais sur le poste.
 */
@Composable
internal fun RigScope.LogTab() {
    val j = rig.journal ?: return
    var newOpen by rememberSaveable { mutableStateOf(false) }
    var kbd by rememberSaveable { mutableStateOf("") }          // grand clavier ouvert : "call", "grid" ou ""
    LaunchedEffect(j.saved) { newOpen = false }
    LaunchedEffect(connected) { if (connected) RigHub.journalRefresh() }
    val formOpen = j.enabled && (j.editing != null || newOpen)
    LaunchedEffect(formOpen) { if (!formOpen) kbd = "" }
    // Grand clavier ouvert : seule la fiche reste (bandeau PTT visible). La fiche garde LE MÊME emplacement dans
    // l'écran, sinon Compose en recrée une autre et l'indicatif tapé est perdu à la fermeture (essai du 2026-12-04).
    val kbdOpen = formOpen && kbd.isNotEmpty()

    if (!kbdOpen) Panel {
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text(Tr.t("journal.title"), style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            if (j.activities.size > 1) ActivityBadge(j) { RigHub.journalSelect(it) }
        }
        if (!j.enabled) {
            Text(Tr.t("journal.off"), color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
            return@Panel
        }
        // Poste hors des bandes radioamateur et journal CB pas activé : « Marquer QSO » grisé, avec la raison (étape 489)
        val cbBlocked = radio?.frequencyHz?.let { Journals.activityOf(it) == Journals.CB && Journals.CB !in j.activities } == true
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Button(onClick = { RigHub.journalMark() }, enabled = connected && !cbBlocked, modifier = Modifier.weight(1f)) {
                Text(Tr.t("journal.mark"))
            }
            OutlinedButton(onClick = { RigHub.journalClose(); newOpen = true }, enabled = connected,
                           modifier = Modifier.weight(1f)) { Text(Tr.t("journal.new")) }
        }
        if (cbBlocked) Text(Tr.t("refus.journal_cb_off"), color = Page.ALERTE, style = MaterialTheme.typography.bodySmall)
        if (j.notice.isNotEmpty()) {
            Text(j.notice, color = if (j.noticeBad) Page.TX else Page.SUCCES, style = MaterialTheme.typography.bodySmall)
        }
    }
    if (!j.enabled) return

    val editing = j.editing
    if (editing != null || newOpen) {
        QsoForm(j, editing, radio?.frequencyHz, radio?.mode, rig.spots, kbd, { kbd = it }) { newOpen = false; RigHub.journalClose() }
    }

    if (kbdOpen) return
    Panel {
        Text(Tr.plural("journal.drafts_title", j.drafts.size), style = MaterialTheme.typography.titleSmall)
        if (j.drafts.isEmpty()) Text(Tr.t("journal.drafts_none"), color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
        for (q in j.drafts) QsoRow(q, draft = true) { newOpen = false; RigHub.journalOpen(q) }
    }
    Panel {
        Text(Tr.t("journal.recent_title"), style = MaterialTheme.typography.titleSmall)
        if (j.recent.isEmpty()) Text(Tr.t("journal.recent_none"), color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
        for (q in j.recent) QsoRow(q, draft = false) { newOpen = false; RigHub.journalOpen(q) }
    }
}

/** Badge RA / CB : affiché seulement si la station tient les deux activités ; un appui bascule (cahier § 3). */
@Composable
private fun ActivityBadge(j: JournalState, onSelect: (String) -> Unit) {
    Row(Modifier.background(Page.PANNEAU, RoundedCornerShape(16.dp)).padding(2.dp)) {
        for (a in j.activities) {
            val on = a == j.activity
            val color = if (a == Journals.CB) Page.ALERTE else Page.ACCENT
            Text(Tr.t("journal.activity_$a"), fontWeight = if (on) FontWeight.Bold else FontWeight.Normal,
                 color = if (on) Page.TEXTE else Page.TEXTE_2,
                 modifier = Modifier.background(if (on) color.copy(alpha = 0.35f) else Page.PANNEAU, RoundedCornerShape(14.dp))
                     .clickable { onSelect(a) }.padding(horizontal = 12.dp, vertical = 4.dp))
        }
    }
}

@Composable
private fun QsoRow(q: JournalQso, draft: Boolean, onOpen: () -> Unit) {
    val mode = q.submode ?: q.mode
    val whenText = if (draft) Journals.utc(q.timeOnMs) else Journals.utcDate(q.timeOnMs) + " " + Journals.utc(q.timeOnMs)
    Row(Modifier.fillMaxWidth().clickable(onClick = onOpen).padding(vertical = 6.dp),
        horizontalArrangement = Arrangement.spacedBy(8.dp), verticalAlignment = Alignment.CenterVertically) {
        Text(q.call ?: "—", fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
        Text("${Journals.mhz(q.freqHz)} $mode", fontFamily = FontFamily.Monospace, color = Page.TEXTE_2)
        Text(whenText, color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
    }
}

/**
 * Fiche d'un QSO (maquette 1) : indicatif, ligne automatique, historique du correspondant, accordéons (une seule
 * section ouverte), reports − / +, note du QSO, note permanente, « Valider le QSO ». `q` null = QSO saisi à la main
 * (heure, fréquence et mode remplis par la station).
 */
@Composable
private fun QsoForm(j: JournalState, q: JournalQso?, rigHz: Long?, rigMode: String?, spots: List<Spot>, kbd: String,
                    onKbd: (String) -> Unit, onClose: () -> Unit) {
    val activity = q?.activity ?: j.activity
    val key = q?.id + ":" + q?.revision
    val adif = q?.let { it.mode to it.submode } ?: Journals.adifMode(rigMode)
    var call by remember(key) { mutableStateOf(q?.call.orEmpty()) }
    var special by remember(key) { mutableStateOf(false) }
    var rstSent by remember(key) { mutableStateOf(q?.text("rst_sent") ?: Journals.defaultRst(adif?.first).orEmpty()) }
    var rstRcvd by remember(key) { mutableStateOf(q?.text("rst_rcvd") ?: Journals.defaultRst(adif?.first).orEmpty()) }
    val f = remember(key) {
        mutableMapOf(
            "name" to mutableStateOf(q?.text("name").orEmpty()), "qth" to mutableStateOf(q?.text("qth").orEmpty()),
            "gridsquare" to mutableStateOf(q?.text("gridsquare").orEmpty()), "rig" to mutableStateOf(q?.text("rig").orEmpty()),
            "rx_pwr_w" to mutableStateOf(q?.number("rx_pwr_w")?.let { fmtW(it) }.orEmpty()),
            "AMP_W" to mutableStateOf(q?.app("AMP_W").orEmpty()), "ANTENNA" to mutableStateOf(q?.app("ANTENNA").orEmpty()),
            "pota_ref" to mutableStateOf(q?.text("pota_ref").orEmpty()), "sota_ref" to mutableStateOf(q?.text("sota_ref").orEmpty()),
            "iota" to mutableStateOf(q?.text("iota").orEmpty()), "wwff_ref" to mutableStateOf(q?.text("wwff_ref").orEmpty()),
            "qsl_via" to mutableStateOf(q?.text("qsl_via").orEmpty()), "comment" to mutableStateOf(q?.text("comment").orEmpty()),
        )
    }
    var note by remember(key) { mutableStateOf<String?>(null) }
    var open by remember(key) { mutableStateOf("") }
    val normalized = Journals.normalizeCall(call, activity)
    val history = j.history?.takeIf { normalized != null && it.call == normalized }

    // Historique du correspondant : demandé quand la frappe s'arrête (cahier § 8 : environ 0,5 s)
    LaunchedEffect(normalized, activity) {
        if (normalized == null) return@LaunchedEffect
        delay(500)
        RigHub.journalHistory(activity, normalized)
        if (activity == Journals.RA && (special || Journals.raLooksValid(normalized))) RigHub.journalLookup(activity, normalized)
    }
    // Fiche annuaire (lot J4) : pré-remplit les champs VIDES (l'opérateur garde la main)
    val card = j.card?.takeIf { normalized != null && it.callKey == Journals.baseCall(normalized, activity) }
    LaunchedEffect(card) {
        if (card == null) return@LaunchedEffect
        for (k in listOf("name", "qth", "gridsquare", "qsl_via")) {
            val v = card.fields[k] ?: continue
            val st = f.getValue(k)
            if (st.value.isBlank()) st.value = v
        }
    }
    LaunchedEffect(history?.note) { if (note == null && history != null) note = history.note }

    // Grand clavier (lot J3) : proposé si le réglage est en service et sans clavier physique
    val big = BigKeyboardPrefs.active(LocalContext.current, LocalConfiguration.current)
    val typed = call.trim()
    LaunchedEffect(typed, kbd, activity) {
        if (kbd != "call" || typed.length < 2) return@LaunchedEffect
        delay(300)
        RigHub.journalSuggest(activity, typed)
    }
    if (big && kbd == "call") {
        val hz = q?.freqHz ?: rigHz
        val near = if (hz == null) emptyList() else spots.filter { kotlin.math.abs(it.hz - hz) <= 3000 }
        val fromCluster = near.filter { typed.isEmpty() || it.dx.contains(typed, ignoreCase = true) }.map { it.dx }.distinct().take(3)
        val sug = j.suggest?.takeIf { typed.length >= 2 && it.text.equals(typed, ignoreCase = true) }
        val list = fromCluster.map { KeySuggestion(it, cluster = true) } +
            sug?.calls.orEmpty().filter { it !in fromCluster && it != typed }.take(6).map { KeySuggestion(it, cluster = false) }
        val spot = near.firstOrNull()
        val line = spot?.let { s ->
            Tr.t("journal.kbd_cluster", "call" to s.dx, "mhz" to Journals.mhz(s.hz)) + s.comment.takeIf { it.isNotBlank() }?.let { " · $it" }.orEmpty()
        }
        val country = sug?.country ?: near.firstOrNull { it.dx.equals(typed, ignoreCase = true) }?.country?.takeIf { it.isNotEmpty() }
        Panel {
            BigKeyboard(call, activity, special, locator = false, country = country, suggestions = list, clusterLine = line,
                        onChange = { call = it }, onClose = { onKbd("") })
        }
        return
    }
    if (big && kbd == "grid") {
        val g = f.getValue("gridsquare")
        Panel {
            BigKeyboard(g.value.uppercase(), activity, special, locator = true, country = null, suggestions = emptyList(),
                        clusterLine = null, onChange = { g.value = it }, onClose = { onKbd("") })
        }
        return
    }

    fun save(validate: Boolean) {
        val form = f.mapValues { it.value.value } + mapOf("call" to normalized.orEmpty(), "rst_sent" to rstSent, "rst_rcvd" to rstRcvd)
        RigHub.journalSave(activity, q?.id, q?.revision, form, validate)
        val n = note
        if (normalized != null && n != null && n != (history?.note ?: "")) RigHub.journalNote(activity, normalized, n.trim())
    }

    Panel {
        Row(verticalAlignment = Alignment.CenterVertically) {
            Text(if (q == null) Tr.t("journal.form_new") else if (q.status == "valid") Tr.t("journal.form_edit") else Tr.t("journal.form_draft"),
                 style = MaterialTheme.typography.titleSmall, modifier = Modifier.weight(1f))
            TextButton(onClick = onClose) { Text("✕") }
        }
        if (big) {
            BigField(Tr.t("journal.call"), call, large = true, bad = call.isNotBlank() && normalized == null) { onKbd("call") }
        } else OutlinedTextField(
            value = call, onValueChange = { call = if (activity == Journals.RA) it.uppercase() else it },
            label = { Text(Tr.t("journal.call")) }, singleLine = true,
            textStyle = MaterialTheme.typography.headlineSmall.copy(fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold),
            keyboardOptions = KeyboardOptions(capitalization = KeyboardCapitalization.Characters, autoCorrectEnabled = false,
                                              keyboardType = KeyboardType.Ascii),
            isError = call.isNotBlank() && normalized == null, modifier = Modifier.fillMaxWidth(),
        )
        if (activity == Journals.RA) {
            Row(Modifier.fillMaxWidth(), horizontalArrangement = Arrangement.spacedBy(6.dp), verticalAlignment = Alignment.CenterVertically) {
                for (sfx in Journals.QUICK_SUFFIXES) {
                    TextButton(onClick = { if (call.isNotBlank() && !call.endsWith(sfx)) call = call.trimEnd() + sfx },
                               modifier = Modifier.weight(1f)) { Text(sfx, fontSize = 13.sp, maxLines = 1) }
                }
            }
            Row(Modifier.fillMaxWidth(), verticalAlignment = Alignment.CenterVertically) {
                Text(Tr.t("journal.special"), style = MaterialTheme.typography.bodyMedium, modifier = Modifier.weight(1f))
                AppSwitch(special, { special = it })
            }
        }
        hint(activity, normalized, special)?.let { Text(it, color = Page.ALERTE, style = MaterialTheme.typography.bodySmall) }

        // Ligne automatique : heure UTC, fréquence, mode (du QSO, ou du poste pour une saisie à la main)
        val hz = q?.freqHz ?: rigHz
        val modeText = adif?.let { it.second ?: it.first } ?: rigMode.orEmpty()
        val at = q?.timeOnMs ?: System.currentTimeMillis()
        Text(listOfNotNull(Journals.utc(at), hz?.let { Journals.mhz(it) + " MHz" }, modeText.ifEmpty { null },
                           q?.number("tx_pwr_w")?.let { fmtW(it) + " W" }).joinToString(" · "),
             color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
        val grid = Journals.normalizeLocator(f.getValue("gridsquare").value)
        val km = Journals.distanceKm(j.locator, grid)
        if (km != null) {
            Text(Tr.t("journal.distance", "km" to km, "az" to (Journals.azimuthDeg(j.locator, grid)?.toString() ?: "—")),
                 color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
        }

        // Historique avec ce correspondant
        if (history != null) {
            Column(Modifier.fillMaxWidth().background(Page.PANNEAU, RoundedCornerShape(10.dp)).padding(8.dp)) {
                val last = history.last
                Text(if (history.count == 0) Tr.t("journal.history_new")
                     else Tr.plural("journal.history_count", history.count,
                                    "date" to (last?.let { Journals.utcDate(it.timeOnMs) } ?: "—"),
                                    "mode" to (last?.let { it.submode ?: it.mode } ?: "")),
                     fontWeight = FontWeight.Bold, color = if (history.count == 0) Page.SUCCES else Page.TEXTE)
                if (history.note.isNotEmpty()) Text(Tr.t("journal.history_note", "note" to history.note),
                                                    style = MaterialTheme.typography.bodySmall)
            }
        }

        if (card != null) CardBox(card)

        Section(Tr.t("journal.section_essential"), "essential", open, { open = it },
                summary = listOf(f.getValue("name").value, grid).filter { it.isNotEmpty() }.joinToString(" · ")) {
            Field(Tr.t("journal.name"), f.getValue("name"))
            Field(Tr.t("journal.qth"), f.getValue("qth"))
            if (big) BigField(Tr.t("journal.locator"), grid, large = false, bad = false) { onKbd("grid") }
            else Field(Tr.t("journal.locator"), f.getValue("gridsquare"), caps = true)
        }
        Section(Tr.t("journal.section_station"), "station", open, { open = it },
                summary = listOf(f.getValue("rig").value, f.getValue("AMP_W").value.takeIf { it.isNotEmpty() }?.let { "$it W" }.orEmpty(),
                                 f.getValue("ANTENNA").value).filter { it.isNotEmpty() }.joinToString(" · ")) {
            Field(Tr.t("journal.rig"), f.getValue("rig"))
            Field(Tr.t("journal.amp_w"), f.getValue("AMP_W"), number = true)
            Field(Tr.t("journal.rx_pwr"), f.getValue("rx_pwr_w"), number = true)
            Field(Tr.t("journal.antenna"), f.getValue("ANTENNA"))
        }
        Section(Tr.t("journal.section_refs"), "refs", open, { open = it },
                summary = listOf("pota_ref", "sota_ref", "iota", "wwff_ref").map { f.getValue(it).value }.filter { it.isNotEmpty() }
                    .joinToString(" · ").ifEmpty { Tr.t("journal.none") }) {
            Field("POTA", f.getValue("pota_ref"), caps = true) // i18n-ok
            Field("SOTA", f.getValue("sota_ref"), caps = true) // i18n-ok
            Field("IOTA", f.getValue("iota"), caps = true) // i18n-ok
            Field("WWFF", f.getValue("wwff_ref"), caps = true) // i18n-ok
        }
        Section(Tr.t("journal.section_qsl"), "qsl", open, { open = it }, summary = f.getValue("qsl_via").value) {
            Field(Tr.t("journal.qsl_via"), f.getValue("qsl_via"))
        }

        Row(horizontalArrangement = Arrangement.spacedBy(16.dp)) {
            Report(Tr.t("journal.rst_sent"), rstSent, adif?.first, Modifier.weight(1f)) { rstSent = it }
            Report(Tr.t("journal.rst_rcvd"), rstRcvd, adif?.first, Modifier.weight(1f)) { rstRcvd = it }
        }
        OutlinedTextField(f.getValue("comment").value, { f.getValue("comment").value = it.take(2000) },
                          label = { Text(Tr.t("journal.comment")) }, modifier = Modifier.fillMaxWidth(), minLines = 2)
        if (normalized != null) {
            OutlinedTextField(note ?: history?.note.orEmpty(), { note = it.take(2000) },
                              label = { Text(Tr.t("journal.permanent_note")) }, modifier = Modifier.fillMaxWidth(), minLines = 2)
        }
        Button(onClick = { save(validate = true) }, enabled = normalized != null, modifier = Modifier.fillMaxWidth()) {
            Text(Tr.t("journal.validate"))
        }
        Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            if (q == null || q.status == "draft") {
                OutlinedButton(onClick = { save(validate = false) }, modifier = Modifier.weight(1f)) { Text(Tr.t("journal.save_draft")) }
            }
            if (q != null) {
                OutlinedButton(onClick = { RigHub.journalDelete(q) }, modifier = Modifier.weight(1f)) { Text(Tr.t("journal.delete")) }
            }
        }
    }
}

/** Rappel non bloquant (cahier § 3) : indicatif radioamateur sur une fréquence CB, forme inhabituelle en RA. */
private fun hint(activity: String, call: String?, special: Boolean): String? = when {
    call == null -> null
    activity == Journals.CB && Journals.raLooksValid(call.replace(" ", "")) -> Tr.t("journal.hint_ra_on_cb")
    activity == Journals.RA && !special && !Journals.raLooksValid(call) -> Tr.t("journal.hint_shape")
    else -> null
}

private fun fmtW(w: Double): String = if (w % 1.0 == 0.0) w.toLong().toString() else w.toString()

@Composable
private fun Section(title: String, id: String, open: String, onOpen: (String) -> Unit, summary: String,
                    content: @Composable () -> Unit) {
    val isOpen = open == id
    Row(Modifier.fillMaxWidth().clickable { onOpen(if (isOpen) "" else id) }.padding(vertical = 6.dp),
        verticalAlignment = Alignment.CenterVertically) {
        Text((if (isOpen) "▾ " else "▸ ") + title, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
        if (!isOpen) Text(summary, color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall, maxLines = 1)
    }
    if (isOpen) Column(verticalArrangement = Arrangement.spacedBy(4.dp)) { content() }
}

/** Fiche annuaire (lot J4, cahier § 8) : chaque information indique discrètement sa source. */
@Composable
private fun CardBox(card: JournalCard) {
    Column(Modifier.fillMaxWidth().background(Page.PANNEAU, RoundedCornerShape(10.dp)).padding(8.dp)) {
        val names = card.sources.values.distinct().map { JournalCard.SOURCE_NAMES[it] ?: it }
        Text(Tr.t("journal.lookup_title", "sources" to names.joinToString(", ").ifEmpty { "—" }),
             color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
        val f = card.fields
        val main = listOfNotNull(f["name"], f["qth"], f["gridsquare"], f["state"], f["country"]).joinToString(" · ")
        if (main.isNotEmpty()) Text(main, fontWeight = FontWeight.Bold)
        val qsl = listOfNotNull(f["qsl_via"], "LoTW".takeIf { f["lotw"] == "Y" }, "eQSL".takeIf { f["eqsl"] == "Y" }) // i18n-ok
        if (qsl.isNotEmpty()) Text(Tr.t("journal.lookup_qsl", "v" to qsl.joinToString(", ")), style = MaterialTheme.typography.bodySmall)
        JournalCard.localTime(f["utc_offset"], System.currentTimeMillis())?.let {
            Text(Tr.t("journal.lookup_local", "time" to it), color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
        }
        when {
            card.pending -> Text(Tr.t("journal.lookup_pending"), color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
            !card.found && card.problems.isEmpty() -> Text(Tr.t("journal.lookup_none"), color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
        }
        for ((src, kind) in card.problems) {
            val key = "journal.lookup_" + (if (kind in listOf("nokey", "keyfile", "auth", "network", "format")) kind else "format")
            Text(Tr.t(key, "source" to (JournalCard.SOURCE_NAMES[src] ?: src)), color = Page.ALERTE,
                 style = MaterialTheme.typography.bodySmall)
        }
    }
}

/** Champ ouvert au grand clavier (lot J3) : un appui ouvre le clavier, aucun clavier du système. */
@Composable
private fun BigField(label: String, value: String, large: Boolean, bad: Boolean, onOpen: () -> Unit) {
    Column(Modifier.fillMaxWidth().border(if (bad) 2.dp else 1.dp, if (bad) Page.TX else Page.TEXTE_2.copy(alpha = 0.6f),
                                          RoundedCornerShape(6.dp))
               .clickable(onClick = onOpen).padding(horizontal = 12.dp, vertical = 6.dp)) {
        Text(label, color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
        Text(value.ifEmpty { "⌨" }, fontFamily = FontFamily.Monospace, fontWeight = FontWeight.Bold,
             style = if (large) MaterialTheme.typography.headlineSmall else MaterialTheme.typography.bodyLarge)
    }
}

@Composable
private fun Field(label: String, state: androidx.compose.runtime.MutableState<String>, caps: Boolean = false, number: Boolean = false) {
    OutlinedTextField(
        value = state.value, onValueChange = { state.value = it.take(100) }, label = { Text(label) }, singleLine = true,
        keyboardOptions = KeyboardOptions(
            capitalization = if (caps) KeyboardCapitalization.Characters else KeyboardCapitalization.Sentences,
            keyboardType = if (number) KeyboardType.Decimal else KeyboardType.Text),
        modifier = Modifier.fillMaxWidth(),
    )
}

@Composable
private fun Report(label: String, value: String, mode: String?, modifier: Modifier, onChange: (String) -> Unit) {
    Column(modifier) {
        Text(label, color = Page.TEXTE_2, style = MaterialTheme.typography.bodySmall)
        Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(6.dp)) {
            Text(value.ifEmpty { "—" }, fontSize = 22.sp, fontWeight = FontWeight.Bold, fontFamily = FontFamily.Monospace,
                 modifier = Modifier.weight(1f))
            OutlinedButton(onClick = { onChange(Journals.rstStep(value, mode, -1)) }) { Text("−") }
            OutlinedButton(onClick = { onChange(Journals.rstStep(value, mode, 1)) }) { Text("+") }
        }
    }
}
