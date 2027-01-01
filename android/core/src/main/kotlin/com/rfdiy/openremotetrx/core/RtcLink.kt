// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.core

import android.content.Context
import android.media.AudioAttributes
import com.rfdiy.openremotetrx.logic.Tr
import java.nio.ByteBuffer
import kotlin.coroutines.resume
import kotlin.coroutines.resumeWithException
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withContext
import kotlinx.coroutines.withTimeoutOrNull
import org.webrtc.AudioSource
import org.webrtc.AudioTrack
import org.webrtc.AudioTrackSink
import org.webrtc.DataChannel
import org.webrtc.ExternalAudioProcessingFactory
import org.webrtc.IceCandidate
import org.webrtc.MediaConstraints
import org.webrtc.MediaStream
import org.webrtc.MediaStreamTrack
import org.webrtc.PeerConnection
import org.webrtc.PeerConnectionFactory
import org.webrtc.RtpTransceiver
import org.webrtc.SdpObserver
import org.webrtc.SessionDescription
import org.webrtc.audio.JavaAudioDeviceModule
import com.rfdiy.openremotetrx.logic.MicProcessing

/**
 * Liaison WebRTC avec la station, comme la page : une piste audio dans chaque sens (micro FERMÉ tant que la
 * session ne l'ouvre pas, en TX confirmé), canal « control » en JSON, canal « spectrum » (binaire, non ordonné,
 * sans renvoi : un balayage perdu est remplacé par le suivant ; la station n'envoie rien sans `spectrum_watch`).
 *
 * Toutes les méthodes s'appellent sur le fil de RigService ; les rappels de WebRTC y sont renvoyés par `post`,
 * et ceux d'une liaison déjà fermée sont ignorés (numéro de génération).
 */
