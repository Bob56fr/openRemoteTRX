// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.core

import com.rfdiy.openremotetrx.logic.Tr
import com.rfdiy.openremotetrx.protocol.Fingerprint
import java.io.IOException
import java.net.URL
import java.security.KeyStore
import java.security.cert.CertPathValidatorException
import java.security.cert.CertificateException
import java.security.cert.X509Certificate
import javax.net.ssl.HostnameVerifier
import javax.net.ssl.HttpsURLConnection
import javax.net.ssl.SSLContext
import javax.net.ssl.SSLHandshakeException
import javax.net.ssl.TrustManagerFactory
import javax.net.ssl.X509TrustManager
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put

/** Échec d'un essai de connexion ; `code` : clé de Texts.LOSSES (network, auth, busy, http, pin…). */
class AttemptException(val code: String, val detail: String = "") : Exception(code)

/**
 * Requêtes HTTPS vers la station (GET /config, POST /offer). Avec une empreinte : SEUL ce certificat est accepté
 * (épinglage, nom d'hôte ignoré : un certificat auto-signé de la station porte rarement l'adresse utilisée).
 * Sans empreinte : vérification normale d'Android (autorité reconnue + nom d'hôte). Jamais « faire confiance à tout ».
 * `keyPin` (accès par Internet, sans empreinte de certificat) : vérification normale d'Android ET clé publique du
 * certificat identique à celle du QR code : même le relais, qui tient le nom, ne peut pas se faire passer pour la station.
 */
class StationHttp(private val baseUrl: String, fingerprint: String, keyPin: String = "") {
    private val pin = fingerprint.takeIf { it.isNotEmpty() }
    private val keyPinned = keyPin.takeIf { it.isNotEmpty() && pin == null }

    private class PinMismatch(val seen: String) : CertificateException("empreinte différente") // i18n-ok
    private class KeyMismatch(val seen: String) : CertificateException("clé différente") // i18n-ok

    // Épinglage voulu (alerte « CustomX509TrustManager » de lint) : seul le certificat dont l'empreinte SHA-256 est
    // exactement celle de l'appairage passe ; tout autre certificat, même valide ailleurs, est refusé.
    private val pinnedTrust: X509TrustManager? = pin?.let { expected ->
        object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
                throw CertificateException("non utilisé") // i18n-ok

            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                val leaf = chain?.firstOrNull() ?: throw CertificateException("aucun certificat") // i18n-ok
                val seen = Fingerprint.of(leaf.encoded)
                if (seen != expected) throw PinMismatch(seen)
            }

