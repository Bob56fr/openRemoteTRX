// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.core

import android.Manifest
import android.content.Context
import android.content.Intent
import android.content.pm.PackageManager
import androidx.core.content.ContextCompat
import com.rfdiy.openremotetrx.logic.RigState
import com.rfdiy.openremotetrx.logic.TX_ORIGIN_APP
import com.rfdiy.openremotetrx.logic.Tr
import com.rfdiy.openremotetrx.protocol.SpectrumFrame
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/** Ce que les vues (écran, notification, voiture) observent. */
data class RigUi(
    val rig: RigState = RigState(),
    val station: StationAccount? = null,
    val muted: Boolean = false,
    /** Faux : micro non autorisé, réception seule. */
    val micAllowed: Boolean = true,
    /** Micro du casque Bluetooth : état lisible (vide si le réglage est désactivé). */
    val headsetMic: String = "",
    /** Message pour l'écran de la voiture (connexion refusée par Android, mot de passe absent…), vide sinon. */
    val carNotice: String = "",
    /** Android Auto a ouvert le lecteur (voiture connectée) : mode conduite automatique. */
    val carConnected: Boolean = false,
    /** « Je suis passager » : mode conduite levé jusqu'à la déconnexion de la voiture. */
    val passenger: Boolean = false,
    /** Radio du téléphone (sonde réseau) : type de réseau, niveau 4G / 5G ; null tant que rien n'est relevé. */
    val radio: com.rfdiy.openremotetrx.logic.RadioSample? = null,
)

/**
 * Point d'accès des vues à RigService, SEUL propriétaire de la connexion. Les vues observent `ui` et envoient des
 * intentions ; aucune ne garde d'état propre ni n'envoie de battement.
 */
object RigHub {
    private val _ui = MutableStateFlow(RigUi())
    val ui: StateFlow<RigUi> = _ui.asStateFlow()

    // Spectre HF : flux à part (jusqu'à 25 balayages par seconde) pour ne pas redessiner tout l'écran à chaque trame.
    private val _spectrum = MutableStateFlow<SpectrumFrame?>(null)
    val spectrum: StateFlow<SpectrumFrame?> = _spectrum.asStateFlow()
    @Volatile private var lastSeq: Long? = null

    /** Trame reçue (fil de WebRTC) : illisible ou plus ancienne que la dernière = jetée (canal non ordonné). */
    internal fun offerSpectrum(bytes: ByteArray) {
        val frame = SpectrumFrame.parse(bytes) ?: return
        if (!SpectrumFrame.newer(frame.seq, lastSeq)) return
        lastSeq = frame.seq
        _spectrum.value = frame
    }

    /** Nouvelle connexion : la station peut avoir redémarré et renuméroter ses balayages depuis 0 (page : idem). */
    internal fun resetSpectrum() {
        lastSeq = null
        _spectrum.value = null
    }

    /** Waterfall audio affiché : prise du son reçu ; `null` à la fermeture (aucun calcul quand il est caché). */
    fun startAudioTap(): AudioTap = AudioTap().also { tap -> service?.setAudioSink(tap) }

    fun stopAudioTap() { service?.setAudioSink(null) }

    private var spectrumWatchers = 0

    /**
     * Vue du spectre ouverte ou fermée : la station n'envoie les balayages qu'aux clients qui regardent. Plusieurs vues
     * peuvent regarder à la fois (petit waterfall de l'onglet Station, grand spectre, liste des spots) : on compte, et
     * seuls le premier abonnement et le dernier désabonnement partent vers la station (appelé sur le fil principal).
     */
    fun watchSpectrum(on: Boolean) {
        val before = spectrumWatchers > 0
        spectrumWatchers = maxOf(0, spectrumWatchers + if (on) 1 else -1)
        val now = spectrumWatchers > 0
        if (now == before) return
        if (!now) { _spectrum.value = null; lastSeq = null }
        service?.onRig { session, t -> session.watchSpectrum(t, now) }
    }

    // Waterfall du SDR (lot S1c-1) : lignes à part, comme le spectre HF, pour ne pas redessiner tout l'écran.
    private val _sdrLine = MutableStateFlow<com.rfdiy.openremotetrx.logic.SdrLine?>(null)
    val sdrLine: StateFlow<com.rfdiy.openremotetrx.logic.SdrLine?> = _sdrLine.asStateFlow()

    internal fun offerSdrLine(line: com.rfdiy.openremotetrx.logic.SdrLine) { _sdrLine.value = line }

