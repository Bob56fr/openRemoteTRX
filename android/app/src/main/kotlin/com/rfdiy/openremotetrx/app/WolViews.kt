// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import android.content.Context
import android.net.ConnectivityManager
import android.net.NetworkCapabilities
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.collectAsState
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.unit.dp
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.core.StationAccount
import com.rfdiy.openremotetrx.core.StationHttp
import com.rfdiy.openremotetrx.core.WolSender
import com.rfdiy.openremotetrx.core.WolStore
import com.rfdiy.openremotetrx.logic.Format
import com.rfdiy.openremotetrx.logic.Tr
import com.rfdiy.openremotetrx.logic.Wol
import com.rfdiy.openremotetrx.protocol.WolDevice
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.delay
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext

/**
 * « Réveiller… » sous le bouton Connecter (étape 428) : liste Wake-on-LAN de la station choisie, gardée dans le
 * téléphone à la dernière connexion. Rien si la station n'a jamais envoyé de liste.
 */
@Composable
internal fun WolBlock(account: StationAccount?) {
    val context = LocalContext.current
    val ui by RigHub.ui.collectAsState()
    val cache = remember(account?.id, ui.rig.wol) { account?.let { WolStore(context).load(it.id) } }
    var open by remember(account?.id) { mutableStateOf(false) }
    if (account == null || cache == null || cache.devices.isEmpty()) return
    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
        OutlinedButton(onClick = { open = true }) { Text(Tr.t("wolviews.button")) }
        if (cache.savedAtMs > 0) Text(Tr.t("wolviews.saved", "date" to Format.dateTime(cache.savedAtMs)),
                                      style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
    }
    if (open) WolDialog(account, cache.devices, viaStation = false) { open = false }
}

/**
 * Fenêtre de réveil. `viaStation` (connecté à cette station, Réglages) : la station envoie le paquet pour tout
 * équipement sauf elle-même ; sinon, et pour la station, le téléphone l'envoie lui-même (Wi-Fi de la maison), puis
 * attend que la station réponde (2 min au plus).
 */
@Composable
internal fun WolDialog(account: StationAccount, devices: List<WolDevice>, viaStation: Boolean, onDismiss: () -> Unit) {
    val context = LocalContext.current
    val scope = rememberCoroutineScope()
    val ui by RigHub.ui.collectAsState()
    var status by remember { mutableStateOf("") }
    var statusBad by remember { mutableStateOf(false) }
    var askedStation by remember { mutableStateOf(false) }
    var job by remember { mutableStateOf<Job?>(null) }

    fun wakeFromPhone(device: WolDevice) {
        job?.cancel()
        askedStation = false
        job = scope.launch {
            val warn = if (isWifi(context)) "" else Tr.t("wolviews.not_wifi") + "\n"
            val sent = WolSender.send(device.mac, Wol.targets(device.ip, Wol.hostOf(account.url)))
            if (sent == 0) {
                status = warn + Tr.t("wolviews.send_failed"); statusBad = true
                return@launch
            }
            statusBad = warn.isNotEmpty()
            status = warn + Tr.t("wolviews.sent_phone", "name" to device.name)
            if (!device.station) return@launch
            val start = System.currentTimeMillis()
            val http = StationHttp(account.url, account.fingerprint)
            while (true) {
                val elapsed = System.currentTimeMillis() - start
                if (elapsed > Wol.WAKE_WAIT_MS) {
                    status = warn + Tr.t("wolviews.no_answer", "seconds" to Wol.WAKE_WAIT_MS / 1000); statusBad = true
                    return@launch
                }
                if (withContext(Dispatchers.IO) { http.health() }) {
                    status = Tr.t("wolviews.awake", "seconds" to elapsed / 1000); statusBad = false
                    return@launch
                }
                status = warn + Tr.t("wolviews.waiting", "seconds" to elapsed / 1000)
                delay(Wol.WAKE_POLL_MS)
            }
        }
    }

    AlertDialog(
        onDismissRequest = { job?.cancel(); onDismiss() },
        confirmButton = { TextButton(onClick = { job?.cancel(); onDismiss() }) { Text(Tr.t("common.close")) } },
        title = { Text(Tr.t("wolviews.title")) },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(8.dp)) {
                Text(Tr.t(if (viaStation) "wolviews.intro_station" else "wolviews.intro_phone"),
                     style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                for (d in devices) Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                    Column(Modifier.weight(1f)) {
                        Text(d.name, fontWeight = FontWeight.Bold)
                        val info = buildList {
                            if (d.station) add(Tr.t("wolviews.this_station"))
                            if (d.ip.isNotEmpty()) add(d.ip)
                            add(d.mac)
                        }.joinToString(" · ")
                        Text(info, style = MaterialTheme.typography.bodySmall, color = Page.TEXTE_2)
                        if (d.station && d.wifi == true) Text(Tr.t("wolviews.wifi_card"), style = MaterialTheme.typography.bodySmall, color = Page.ALERTE)
                    }
                    OutlinedButton(onClick = {
                        if (viaStation && !d.station) {
                            job?.cancel(); status = ""; askedStation = true
                            RigHub.wolWake(d.mac)
                        } else {
                            wakeFromPhone(d)
                        }
                    }, contentPadding = PaddingValues(horizontal = 12.dp)) { Text(Tr.t("wolviews.wake")) }
                }
                val shown = if (askedStation) ui.rig.wolNotice else status
                val bad = if (askedStation) ui.rig.wolNoticeBad else statusBad
                if (shown.isNotEmpty()) Text(shown, style = MaterialTheme.typography.bodyMedium,
                                             color = if (bad) Page.ALERTE else Page.SUCCES)
            }
        },
    )
}

/** Fenêtre ouverte depuis les Réglages, connecté : liste reçue de la station en direct. */
@Composable
internal fun WolSettingsDialog(onDismiss: () -> Unit) {
    val ui by RigHub.ui.collectAsState()
    val account = ui.station
    val devices = ui.rig.wol
    if (account == null || devices == null) { onDismiss(); return }
    WolDialog(account, devices, viaStation = true, onDismiss = onDismiss)
}

private fun isWifi(context: Context): Boolean {
    val cm = context.getSystemService(ConnectivityManager::class.java) ?: return false
    val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return false
    return caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
}