            override fun getAcceptedIssuers(): Array<X509Certificate> = emptyArray()
        }
    }

    // Clé épinglée : la chaîne passe d'abord la vérification d'Android (autorité, dates), puis la clé du certificat
    // de la station doit être exactement celle du QR code ; le nom d'hôte reste vérifié par Android.
    private val keyTrust: X509TrustManager? = keyPinned?.let { expected ->
        val system = TrustManagerFactory.getInstance(TrustManagerFactory.getDefaultAlgorithm()).run {
            init(null as KeyStore?)
            trustManagers.filterIsInstance<X509TrustManager>().first()
        }
        object : X509TrustManager {
            override fun checkClientTrusted(chain: Array<out X509Certificate>?, authType: String?) =
                throw CertificateException("non utilisé") // i18n-ok

            override fun checkServerTrusted(chain: Array<out X509Certificate>?, authType: String?) {
                system.checkServerTrusted(chain, authType)
                val leaf = chain?.firstOrNull() ?: throw CertificateException("aucun certificat") // i18n-ok
                val seen = Fingerprint.of(leaf.publicKey.encoded)
                if (seen != expected) throw KeyMismatch(seen)
            }

            override fun getAcceptedIssuers(): Array<X509Certificate> = system.acceptedIssuers
        }
    }

    private val sslContext: SSLContext? = (pinnedTrust ?: keyTrust)?.let { tm ->
        SSLContext.getInstance("TLS").apply { init(null, arrayOf(tm), null) }
    }

    /** Serveurs STUN annoncés par la station (vide si /config est indisponible : réseau local ou VPN). */
    fun iceServers(): List<String> = try {
        val (status, body) = request("GET", "/config", null)
        if (status != 200) emptyList() else {
            val arr = Json.parseToJsonElement(body).jsonObject["ice_servers"] as? JsonArray
            arr?.mapNotNull { (it as? JsonPrimitive)?.contentOrNull }?.take(8) ?: emptyList()
        }
    } catch (e: AttemptException) {
        if (e.code == "pin" || e.code == "keypin") throw e                            // empreinte différente : on s'arrête là, jamais d'offre
        emptyList()
    } catch (e: Exception) {
        emptyList()
    }

    /** POST /offer ; renvoie le SDP de réponse. 401 => auth, 403 => refused (message de la station), 503 => busy, autre => http. */
    fun offer(clientId: String, password: String, sdp: String, device: String = "", agent: String = ""): String {
        val body = buildJsonObject {
            put("client_id", clientId); put("password", password); put("sdp", sdp); put("type", "offer")
            // sonde réseau (station 0.106.0+) : appareil tiré au hasard, nom affiché à l'opérateur ; ignorés par une station plus ancienne
            if (device.isNotEmpty()) put("device", device)
            if (agent.isNotEmpty()) put("agent", agent)
            put("lang", Tr.stationLang)                                // textes de la station dans cette langue (0.236.0+, lot T1)
        }.toString()
        val (status, text) = request("POST", "/offer", body)
        // 403 / 503 avec {error, message} : accès refusé alors que le mot de passe est juste (visiteurs, station 0.71.0+)
        val reply = try { Json.parseToJsonElement(text).jsonObject } catch (e: Exception) { null }
        val error = (reply?.get("error") as? JsonPrimitive)?.contentOrNull ?: ""
        // station mise en sécurité (page de secours du superviseur, ORT-8008) : message entier, cause comprise (0.504.0+)
        val said = (reply?.get("message") as? JsonPrimitive)?.contentOrNull?.take(if (error == "safe_mode") 600 else 200) ?: ""
        when (status) {
            200 -> Unit
            401 -> throw AttemptException("auth")
            403 -> throw AttemptException("refused", said)
            503 -> throw AttemptException(if (error == "safe_mode") "safe_mode" else "busy", said)
            else -> throw AttemptException("http", "HTTP $status")
        }
        val obj = try { Json.parseToJsonElement(text).jsonObject } catch (e: Exception) { throw AttemptException("http", Tr.t("stationhttp.unreadable_reply")) }
        return (obj["sdp"] as? JsonPrimitive)?.contentOrNull ?: throw AttemptException("http", Tr.t("stationhttp.reply_without_sdp"))
    }

    /** Sonde réseau : GET /health (HTTPS, hors WebRTC), 3 s au plus ; vrai si la station répond. */
    fun health(): Boolean = try {
        request("GET", "/health", null, timeoutMs = 3000).first == 200
    } catch (e: Exception) {
        false
    }

    private fun request(method: String, path: String, body: String?, timeoutMs: Int = 0): Pair<Int, String> {
        val conn = try {
            URL(baseUrl + path).openConnection() as HttpsURLConnection
        } catch (e: Exception) {
            throw AttemptException("network", e.message ?: "")
        }
        try {
            sslContext?.let {
                conn.sslSocketFactory = it.socketFactory
                if (pin != null) conn.hostnameVerifier = HostnameVerifier { _, _ -> true }   // l'empreinte suffit
            }
            conn.requestMethod = method
            conn.connectTimeout = if (timeoutMs > 0) timeoutMs else 8000
            conn.readTimeout = if (timeoutMs > 0) timeoutMs else 10_000
            conn.useCaches = false
            if (body != null) {
                conn.doOutput = true
                conn.setRequestProperty("Content-Type", "application/json")
                conn.outputStream.use { it.write(body.toByteArray(Charsets.UTF_8)) }
            }
            val status = conn.responseCode
            val stream = if (status in 200..299) conn.inputStream else conn.errorStream
            val text = stream?.use { s -> s.readBytes().take(MAX_BODY).toByteArray().toString(Charsets.UTF_8) } ?: ""
            return status to text
        } catch (e: SSLHandshakeException) {
            val mismatch = generateSequence(e as Throwable) { it.cause }.filterIsInstance<PinMismatch>().firstOrNull()
            if (mismatch != null) throw AttemptException("pin", Tr.t("stationhttp.pin_seen", "fingerprint" to mismatch.seen.take(23)))
            val key = generateSequence(e as Throwable) { it.cause }.filterIsInstance<KeyMismatch>().firstOrNull()
            if (key != null) throw AttemptException("keypin", Tr.t("stationhttp.keypin_seen", "fingerprint" to key.seen.take(23)))
            // Sans empreinte, un certificat auto-signé (cas normal de la station) est refusé par Android.
            if (pin == null && generateSequence(e as Throwable) { it.cause }.any { it is CertPathValidatorException }) {
                throw AttemptException("untrusted")
            }
            throw AttemptException("network", Tr.t("stationhttp.tls_error", "error" to (e.message ?: "")).take(160))
        } catch (e: IOException) {
            throw AttemptException("network", (e.message ?: e.javaClass.simpleName).take(160))
        } finally {
            conn.disconnect()
        }
    }

    companion object {
        private const val MAX_BODY = 256 * 1024
    }
}