    /** Vue du waterfall du SDR ouverte ou fermée (une seule vue à la fois dans l'application). */
    fun watchSdr(on: Boolean) {
        if (!on) _sdrLine.value = null
        service?.onRig { session, t -> session.sdrWatch(t, on) }
    }

    /** Écouter le son du SDR (seconde piste ; la station le coupe pendant toute émission). */
    fun sdrListen(on: Boolean) { service?.onRig { session, now -> session.sdrListen(now, on) } }

    /** Balance TRX / SDR du téléphone (-100 TRX seul … +100 SDR seul). */
    fun sdrBalance(balance: Int) { service?.setSdrBalance(balance) }
    fun sdrPriority(on: Boolean) { service?.setSdrPriority(on) }

    /** Refus d'un réglage du SDR lu : effacé. */
    fun sdrClearNotice() { service?.onRig { session, now -> session.sdrClearNotice(now) } }

    /** Réglage du SDR (`set`) ; n'agit jamais sur le poste. */
    private fun sdrSet(args: kotlinx.serialization.json.JsonObject) { service?.onRig { session, now -> session.sdrSet(now, args) } }

    /** Le SDR écoute `hz` (le centre suit si elle sort de la fenêtre, comme la page). */
    fun sdrTune(hz: Long, centerHz: Long?, spanHz: Long?) = sdrSet(com.rfdiy.openremotetrx.logic.Sdrs.tuneArgs(hz, centerHz, spanHz))

    fun sdrSet(name: String, value: Int) = sdrSet(kotlinx.serialization.json.JsonObject(mapOf(name to JsonPrimitive(value))))

    fun sdrSet(name: String, value: String) = sdrSet(kotlinx.serialization.json.JsonObject(mapOf(name to JsonPrimitive(value))))

    /** Réglage du spectre DU POSTE (mode, span, ref, speed) ; refusé par la station hors réception. */
    fun spectrumSet(name: String, value: String) = spectrumSet(name, JsonPrimitive(value))

    fun spectrumSet(name: String, value: Number) = spectrumSet(name, JsonPrimitive(value))

    private fun spectrumSet(name: String, value: JsonPrimitive) { service?.onRig { session, now -> session.spectrumSet(now, name, value) } }

    /** Réglages du téléphone lus par le service (fichier de préférences de l'application). */
    const val PREFS = "ui"
    const val PREF_DEVICE = "device_id"
    /** Sonde réseau : repérer les changements de cellule (autorisation de localisation, hors Google Play). */
    const val PREF_NET_CELLS = "net_cells"

