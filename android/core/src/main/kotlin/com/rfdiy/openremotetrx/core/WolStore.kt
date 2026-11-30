// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.core

import android.content.Context
import com.rfdiy.openremotetrx.logic.Wol
import com.rfdiy.openremotetrx.logic.WolCache
import com.rfdiy.openremotetrx.protocol.WolDevice
import java.net.DatagramPacket
import java.net.DatagramSocket
import java.net.InetAddress
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

/**
 * Liste Wake-on-LAN de chaque station, gardée dans le téléphone (étape 428) : écrite à chaque liste reçue (hello,
 * `wol_devices`), relue sur l'écran de connexion pour rallumer la station éteinte ; effacée avec la station.
 */
class WolStore(context: Context) {
    private val prefs = context.getSharedPreferences("wol", Context.MODE_PRIVATE)

    fun load(stationId: String): WolCache? = Wol.decode(prefs.getString(stationId, null))

    /** Vrai si la liste a changé (date mise à jour à chaque réception quand même). */
    fun save(stationId: String, devices: List<WolDevice>, now: Long = System.currentTimeMillis()): Boolean {
        val changed = load(stationId)?.devices != devices
        prefs.edit().putString(stationId, Wol.encode(WolCache(devices, now))).apply()
        return changed
    }

    /** Réveil déjà réussi depuis ce téléphone : paquet envoyé station éteinte, puis station revenue (étape 429). */
    fun markProven(stationId: String, now: Long = System.currentTimeMillis()) {
        prefs.edit().putLong("$stationId.proven", now).apply()
    }

    fun provenAt(stationId: String): Long? = prefs.getLong("$stationId.proven", 0).takeIf { it > 0 }

    fun forget(stationId: String) { prefs.edit().remove(stationId).remove("$stationId.proven").apply() }
}

/** Envoi du paquet magique depuis le téléphone (UDP, diffusion permise) ; nombre d'envois réussis. */
object WolSender {
    suspend fun send(mac: String, targets: List<String>): Int = withContext(Dispatchers.IO) {
        val packet = Wol.magicPacket(mac) ?: return@withContext 0
        var sent = 0
        try {
            DatagramSocket().use { socket ->
                socket.broadcast = true
                for (t in targets) {
                    try {
                        socket.send(DatagramPacket(packet, packet.size, InetAddress.getByName(t), Wol.PORT))
                        sent++
                    } catch (e: Exception) {
                        // réseau injoignable pour cette adresse : on essaie les autres
                    }
                }
            }
        } catch (e: Exception) {
            return@withContext sent
        }
        sent
    }
}
