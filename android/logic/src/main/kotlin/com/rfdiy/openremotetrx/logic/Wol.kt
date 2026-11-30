// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.ServerMessages
import com.rfdiy.openremotetrx.protocol.WolDevice
import kotlinx.serialization.builtins.ListSerializer
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.longOrNull
import kotlinx.serialization.json.put

/** Liste Wake-on-LAN gardée dans le téléphone pour UNE station (étape 428) : la dernière reçue et quand. */
data class WolCache(val devices: List<WolDevice> = emptyList(), val savedAtMs: Long = 0)

/**
 * Réveil Wake-on-LAN depuis le téléphone (étape 428, demande de l'utilisateur du 2026-11-30) : calculs seulement,
 * l'envoi UDP est dans core/WolSender. Paquet magique = 6 x FF puis 16 fois la MAC, en UDP port 9, vers la diffusion
 * générale, la diffusion du /24 de chaque adresse connue et l'adresse elle-même. Par le VPN la diffusion ne passe en
 * général pas : le réveil de la station éteinte se fait sur le Wi-Fi de la maison (ou par la box).
 */
object Wol {
    const val PORT = 9
    const val WAKE_WAIT_MS = 120_000L
    const val WAKE_POLL_MS = 3_000L
    const val PROBE_EVERY_MS = 5_000L
    /** Durée annoncée de la première vérification (décompte de la fenêtre) : ping 2 s + ports 5 x 0,6 s au pire. */
    const val FIRST_PROBE_S = 6
    /** « Envoyé ✓ » montré sur le bouton après un réveil, avant qu'il redevienne « Réveiller ». */
    const val SENT_SHOWN_MS = 4_000L
    /** Réponse de la station à `wol_wake` attendue au plus : au-delà, le bouton est rendu quand même. */
    const val STATION_ANSWER_MS = 5_000L
    /** Ports essayés quand le ping ne répond pas (même liste que la station, wol.TCP_PORTS) : une connexion acceptée
     *  OU refusée prouve que la machine est allumée (un Windows bloque le ping par défaut). */
    val TCP_PORTS = listOf(22, 80, 443, 445, 3389)
    const val TCP_TIMEOUT_MS = 600

    /** Refus de connexion = machine allumée (rien n'écoute sur ce port) ; délai dépassé = rien su. */
    fun refusedMeansUp(message: String?): Boolean =
        message?.let { "ECONNREFUSED" in it || "refused" in it.lowercase() } == true      // i18n-ok
    private val MAC = Regex("^[0-9A-Fa-f]{2}([:-]?[0-9A-Fa-f]{2}){5}$")
    private val IPV4 = Regex("^(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})\\.(\\d{1,3})$")

    /** 6 octets d'une MAC valide (ni nulle, ni de diffusion, ni de groupe) ; null sinon. */
    fun macBytes(mac: String): ByteArray? {
        if (!MAC.matches(mac.trim())) return null
        val hex = mac.trim().replace(":", "").replace("-", "")
        val bytes = ByteArray(6) { hex.substring(it * 2, it * 2 + 2).toInt(16).toByte() }
        if (bytes.all { it == 0.toByte() } || (bytes[0].toInt() and 1) == 1) return null
        return bytes
    }

    fun magicPacket(mac: String): ByteArray? {
        val m = macBytes(mac) ?: return null
        return ByteArray(6) { 0xFF.toByte() } + ByteArray(16 * 6) { m[it % 6] }
    }

    /** Adresse IPv4 PRIVÉE (10/8, 172.16/12, 192.168/16) ; null sinon (jamais une adresse d'Internet). */
    fun privateIp(text: String): List<Int>? {
        val m = IPV4.matchEntire(text.trim()) ?: return null
        val p = m.groupValues.drop(1).map { it.toInt() }
        if (p.any { it > 255 }) return null
        val private = p[0] == 10 || (p[0] == 172 && p[1] in 16..31) || (p[0] == 192 && p[1] == 168)
        return if (private) p else null
    }

    /** Destinations du paquet : diffusion générale, puis pour chaque adresse privée connue son /24 et elle-même. */
    fun targets(vararg addresses: String): List<String> {
        val out = mutableListOf("255.255.255.255")      // i18n-ok
        for (a in addresses) {
            val p = privateIp(a) ?: continue
            for (t in listOf("${p[0]}.${p[1]}.${p[2]}.255", p.joinToString("."))) if (t !in out) out += t
        }
        return out
    }

    /** Le téléphone est-il sur le réseau local de la station ? Vrai si l'une de ses adresses (cartes qui ne sont PAS
     *  un VPN) est dans le même /24 que `stationIp` (retour de l'utilisateur du 2026-11-30 : un autre Wi-Fi joint par le
     *  VPN n'est pas « la maison », le paquet de réveil n'y passe pas). `stationIp` qui n'est pas une adresse privée :
     *  null (inconnu). */
    fun sameLan(phoneAddresses: List<String>, stationIp: String): Boolean? {
        val ref = privateIp(stationIp) ?: return null
        return phoneAddresses.any { a -> privateIp(a)?.let { it.take(3) == ref.take(3) } == true }
    }

    /** Hôte d'une adresse de station « https://192.168.1.19:8443 » (pour viser son réseau). */
    fun hostOf(url: String): String =
        url.substringAfter("://").substringBefore('/').substringBefore('?').let {
            if (it.startsWith("[")) "" else it.substringBefore(':')
        }

    /** Arrêt du PC de la station (étape 429) : null = permis, sinon la clé du texte qui dit pourquoi c'est grisé.
     *  Exige une carte filaire, le Wake-on-LAN armé ET un réveil déjà réussi depuis ce téléphone (décision du 2026-11-30). */
    fun shutdownBlock(station: WolDevice?, provenAtMs: Long?): String? = when {
        station == null -> "wolviews.shutdown_unknown"                           // i18n-ok
        station.wifi != false -> "wolviews.shutdown_wifi"                         // i18n-ok
        station.wolArmed != true -> "wolviews.shutdown_unarmed"                   // i18n-ok
        provenAtMs == null || provenAtMs <= 0 -> "wolviews.shutdown_unproven"     // i18n-ok
        else -> null
    }

    private val LIST = ListSerializer(WolDevice.serializer())

    fun encode(cache: WolCache): String = buildJsonObject {
        put("saved_at", cache.savedAtMs)                                                       // i18n-ok
        put("devices", ServerMessages.json.encodeToJsonElement(LIST, cache.devices))           // i18n-ok
    }.toString()

    /** Liste gardée relue ; illisible = null (rien à proposer). */
    fun decode(text: String?): WolCache? = try {
        if (text.isNullOrEmpty()) null else {
            val obj = ServerMessages.json.parseToJsonElement(text).jsonObject
            WolCache(ServerMessages.json.decodeFromJsonElement(LIST, obj["devices"] ?: JsonArray(emptyList())),   // i18n-ok
                     (obj["saved_at"] as? JsonPrimitive)?.longOrNull ?: 0)                                      // i18n-ok
        }
    } catch (e: Exception) {
        null
    }
}