    /** Identifiant d'appareil de la sonde réseau : 128 bits tirés au hasard UNE fois, rien de personnel. */
    fun deviceId(context: android.content.Context): String {
        val prefs = context.getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE)
        prefs.getString(PREF_DEVICE, null)?.takeIf { Regex("[0-9a-f]{32}").matches(it) }?.let { return it }
        val bytes = ByteArray(16).also { java.security.SecureRandom().nextBytes(it) }
        val id = bytes.joinToString("") { "%02x".format(it) }
        prefs.edit().putString(PREF_DEVICE, id).apply()
        return id
    }
    const val PREF_MEDIA_PTT = "media_ptt"
    const val PREF_HEADSET_MIC = "headset_mic"
    const val PREF_MIC_PROFILE = "mic_profile"
    const val PREF_MIC_ECHO = "mic_echo"
    const val PREF_MIC_NOISE = "mic_noise"
    const val PREF_DRIVING = "driving_manual"
    const val PREF_DRIVING_AUTO = "driving_auto"
    /** Groupes « Amis » dont l'opérateur veut les arrivées (étape 554) : ensemble d'identifiants de groupe. */
    const val PREF_FRIENDS_ALERTS = "friends_alert_groups"

    /** Groupes suivis pour les arrivées (vide = aucune alerte, valeur par défaut). */
    fun friendsAlertGroups(context: android.content.Context): Set<String> =
        context.getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE).getStringSet(PREF_FRIENDS_ALERTS, null)?.toSet().orEmpty()

    /** Prévenir (ou non) des arrivées d'amis dans le groupe [g] : gardé dans le téléphone et passé à la session. */
    fun setFriendsAlert(context: android.content.Context, g: String, on: Boolean) {
        val groups = friendsAlertGroups(context).let { if (on) it + g else it - g }
        context.getSharedPreferences(PREFS, android.content.Context.MODE_PRIVATE).edit().putStringSet(PREF_FRIENDS_ALERTS, groups).apply()
        service?.onRig { session, now -> session.friendsAlerts(now, groups) }
    }

    internal data class Request(val account: StationAccount, val password: String, val useMic: Boolean)

    @Volatile internal var pending: Request? = null
    @Volatile internal var service: RigService? = null

    internal fun publish(update: (RigUi) -> RigUi) {
        _ui.value = update(_ui.value)
    }

    /** Connexion : démarre le service au premier plan (application visible : exigé par Android 14+ pour le micro). */
    fun connect(context: Context, account: StationAccount, password: String, useMic: Boolean) {
        pending = Request(account, password, useMic)
        publish { it.copy(carNotice = "") }
        ContextCompat.startForegroundService(context, Intent(context, RigService::class.java).setAction(RigService.ACTION_CONNECT))
    }

    /**
     * Connexion choisie dans la voiture (Parcourir > Stations) : compte et mot de passe enregistrés sur le téléphone.
     * Android peut refuser de démarrer le service (application en arrière-plan) : message sur l'écran de la voiture.
     */
    internal fun connectFromCar(context: Context, accountId: String) {
        val store = AccountStore(context)
        val account = store.list().firstOrNull { it.id == accountId } ?: return carNotice(Tr.t("righub.unknown_station"))
        val busy = _ui.value.rig.status != com.rfdiy.openremotetrx.logic.LinkStatus.DISCONNECTED && service != null
        if (busy) {
            if (_ui.value.station?.id != accountId) carNotice(Tr.t("righub.disconnect_first", "name" to (_ui.value.station?.name ?: Tr.t("righub.the_station"))))
            return
        }
        val password = store.password(account) ?: return carNotice(Tr.t("righub.password_on_phone"))
        val mic = ContextCompat.checkSelfPermission(context, Manifest.permission.RECORD_AUDIO) == PackageManager.PERMISSION_GRANTED
        pending = Request(account, password, mic)
        publish { it.copy(carNotice = "") }
        val intent = Intent(context, RigService::class.java).setAction(RigService.ACTION_CONNECT)
        if (!RigMedia.startService(context, intent)) {
            pending = null
            carNotice(Tr.t("righub.car_start_refused"))
        }
    }

    internal fun carNotice(text: String) = publish { it.copy(carNotice = text) }

    /** Voiture connectée ou partie (RigAutoService) ; à la déconnexion, le mode passager retombe. */
    internal fun carConnected(on: Boolean) = publish { it.copy(carConnected = on, passenger = on && it.passenger) }

    /** « Je suis passager » : lève le mode conduite automatique pour cette connexion de la voiture. */
    fun setPassenger(on: Boolean) = publish { it.copy(passenger = on) }

    /** PTT. [origin] : `app` (écran du téléphone) ou `auto` (Android Auto) : statistiques d'usage seulement. */
    fun toggle(origin: String = TX_ORIGIN_APP) { service?.onRig { session, now -> session.pressPtt(now, origin) } }

    /** STOP : toujours transmis, armé ou non. */
    fun stop() { service?.onRig { session, now -> session.stop(now) } }

    /**
     * Application quittée (autre application, écran verrouillé) : si CE téléphone émet et que l'utilisateur n'a pas
     * choisi de rester en émission, retour en réception (STOP), noté au journal.
     */
    fun leaving(keepTransmitting: Boolean) {
        val ptt = _ui.value.rig.ptt ?: return
        if (keepTransmitting || !(ptt.mine && ptt.transmitting)) return
        service?.onRig { session, now -> session.stop(now, Tr.t("righub.left_during_tx")) }
    }

    fun setArmed(on: Boolean) { service?.onRig { session, now -> session.setArmed(now, on) } }

    fun releaseLocal() { service?.onRig { session, now -> session.releaseLocal(now) } }

    /** Nouvelle langue de l'application annoncée à la station connectée (`set_lang`, station 0.243.0+). */
    fun announceLang(lang: String) { service?.onRig { session, now -> session.setLang(now, lang) } }

    /** Visiteurs (opérateur seulement) : déconnecter, rouvrir après une surcharge, commutateur « Écoute des visiteurs ». */
    fun kickListener(account: String) { service?.onRig { session, now -> session.kickListener(now, account) } }

    fun reopenListeners() { service?.onRig { session, now -> session.reopenListeners(now) } }

    /** Profils d'égaliseur de l'opérateur rangés sur la station : la liste revient dans RigState.voiceProfiles. */
    fun saveVoiceProfile(name: String, settings: com.rfdiy.openremotetrx.logic.VoiceSettings) {
        val json = com.rfdiy.openremotetrx.logic.VoiceEq.toJson(com.rfdiy.openremotetrx.logic.VoiceEq.validate(settings))
        service?.onRig { session, now -> session.saveVoiceProfile(now, name, json) }
    }

    fun deleteVoiceProfile(name: String) { service?.onRig { session, now -> session.deleteVoiceProfile(now, name) } }

    /** Mesure de TOS (opérateur) : plan, lancement, annulation, dernière mesure ; tout revient dans RigState.swr*. */
    fun swrPlan(lowHz: Long, highHz: Long, points: Int, powerPct: Double) {
        service?.onRig { session, now -> session.swrPlan(now, lowHz, highHz, points, powerPct) }
    }

    fun swrStart(lowHz: Long, highHz: Long, points: Int, powerPct: Double) {
        service?.onRig { session, now -> session.swrStart(now, lowHz, highHz, points, powerPct) }
    }

    fun swrCancel() { service?.onRig { session, now -> session.swrCancel(now) } }

    /** Étalonnage du niveau d'émission numérique (lot N2b) : une émission de ce téléphone ; annuler = stop. */
    fun digitalCalibrate() { service?.onRig { session, now -> session.digitalCalibrate(now) } }

    fun digitalCalDismiss() { service?.onRig { session, now -> session.digitalCalDismiss(now) } }
    fun digitalCheck() { service?.onRig { session, now -> session.digitalCheck(now) } }
    fun digitalModLevelSet() { service?.onRig { session, now -> session.digitalModLevelSet(now) } }

    /** Manipulation CW (étape 413) : armement (prise d'émission normale), désarmement, palettes, réglages. */
    fun cwArm() { service?.cwArm() }
    fun cwDisarm() { service?.cwDisarm() }
    fun cwPress(paddle: com.rfdiy.openremotetrx.logic.Paddle, pressed: Boolean, atElapsedMs: Double) {
        service?.cwPress(paddle, pressed, atElapsedMs)
    }
    fun cwSettings(settings: com.rfdiy.openremotetrx.logic.CwSettings) { service?.cwSettings(settings) }

    fun swrLast() { service?.onRig { session, now -> session.swrLast(now) } }

    /** Synthèse du matériel de la station (opérateurs) : réponse dans RigState.hostSections. */
    fun hostInfo() { service?.onRig { session, now -> session.hostInfo(now) } }

    /** Réveil Wake-on-LAN d'un équipement de la liste, par la station (étape 428) : résultat dans RigState.wolNotice. */
    fun wolWake(mac: String) { service?.onRig { session, now -> session.wolWake(now, mac) } }
    fun wolProbe() { service?.onRig { session, now -> session.wolProbe(now) } }

    /** Banc du SQLvox (lot SV1, étape 497) : label voice ou other ; résultat dans RigState.sqlvoxNotice. */
    fun sqlvoxSample(label: String) { service?.onRig { session, now -> session.sqlvoxSample(now, label) } }

    /** Arrêt du PC de la station (administrateurs, étape 429) : résultat dans RigState.hostShutdownNotice. */
    fun hostShutdown() { service?.onRig { session, now -> session.hostShutdown(now) } }
    fun clearHostShutdownNotice() { service?.onRig { session, now -> session.clearHostShutdownNotice(now) } }

    fun setListenersOpen(on: Boolean) { service?.onRig { session, now -> session.setListenersOpen(now, on) } }

    /** Breizh Audio Box (opérateur) : volume retour et/ou « Direct », pris à la prochaine émission. */
    fun breizhSet(returnGainDb: Double? = null, bypass: Boolean? = null) {
        service?.onRig { session, now -> session.breizhSet(now, returnGainDb, bypass) }
    }

    fun breizhReactivate() { service?.onRig { session, now -> session.breizhReactivate(now) } }

    /** Avis de la station sur le poste (VOX, coupleur, TOS) : bandeau fermé par l'opérateur. */
    fun dismissRigNotice() { service?.onRig { session, now -> session.dismissRigNotice(now) } }
    /** Message du service d'accès par Internet : bandeau fermé par l'opérateur. */
    fun dismissServiceNotice() { service?.onRig { session, now -> session.dismissServiceNotice(now) } }
    /** Fenêtre du TOT du poste fermée (docs/tot-poste-cahier-des-charges.md). */
    fun dismissRigTot() { service?.onRig { session, now -> session.dismissRigTot(now) } }
    /** Réglages du poste pour le distant (docs/bascule-distant-cahier-des-charges.md) : fenêtre fermée sans rien
     *  écrire, ou « Régler le poste pour le distant » (la station choisit les valeurs et les remet à la fin). */
    fun dismissRigSettings() { service?.onRig { session, now -> session.dismissRigSettings(now) } }
    fun applyRigSettings() { service?.onRig { session, now -> session.applyRigSettings(now) } }
    /** Scan de fréquences (station 0.333.0+) : piloté par la station, le téléphone n'en est que la télécommande. */
    fun scanStart(choice: com.rfdiy.openremotetrx.logic.ScanChoice) { service?.onRig { session, now -> session.scanStart(now, choice) } }
    fun scanStop() { service?.onRig { session, now -> session.scanStop(now) } }
    fun scanSkip() { service?.onRig { session, now -> session.scanSkip(now) } }
    fun scanReturn() { service?.onRig { session, now -> session.scanReturn(now) } }
    fun scanQsy(hz: Long, mode: String?) { service?.onRig { session, now -> session.scanQsy(now, hz, mode) } }
    fun scanExclude(hz: Long, mode: String, skip: Boolean = false) { service?.onRig { session, now -> session.scanExclude(now, hz, mode, skip) } }
    fun scanUnexclude(hz: Long, mode: String) { service?.onRig { session, now -> session.scanUnexclude(now, hz, mode) } }
    fun scanTemplateSave(t: com.rfdiy.openremotetrx.protocol.ScanTemplate, replace: Boolean) { service?.onRig { session, now -> session.scanTemplateSave(now, t, replace) } }
    fun scanTemplateDelete(name: String) { service?.onRig { session, now -> session.scanTemplateDelete(now, name) } }
    // Allumage et extinction du poste (fonction « power », lot P3) : la station vérifie et fait tout
    fun powerOn() { service?.onRig { session, now -> session.powerOn(now, "button") } }
    fun powerOff() { service?.onRig { session, now -> session.powerOff(now) } }
    fun powerHide() { service?.onRig { session, now -> session.powerHide(now) } }
    fun clearPowerOffNotice() { service?.onRig { session, now -> session.clearPowerOffNotice(now) } }

    // Diffusion en direct (fonction « diffusion », opérateurs) : la station et son module font tout le travail
    fun diffusionStart(form: com.rfdiy.openremotetrx.logic.Diffusions.Form) { service?.onRig { session, now -> session.diffusionStart(now, form) } }
    fun diffusionConfirm(yes: Boolean) { service?.onRig { session, now -> session.diffusionConfirm(now, yes) } }
    fun diffusionStop() { service?.onRig { session, now -> session.diffusionStop(now) } }
    // Journal de trafic (lot J2) : tenu par la station
    // Réception SSTV (lot SS1c) : onglet affiché = mode SSTV ; galerie de la station
    /** Boutons « FT8 » / « SSTV » de la rangée des modes (lot W1c, décision 21) ; un mode du poste les quitte. */
    fun ft8Enter() { service?.onRig { session, now -> session.ft8Enter(now) } }
    /** Émission FT8 manuelle (lot W2b) : armer (n'émet rien), un message par créneau, STOP, arrêt après ce créneau. */
    fun ft8Arm(txHz: Int) { service?.onRig { session, now -> session.ft8Arm(now, txHz) } }
    fun ft8Send(message: String, parity: Int) { service?.onRig { session, now -> session.ft8Send(now, message, parity) } }
    fun ft8Stop() { service?.onRig { session, now -> session.ft8Stop(now) } }
    fun ft8StopAfter() { service?.onRig { session, now -> session.ft8StopAfter(now) } }
    /** QSO enchaîné par la station (lot W3b) : appel CQ ou réponse à un message décodé. */
    fun ft8QsoCq(parity: Int) { service?.onRig { session, now -> session.ft8QsoCq(now, parity) } }
    fun ft8QsoReply(row: com.rfdiy.openremotetrx.logic.Ft8Row) { service?.onRig { session, now -> session.ft8QsoReply(now, row) } }
    fun sstvEnter() { service?.onRig { session, now -> session.sstvEnter(now) } }
    fun sstvView(on: Boolean) { service?.onRig { session, now -> session.sstvView(now, on) } }
    fun sstvRefresh() { service?.onRig { session, now -> session.sstvRefresh(now) } }
    fun sstvOpen(e: com.rfdiy.openremotetrx.logic.SstvImage) { service?.onRig { session, now -> session.sstvOpen(now, e) } }
    fun sstvSave(e: com.rfdiy.openremotetrx.logic.SstvImage) { service?.onRig { session, now -> session.sstvSave(now, e) } }
    fun sstvClose() { service?.onRig { session, now -> session.sstvClose(now) } }
    fun sstvKeep(e: com.rfdiy.openremotetrx.logic.SstvImage) { service?.onRig { session, now -> session.sstvKeep(now, e) } }
    fun sstvDelete(e: com.rfdiy.openremotetrx.logic.SstvImage) { service?.onRig { session, now -> session.sstvDelete(now, e) } }
    /** Émission SSTV (lot SS2b) : photo préparée envoyée à la station (n'émet rien), TOT autorisé, image émise, STOP. */
    fun sstvTxPrepare(mode: com.rfdiy.openremotetrx.logic.SstvTxMode, png: ByteArray) { service?.onRig { session, now -> session.sstvTxPrepare(now, mode, png) } }
    fun sstvTxAck() { service?.onRig { session, now -> session.sstvTxAck(now) } }
    fun sstvTxDecline() { service?.onRig { session, now -> session.sstvTxDecline(now) } }
    fun sstvTxAskAgain() { service?.onRig { session, now -> session.sstvTxAskAgain(now) } }
    fun sstvTxSend(mode: String) { service?.onRig { session, now -> session.sstvTxSend(now, mode) } }
    fun sstvTxStop() { service?.onRig { session, now -> session.sstvTxStop(now) } }
    /** Gabarits de la station (lot SS4) : liste, téléchargement d'un gabarit pour le poser sur la photo. */
    fun sstvTemplates() { service?.onRig { session, now -> session.sstvTemplates(now) } }
    fun sstvTemplateFetch(t: com.rfdiy.openremotetrx.logic.SstvTemplate) { service?.onRig { session, now -> session.sstvTemplateFetch(now, t) } }

    fun journalSelect(activity: String) { service?.onRig { session, now -> session.journalSelect(now, activity) } }
    fun journalRefresh() { service?.onRig { session, now -> session.journalRefresh(now) } }
    fun journalOpen(q: com.rfdiy.openremotetrx.logic.JournalQso) { service?.onRig { session, now -> session.journalOpen(now, q) } }
    fun journalClose() { service?.onRig { session, now -> session.journalClose(now) } }
    fun journalMark() { service?.onRig { session, now -> session.journalMark(now) } }
    /** `form` : valeurs saisies dans la fiche (texte), converties en champs du QSO par [com.rfdiy.openremotetrx.logic.Journals.formFields]. */
    fun journalSave(activity: String, id: String?, revision: Int?, form: Map<String, String>, validate: Boolean) {
        val fields = com.rfdiy.openremotetrx.logic.Journals.formFields(form)
        service?.onRig { session, now -> session.journalSave(now, activity, id, revision, fields, validate) }
    }
    fun journalDelete(q: com.rfdiy.openremotetrx.logic.JournalQso) { service?.onRig { session, now -> session.journalDelete(now, q) } }
    fun journalHistory(activity: String, call: String) { service?.onRig { session, now -> session.journalHistory(now, activity, call) } }
    fun journalLookup(activity: String, call: String) { service?.onRig { session, now -> session.journalLookup(now, activity, call) } }
    fun journalSuggest(activity: String, text: String) { service?.onRig { session, now -> session.journalSuggest(now, activity, text) } }
    fun journalNote(activity: String, call: String, note: String) {
        service?.onRig { session, now -> session.journalNote(now, activity, call, note) }
    }
    fun diffusionReveal() { service?.onRig { session, now -> session.diffusionReveal(now) } }
    fun diffusionNewPassword() { service?.onRig { session, now -> session.diffusionNewPassword(now) } }
    fun diffusionForget() { service?.onRig { session, now -> session.diffusionForget(now) } }

    fun breizhLog() { service?.onRig { session, now -> session.breizhLog(now) } }

    /** FreeDV (opérateurs) : mode de la station en réception ; refusé par la station pendant l'émission. */
    fun freedvSet(on: Boolean) { service?.onRig { session, now -> session.freedvSet(now, on) } }
    /** Liste « Activité FreeDV » : QSY immédiat vers une fréquence (opérateurs ; refusé pendant l'émission). */
    fun freedvActivityQsy(hz: Long) { service?.onRig { session, now -> session.freedvActivityQsy(now, hz) } }

    // ---- sonde de qualité réseau (opérateurs) : statistiques, seuils, effacement, export anonyme
    fun netStats(days: Int) { service?.onRig { session, now -> session.netStats(now, days) } }

    fun netClear() { service?.onRig { session, now -> session.netClear(now) } }

    fun netThresholds(netType: String, rttWarn: Double, rttAlert: Double, lossWarn: Double, lossAlert: Double) {
        service?.onRig { session, now -> session.netThresholds(now, netType, rttWarn, rttAlert, lossWarn, lossAlert) }
    }

    fun netThresholdsReset(netType: String) { service?.onRig { session, now -> session.netThresholdsReset(now, netType) } }

    fun netVpnIgnore(address: String) { service?.onRig { session, now -> session.netVpnIgnore(now, address) } }

    fun netExport() { service?.onRig { session, now -> session.netExport(now) } }

    /** Export reçu en entier : à partager par l'écran (puis `netExportTaken`). */
    private val _netExport = MutableStateFlow<Pair<String, ByteArray>?>(null)
    val netExportReady: StateFlow<Pair<String, ByteArray>?> = _netExport.asStateFlow()
    internal fun offerNetExport(name: String, bytes: ByteArray) { _netExport.value = name to bytes }
    fun netExportTaken() { _netExport.value = null }

    /** « Signaler un problème » (lot A3) : texte préparé par la session, montré à l'utilisateur, puis envoyé tel quel. */
    private val _problemText = MutableStateFlow<String?>(null)
    val problemText: StateFlow<String?> = _problemText.asStateFlow()
    fun prepareProblemReport(description: String, device: String, screen: String) {
        service?.onRig { session, now -> _problemText.value = session.problemReport(now, description, device, screen) }
    }
    fun problemReportClosed() { _problemText.value = null }
    fun sendProblemReport(text: String) { service?.onRig { session, now -> session.sendProblemReport(now, text) } }

    fun setFrequency(hz: Long) { service?.onRig { session, now -> session.setFrequency(now, hz) } }

    fun setMode(mode: String) { service?.onRig { session, now -> session.setMode(now, mode) } }

    fun selectBand(key: String) { service?.onRig { session, now -> session.selectBand(now, key) } }

    fun recallMemory(id: String) { service?.onRig { session, now -> session.recallMemory(now, id) } }

    /** QSY sur un spot du Cluster DX (mode adapté au poste, puis fréquence). */
    fun qsySpot(id: Long) { service?.onRig { session, now -> session.qsySpot(now, id) } }

    // Présence de groupe « Amis » : relayée au module « presence » de la station, qui n'agit jamais sur le poste ;
    // le QSY vers un ami est confirmé par l'écran, refusé pendant l'émission, et passe par mode puis fréquence.
    fun friendsWatch(on: Boolean) { service?.onRig { session, now -> session.friendsWatch(now, on) } }
    fun friendsRefresh() { service?.onRig { session, now -> session.friendsRefresh(now) } }
    fun friendsAction(action: String, args: Map<String, Any?> = emptyMap()) {
        val json = kotlinx.serialization.json.JsonObject(args.mapNotNull { (k, v) ->
            when (v) {
                null -> null
                is Boolean -> k to kotlinx.serialization.json.JsonPrimitive(v)
                is Number -> k to kotlinx.serialization.json.JsonPrimitive(v)
                else -> k to kotlinx.serialization.json.JsonPrimitive(v.toString())
            }
        }.toMap())
        service?.onRig { session, now -> session.friendsAction(now, action, json) }
    }
    fun friendsJoin(url: String, name: String, level: String) { service?.onRig { session, now -> session.friendsJoin(now, url, name, level) } }
    fun friendsQsy(hz: Long, mode: String) { service?.onRig { session, now -> session.friendsQsy(now, hz, mode) } }
    fun friendsBack() { service?.onRig { session, now -> session.friendsBack(now) } }
    fun friendsDismiss() { service?.onRig { session, now -> session.friendsDismiss(now) } }

    // Monitoring inter-stations : relayé au module « monlink », qui n'agit jamais sur le poste ; la station qui aide
    // ne peut que lire et DEMANDER (mêmes actions que la page et le menu 6.5 d'openRemoteTRX Console).
    fun monitoringWatch(on: Boolean) { service?.onRig { session, now -> session.monitoringWatch(now, on) } }
    fun monitoringRefresh() { service?.onRig { session, now -> session.monitoringRefresh(now) } }
    fun monitoringAction(action: String, args: Map<String, Any?> = emptyMap()) {
        val json = toJson(args) as kotlinx.serialization.json.JsonObject
        service?.onRig { session, now -> session.monitoringAction(now, action, json) }
    }
    fun monitoringEvents(peer: String) { service?.onRig { session, now -> session.monitoringEvents(now, peer) } }
    fun monitoringReport(peer: String) { service?.onRig { session, now -> session.monitoringReport(now, peer) } }
    fun monitoringDismiss() { service?.onRig { session, now -> session.monitoringDismiss(now) } }
    private val _monitoringReport = MutableStateFlow<Pair<String, ByteArray>?>(null)
    /** Rapport de dépannage reçu en entier : à partager par l'écran (puis `monitoringReportTaken`). */
    val monitoringReportReady: StateFlow<Pair<String, ByteArray>?> = _monitoringReport.asStateFlow()
    internal fun offerMonitoringReport(name: String, bytes: ByteArray) { _monitoringReport.value = name to bytes }
    fun monitoringReportTaken() { _monitoringReport.value = null }

    /** Valeurs Kotlin (texte, nombre, booléen, Map, JsonElement) -> JSON, objets imbriqués compris (profil d'envoi). */
    private fun toJson(value: Any?): kotlinx.serialization.json.JsonElement = when (value) {
        null -> kotlinx.serialization.json.JsonNull
        is kotlinx.serialization.json.JsonElement -> value
        is Boolean -> kotlinx.serialization.json.JsonPrimitive(value)
        is Number -> kotlinx.serialization.json.JsonPrimitive(value)
        is Map<*, *> -> kotlinx.serialization.json.JsonObject(value.entries.filter { it.value != null }
            .associate { it.key.toString() to toJson(it.value) })
        else -> kotlinx.serialization.json.JsonPrimitive(value.toString())
    }

    fun setSquelch(value: Double) { service?.onRig { session, now -> session.setSquelch(now, value) } }

    fun setOffset(name: String, hz: Int) { service?.onRig { session, now -> session.setOffset(now, name, hz) } }

    fun setLevel(name: String, value: Double) { service?.onRig { session, now -> session.setLevel(now, name, value) } }

    fun saveMemory(name: String, hz: Long, mode: String, favorite: Boolean, id: String?) {
        service?.onRig { session, now -> session.saveMemory(now, name, hz, mode, favorite, id) }
    }

    fun deleteMemory(id: String) { service?.onRig { session, now -> session.deleteMemory(now, id) } }

    /** Bouton d'une fonction du poste (logic.Controls) ; refusé pendant l'émission. */
    fun pressControl(key: String) { service?.onRig { session, now -> session.pressControl(now, key) } }
    fun readFilterWidths() { service?.onRig { session, now -> session.readFilterWidths(now) } }
    fun setFilterWidth(filter: Int?, hz: Int) { service?.onRig { session, now -> session.setFilterWidth(now, filter, hz) } }

    /** Bips de fin (réglage commun de la station). */
    fun setBeep(name: String, value: Boolean) = setBeep(name, JsonPrimitive(value))

    fun setBeep(name: String, value: String) = setBeep(name, JsonPrimitive(value))

    fun setBeep(name: String, value: Int) = setBeep(name, JsonPrimitive(value))

    private fun setBeep(name: String, value: JsonPrimitive) { service?.onRig { session, now -> session.setBeeps(now, mapOf(name to value)) } }

    /** Réglage « PTT par le bouton du casque ou du volant » changé : session média ouverte ou fermée tout de suite. */
    fun mediaButtonsChanged() { service?.refreshMediaSession() }

    /** SELCALL de la station : armer sur un code, réarmer, désactiver, filtrage des tonalités. */
    fun selcallActivate(code: String) { service?.onRig { session, now -> session.selcallActivate(now, code) } }

    fun selcallRearm() { service?.onRig { session, now -> session.selcallRearm(now) } }

    fun selcallDeactivate() { service?.onRig { session, now -> session.selcallDeactivate(now) } }

    fun selcallOptions(filterMode: String? = null, attenuationDb: Int? = null, sendOnTxEnd: Boolean? = null, txLevelDbfs: Double? = null) {
        service?.onRig { session, now -> session.selcallOptions(now, filterMode, attenuationDb, sendOnTxEnd, txLevelDbfs) }
    }

    /** Réglage automatique du niveau de la trame d'après l'ALC : une émission (annuler = stop). */
    fun selcallCalibrate() { service?.onRig { session, now -> session.selcallCalibrate(now) } }

    /** Appel SELCALL manuel : une émission (annuler = stop). */
    fun selcallSend() { service?.onRig { session, now -> session.selcallSend(now) } }

    fun setMuted(on: Boolean) { service?.setMuted(on) ?: publish { it.copy(muted = on) } }

    fun disconnect(context: Context) {
        val s = service
        if (s != null) s.userDisconnect() else context.stopService(Intent(context, RigService::class.java))
    }
}
