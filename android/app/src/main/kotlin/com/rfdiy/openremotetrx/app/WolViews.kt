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
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.size
import androidx.compose.material3.CircularProgressIndicator
import androidx.compose.material3.LinearProgressIndicator
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.AlertDialog
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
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
import androidx.compose.ui.unit.sp
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.core.StationAccount
import com.rfdiy.openremotetrx.core.StationHttp
import com.rfdiy.openremotetrx.core.WolSender
import com.rfdiy.openremotetrx.core.WolStore
import com.rfdiy.openremotetrx.logic.Format
import com.rfdiy.openremotetrx.logic.Tr
import com.rfdiy.openremotetrx.logic.Wol
import com.rfdiy.openremotetrx.protocol.WolDevice
import java.net.ConnectException
import java.net.InetAddress
import java.net.InetSocketAddress
import java.net.NetworkInterface
import java.net.Socket
import java.util.concurrent.TimeUnit
import kotlinx.coroutines.async
import kotlinx.coroutines.awaitAll
import kotlinx.coroutines.coroutineScope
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
        OutlinedButton(onClick = { open = true }, border = Frames.BUTTON) { Text(Tr.t("wolviews.button")) }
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
    // Retour au toucher de « Réveiller » (demande de l'utilisateur du 2026-11-30) : bouton grisé « Envoi… », puis
    // « Envoyé ✓ » 4 s ; le message s'affiche SOUS l'équipement touché (en bas, il se perdait sous une longue liste)
    var lastMac by remember { mutableStateOf("") }
    var sending by remember { mutableStateOf<Set<String>>(emptySet()) }
    var sentRecently by remember { mutableStateOf<Set<String>>(emptySet()) }

    fun markSent(mac: String) {
        sending = sending - mac
        sentRecently = sentRecently + mac
        scope.launch { delay(Wol.SENT_SHOWN_MS); sentRecently = sentRecently - mac }
    }
    var job by remember { mutableStateOf<Job?>(null) }
    var phoneStates by remember { mutableStateOf<Map<String, String>>(emptyMap()) }
    // « À la maison » = le téléphone a une adresse dans le réseau de la station (pas seulement « en Wi-Fi »)
    val stationIp = devices.firstOrNull { it.station }?.ip?.takeIf { it.isNotEmpty() } ?: Wol.hostOf(account.url)
    val local = remember(stationIp) { onStationLan(context, stationIp) }

    // État de chaque équipement, toutes les 5 s tant que la fenêtre est ouverte (étape 429) : sondé par la station quand
    // on y est connecté, sinon par le téléphone (ping ; la station par /health, preuve qu'elle est vraiment revenue)
    LaunchedEffect(viaStation, devices) {
        while (true) {
            if (viaStation) RigHub.wolProbe()
            else phoneStates = probeFromPhone(account, devices)
            delay(Wol.PROBE_EVERY_MS)
        }
    }
    val states = if (viaStation) ui.rig.wolStates.orEmpty() else phoneStates
    // Première vérification en cours (quelques secondes) : décompte et barre, sinon on croit que rien ne se passe
    val checking = states.isEmpty()
    var waitedS by remember { mutableStateOf(0) }
    LaunchedEffect(checking) {
        waitedS = 0
        while (checking) { delay(1_000); waitedS++ }
    }

    fun wakeFromPhone(device: WolDevice, knownState: String?) {
        job?.cancel()
        askedStation = false
        lastMac = device.mac; status = ""
        sending = sending + device.mac
        job = scope.launch {
            val warn = if (onStationLan(context, stationIp)) "" else Tr.t("wolviews.not_wifi") + "\n"
            val http = StationHttp(account.url, account.fingerprint, account.keyPin)
            // Preuve du réveil (arrêt du PC permis ensuite) : la station NE répondait PAS avant le paquet (dernière
            // sonde de la fenêtre ; pas encore sondée : /health tout de suite)
            val wasOff = device.station && (knownState == "off" || (knownState == null && !withContext(Dispatchers.IO) { http.health() }))
            val sent = WolSender.send(device.mac, Wol.targets(device.ip, Wol.hostOf(account.url)))
            markSent(device.mac)
            if (sent == 0) {
                status = warn + Tr.t("wolviews.send_failed"); statusBad = true
                return@launch
            }
            statusBad = warn.isNotEmpty()
            status = warn + Tr.t("wolviews.sent_phone", "name" to device.name)
            if (!device.station) return@launch
            val start = System.currentTimeMillis()
            while (true) {
                val elapsed = System.currentTimeMillis() - start
                if (elapsed > Wol.WAKE_WAIT_MS) {
                    status = warn + Tr.t("wolviews.no_answer", "seconds" to Wol.WAKE_WAIT_MS / 1000); statusBad = true
                    return@launch
                }
                if (withContext(Dispatchers.IO) { http.health() }) {
                    status = Tr.t("wolviews.awake", "seconds" to elapsed / 1000); statusBad = false
                    if (wasOff) WolStore(context).markProven(account.id)
                    return@launch
                }
                status = warn + Tr.t("wolviews.waiting", "seconds" to elapsed / 1000)
                delay(Wol.WAKE_POLL_MS)
            }
        }
    }

    AlertDialog(
        onDismissRequest = { job?.cancel(); onDismiss() },
        modifier = Modifier.framedDialog(),
        // « Fermer » en haut à droite (✕) : en bas il se perdait sous une longue liste à faire défiler
        confirmButton = {},
        // Textes en tailles fixes, plus grandes que le thème compact de l'application (retour de l'utilisateur du
        // 2026-11-30 : « le popup est écrit très petit », décompte peu lisible)
        title = {
            Row(verticalAlignment = Alignment.CenterVertically) {
                Text(Tr.t("wolviews.title"), fontSize = 22.sp, fontWeight = FontWeight.Bold, modifier = Modifier.weight(1f))
                OutlinedButton(onClick = { job?.cancel(); onDismiss() }, border = Frames.BUTTON,
                               contentPadding = PaddingValues(horizontal = 12.dp, vertical = 6.dp)) {
                    Text("✕", fontSize = 20.sp)                                                       // i18n-ok
                }
            }
        },
        text = {
            Column(Modifier.verticalScroll(rememberScrollState()), verticalArrangement = Arrangement.spacedBy(12.dp)) {
                Text(Tr.t(if (viaStation) "wolviews.intro_station" else "wolviews.intro_phone"),
                     fontSize = 15.sp, lineHeight = 20.sp, color = Page.TEXTE_2)
                if (!viaStation && !local) Text(Tr.t("wolviews.states_unreliable"), fontSize = 15.sp, lineHeight = 20.sp,
                                               color = Page.ALERTE)
                if (checking) {
                    val left = Wol.FIRST_PROBE_S - waitedS
                    Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(12.dp)) {
                        CircularProgressIndicator(Modifier.size(28.dp), strokeWidth = 3.dp, color = Page.MESURE)
                        Text(if (left > 0) Tr.t("wolviews.checking", "seconds" to left) else Tr.t("wolviews.checking_more"),
                             fontSize = 19.sp, lineHeight = 24.sp, fontWeight = FontWeight.Bold, color = Page.MESURE)
                    }
                    LinearProgressIndicator(progress = { (waitedS.toFloat() / Wol.FIRST_PROBE_S).coerceAtMost(1f) },
                                            modifier = Modifier.fillMaxWidth().height(12.dp), color = Page.MESURE,
                                            trackColor = Page.CADRE)
                }
                // Réponse de la station à MON réveil : le bouton repasse de « Envoi… » à « Envoyé ✓ »
                LaunchedEffect(ui.rig.wolNotice) {
                    if (askedStation && ui.rig.wolNotice.isNotEmpty() && lastMac in sending) markSent(lastMac)
                }
                val shown = if (askedStation) ui.rig.wolNotice else status
                val bad = if (askedStation) ui.rig.wolNoticeBad else statusBad
                for (d in devices) Column(verticalArrangement = Arrangement.spacedBy(6.dp)) {
                Row(verticalAlignment = Alignment.CenterVertically, horizontalArrangement = Arrangement.spacedBy(10.dp)) {
                    val state = states[d.mac]
                    Text("●", color = when (state) { "on" -> Page.SUCCES; "off" -> Page.TX; else -> Page.TEXTE_2 },   // i18n-ok
                         fontSize = 30.sp)
                    Column(Modifier.weight(1f)) {
                        Text(d.name, fontSize = 18.sp, fontWeight = FontWeight.Bold)
                        Text(when (state) {
                                 "on" -> Tr.t("wolviews.state_on"); "off" -> Tr.t("wolviews.state_off")
                                 null -> Tr.t("wolviews.state_checking"); else -> Tr.t("wolviews.state_unknown")
                             }, fontSize = 16.sp,
                             color = if (state == "on") Page.SUCCES else Page.TEXTE_2)
                        val info = buildList {
                            if (d.station) add(Tr.t("wolviews.this_station"))
                            if (d.ip.isNotEmpty()) add(d.ip)
                            add(d.mac)
                        }.joinToString(" · ")
                        Text(info, fontSize = 14.sp, color = Page.TEXTE_2)
                        if (d.station && d.wifi == true) Text(Tr.t("wolviews.wifi_card"), fontSize = 14.sp, color = Page.ALERTE)
                    }
                    val busy = d.mac in sending
                    val done = d.mac in sentRecently
                    OutlinedButton(onClick = {
                        if (viaStation && !d.station) {
                            job?.cancel(); status = ""; askedStation = true; lastMac = d.mac
                            sending = sending + d.mac
                            RigHub.wolWake(d.mac)
                            scope.launch { delay(Wol.STATION_ANSWER_MS); if (d.mac in sending) markSent(d.mac) }   // réponse perdue
                        } else {
                            wakeFromPhone(d, states[d.mac])
                        }
                    }, enabled = !busy && !done, border = if (done) Frames.SENT else Frames.button(!busy),
                       contentPadding = PaddingValues(horizontal = 14.dp, vertical = 10.dp)) {
                        Text(when { busy -> Tr.t("wolviews.sending"); done -> Tr.t("wolviews.sent"); else -> Tr.t("wolviews.wake") },
                             fontSize = 16.sp, color = if (done) Page.SUCCES else androidx.compose.ui.graphics.Color.Unspecified)
                    }
                }
                if (d.mac == lastMac && shown.isNotEmpty()) Text(shown, fontSize = 16.sp, lineHeight = 21.sp,
                                                                color = if (bad) Page.ALERTE else Page.SUCCES,
                                                                modifier = Modifier.padding(start = 34.dp))
                }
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

/** Sonde depuis le téléphone, comme la station (menu 8.6) : station par /health ; autres par le ping du système, puis
 *  une connexion TCP sur les ports courants (acceptée ou refusée = allumée) ; tous les équipements en même temps. */
private suspend fun probeFromPhone(account: StationAccount, devices: List<WolDevice>): Map<String, String> =
    withContext(Dispatchers.IO) {
        coroutineScope {
            devices.map { d ->
                async {
                    d.mac to when {
                        d.station -> if (StationHttp(account.url, account.fingerprint, account.keyPin).health()) "on" else "off"   // i18n-ok
                        d.ip.isEmpty() -> "unknown"                                                                 // i18n-ok
                        reachable(d.ip) -> "on"                                                                     // i18n-ok
                        d.ping == false -> "unknown"                                                                // i18n-ok
                        else -> "off"                                                                               // i18n-ok
                    }
                }
            }.awaitAll().toMap()
        }
    }

private fun reachable(ip: String): Boolean {
    try {                                    // ping du système : sockets ICMP permis aux applications sur Android
        val p = ProcessBuilder("ping", "-c", "1", "-W", "1", ip).redirectErrorStream(true).start()   // i18n-ok
        if (p.waitFor(2, TimeUnit.SECONDS) && p.exitValue() == 0) return true
        p.destroy()
    } catch (e: Exception) {
        // pas de ping sur ce téléphone : on essaie la suite
    }
    try {
        if (InetAddress.getByName(ip).isReachable(800)) return true
    } catch (e: Exception) {
        // suite
    }
    for (port in Wol.TCP_PORTS) {
        try {
            Socket().use { it.connect(InetSocketAddress(ip, port), Wol.TCP_TIMEOUT_MS) }
            return true
        } catch (e: ConnectException) {
            if (Wol.refusedMeansUp(e.message)) return true
        } catch (e: Exception) {
            // délai dépassé : port filtré, machine peut-être éteinte
        }
    }
    return false
}

/** Adresses IPv4 du téléphone sur ses cartes qui ne sont pas un VPN (tun, ppp, wg, ipsec), puis même /24 que la
 *  station ; adresse de la station inconnue : repli sur « en Wi-Fi ». */
private fun onStationLan(context: Context, stationIp: String): Boolean {
    val addresses = try {
        NetworkInterface.getNetworkInterfaces()?.toList().orEmpty()
            .filter { it.isUp && !it.isLoopback && !VPN_NAMES.any { p -> it.name.startsWith(p) } }
            .flatMap { it.inetAddresses.toList() }
            .mapNotNull { a -> a.hostAddress?.takeIf { '.' in it && ':' !in it } }
    } catch (e: Exception) {
        emptyList()
    }
    return Wol.sameLan(addresses, stationIp) ?: isWifi(context)
}

private val VPN_NAMES = listOf("tun", "ppp", "wg", "ipsec", "tap")     // i18n-ok

private fun isWifi(context: Context): Boolean {
    val cm = context.getSystemService(ConnectivityManager::class.java) ?: return false
    val caps = cm.getNetworkCapabilities(cm.activeNetwork) ?: return false
    return caps.hasTransport(NetworkCapabilities.TRANSPORT_WIFI) || caps.hasTransport(NetworkCapabilities.TRANSPORT_ETHERNET)
}