class RtcLink(
    context: Context,
    private val post: (() -> Unit) -> Unit,
    private val onMessage: (String) -> Unit,
    private val onClosed: (String) -> Unit,
    /** Balayage du spectre HF (binaire), sur le fil de WebRTC : à traiter vite (une copie, pas de calcul lourd). */
    private val onSpectrum: (ByteArray) -> Unit = {},
    /** Annulation d'écho et réduction de bruit du micro (profil choisi par l'utilisateur, logic.MicProfiles). */
    private val processing: MicProcessing = MicProcessing(echo = true, noise = true),
    /** Sonde réseau : identifiant d'appareil (tiré au hasard une fois) et nom affiché à l'opérateur. */
    private val device: String = "",
    private val agent: String = "",
) {
    private val factory: PeerConnectionFactory
    private var generation = 0
    private var pc: PeerConnection? = null
    private var dc: DataChannel? = null
    private var sc: DataChannel? = null
    private var cwc: DataChannel? = null                          // manipulation CW (étape 413) : vers la station seulement
    private var micSource: AudioSource? = null
    private var micTrack: AudioTrack? = null
    private var remoteTrack: AudioTrack? = null
    // Son du SDR (lot S1c-2) : seconde réception audio de l'offre, toujours demandée comme la page ; la station n'y met
    // le son que sur `sdr listen` et le coupe pendant toute émission.
    private var sdrTransceiver: RtpTransceiver? = null
    private var sdrTrack: AudioTrack? = null
    private var trxGain = 1.0                        // balance TRX / SDR (Sdrs.balanceGains), gardée d'une connexion à l'autre
    private var sdrGain = 1.0
    private var sink: AudioTrackSink? = null                       // waterfall audio : gardée d'une connexion à l'autre
    private var stereo: AudioTrackSink? = null                     // spatialisation (SpatialHub) : idem
    private var muted = false
    private var ducked = false                       // CW armée (étape 413) : son reçu atténué de 20 dB

    init {
        PeerConnectionFactory.initialize(PeerConnectionFactory.InitializationOptions.builder(context.applicationContext).createInitializationOptions())
        val adm = JavaAudioDeviceModule.builder(context.applicationContext)
            .setUseHardwareAcousticEchoCanceler(processing.echo)
            .setUseHardwareNoiseSuppressor(processing.noise)
            // Son de la station joué comme un média : haut-parleur, casque, Bluetooth ou voiture, volume « média ».
            // Toujours, même avec le micro du casque (pris en mode appel pendant l'émission seulement, RigService).
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH).build()
            )
            .createAudioDeviceModule()
        factory = PeerConnectionFactory.builder().setAudioDeviceModule(adm)
            .apply { voiceFx()?.let { setAudioProcessingFactory(it) } }
            .createPeerConnectionFactory()
    }

    /**
     * Un essai de connexion complet jusqu'à la réponse de la station. AttemptException en cas d'échec (la liaison
     * est alors déjà fermée). `useMic` faux : réception seule (pas d'autorisation du micro).
     */
    suspend fun open(account: StationAccount, password: String, useMic: Boolean) {
        close()
        val gen = ++generation
        val http = StationHttp(account.url, account.fingerprint, account.keyPin)
        val ice = withContext(Dispatchers.IO) { http.iceServers() }
        val gathered = CompletableDeferred<Unit>()
        val config = PeerConnection.RTCConfiguration(ice.map { PeerConnection.IceServer.builder(it).createIceServer() }).apply {
            sdpSemantics = PeerConnection.SdpSemantics.UNIFIED_PLAN
        }
        val peer = factory.createPeerConnection(config, object : PeerConnection.Observer {
            override fun onSignalingChange(s: PeerConnection.SignalingState?) {}
            override fun onIceConnectionChange(s: PeerConnection.IceConnectionState?) {
                if (s == PeerConnection.IceConnectionState.FAILED) closedBy(gen, "ice_failed")
            }
            override fun onConnectionChange(s: PeerConnection.PeerConnectionState?) {
                when (s) {
                    PeerConnection.PeerConnectionState.FAILED -> closedBy(gen, "connection_failed")
                    PeerConnection.PeerConnectionState.CLOSED -> closedBy(gen, "connection_closed")
                    else -> Unit
                }
            }
            override fun onIceConnectionReceivingChange(b: Boolean) {}
            override fun onIceGatheringChange(s: PeerConnection.IceGatheringState?) {
                if (s == PeerConnection.IceGatheringState.COMPLETE) gathered.complete(Unit)
            }
            override fun onIceCandidate(c: IceCandidate?) {}
            override fun onIceCandidatesRemoved(c: Array<out IceCandidate>?) {}
            override fun onAddStream(m: MediaStream?) {}
            override fun onRemoveStream(m: MediaStream?) {}
            override fun onDataChannel(d: DataChannel?) {}
            override fun onRenegotiationNeeded() {}
            override fun onTrack(t: RtpTransceiver?) {
                val track = t?.receiver?.track() as? AudioTrack ?: return
                val mid = runCatching { t.mid }.getOrNull()
                post {
                    if (gen != generation) return@post
                    val sdrMid = sdrTransceiver?.let { runCatching { it.mid }.getOrNull() }
                    if (mid != null && mid == sdrMid) {                  // son du SDR : sa propre piste, son volume
                        sdrTrack = track
                        track.setEnabled(!muted)
                        runCatching { track.setVolume(sdrVolume()) }
                        return@post
                    }
                    remoteTrack = track
                    track.setEnabled(!muted)
                    sink?.let { track.addSink(it) }
                    stereo?.let { track.addSink(it); track.setVolume(0.0) } ?: track.setVolume(rxVolume())
                }
            }
        }) ?: throw AttemptException("client_error", Tr.t("rtclink.webrtc_unavailable"))
        pc = peer

        if (useMic) {
            val constraints = MediaConstraints().apply {
                // Comme la page : pas de contrôle automatique de gain (il fausserait le niveau d'émission).
                optional.add(MediaConstraints.KeyValuePair("googAutoGainControl", "false"))
                optional.add(MediaConstraints.KeyValuePair("googEchoCancellation", processing.echo.toString()))
                optional.add(MediaConstraints.KeyValuePair("googNoiseSuppression", processing.noise.toString()))
                optional.add(MediaConstraints.KeyValuePair("googHighpassFilter", "true"))
            }
            val source = factory.createAudioSource(constraints)
            val track = factory.createAudioTrack("mic", source)
            track.setEnabled(false)                                   // FERMÉ tant que l'émission n'est pas confirmée
            micSource = source
            micTrack = track
            peer.addTrack(track, listOf("trx"))
        } else {
            peer.addTransceiver(
                MediaStreamTrack.MediaType.MEDIA_TYPE_AUDIO,
                RtpTransceiver.RtpTransceiverInit(RtpTransceiver.RtpTransceiverDirection.RECV_ONLY),
            )
        }

        // Seconde réception audio : le son du SDR (station 0.142.0+, fonction « sdr_audio ») ; sans effet ailleurs
        sdrTransceiver = runCatching {
            peer.addTransceiver(
                MediaStreamTrack.MediaType.MEDIA_TYPE_AUDIO,
                RtpTransceiver.RtpTransceiverInit(RtpTransceiver.RtpTransceiverDirection.RECV_ONLY),
            )
        }.getOrNull()

        val channel = peer.createDataChannel("control", DataChannel.Init())
            ?: throw fail("client_error", Tr.t("rtclink.no_control_channel"))
        dc = channel
        channel.registerObserver(object : DataChannel.Observer {
            override fun onBufferedAmountChange(amount: Long) {}
            override fun onStateChange() {
                if (channel.state() == DataChannel.State.CLOSED) closedBy(gen, "datachannel_closed")
            }
            override fun onMessage(buffer: DataChannel.Buffer) {
                if (buffer.binary) return
                val bytes = ByteArray(buffer.data.remaining()).also { buffer.data.get(it) }
                val text = String(bytes, Charsets.UTF_8)
                post { if (gen == generation) onMessage(text) }
            }
        })

        // Spectre HF : non ordonné, sans renvoi (comme la page) ; facultatif, le reste fonctionne sans lui.
        val spectrumInit = DataChannel.Init().apply { ordered = false; maxRetransmits = 0 }
        peer.createDataChannel("spectrum", spectrumInit)?.let { channel ->
            sc = channel
            channel.registerObserver(object : DataChannel.Observer {
                override fun onBufferedAmountChange(amount: Long) {}
                override fun onStateChange() {}
                override fun onMessage(buffer: DataChannel.Buffer) {
                    if (!buffer.binary || gen != generation) return
                    val bytes = ByteArray(buffer.data.remaining()).also { buffer.data.get(it) }
                    onSpectrum(bytes)
                }
            })
        }

        // Manipulation CW (étape 413) : non ordonné, sans renvoi (la station élimine les doublons de la fenêtre) ;
        // une station sans CW n'y lit rien
        cwc = peer.createDataChannel("cw", DataChannel.Init().apply { ordered = false; maxRetransmits = 0 })   // i18n-ok

        try {
            val offer = sdp { peer.createOffer(it, MediaConstraints()) }
            sdpSet { peer.setLocalDescription(it, offer) }
            withTimeoutOrNull(3000) { gathered.await() }            // la station attend un SDP complet
            val local = peer.localDescription?.description ?: throw AttemptException("client_error", Tr.t("rtclink.empty_offer"))
            val answer = withContext(Dispatchers.IO) { http.offer(account.user, password, local, device, agent) }
            if (gen != generation) throw AttemptException("client_error", Tr.t("rtclink.attempt_cancelled"))
            sdpSet { peer.setRemoteDescription(it, SessionDescription(SessionDescription.Type.ANSWER, answer)) }
        } catch (e: AttemptException) {
            if (gen == generation) close()
            throw e
        } catch (e: Exception) {
            if (gen == generation) close()
            throw AttemptException("client_error", (e.message ?: e.javaClass.simpleName).take(160))
        }
    }

    fun send(text: String): Boolean {
        val channel = dc ?: return false
        if (channel.state() != DataChannel.State.OPEN) return false
        return channel.send(DataChannel.Buffer(ByteBuffer.wrap(text.toByteArray(Charsets.UTF_8)), false))
    }

    /** Paquet du canal « cw » ; faux si le canal n'est pas (encore) ouvert : le paquet suivant porte la même fenêtre. */
    fun sendCw(text: String): Boolean {
        val channel = cwc ?: return false
        if (channel.state() != DataChannel.State.OPEN) return false
        return channel.send(DataChannel.Buffer(ByteBuffer.wrap(text.toByteArray(Charsets.UTF_8)), false))
    }

    fun setMicOpen(open: Boolean) {
        micTrack?.setEnabled(open)
        VoiceHub.setTx(open)                                        // traîne coupée, relecture arrêtée à la prise
        SpatialHub.setTx(open)
    }

    /**
     * Spatialisation : le son reçu part vers la sortie stéréo de l'application (`value`), la piste de WebRTC est mise
     * au volume 0 ; null = retour au son de WebRTC.
     */
    fun useStereo(value: AudioTrackSink?) {
        stereo?.let { old -> remoteTrack?.let { runCatching { it.removeSink(old) } } }
        stereo = value
        remoteTrack?.let { t ->
            runCatching {
                if (value != null) { t.addSink(value); t.setVolume(0.0) } else t.setVolume(rxVolume())
            }
        }
    }

    private fun rxVolume(): Double = (if (ducked) DUCK_VOLUME else 1.0) * trxGain

    private fun sdrVolume(): Double = (if (ducked) DUCK_VOLUME else 1.0) * sdrGain

    /** Balance TRX / SDR (lot S1c-2) : facteurs de volume des deux pistes (1 = plein). */
    fun setMix(trx: Double, sdr: Double) {
        trxGain = trx.coerceIn(0.0, 1.0)
        sdrGain = sdr.coerceIn(0.0, 1.0)
        remoteTrack?.let { t -> if (stereo == null) runCatching { t.setVolume(rxVolume()) } }
        sdrTrack?.let { t -> runCatching { t.setVolume(sdrVolume()) } }
    }

    /** CW armée (cahier CW § 6) : son reçu atténué de 20 dB, jamais coupé ; le retour local reste à part. */
    fun setDucked(value: Boolean) {
        ducked = value
        SpatialHub.setDucked(value)
        remoteTrack?.let { t -> if (stereo == null) runCatching { t.setVolume(rxVolume()) } }
        sdrTrack?.let { t -> runCatching { t.setVolume(sdrVolume()) } }
    }

    /** Sourdine de la réception (le volume se règle par les touches « média » du téléphone). */
    fun setMuted(value: Boolean) {
        muted = value
        SpatialHub.setMuted(value)
        remoteTrack?.setEnabled(!value)
        sdrTrack?.let { runCatching { it.setEnabled(!value) } }
    }

    /** Prise du son reçu (waterfall audio) ; null = débranchée. */
    fun setAudioSink(value: AudioTrackSink?) {
        sink?.let { old -> remoteTrack?.let { runCatching { it.removeSink(old) } } }
        sink = value
        value?.let { s -> remoteTrack?.let { runCatching { it.addSink(s) } } }
    }

    /** Ferme tout, micro d'abord ; les rappels de cette liaison seront ignorés. */
    fun close() {
        generation++
        micTrack?.setEnabled(false)
        VoiceHub.setTx(false)
        SpatialHub.setTx(false)
        dc?.let { d -> runCatching { d.unregisterObserver(); d.close(); d.dispose() } }
        dc = null
        sc?.let { d -> runCatching { d.unregisterObserver(); d.close(); d.dispose() } }
        sc = null
        cwc?.let { d -> runCatching { d.close(); d.dispose() } }
        cwc = null
        sink?.let { s -> remoteTrack?.let { runCatching { it.removeSink(s) } } }   // avant de libérer la piste
        stereo?.let { s -> remoteTrack?.let { runCatching { it.removeSink(s) } } }
        pc?.let { p -> runCatching { p.close(); p.dispose() } }
        pc = null
        micTrack?.let { t -> runCatching { t.dispose() } }
        micTrack = null
        micSource?.let { s -> runCatching { s.dispose() } }
        micSource = null
        remoteTrack = null
        sdrTrack = null
        sdrTransceiver = null
    }

    fun release() {
        close()
        SpatialHub.detach(this)
        runCatching { factory.dispose() }
        // JAMAIS voiceFx.destroy() : voir voiceFx() plus bas.
    }

    private fun closedBy(gen: Int, code: String) {
        post { if (gen == generation) onClosed(code) }
    }

    private fun fail(code: String, detail: String): AttemptException {
        close()
        return AttemptException(code, detail)
    }

    private suspend fun sdp(call: (SdpObserver) -> Unit): SessionDescription = suspendCancellableCoroutine { cont ->
        call(object : SdpObserver {
            override fun onCreateSuccess(d: SessionDescription?) {
                if (d != null) cont.resume(d) else cont.resumeWithException(AttemptException("client_error", Tr.t("rtclink.empty_offer")))
            }
            override fun onSetSuccess() {}
            override fun onCreateFailure(e: String?) = cont.resumeWithException(AttemptException("client_error", e ?: "offre"))
            override fun onSetFailure(e: String?) {}
        })
    }

    private suspend fun sdpSet(call: (SdpObserver) -> Unit): Unit = suspendCancellableCoroutine { cont ->
        call(object : SdpObserver {
            override fun onCreateSuccess(d: SessionDescription?) {}
            override fun onSetSuccess() = cont.resume(Unit)
            override fun onCreateFailure(e: String?) {}
            override fun onSetFailure(e: String?) = cont.resumeWithException(AttemptException("client_error", e ?: Tr.t("rtclink.sdp_refused")))
        })
    }

    private companion object {
        const val DUCK_VOLUME = 0.1                  // -20 dB
        private var voiceFx: ExternalAudioProcessingFactory? = null
        private var voiceFxTried = false

        /**
         * Égaliseur et effets de voix (VoiceHub) : après l'annulation d'écho, avant l'encodage Opus. UN SEUL par processus,
         * gardé jusqu'à sa fin : le code natif de stream-webrtc (1.3.10) tient un objet GLOBAL que `destroy()` libère sans
         * l'oublier ; la liaison suivante réutilisait l'objet libéré et la fermeture suivante le libérait deux fois
         * (SIGABRT dans ExternalAudioProcessingFactory.destroy, relevé par trx-journal-android le 2026-10-30, étape 95).
         * Appelé APRÈS PeerConnectionFactory.initialize (bibliothèque chargée) ; en cas d'échec, liaison sans égaliseur.
         */
        @Synchronized
        fun voiceFx(): ExternalAudioProcessingFactory? {
            if (voiceFxTried) return voiceFx
            voiceFxTried = true
            voiceFx = try {
                ExternalAudioProcessingFactory().apply {
                    setCapturePostProcessing(VoiceHub.processor)
                    setBypassFlagForCapturePost(false)
                    setRenderPreProcessing(VoiceHub.rxProcessor)            // débrouillage du scrambler (réception)
                    setBypassFlagForRenderPre(false)
                }
            } catch (e: Throwable) {                               // UnsatisfiedLinkError compris
                VoiceHub.unavailable(Tr.t("rtclink.eq_unavailable", "error" to e.javaClass.simpleName))
                null
            }
            return voiceFx
        }
    }
}
