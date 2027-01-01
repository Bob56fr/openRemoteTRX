// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.ScanZone
import com.rfdiy.openremotetrx.protocol.Beeps
import com.rfdiy.openremotetrx.protocol.BreizhEvent
import com.rfdiy.openremotetrx.protocol.ServiceNotice
import com.rfdiy.openremotetrx.protocol.RigNotice
import com.rfdiy.openremotetrx.protocol.RigSettingsMessage
import com.rfdiy.openremotetrx.protocol.FreedvEvent
import com.rfdiy.openremotetrx.protocol.Bye
import com.rfdiy.openremotetrx.protocol.Command
import com.rfdiy.openremotetrx.protocol.ErrorMessage
import com.rfdiy.openremotetrx.protocol.Hello
import com.rfdiy.openremotetrx.protocol.Memory
import com.rfdiy.openremotetrx.protocol.Memories
import com.rfdiy.openremotetrx.protocol.ModuleMessage
import com.rfdiy.openremotetrx.protocol.NetEvent
import com.rfdiy.openremotetrx.protocol.NetPing
import com.rfdiy.openremotetrx.protocol.NetPong
import com.rfdiy.openremotetrx.protocol.PowerProgress
import com.rfdiy.openremotetrx.protocol.Protocol
import com.rfdiy.openremotetrx.protocol.ProtocolException
import com.rfdiy.openremotetrx.protocol.Result
import com.rfdiy.openremotetrx.protocol.Selcall
import com.rfdiy.openremotetrx.protocol.ServerMessages
import com.rfdiy.openremotetrx.protocol.State
import com.rfdiy.openremotetrx.protocol.SwrMessage
import com.rfdiy.openremotetrx.protocol.WolDevice
import com.rfdiy.openremotetrx.protocol.WolDevices
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.longOrNull

enum class LinkStatus { DISCONNECTED, CONNECTING, CONNECTED, RECONNECTING }

/** Sons de liaison (mêmes notes que la page) : perdue, rétablie, perdue pour de bon. */
enum class LinkAlert { LOST, RESTORED, FAILED, SELCALL_CALL,
    /** Breizh Audio Box perdu pendant MON émission : repli en direct (bip court du téléphone, jamais de la station). */
    BREIZH_FALLBACK,
    /** TOS élevé pendant MON émission (rig_notice swr_high) : bip triple ; la station ne coupe pas. */
    SWR_HIGH }

enum class LogLevel { INFO, WARN, BAD }

/** `help` : dépanneur ouvert sur l'explication (refus, échec de connexion ; lot D3b), "" sinon. */
data class LogLine(val atMs: Long, val text: String, val level: LogLevel, val help: String = "")

data class ReconnectInfo(val remainingS: Int, val attempts: Int, val windowS: Int, val lastError: String)

/** Ce que l'écran, la notification et (plus tard) la voiture affichent. Une seule source : RigSession. */
data class RigState(
    val status: LinkStatus = LinkStatus.DISCONNECTED,
    val hello: Hello? = null,
    val state: State? = null,
    val ptt: PttView? = null,
    val armed: Boolean = false,
    /** Faux si la station parle une autre version du protocole : réception et STOP seulement. */
    val protocolOk: Boolean = true,
    val reconnect: ReconnectInfo? = null,
    val rttMs: Int? = null,
    val log: List<LogLine> = emptyList(),
    /** Mémoires partagées de la station, favorites d'abord. */
    val memories: List<Memory> = emptyList(),
    /** Dernière fréquence et dernier mode par bande (gardés sur le téléphone). */
    val bandSpots: Map<String, BandSpot> = emptyMap(),
    /** Spots du Cluster DX reçus (vue du spectre ouverte), triés par fréquence. */
    val spots: List<Spot> = emptyList(),
    /** Santé des sources du Cluster DX (« green », « orange », « red », « off »), null = module muet. */
    val clusterHealth: String? = null,
    /** Dernier état des flux du Cluster DX (`cluster_status`) et son heure de réception (ms, horloge murale). */
    val clusterStatus: JsonObject? = null,
    val clusterStatusAtMs: Long = 0,
    /** 30 derniers spots toutes bandes (message « recent » du cluster, vue du spectre ou liste ouverte), le plus récent en tête. */
    val recentSpots: List<Spot> = emptyList(),
    /** SELCALL de la station (null : station sans SELCALL). */
    val selcall: SelcallStatus? = null,
    /** Compte VISITEUR (hello.role) : réception seule, commandes inertes. */
    val listener: Boolean = false,
    /** Visiteurs connectés, attente de l'opérateur, surcharge (state.presence) ; null = rien de la station. */
    val presence: PresenceUi? = null,
    /** Bips de fin d'émission de la station (null : station sans bips). */
    val beeps: BeepSettings? = null,
    /** Santé de la machine de la station (state.host) : petit bargraph ; null = visiteur ou station plus ancienne. */
    val host: HostHealth? = null,
    /** Synthèse du matériel (host_info) : null = pas demandée ou en cours ; vide = indisponible. */
    val hostSections: List<HostSection>? = null,
    /** Profils d'égaliseur du compte rangés sur la station ; null = station sans cette fonction (ou visiteur). */
    val voiceProfiles: List<VoiceProfile>? = null,
    /** Mesure de TOS : progression de MA mesure (messages « swr »), plan de la station, derniers choix, dernière mesure. */
    val swr: SwrProgress? = null,
    val swrPlan: SwrPlanView? = null,
    val swrChoices: Pair<Double, Int>? = null,
    val swrLast: SwrResult? = null,
    /** Équipements à réveiller (Wake-on-LAN, étape 428) : null = station sans cette fonction ou visiteur. */
    val wol: List<WolDevice>? = null,
    /** Résultat du dernier réveil demandé à la station (`wolNoticeBad` = refus). */
    val wolNotice: String = "",
    val wolNoticeBad: Boolean = false,
    /** État de chaque équipement sondé par la station (`wol_probe`) : MAC -> on / off / unknown ; null = pas encore. */
    val wolStates: Map<String, String>? = null,
    /** Arrêt du PC de la station (étape 429) : annoncé à CE compte (administrateur), résultat de la demande. */
    val hostShutdownOffered: Boolean = false,
    val hostShutdownNotice: String = "",
    val hostShutdownBad: Boolean = false,
    /** Banc du SQLvox (lot SV1, étape 497) : boutons « Voix » / « Pas voix » offerts à CE compte, dernier résultat. */
    val sqlvoxBench: Boolean = false,
    val sqlvoxNotice: String = "",
    val sqlvoxNoticeBad: Boolean = false,
    /** Breizh Audio Box (state.breizh) : null = station sans Breizh, ou visiteur. */
    val breizh: BreizhView? = null,
    /** Journal de la liaison avec Breizh (relu à la connexion, complété par breizh_event), le plus ancien en tête. */
    val breizhEvents: List<BreizhEntry> = emptyList(),
    /** Sonde réseau : la liaison de CE téléphone (state.net) ; null = station sans sonde. */
    val net: NetUi.View? = null,
    /** Statistiques de la sonde (net_stats) ; null = pas demandées ; `netStatus` = texte d'état (lecture, refus, export). */
    val netStats: NetUi.Stats? = null,
    val netStatus: String = "",
    /** Présence de groupe « Amis » (fonction « friends », opérateurs) ; null = pas offerte par la station. */
    val friends: FriendsState? = null,
    /** Monitoring inter-stations (fonction « monitoring », opérateurs) ; null = pas offert par la station. */
    val monitoring: MonitoringState? = null,
    /** Diffusion en direct (fonction « diffusion », opérateurs) ; null = pas offerte par la station, ou visiteur. */
    val diffusion: DiffusionState? = null,
    /** Journal de trafic (fonction « journal », opérateurs, lot J2) ; null = pas offert par la station, ou visiteur. */
    val journal: JournalState? = null,
    /** Réception SSTV (fonction « sstv », opérateurs, lot SS1c) ; null = pas offerte par la station, ou visiteur. */
    val sstv: SstvState? = null,
    /** Module SDR (fonction « sdr », opérateurs, lot S1c-1 du cahier du SDR) ; null = pas offert, ou visiteur. */
    val sdr: SdrStatus? = null,
    /** Mode FT8 de la station (fonction « ft8 », lot W1c, TOUS les comptes) ; null = pas offert par la station. */
    val ft8: Ft8View? = null,
    /** Boutons « FT8 » / « SSTV » de la rangée des modes (opérateurs, fonctions annoncées ; décision 21). */
    val digitalChips: List<String> = emptyList(),
    /** Étalonnage de l'émission numérique (fonction « digital_calibrate », opérateurs, lot N2b) : état connu de la
     *  station ; null = pas offert (station plus ancienne, visiteur). */
    val digitalCalState: com.rfdiy.openremotetrx.protocol.DigitalCalibrationState? = null,
    /** Étalonnage lancé par CE téléphone : progression et résultat ; null sinon. */
    val digitalCal: DigitalCalProgress? = null,
    /** Dernier contrôle des réglages avant émission (fonction « digital_check », lot N3b) ; null = pas encore fait. */
    val digitalCheck: DigitalCheckResult? = null,
    /** Niveau d'entrée du poste (hello.digital.mod_level) et bouton « Mettre … à 50 % » offert par la station
     *  (fonction « digital_mod_level », étape 609) ; dernier résultat de ce bouton. */
    val digitalModLevel: com.rfdiy.openremotetrx.protocol.DigitalModLevel? = null,
    val digitalModLevelOffered: Boolean = false,
    val modLevelSet: ModLevelSetResult? = null,
    /** Puissance maximale du poste (hello.max_power_w, 0 = inconnue) : watts de l'autorisation de l'étalonnage. */
    val maxPowerW: Int = 0,
    /** FreeDV RADE V1 en réception (state.freedv, TOUS les comptes) ; null = station sans FreeDV. */
    val freedv: FreeDvView? = null,
    /** Dernier refus du mode FreeDV (montré dans sa fenêtre, là où l'on a cliqué) ; vide sinon. */
    val freedvNotice: String = "",
    /** Activité FreeDV par fréquence (module « freedv_activity », TOUS les comptes) ; null = aucun message reçu. */
    val freedvActivity: FreeDvActivityView? = null,
    /** Dernier refus d'un QSY de la liste d'activité (montré dans la fenêtre FreeDV) ; vide sinon. */
    val freedvActivityNotice: String = "",
    /** Dernier avis de la station sur le poste (VOX coupé, coupleur, TOS élevé) : bandeau fermé d'un toucher ; vide sinon. */
    val rigNotice: String = "",
    /** L'avis est grave (VOX impossible à couper ou illisible, TOS élevé) : bandeau rouge, sinon orange. */
    val rigNoticeBad: Boolean = false,
    /** Message du service d'accès par Internet (hello.service_notice, station 0.516.0+) : bandeau fermé d'un toucher,
     *  revenu si le texte change ; vide sinon. */
    val serviceNotice: String = "",
    /** TOT du poste lu sur OFF à la connexion (rig_notice « rig_tot_off », station 0.245.0+) : fenêtre « J'ai compris » /
     *  « Quitter » en attente ; jamais montrée en mode conduite (elle attend l'écran du téléphone). */
    val rigTotOff: Boolean = false,
    /** Réglages de menu du poste pour le distant (station 0.328.0+) : fenêtre « Régler le poste pour le distant » en
     *  attente (null = rien à montrer ; jamais en mode conduite : elle attend l'écran du téléphone), ligne d'état. */
    val rigSettingsDialog: RigSettingsView? = null,
    val rigSettingsStatus: String = "",
    /** Scan de fréquences piloté par la station (fonction « scan », station 0.333.0+) : null = jamais vu à cette
     *  connexion ; `scanOffered` = bouton SCAN permis (opérateur) ; dernier refus de lancement. */
    val scan: ScanView? = null,
    /** Stations entendues du dernier scan (gardées jusqu'au scan suivant) et heure du téléphone de leur début. */
    val scanHeard: List<HeardRow> = emptyList(),
    val scanHeardSince: Long? = null,
    /** Fréquences sautées par le scan guidé (liste de la station) ; `scanExcludeOffered` = la station la gère. */
    val scanExcludes: List<com.rfdiy.openremotetrx.protocol.ScanExclude> = emptyList(),
    val scanExcludeOffered: Boolean = false,
    /** Modèles de scan de la station ; `scanTemplateOffered` = la station les gère (plage et modes au lancement). */
    val scanTemplates: List<com.rfdiy.openremotetrx.protocol.ScanTemplate> = emptyList(),
    val scanTemplateOffered: Boolean = false,
    val scanOffered: Boolean = false,
    /** Scan guidé par le waterfall du poste proposé par la station (fonction « scan_spectrum », 0.334.0+). */
    val scanSpectrumOffered: Boolean = false,
    /** Zones du scan proposées pour la fréquence du poste (fonction « scan_zone », 0.347.0+). */
    val scanZones: List<ScanZone> = emptyList(),
    val scanNotice: String = "",
    /** Allumage et extinction du poste (fonction « power », lot P3) : fenêtre « Allumage du TRX » (null = rien à
     *  montrer), bandeau « POSTE ÉTEINT » (null = poste allumé ou inconnu), choix de STOP maintenu 3 s, dernier refus
     *  de l'arrêt (montré dans sa fenêtre), titre d'Android Auto (null = titre habituel). */
    val powerDialog: PowerDialogView? = null,
    val powerBanner: PowerBanner? = null,
    val stopHold: StopHoldChoices = StopHoldChoices(false, ""),
    val powerOffNotice: String = "",
    val powerCarTitle: String? = null,
    /** Station mise en sécurité (étape 649) : texte du dernier refus `safe_mode` de `/offer` (vide = texte de
     *  l'application), null sinon ; effacé à la liaison, à une connexion demandée et à la déconnexion voulue. */
    val safeLockout: String? = null,
    /** Manipulation CW (étape 413) : état montré par l'onglet CW ; `offered` faux = onglet absent. */
    val cw: CwUi = CwUi(),
) {
    /** Station connectée qui connaît `set_lang` (0.243.0+) : un changement de langue lui est annoncé aussitôt. */
    val stationSetsLang: Boolean get() = status == LinkStatus.CONNECTED && hello?.offers("set_lang") == true
}

/**
 * Présence de groupe telle que reçue : `data` = vue de la station (action « view »), lue à `atWallMs` (heure du
 * téléphone) ; l'interface la met en forme avec [Friends.view]. `back` : un point de retour est retenu (« Retour »).
 */
data class FriendsState(
    val data: JsonObject? = null,
    val atWallMs: Long = 0,
    val back: Boolean = false,
    /** Statistiques de l'administrateur : (groupe, statistiques), après « stats ». */
    val stats: Pair<String, JsonObject>? = null,
    /** Invitation créée : (groupe, lien), à montrer ou partager une seule fois. */
    val invite: Pair<String, String>? = null,
    /** Dernier message pour l'opérateur (refus, adhésion envoyée…) ; vide = rien. */
    val notice: String = "",
)

/**
 * Monitoring inter-stations tel que reçu : `data` = vue du module (action « view ») ; `code` = code d'invitation à
 * dicter (après « invite ») ; `joined` = liaison demandée avec un code (empreinte à comparer) ; `events` = (station,
 * derniers événements reçus) ; `notice` = dernier refus ou message pour l'opérateur.
 */
data class MonitoringState(
    val data: JsonObject? = null,
    val code: String? = null,
    val joined: JsonObject? = null,
    val events: Pair<String, List<JsonObject>>? = null,
    val notice: String = "",
)

/** Profil d'égaliseur de l'opérateur, rangé sur la station (étape 102) ; `settings` revalidé à l'application. */
data class VoiceProfile(val name: String, val settings: JsonObject) {
    /** Réglages du profil, revalidés comme un fichier importé. */
    fun voiceSettings(): VoiceSettings = VoiceEq.validate(settings)
}

/**
 * Ce que la session demande à la couche Android (WebRTC). Appelé sur le fil de la session uniquement.
 * `close()` ferme la liaison SANS rappeler `onLinkClosed`.
 */
interface SessionLink {
    fun startAttempt()
    fun send(text: String): Boolean
    fun setMicOpen(open: Boolean)
    /** Paquet du canal « cw » (non ordonné, sans renvoi) ; faux si le canal n'est pas ouvert (Lite : jamais). */
    fun sendCw(text: String): Boolean = false
    fun close()
    fun alert(kind: LinkAlert)
}

/** Origine d'une prise d'émission (`origin` de `toggle`, `cw_arm`, `selcall_send`) : statistiques d'usage seulement. */
const val TX_ORIGIN_APP = "app"
const val TX_ORIGIN_AUTO = "auto"

/** Commandes de l'émission FT8 (lot W2b) : réponses lues par Ft8TxClient. */
private val FT8_TX_COMMANDS = setOf("ft8_arm", "ft8_send", "ft8_stop", "ft8_stop_after", "ft8_qso")

/** Commandes de l'émission SSTV (lot SS2b) : réponses lues par SstvTxClient. */
private val SSTV_TX_COMMANDS = setOf("sstv_upload", "sstv_tot_ack", "sstv_send", "sstv_stop")

/**
 * Session avec la station, reprise de la page (client.js, TrxClient) : messages, battements, micro, surveillance
 * de la liaison, reconnexion automatique, commandes en attente. Kotlin pur, piloté par des appels datés (`now` en
 * millisecondes monotones) : RigService l'appelle depuis UN seul fil, et les tests de panne la pilotent sans réseau.
 *
 * Sécurité : l'émission affichée vient TOUJOURS de `state.ptt` ; le micro n'est ouvert qu'en TX confirmé de ce
 * téléphone ; après une reconnexion, le téléphone est en réception et désarmé ; STOP est toujours permis.
 */
class RigSession(
    private val link: SessionLink,
    bandSpots: Map<String, BandSpot> = emptyMap(),
    /** Type de réseau du téléphone pour la sonde (lan, wifi, 4g, 5g, mobile, unknown) ; null = inconnu. */
    private val netType: () -> String? = { null },
    /** Radio du téléphone (lot 6) : lue UNE fois par résumé (les faits « changement » repartent à zéro chez l'appelant). */
    private val radio: () -> RadioSample? = { null },
    private val wall: () -> Long = System::currentTimeMillis,
) {
    /** Export anonyme de la sonde reçu en entier : (nom du fichier, contenu du zip), à partager par l'application. */
    var onNetExport: ((String, ByteArray) -> Unit)? = null
    /** Rapport de dépannage reçu d'une station suivie (monitoring), recollé : à partager par l'écran. */
    var onMonitoringReport: ((String, ByteArray) -> Unit)? = null
    /** Ligne du waterfall du SDR (lot S1c-1) : flux à part, jamais par `publish` (jusqu'à 15 lignes par seconde). */
    var onSdrLine: ((SdrLine) -> Unit)? = null
    var snapshot = RigState()
        private set
    var onChange: ((RigState) -> Unit)? = null
    /** Amis arrivés dans un groupe suivi (étape 554) : à signaler par une notification de l'application. */
    var onFriendsArrivals: ((List<FriendsArrivals.Arrival>) -> Unit)? = null
    /** Image SSTV complète téléchargée pour Photos (lot SS1c) : à ranger par l'application. */
    var onSstvSave: ((SstvImage, ByteArray) -> Unit)?
        get() = sstv.onSave
        set(value) { sstv.onSave = value }
    /** Image SSTV complète de la galerie qui manque au téléphone (lot SS1c) ; réglé par l'application. */
    var sstvWantSave: (SstvImage) -> Boolean
        get() = sstv.wantSave
        set(value) { sstv.wantSave = value }
    /** Mémoire des bandes modifiée : à enregistrer par l'application. */
    var onBandSpots: ((Map<String, BandSpot>) -> Unit)? = null
    private var bands = BandMemory(bandSpots)
    private var memories: List<Memory> = emptyList()
    private var spectrumWanted = false
    private var sdrOffered = false
    private var sdrWanted = false                       // vue du waterfall du SDR ouverte dans l'application
    private var sdrListenWanted = false                 // son du SDR demandé par l'opérateur (lot S1c-2)
    private var sdrStatus: SdrStatus? = null
    private val spotBook = SpotBook()
    private var clusterHealth: String? = null
    private var clusterStatus: JsonObject? = null
    private var clusterStatusAt = 0L
    private var beeps: BeepSettings? = null
    private var recentSpots: List<Spot> = emptyList()
    private var selcall: SelcallStatus? = null
    private var hostSections: List<HostSection>? = null
    private var voiceProfiles: List<VoiceProfile>? = null
    private var swr: SwrProgress? = null
    private var digitalCal: DigitalCalProgress? = null                 // étalonnage numérique lancé par ce téléphone
    private var digitalCalState: com.rfdiy.openremotetrx.protocol.DigitalCalibrationState? = null
    private var digitalCheck: DigitalCheckResult? = null                // dernier contrôle des réglages (lot N3b)
    private var modLevelSet: ModLevelSetResult? = null                  // « Mettre USB MOD Level à 50 % » (étape 609)
    private var swrPlan: SwrPlanView? = null
    private var swrChoices: Pair<Double, Int>? = null
    private var swrLast: SwrResult? = null
    private var breizhEvents: List<BreizhEntry> = emptyList()
    private var freedvNotice = ""
    private var freedvActivity: com.rfdiy.openremotetrx.protocol.FreedvActivity? = null
    private var freedvActivityNotice = ""
    private var rigNotice = ""
    private var rigNoticeBad = false
    private var serviceNotice = ""
    private var serviceNoticeClosed = ""
    private var rigTotOff = false
    // Réglages de menu du poste pour le distant (fonction « rig_settings », station 0.328.0+) : opérateurs seulement
    private var rigSettingsOffered = false
    // Scan de fréquences (fonction « scan », station 0.333.0+) : état vu par tous, commandes des opérateurs
    private var scanOffered = false
    private var scanMsg: com.rfdiy.openremotetrx.protocol.ScanMessage? = null
    private var scanSilence = true
    private var scanNotice = ""
    private var rigSettings: RigSettingsView? = null
    private var rigSettingsAsked = false               // fenêtre déjà montrée à cette connexion
    private var rigSettingsDialog = false              // fenêtre en attente d'un choix de l'opérateur
    private val net = NetClient()
    private var netOffered = false                   // la station a annoncé « netprobe » à la dernière connexion
    private var netStats: NetUi.Stats? = null
    private var netStatus = ""
    private var netExport: Pair<String, java.io.ByteArrayOutputStream>? = null
    private var friendsOffered = false                // la station a annoncé « friends » (opérateur) à la dernière connexion
    private var friendsData: JsonObject? = null
    private var friendsAt = 0L
    private var friendsBackPoint: JsonObject? = null
    private var friendsTarget: Pair<Long, String>? = null    // QSY confirmé, en attente du point de retour (qsy_mark)
    private var friendsStats: Pair<String, JsonObject>? = null
    private var friendsInvite: Pair<String, String>? = null
    private var friendsNotice = ""
    private var friendsJoinLevel: String? = null
    private var friendsInviteGroup = ""
    private var friendsWatching = false
    private var friendsAlertGroups: Set<String> = emptySet()    // groupes dont l'opérateur veut les arrivées (étape 554)
    private val friendsArrivals = FriendsArrivals()
    private var friendsAskedAt = Long.MIN_VALUE / 2
    private var monitoringOffered = false               // la station a annoncé « monitoring » (opérateur)
    private var diffusionOffered = false                // la station a annoncé « diffusion » (opérateur)
    private var diffusionSdrOffered = false             // … et « diffusion_sdr » (diffusion depuis le SDR, lot AN1b)
    private var diffusionAnalysisOffered = false        // … et « analysis » (analyse du signal, lot AN3b)
    private val journal = JournalClient()               // journal de trafic (fonction « journal », opérateurs)
    private val ft8 = Ft8Client()                       // mode FT8 de la station (fonction « ft8 », lot W1c)
    private val ft8Tx = Ft8TxClient()                   // émission FT8 manuelle (fonction « ft8_tx », lot W2b)
    private var sstvSawDigital = false                  // poste vu dans le mode numérique depuis le choix de SSTV
    private val sstv = SstvClient()                     // réception SSTV (fonction « sstv », opérateurs, lot SS1c)
    private val sstvTx = SstvTxClient()                 // émission SSTV (fonction « sstv_tx », lot SS2b)
    private var diffusionNotice = ""
    private var diffusionNoticeBad = false
    private var diffusionUser: String? = null           // identifiants des auditeurs révélés à la demande
    private var diffusionPassword: String? = null
    private var diffusionStartArgs: JsonObject? = null  // dernier lancement demandé (repris avec « confirm »)
    private var diffusionConfirm = false                // la station demande l'avertissement de responsabilité
    private var powerOffered = false                    // la station a annoncé « power » (opérateur)
    private var powerOnConnect = false                  // connexion DEMANDÉE : allumer le poste s'il est éteint (une fois)
    private var powerRun: PowerRun? = null
    private var powerOffNotice = ""
    private var wolDevices: List<WolDevice>? = null
    private var wolNotice = ""
    private var wolNoticeBad = false
    private var wolStates: Map<String, String>? = null
    private var wolProbeAt = Long.MIN_VALUE / 2
    private var hostShutdownOffered = false
    private var hostShutdownNotice = ""
    private var hostShutdownBad = false
    private var sqlvoxBench = false
    private var sqlvoxNotice = ""
    private var sqlvoxNoticeBad = false
    private var monitoringData: JsonObject? = null
    private var monitoringCode: String? = null
    private var monitoringJoined: JsonObject? = null
    private var monitoringEvents: Pair<String, List<JsonObject>>? = null
    private var monitoringNotice = ""
    private var monitoringWatching = false
    private var monitoringAskedAt = Long.MIN_VALUE / 2
    private var monitoringReport: Triple<String, String, java.io.ByteArrayOutputStream>? = null   // (station, nom, octets)

    private var status = LinkStatus.DISCONNECTED
    private var attemptActive = false
    private var helloDeadline: Long? = null
    private var windowS = 0
    private var reconnect: ReconnectPolicy? = null
    private var lastReconnectAlert = 0L
    private var lastAttemptError = ""
    private var safeLockout: String? = null
    private val heartbeat = HeartbeatPolicy()
    private var bye: Bye? = null                     // « bye » reçu : la fermeture qui suit ne relance pas de reconnexion
    private var lastForbiddenLog = Long.MIN_VALUE / 2
    private val watch = LinkWatch()
    private val arming = TxArming()
    private val cw = CwClient()                          // manipulation CW (étape 413)
    private var silenceAlerted = false
    private var hello: Hello? = null
    private var state: State? = null
    private var protocolOk = true
    private var nextId = 1
    private val pending = LinkedHashMap<Int, Pending>()
    private var lastPing = Long.MIN_VALUE
    private var rttMs: Int? = null
    private val log = ArrayDeque<LogLine>()

    private class Pending(val cmd: String, val sentAt: Long, val tag: String = "")
    private var fdvaTargetText = ""                    // fréquence du dernier QSY de la liste d'activité (journal)

    val connected: Boolean get() = status == LinkStatus.CONNECTED

    // ------------------------------------------------------------------ connexion

    /**
     * Connexion demandée par l'utilisateur. `windowS` : fenêtre de reconnexion automatique (0 = aucune) ;
     * `bandSpots` : mémoire des bandes de CETTE station (null = garder l'actuelle).
     */
    fun begin(now: Long, windowS: Int, bandSpots: Map<String, BandSpot>? = null) {
        if (bandSpots != null) bands = BandMemory(bandSpots)
        teardown()
        // Allumage du poste à la connexion (décision de l'utilisateur, 2026-11-19) : connexion DEMANDÉE seulement,
        // jamais une reconnexion automatique (elle passe par tick, pas par begin) ; décidé au premier « state »
        powerOnConnect = true
        reconnect = null
        safeLockout = null
        this.windowS = windowS.coerceIn(0, ReconnectPolicy.MAX_WINDOW_S)
        status = LinkStatus.CONNECTING
        attemptActive = true
        link.startAttempt()
        publish()
    }

    /** La station a accepté l'offre : le canal doit maintenant s'ouvrir (« hello »). */
    fun answered(now: Long) {
        if (!attemptActive) return
        helloDeadline = now + if (reconnect != null) ReconnectPolicy.HELLO_TIMEOUT_MS else HELLO_TIMEOUT_MS
    }

    /** Essai échoué avant « hello » : code de Texts.LOSSES (auth, busy, network, http, pin, no_hello, client_error…). */
    fun attemptFailed(now: Long, code: String, detail: String = "") {
        if (!attemptActive) return
        attemptActive = false
        helloDeadline = null
        link.setMicOpen(false)
        link.close()
        if (code == "safe_mode") safeLockout = detail
        val text = Texts.loss(code) + if (detail.isNotBlank() && code != "safe_mode") " ($detail)" else ""
        val r = reconnect
        if (r != null) {
            lastAttemptError = text
            // identifiants refusés, ou accès refusé (visiteurs) : on n'insiste jamais
            if (r.attemptFailed(now, authRefused = code == "auth" || code == "refused") == ReconnectOutcome.AUTH) {
                giveUp(now, if (code == "refused") (if (detail.isNotBlank()) Tr.t("rigsession.giveup_refused_detail", "detail" to detail)
                                                    else Tr.t("rigsession.giveup_refused"))
                            else Tr.t("rigsession.giveup_auth"))
            }
            publish(now)
            return
        }
        status = LinkStatus.DISCONNECTED
        log(Tr.t("rigsession.connect_failed", "cause" to text), LogLevel.BAD, Depanneur.connection())
        publish(now)
    }

    /** Liaison fermée par le réseau ou la station (canal fermé, ICE échoué, silence…). */
    fun onLinkClosed(now: Long, code: String) {
        if (!connected) {
            if (attemptActive) attemptFailed(now, code)
            return
        }
        val mine = mineActive()
        val farewell = bye
        teardown()
        val title = Texts.loss(code)
        if (farewell != null) {                                  // la station a dit pourquoi : pas de reconnexion automatique
            status = LinkStatus.DISCONNECTED
            log(Tr.t("rigsession.closed_by_station", "reason" to farewell.message.ifBlank { farewell.reason }), LogLevel.BAD)
            link.alert(LinkAlert.FAILED)
        } else if (windowS > 0) {
            reconnect = ReconnectPolicy(windowS, now)
            lastReconnectAlert = now
            lastAttemptError = ""
            status = LinkStatus.RECONNECTING
            log(Tr.t(if (mine) "rigsession.lost_reconnect_mine" else "rigsession.lost_reconnect",
                     "cause" to title, "seconds" to windowS), LogLevel.BAD)
            link.alert(LinkAlert.LOST)
        } else {
            status = LinkStatus.DISCONNECTED
            log(Tr.t("rigsession.lost", "cause" to title), LogLevel.BAD)
            link.alert(LinkAlert.FAILED)
        }
        publish(now)
    }

    /** Déconnexion voulue : jamais de reconnexion automatique. */
    fun disconnect(now: Long) {
        val was = status != LinkStatus.DISCONNECTED
        teardown()
        reconnect = null
        safeLockout = null
        net.forget()
        netOffered = false
        status = LinkStatus.DISCONNECTED
        if (was) log(Tr.t("rigsession.disconnected"), LogLevel.INFO)
        publish(now)
    }

    // ------------------------------------------------------------------ messages de la station

    fun onMessage(now: Long, text: String) {
        if (!attemptActive && !connected) return
        val msg = try {
            ServerMessages.decode(text)
        } catch (e: ProtocolException) {
            return                                              // message illisible : ignoré, comme la page
        }
        watch.onMessage(now)
        if (silenceAlerted) {
            silenceAlerted = false
            log(Tr.t("rigsession.station_back"), LogLevel.INFO)
            link.alert(LinkAlert.RESTORED)
        }
        when (msg) {
            is Hello -> onHello(now, msg)
            is State -> {
                state = msg
                afterState(now)
                powerAfterState(now, msg)
                if (bands.observe(now, msg.rig.frequencyHz, msg.rig.mode)) onBandSpots?.invoke(bands.spots)
            }
            is Result -> onResult(now, msg)
            is ErrorMessage -> log(if (msg.detail.isNotEmpty()) Tr.t("rigsession.station_error_detail", "code" to msg.code, "detail" to msg.detail)
                                  else Tr.t("rigsession.station_error", "code" to msg.code), LogLevel.WARN)
            is Memories -> memories = Radio.sortMemories(msg.items)
            is Beeps -> beeps = BeepSettings.parse(msg.settings)
            is Selcall -> onSelcall(SelcallStatus.parse(msg.status))
            is BreizhEvent -> onBreizhEvent(msg)
            is RigNotice -> onRigNotice(msg)
            is ServiceNotice -> serviceNotice = ServiceNotices.clean(msg.text)
            is RigSettingsMessage -> onRigSettings(msg)
            is com.rfdiy.openremotetrx.protocol.ScanMessage -> onScan(msg)
            is FreedvEvent -> onFreedvEvent(msg)
            is com.rfdiy.openremotetrx.protocol.SstvRx -> if (!listener) sstv.onRx(msg.raw, sstvSend(now))
            is com.rfdiy.openremotetrx.protocol.SstvTxMessage -> if (!listener) onSstvTx(now, msg)
            is com.rfdiy.openremotetrx.protocol.Ft8Decodes -> ft8.onDecodes(msg.raw)
            is com.rfdiy.openremotetrx.protocol.Ft8TxMessage -> if (!listener) onFt8Tx(now, msg)
            is NetPing -> link.send(Command.NetPong(msg.seq, msg.t, now).encode())      // écho immédiat, sans file d'attente
            is NetPong -> net.pong(msg.seq, msg.t, now)
            is NetEvent -> onNetEvent(msg)
            is PowerProgress -> onPowerProgress(msg)
            is WolDevices -> if (wolDevices != null) wolDevices = msg.devices          // liste changée au menu 8.6
            is com.rfdiy.openremotetrx.protocol.CwMessage -> if (!listener) cw.onMessage(msg.type, msg.raw)
            is com.rfdiy.openremotetrx.protocol.DigitalCalibrationMessage -> if (!listener) {
                val p = DigitalCals.progress(msg.raw)
                digitalCal = p
                p.calibration?.let { digitalCalState = it }
                if (p.finished) heartbeat.cancelGrace()
                if (p.state == "done") digitalCheck = null                // nouvel étalonnage : ancien contrôle caduc
            }
            is SwrMessage -> {
                val p = SwrUi.progress(msg.raw)
                swr = p
                p.result?.let { if (it.points.any { pt -> pt.swr != null }) swrLast = it }
            }
            is Bye -> {
                bye = msg
                log(Tr.t("rigsession.bye", "reason" to msg.message.ifBlank { msg.reason }), LogLevel.BAD)
            }
            is ModuleMessage -> {                                       // spots et santé du cluster ; autres modules : ignorés ici
                if (msg.module == "sdr") {                                  // waterfall du SDR (lot S1c-1)
                    val d = msg.data as? JsonObject
                    if (d != null && sdrOffered && !listener) {
                        Sdrs.parseLine(d)?.let { line -> if (sdrWanted) onSdrLine?.invoke(line); return }   // sans publish
                        Sdrs.parseState(d, sdrStatus)?.let { sdrStatus = it }
                    }
                }
                spotBook.apply(msg.data, wall())
                com.rfdiy.openremotetrx.protocol.FreedvActivity.of(msg.data)?.let { freedvActivity = it }   // toutes les 10 s
                Spots.recentOf(msg.data, wall())?.let { recentSpots = it }
                if (msg.module == "presence" && friendsOffered &&
                    ((msg.data as? JsonObject)?.get("kind") as? JsonPrimitive)?.contentOrNull == "friends_changed") friendsAsk(now)
                if (msg.module == "journal") (msg.data as? JsonObject)?.let { d -> journal.onModule(d) { c, t -> send(now, c, t) } }
                if (msg.module == "cluster") {
                    val data = msg.data as? JsonObject
                    (data?.get("health") as? JsonPrimitive)?.contentOrNull?.let { clusterHealth = it }
                    if ((data?.get("kind") as? JsonPrimitive)?.contentOrNull == "cluster_status") {
                        clusterStatus = data
                        clusterStatusAt = wall()
                    }
                }
            }
            else -> Unit                                         // type inconnu ou non affiché : ignoré
        }
        publish(now)
    }

    private fun onHello(now: Long, msg: Hello) {
        helloDeadline = null
        attemptActive = false
        hello = msg
        serviceNotice = ServiceNotices.clean(msg.serviceNotice)
        scanExcludes = msg.scanExcludes
        scanTemplates = msg.scanTemplates
        beeps = BeepSettings.parse(msg.beeps)
        selcall = SelcallStatus.parse(msg.selcall)
        digitalCalState = if (!msg.listener && msg.offers("digital_calibrate")) msg.digital?.calibration else null
        memories = Radio.sortMemories(msg.memories)
        safeLockout = null
        status = LinkStatus.CONNECTED
        // Langue (étape 576) : une station sans `lang_pt` a pris le français pour « pt » : l'anglais à la place
        val wantedLang = Tr.forStation(Tr.stationLang, msg.features)
        if (msg.offers("set_lang") && msg.lang.isNotEmpty() && msg.lang != wantedLang) send(now, Command.SetLang(wantedLang))
        // La station oublie l'abonnement avec la connexion : on le redemande si la vue du spectre est ouverte.
        if (spectrumWanted && msg.spectrum != null && msg.protocol == Protocol.VERSION) send(now, Command.SpectrumWatch(true))
        // Waterfall du SDR (lot S1c-1) : opérateurs, fonction « sdr » ; abonnement redemandé si la vue est ouverte
        sdrOffered = msg.protocol == Protocol.VERSION && !msg.listener && msg.offers("sdr")
        val sdrAudio = sdrOffered && msg.offers("sdr_audio")
        sdrStatus = if (sdrOffered) SdrStatus(watching = sdrWanted, audioOffered = sdrAudio) else null
        if (sdrOffered && sdrWanted) send(now, Command.Sdr("watch", JsonObject(mapOf("on" to JsonPrimitive(true)))), "watch")
        if (sdrAudio && sdrListenWanted) send(now, Command.Sdr("listen", JsonObject(mapOf("on" to JsonPrimitive(true)))), "listen")
        // Profils d'égaliseur de ce compte (opérateur) : relus à chaque connexion
        voiceProfiles = null
        if (msg.protocol == Protocol.VERSION && !msg.listener && msg.offers("voice_profiles")) send(now, Command.VoiceProfiles)
        // Journal de la liaison avec Breizh Audio Box : relu sur la station à chaque connexion
        breizhEvents = emptyList()
        if (msg.protocol == Protocol.VERSION && !msg.listener && msg.offers("breizh")) send(now, Command.BreizhLog)
        arming.onConnected()                                     // toujours désarmé à la connexion
        lastPing = now
        // Sonde réseau : battement et résumés si la station l'annonce ; résumés d'avant la coupure remis (opérateurs)
        netOffered = msg.protocol == Protocol.VERSION && msg.offers("netprobe")
        if (netOffered) {
            net.start(now)
            val backlog = net.backlog()
            if (backlog.isNotEmpty() && !msg.listener) send(now, Command.NetBacklog(kotlinx.serialization.json.JsonArray(backlog)))
        }
        protocolOk = msg.protocol == Protocol.VERSION
        // Présence de groupe : vue relue à chaque connexion (opérateurs seulement)
        friendsOffered = protocolOk && !msg.listener && msg.offers("friends")
        friendsData = null; friendsBackPoint = null; friendsTarget = null; friendsStats = null; friendsInvite = null
        friendsNotice = ""; friendsJoinLevel = null
        friendsArrivals.reset()                                     // première vue = référence, jamais d'alerte
        if (friendsOffered) friendsAsk(now)
        // Monitoring inter-stations : vue relue à chaque connexion (opérateurs seulement)
        monitoringOffered = protocolOk && !msg.listener && msg.offers("monitoring")
        monitoringData = null; monitoringCode = null; monitoringJoined = null; monitoringEvents = null
        monitoringNotice = ""; monitoringReport = null
        if (monitoringOffered) monitoringAsk(now)
        // Diffusion en direct : état dans chaque state ; rien de gardé d'une connexion à l'autre (mot de passe compris)
        diffusionOffered = protocolOk && !msg.listener && msg.offers("diffusion")
        diffusionSdrOffered = diffusionOffered && msg.offers("diffusion_sdr")
        diffusionAnalysisOffered = diffusionSdrOffered && msg.offers("analysis")
        diffusionNotice = ""; diffusionNoticeBad = false; diffusionUser = null; diffusionPassword = null
        diffusionStartArgs = null; diffusionConfirm = false
        // Journal de trafic : tenu par la station, relu à chaque connexion (opérateurs seulement)
        journal.reset(protocolOk && !msg.listener && msg.offers("journal")) { c, t -> send(now, c, t) }
        // Réception SSTV : galerie relue (images manquantes vers Photos), mode SSTV redemandé si l'onglet est ouvert
        sstv.reset(protocolOk && !msg.listener && msg.offers("sstv")) { c, t -> send(now, c, t) }
        sstvSawDigital = false
        sstvTx.reset(protocolOk && !msg.listener && msg.offers("sstv_tx"))
        sstv.setTemplatesOffered(protocolOk && !msg.listener && msg.offers("sstv_templates"))   // gabarits (lot SS4)
        // Mode FT8 : état dans chaque state (visiteurs compris) ; derniers créneaux renvoyés par la station
        ft8.reset(protocolOk && msg.offers("ft8"))
        ft8Tx.reset()
        // Allumage et extinction du poste : opérateurs seulement
        powerOffered = protocolOk && !msg.listener && msg.offers("power")
        powerRun = null; powerOffNotice = ""
        // Réglages de menu du poste : fenêtre une fois par connexion (comme la page)
        rigSettingsOffered = protocolOk && !msg.listener && msg.offers("rig_settings")       // i18n-ok
        rigSettings = null; rigSettingsAsked = false; rigSettingsDialog = false
        // Scan de fréquences : bouton pour les opérateurs ; l'état (bandeau) arrive à tous par le message « scan »
        scanOffered = protocolOk && !msg.listener && msg.offers("scan")       // i18n-ok
        scanMsg = null; scanNotice = ""
        // Wake-on-LAN (étape 428) : liste de la station, opérateurs seulement ; gardée par l'application (core/WolStore)
        wolDevices = if (protocolOk && !msg.listener && msg.offers("wol")) msg.wol?.devices.orEmpty() else null   // i18n-ok
        wolNotice = ""; wolNoticeBad = false; wolStates = null
        hostShutdownOffered = protocolOk && !msg.listener && msg.offers("host_shutdown")      // i18n-ok
        hostShutdownNotice = ""; hostShutdownBad = false
        sqlvoxBench = protocolOk && !msg.listener && msg.offers("sqlvox_bench")      // i18n-ok
        sqlvoxNotice = ""; sqlvoxNoticeBad = false
        cw.offered(protocolOk && !msg.listener && msg.offers("cw"))     // i18n-ok
        if (!protocolOk) {
            log(Tr.t("rigsession.protocol_mismatch", "station" to msg.protocol, "app" to Protocol.VERSION), LogLevel.BAD)
        } else {
            log(if (msg.version.isNotEmpty()) Tr.t("rigsession.connected_version", "version" to msg.version)
                else Tr.t("rigsession.connected"), LogLevel.INFO)
        }
        val r = reconnect
        if (r != null) {
            reconnect = null
            log(Tr.plural("rigsession.reconnected", r.attempts, "seconds" to r.elapsedS(now)), LogLevel.INFO)
            link.alert(LinkAlert.RESTORED)                       // la station est en RÉCEPTION : rien ne reprend tout seul
        }
        afterState(now)
    }

    private fun onResult(now: Long, msg: Result) {
        val entry = msg.id?.let { pending.remove(it) } ?: return
        if (entry.cmd == "get_state") {
            rttMs = (now - entry.sentAt).toInt()
            return
        }
        if (entry.cmd == "cw_arm") {                            // manipulation CW : armée seulement sur accord de la station
            if (msg.ok) {
                val (carrier, delay) = cwArmInfo(msg.raw)
                cw.armResult(true, "", carrier, delay)
            } else {
                heartbeat.cancelGrace()
                cw.armResult(false, refusalOf(msg), null, null)
                log(Tr.t("cw.refused", "detail" to refusalOf(msg)), LogLevel.WARN, Depanneur.link("refus." + msg.reason))
            }
            afterState(now)
            publish(now)
            return
        }
        if (entry.cmd == "digital_mod_level_set") {            // niveau du poste à 50 % : résultat et nouvel état
            modLevelSet = DigitalCals.modLevelSet(msg.raw, msg.ok, msg.reason, msg.detail)
            DigitalCals.state(msg.raw["calibration"] as? JsonObject)?.let { digitalCalState = it }
            if (msg.ok) {
                digitalCheck = null; digitalCal = null                   // ancien contrôle et ancien avis caducs
                val label = hello?.digital?.modLevel?.label.orEmpty()
                log(DigitalCals.modLevelSetText(modLevelSet!!, label), LogLevel.INFO)
                if (modLevelSet!!.changed) {                             // niveau changé : contrôle refait aussitôt
                    publish(now)
                    digitalCheck(now)
                    return
                }
            } else {
                log(Tr.t("digitalcal.mod_set_refused", "detail" to refusalOf(msg)), LogLevel.WARN, Depanneur.link("refus." + msg.reason))
            }
            publish(now)
            return
        }
        if (entry.cmd == "digital_check") {                    // contrôle des réglages : résultat et nouvel état
            digitalCheck = DigitalCals.check(msg.raw, msg.ok, msg.reason, msg.detail).copy(atMs = wall())
            DigitalCals.state(msg.raw["calibration"] as? JsonObject)?.let { digitalCalState = it }
            publish(now)
            return
        }
        if (entry.cmd == "digital_calibrate") {                // étalonnage : la progression arrive par « digital_calibration »
            if (!msg.ok) {
                heartbeat.cancelGrace()
                digitalCal = DigitalCalProgress("failed", reason = msg.reason, detail = msg.detail)
                log(Tr.t("digitalcal.refused", "detail" to refusalOf(msg)), LogLevel.WARN, Depanneur.link("refus." + msg.reason))
            }
            publish(now)
            return
        }
        if (entry.cmd.startsWith("swr_")) {                     // mesure de TOS : plan, derniers choix, dernière mesure
            if (msg.ok) {
                (msg.raw["plan"] as? JsonObject)?.let { if (entry.cmd == "swr_plan") swrPlan = SwrUi.planView(it) }
                (msg.raw["choices"] as? JsonObject)?.let { c ->
                    val power = (c["power_pct"] as? JsonPrimitive)?.contentOrNull?.toDoubleOrNull()
                    val points = (c["points"] as? JsonPrimitive)?.contentOrNull?.toIntOrNull()
                    if (power != null && points != null) swrChoices = power to points
                }
                if (entry.cmd == "swr_last") SwrUi.result(msg.raw["last"])?.let { swrLast = it }
            } else {
                log(Tr.t("rigsession.swr_refused", "detail" to refusalOf(msg)), LogLevel.WARN)
                if (entry.cmd == "swr_start") swr = null
            }
            publish(now)
            return
        }
        if (entry.cmd.startsWith("voice_profile")) {              // liste à jour après lecture, ajout ou suppression
            if (msg.ok) voiceProfiles = parseVoiceProfiles(msg.raw["profiles"]) ?: voiceProfiles
            else log(Tr.t("rigsession.voice_profiles_refused", "detail" to msg.detail.ifEmpty { refusalOf(msg) }), LogLevel.WARN)
            publish(now)
            return
        }
        if (entry.cmd.startsWith("breizh_")) {                  // Breizh Audio Box : journal, réactivation, réglages
            if (!msg.ok) {
                log(Tr.t("rigsession.breizh_refused", "detail" to refusalOf(msg)), LogLevel.WARN)
            } else if (entry.cmd == "breizh_log") {
                (msg.raw["entries"] as? kotlinx.serialization.json.JsonArray)?.let { list ->
                    breizhEvents = list.mapNotNull { item ->
                        val o = item as? JsonObject ?: return@mapNotNull null
                        fun f(k: String) = (o[k] as? JsonPrimitive)?.contentOrNull
                        val event = f("event") ?: return@mapNotNull null
                        BreizhEntry(f("t").orEmpty(), event, f("detail").orEmpty().take(300))
                    }.takeLast(Breizhs.EVENTS_MAX)
                }
            } else if (entry.cmd == "breizh_reactivate") {
                val pending = (msg.raw["pending"] as? JsonPrimitive)?.contentOrNull == "true"
                log(Tr.t(if (pending) "rigsession.breizh_pending" else "rigsession.breizh_resumed"), LogLevel.INFO)
            }
            publish(now)
            return
        }
        if (entry.cmd in FT8_TX_COMMANDS) {                     // émission FT8 : refus montré dans l'onglet et le journal
            ft8Tx.onResult(entry.cmd, msg.ok) { refusalOf(msg) }
            if (!msg.ok) {
                heartbeat.cancelGrace()
                log(Tr.t("ft8.tx_refused_log", "detail" to refusalOf(msg)), LogLevel.WARN, Depanneur.link("refus." + msg.reason))
            } else if (entry.cmd == "ft8_arm") log(Tr.t("ft8.tx_armed_log"), LogLevel.INFO)
            publish(now)
            return
        }
        if (entry.cmd == "ft8_set") {                           // mode FT8 : refus montré dans l'onglet et le journal
            ft8.onResult(msg.ok) { refusalOf(msg) }
            if (msg.ok) log(Tr.t(if (entry.tag == "true") "rigsession.ft8_on" else "rigsession.ft8_off"), LogLevel.INFO)
            else log(Tr.t("rigsession.ft8_refused", "detail" to refusalOf(msg)), LogLevel.WARN)
            publish(now)
            return
        }
        if (entry.cmd == "freedv_set") {                        // mode FreeDV : refus montré dans sa fenêtre
            if (msg.ok) {
                freedvNotice = ""
                log(Tr.t(if (entry.tag == "true") "rigsession.freedv_on" else "rigsession.freedv_off"), LogLevel.INFO)
            } else {
                freedvNotice = refusalOf(msg)
                log(Tr.t("rigsession.freedv_refused", "detail" to freedvNotice), LogLevel.WARN)
            }
            publish(now)
            return
        }
        if (entry.cmd == "sdr") {                                     // réglage du SDR (lot S1c-1)
            sdrStatus?.let { cur ->
                sdrStatus = if (entry.tag == "listen") {                  // écoute : état confirmé par la station
                    val on = msg.ok && (msg.raw["on"] as? JsonPrimitive)?.contentOrNull == "true"
                    if (!msg.ok) sdrListenWanted = false
                    cur.copy(listening = on, notice = if (msg.ok) cur.notice else refusalOf(msg))
                }
                else if (!msg.ok) cur.copy(notice = refusalOf(msg))
                else if (entry.tag == "set") Sdrs.stateOfResult(msg.raw)?.let { Sdrs.parseState(it, cur.copy(notice = "")) } ?: cur.copy(notice = "")
                else cur
            }
            if (!msg.ok) log(refusalOf(msg), LogLevel.WARN, Depanneur.link("refus." + msg.reason))
            publish(now)
            return
        }
        if (entry.cmd == "monitoring") {
            onMonitoringResult(now, entry.tag, msg)
            publish(now)
            return
        }
        if (entry.cmd == "diffusion") {
            onDiffusionResult(entry.tag, msg)
            publish(now)
            return
        }
        if (entry.cmd in SSTV_TX_COMMANDS) {                    // émission SSTV : refus montré dans l'onglet et le journal
            sstvTx.onResult(entry.cmd, entry.tag, msg.ok, msg.raw, hello?.clientId, { refusalOf(msg) }, sstvSend(now))
            if (!msg.ok) {
                heartbeat.cancelGrace()
                log(Tr.t("sstvtx.refused_log", "detail" to refusalOf(msg)), LogLevel.WARN, Depanneur.link("refus." + msg.reason))
            }
            publish(now)
            return
        }
        if (entry.cmd == "sstv") {
            sstv.onResult(entry.tag, msg.ok, msg.raw, { refusalOf(msg) }, sstvSend(now))
            if (entry.tag == "set" && msg.ok && sstv.isWanted) sstvTx.onStatus(msg.raw["tx"] as? JsonObject, hello?.clientId)
            publish(now)
            return
        }
        if (entry.cmd == "journal") {
            journal.onResult(entry.tag, msg.ok, msg.raw["data"] as? JsonObject, { refusalOf(msg) }) { c, t -> send(now, c, t) }
            publish(now)
            return
        }
        if (entry.cmd == "wol_probe") {
            if (msg.ok) wolStates = (msg.raw["states"] as? JsonObject)?.mapValues { (it.value as? JsonPrimitive)?.contentOrNull.orEmpty() }
            publish(now)
            return
        }
        if (entry.cmd == "sqlvox_sample") {
            sqlvoxNoticeBad = !msg.ok
            sqlvoxNotice = if (msg.ok) {
                val label = Tr.t(if (entry.tag == "voice") "sqlvox.voice" else "sqlvox.other")     // i18n-ok
                Tr.t("sqlvox.kept", "label" to label,
                    "count" to ((msg.raw["count"] as? JsonPrimitive)?.contentOrNull ?: "?"),
                    "max" to ((msg.raw["max"] as? JsonPrimitive)?.contentOrNull ?: "?"))
            } else refusalOf(msg)
            log(sqlvoxNotice, if (msg.ok) LogLevel.INFO else LogLevel.WARN)
            publish(now)
            return
        }
        if (entry.cmd == "host_shutdown") {
            hostShutdownBad = !msg.ok
            hostShutdownNotice = if (msg.ok) Tr.t("rigsession.host_shutdown_accepted") else refusalOf(msg)
            log(hostShutdownNotice, if (msg.ok) LogLevel.INFO else LogLevel.WARN)
            publish(now)
            return
        }
        if (entry.cmd == "wol_wake") {
            wolNoticeBad = !msg.ok
            wolNotice = if (msg.ok) Tr.t("rigsession.wol_sent", "name" to ((msg.raw["name"] as? JsonPrimitive)?.contentOrNull.orEmpty()))
                        else refusalOf(msg)
            log(wolNotice, if (msg.ok) LogLevel.INFO else LogLevel.WARN)
            publish(now)
            return
        }
        if (entry.cmd == "scan_start" || entry.cmd == "scan_return") {      // i18n-ok
            scanNotice = if (msg.ok) "" else Tr.t("scan.refused", "detail" to refusalOf(msg))
            if (!msg.ok) log(scanNotice, LogLevel.WARN)
            publish(now)
            return
        }
        if (entry.cmd == "rig_settings_apply") {               // i18n-ok
            onRigSettingsResult(msg)
            publish(now)
            return
        }
        if (entry.cmd == "power_on" || entry.cmd == "power_off") {
            onPowerResult(entry.cmd, msg)
            publish(now)
            return
        }
        if (entry.cmd == "friends") {
            onFriendsResult(now, entry.tag, msg)
            publish(now)
            return
        }
        if (entry.cmd.startsWith("net_")) {
            onNetResult(now, entry.cmd, msg)
            publish(now)
            return
        }
        if (entry.cmd == "bug_report") {
            if (msg.ok) {
                val name = (msg.raw["name"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                log(if (name.isNotEmpty()) Tr.t("rigsession.bug_report_sent_name", "name" to name)
                    else Tr.t("rigsession.bug_report_sent"), LogLevel.INFO)
            } else {
                log(Tr.t("rigsession.bug_report_refused", "detail" to refusalOf(msg)), LogLevel.WARN)
            }
            publish(now)
            return
        }
        if (entry.cmd == "host_info") {                         // synthèse du matériel : affichée telle quelle
            hostSections = if (msg.ok) HostSection.parse(msg.raw["sections"]).orEmpty() else emptyList()
            publish(now)
            return
        }
        if (entry.tag == FDVA_TAG) {                                // QSY depuis la liste d'activité FreeDV
            if (!msg.ok) freedvActivityNotice = refusalOf(msg)
            else if (entry.cmd == "set_frequency") log(Tr.t("rigsession.freedv_qsy", "freq" to fdvaTargetText), LogLevel.INFO)
        }
        if (!msg.ok) {
            if (entry.cmd == "toggle") heartbeat.cancelGrace()
            log(refusalOf(msg), LogLevel.WARN, Depanneur.link("refus." + msg.reason))
        }
    }

    /** Avis de la station sur le poste : journal, bandeau (comme la page), bip triple pour un TOS élevé. */
    private fun onRigNotice(msg: RigNotice) {
        if (msg.event.isEmpty() || msg.detail.isEmpty()) return
        val text = msg.detail.take(300) + (if (msg.ort.isNotEmpty()) " [" + msg.ort.take(12) + "]" else "")
        if (msg.event == "rig_tot_off") {                // fenêtre à deux choix au lieu du bandeau (comme la page)
            rigTotOff = true
            log(text, LogLevel.WARN)
            return
        }
        val bad = msg.event in setOf("vox_still_on", "vox_unknown", "swr_high")
        rigNotice = text
        rigNoticeBad = bad
        log(text, if (bad) LogLevel.BAD else LogLevel.WARN)
        if (msg.event == "swr_high") link.alert(LinkAlert.SWR_HIGH)
    }

    /** Message `rig_settings` : vue gardée, fenêtre ouverte une fois par connexion (jamais pour un visiteur). */
    private fun onRigSettings(msg: RigSettingsMessage) {
        if (!rigSettingsOffered) return
        val view = RigSettings.view(msg, rigSettingsAsked)
        if (view.dialog) {
            rigSettingsAsked = true
            rigSettingsDialog = true
        }
        rigSettings = view
    }

    /** Lancer un scan (opérateur) : la STATION balaie la bande du poste, réception seule (docs/protocole.md § 25). */
    fun scanStart(now: Long, choice: ScanChoice) {
        if (!connected || !scanOffered || listener) return
        scanSilence = choice.silence
        scanNotice = ""
        val waterfall = hello?.offers("scan_spectrum") == true                               // i18n-ok
        // Toute la bande seulement guidée par le waterfall du poste ; sans lui, mémoires seulement (2026-12-02)
        val source = if (choice.source == "range" && waterfall) "range" else "memories"     // i18n-ok
        val guided = source == "range"                                                     // i18n-ok
        val templates = hello?.offers("scan_template") == true                             // i18n-ok
        val custom = guided && templates && choice.lowKhz != null && choice.highKhz != null && Scan.rangeOk(choice)
        send(now, Command.ScanStart(
            source = source,
            favoritesOnly = choice.favoritesOnly,
            stepHz = choice.stepHz.takeIf { it > 0 && source == "range" },   // i18n-ok
            dwellMs = choice.dwellMs,
            hangS = choice.hangS, resume = if (choice.resume == "stop") "stop" else "resume",   // i18n-ok
            spectrum = guided,
            acquireS = choice.acquireS.takeIf { guided && it != 20 },
            presentS = choice.presentS.takeIf { guided && it != 10 },
            lowHz = choice.lowKhz?.takeIf { custom }?.let { it * 1000 },
            highHz = choice.highKhz?.takeIf { custom }?.let { it * 1000 },
            modes = Scan.MODES.filter { it in choice.modes }.takeIf { guided && templates && it.size in 1..3 },
            zone = choice.zone.takeIf { !custom && it.isNotEmpty() && hello?.offers("scan_zone") == true &&   // i18n-ok
                Scan.zones(hello?.scanZones.orEmpty(), state?.rig?.frequencyHz).any { z -> z.id == it } },
        ))
        publish(now)
    }

    /** Arrêter (tout opérateur), passer au canal suivant, retour à la fréquence du lancement. */
    fun scanStop(now: Long) { if (connected && scanOffered) send(now, Command.ScanStop) }
    fun scanSkip(now: Long) { if (connected && scanOffered) send(now, Command.ScanSkip) }
    fun scanReturn(now: Long) { if (connected && scanOffered) send(now, Command.ScanReturn) }
    /** Liste des stations entendues GARDÉE après l'arrêt du scan ou un QSY (demande du 2026-12-02) ; effacée au
     *  lancement d'un nouveau scan (phase « preparing ») ; `scanHeardSince` = heure du téléphone du premier élément. */
    private var scanHeard: List<com.rfdiy.openremotetrx.protocol.ScanHeard> = emptyList()
    private var scanHeardSince: Long? = null

    private var scanExcludes: List<com.rfdiy.openremotetrx.protocol.ScanExclude> = emptyList()
    private var scanTemplates: List<com.rfdiy.openremotetrx.protocol.ScanTemplate> = emptyList()

    /** Modèle de scan : « Mettre à jour » (replace) ou « Enregistrer sous » ; supprimer. Gardés par la station. */
    fun scanTemplateSave(now: Long, template: com.rfdiy.openremotetrx.protocol.ScanTemplate, replace: Boolean) {
        if (connected && !listener && hello?.offers("scan_template") == true && template.name.isNotBlank())   // i18n-ok
            send(now, Command.ScanTemplateSave(template, replace))
    }
    fun scanTemplateDelete(now: Long, name: String) {
        if (connected && !listener && hello?.offers("scan_template") == true) send(now, Command.ScanTemplateDelete(name))   // i18n-ok
    }

    private fun onScan(msg: com.rfdiy.openremotetrx.protocol.ScanMessage) {
        scanMsg = msg
        msg.excludes?.let { scanExcludes = it }
        msg.templates?.let { scanTemplates = it }
        if (msg.active && msg.phase == "preparing") { scanHeard = emptyList(); scanHeardSince = null }   // i18n-ok
        if (msg.heard.isNotEmpty()) {
            scanHeard = msg.heard
            if (scanHeardSince == null) scanHeardSince = wall()
        }
    }

    /** Station entendue touchée : QSY (fréquence et mode) ; la station arrête le scan avant d'exécuter la commande. */
    fun scanQsy(now: Long, hz: Long, mode: String?) { if (connected && !listener) qsyTo(now, hz, mode) }
    /** Ne plus présenter cette station (liste de la station) ; pendant sa présentation, passe aussi à la suivante. */
    fun scanExclude(now: Long, hz: Long, mode: String, skip: Boolean = false) {
        if (!connected || listener || hello?.offers("scan_exclude") != true) return   // i18n-ok
        send(now, Command.ScanExcludeAdd(hz, mode))
        if (skip) send(now, Command.ScanSkip)
    }
    fun scanUnexclude(now: Long, hz: Long, mode: String) {
        if (connected && !listener && hello?.offers("scan_exclude") == true) send(now, Command.ScanExcludeRemove(hz, mode))   // i18n-ok
    }

    /** « Continuer sans » ou « Quitter » : rien n'est écrit sur le poste. */
    fun dismissRigSettings(now: Long) {
        if (!rigSettingsDialog) return
        rigSettingsDialog = false
        publish(now)
    }

    /** « Régler le poste pour le distant » : la station choisit les valeurs et remet le poste comme avant à la fin ;
     *  jamais pendant une émission (refus de la station). */
    fun applyRigSettings(now: Long) {
        rigSettingsDialog = false
        val ids = rigSettings?.takeIf { it.canApply }?.toChange.orEmpty()
        if (connected && rigSettingsOffered && ids.isNotEmpty()) send(now, Command.RigSettingsApply(ids))
        publish(now)
    }

    private fun onRigSettingsResult(msg: Result) {
        if (msg.ok) {
            val done = (msg.raw["switched"] as? kotlinx.serialization.json.JsonArray)?.size ?: 0
            val failed = (msg.raw["failed"] as? kotlinx.serialization.json.JsonArray)?.size ?: 0
            val text = Tr.t("rigsettings.applied", "n" to done.toString()) +
                (if (failed > 0) " · " + Tr.t("rigsettings.applied_failed", "n" to failed.toString()) else "")
            log(text, if (failed > 0) LogLevel.WARN else LogLevel.INFO)
        } else {
            log(Tr.t("rigsettings.apply_refused", "detail" to refusalOf(msg)), LogLevel.WARN)
        }
    }

    /** Fenêtre du TOT du poste fermée (« J'ai compris » ou « Quitter ») : la station ne le redit pas avant demain. */
    fun dismissRigTot(now: Long) {
        if (!rigTotOff) return
        rigTotOff = false
        publish(now)
    }

    /** Bandeau du message du service fermé par l'opérateur (revient si le texte change). */
    fun dismissServiceNotice(now: Long) {
        if (serviceNotice.isEmpty() || serviceNotice == serviceNoticeClosed) return
        serviceNoticeClosed = serviceNotice
        publish(now)
    }

    /** Bandeau de l'avis fermé par l'opérateur. */
    fun dismissRigNotice(now: Long) {
        if (rigNotice.isEmpty()) return
        rigNotice = ""
        rigNoticeBad = false
        publish(now)
    }

    private fun onBreizhEvent(msg: BreizhEvent) {
        if (msg.event.isEmpty() || msg.detail.isEmpty()) return
        val entry = BreizhEntry.of(msg)
        breizhEvents = (breizhEvents + entry).takeLast(Breizhs.EVENTS_MAX)
        val alarm = entry.event == "fallback" && mineActive()
        log(Tr.t("rigsession.breizh_event", "detail" to entry.detail), if (alarm) LogLevel.BAD else if (entry.warn) LogLevel.WARN else LogLevel.INFO)
        if (alarm) link.alert(LinkAlert.BREIZH_FALLBACK)
    }

    /** Indicatif décodé et abandon après panne : journal (la séquence notée s'affiche par state.freedv), comme la page. */
    private fun onFreedvEvent(msg: FreedvEvent) {
        when (msg.kind) {
            "callsign" -> if (msg.callsign.isNotEmpty()) {
                val callsign = msg.callsign.take(12)
                val snr = msg.snrDb?.takeIf { it.isFinite() }?.let { jsNumber(it) }
                log(if (snr != null) Tr.t("rigsession.freedv_callsign_snr", "callsign" to callsign, "snr" to snr)
                    else Tr.t("rigsession.freedv_callsign", "callsign" to callsign), LogLevel.INFO)
            }
            "fault" -> log(Tr.t("rigsession.freedv_fault",
                                "cause" to msg.cause.ifEmpty { Tr.t("rigsession.freedv_fault_default") }.take(200)), LogLevel.WARN)
        }
    }

    private fun jsNumber(v: Double): String = if (v == Math.floor(v) && Math.abs(v) < 1e15) v.toLong().toString() else v.toString()

    private fun onNetEvent(msg: NetEvent) {
        if (msg.event == "outage") {
            val o = msg.raw["outage"] as? JsonObject ?: return
            val ms = (o["duration_ms"] as? JsonPrimitive)?.contentOrNull?.toDoubleOrNull() ?: 0.0
            val diag = (o["diagnosis"] as? JsonPrimitive)?.contentOrNull
            val agent = (o["agent"] as? JsonPrimitive)?.contentOrNull.orEmpty()
            val duration = NetUi.duration(ms / 1000)
            val diagnosis = NetUi.DIAGNOSES[diag] ?: Tr.t("rigsession.net_diagnosis_unknown")
            log(if (agent.isNotEmpty()) Tr.t("rigsession.net_outage_agent", "duration" to duration, "agent" to agent, "diagnosis" to diagnosis)
                else Tr.t("rigsession.net_outage", "duration" to duration, "diagnosis" to diagnosis), LogLevel.WARN)
        } else if (msg.event == "vpn_shared") {
            val w = msg.raw["warning"] as? JsonObject ?: return
            val warning = kotlinx.serialization.json.Json { ignoreUnknownKeys = true }
                .decodeFromJsonElement(com.rfdiy.openremotetrx.protocol.NetVpnWarning.serializer(), w)
            log(NetUi.vpnText(warning), LogLevel.BAD)
        }
    }

    private fun onNetResult(now: Long, cmd: String, msg: Result) {
        if (!msg.ok) {
            netStatus = Tr.t(when (cmd) {
                "net_stats" -> "rigsession.net_stats_refused"
                "net_export" -> "rigsession.net_export_refused"
                else -> "rigsession.net_refused"
            }, "detail" to refusalOf(msg))
            if (cmd == "net_export") netExport = null
            return
        }
        when (cmd) {
            "net_stats" -> {
                netStats = NetUi.stats(msg.raw["stats"] as? JsonObject)
                netStatus = Tr.t(if (netStats != null) "rigsession.net_stats_ok" else "rigsession.net_stats_unreadable")
            }
            "net_clear" -> { netStatus = Tr.t("rigsession.net_cleared"); netStats(now) }
            "net_thresholds" -> { netStatus = Tr.t("rigsession.net_thresholds_saved"); netStats(now) }
            "net_vpn_ignore" -> netStatus = Tr.t("rigsession.net_vpn_ignored")
            "net_export" -> {
                val current = netExport ?: return
                val data = (msg.raw["data"] as? JsonPrimitive)?.contentOrNull ?: return
                current.second.write(java.util.Base64.getDecoder().decode(data))
                val part = (msg.raw["part"] as? JsonPrimitive)?.contentOrNull?.toIntOrNull() ?: 0
                val parts = (msg.raw["parts"] as? JsonPrimitive)?.contentOrNull?.toIntOrNull() ?: 1
                val name = (msg.raw["name"] as? JsonPrimitive)?.contentOrNull?.replace(Regex("[^\\w.-]"), "_") ?: "openremotetrx-reseau.zip"
                if (part + 1 < parts && part < 99) {
                    netExport = name to current.second
                    send(now, Command.NetExport(part + 1))
                } else {
                    netExport = null
                    netStatus = Tr.t("rigsession.net_export_ready", "name" to name)
                    onNetExport?.invoke(name, current.second.toByteArray())
                }
            }
        }
    }

    private fun afterState(now: Long) {
        // CW armée : l'émission est celle de la tonalité recréée par la station, le micro reste FERMÉ ; la fin de
        // l'armement vient TOUJOURS de la station (cw_state « idle », pour toute coupure) ou de la perte de la liaison
        link.setMicOpen(mineTx() && !cw.active)                 // micro ouvert seulement en TX confirmé de ce téléphone
        // Mode SSTV (lot W1c) : quitté quand le poste sort du mode numérique (autre mode, face avant), comme FT8
        val digital = DigitalModes.rigMode(hello)
        val mode = state?.rig?.mode
        if (sstv.isWanted && digital.isNotEmpty() && !mode.isNullOrEmpty()) {
            if (mode == digital) sstvSawDigital = true
            else if (sstvSawDigital) {
                sstvSawDigital = false
                sstv.setView(false) { c, t -> if (connected && protocolOk) send(now, c, t) }
                log(Tr.t("rigsession.sstv_mode_left", "mode" to digital), LogLevel.INFO)
            }
        }
    }

    // ------------------------------------------------------------------ manipulation CW (étape 413)

    /** L'onglet CW a besoin d'un rappel fin (quelques ms) : armement en cours ou armé. */
    val cwActive: Boolean get() = cw.active

    /** Prochain instant (ms) où le manipulateur iambique change de lui-même, pour régler le rappel fin. */
    val cwNextEventAt: Double? get() = cw.nextEventAt

    fun cwSettings(now: Long, settings: CwSettings) {
        cw.settings = settings
        publish(now)
    }

    /** « Armer CW » : prise d'émission normale demandée à la station (mêmes refus que le PTT) ; battements dès la demande. */
    fun cwArm(now: Long, net: String? = null) {
        if (!connected || listener || !protocolOk || !cw.ui.offered || cw.active) return
        if (!arming.armed) {                                     // même double sécurité que le PTT (décision du 2026-11-26)
            cw.forget(Tr.t("cw.arm_first"))
            log(Tr.t("cw.arm_first"), LogLevel.WARN)
            publish(now)
            return
        }
        val ptt = state?.ptt
        if (ptt != null && ptt.state != "RX") {
            log(Tr.t("rigsession.tx_busy", "owner" to (ptt.owner ?: "?")), LogLevel.WARN)
            publish(now)
            return
        }
        val s = cw.settings
        cw.requestArm()
        heartbeat.onToggleSent(now)
        send(now, originCommand(com.rfdiy.openremotetrx.protocol.Command.CwArm(
            wpm = s.wpm, toneHz = s.toneHz, align = s.align, keyInterface = s.keyInterface.wire, net = net), TX_ORIGIN_APP))
        publish(now)
    }

    /** « Désarmer », « Quitter » l'onglet, mode conduite : fermeture adoucie puis réception, côté station. */
    fun cwDisarm(now: Long) {
        if (!cw.active) return
        cw.forget(Tr.t("cw.disarmed"))
        if (connected) send(now, com.rfdiy.openremotetrx.protocol.Command.CwDisarm)
        publish(now)
    }

    /** Appui ou relâchement d'une palette à l'instant `at` (ms, même horloge que `now`). */
    fun cwPress(now: Long, at: Double, paddle: Paddle, pressed: Boolean) {
        if (!connected) return
        for (p in cw.press(at, paddle, pressed)) link.sendCw(p.text)
        publish(now)
    }

    /** Rappel fin pendant l'armement : éléments iambiques, paquets de 20 ms et de silence. */
    fun cwPoll(now: Long, at: Double = now.toDouble()) {
        if (!connected || !cw.armed) return
        val before = cw.ui
        for (p in cw.poll(at)) link.sendCw(p.text)
        if (cw.ui != before) publish(now)
    }

    // ------------------------------------------------------------------ allumage et extinction du poste (lot P3)

    private fun powerAfterState(now: Long, msg: State) {
        if (!powerOnConnect) return
        powerOnConnect = false                                   // une fois par connexion demandée
        if (powerOffered && msg.rig.power == "off" && powerRun == null) powerOn(now, "connect")
    }

    private fun onPowerProgress(msg: PowerProgress) {
        if (msg.step.isEmpty()) return
        val run = powerRun ?: PowerRun()
        powerRun = run.copy(steps = run.steps + (msg.step to PowerStep(msg.status, msg.detail, msg.ort, msg.remainingS)))
    }

    private fun onPowerResult(cmd: String, msg: Result) {
        fun text(key: String) = (msg.raw[key] as? JsonPrimitive)?.contentOrNull.orEmpty()
        if (cmd == "power_off") {
            if (msg.ok) {
                powerOffNotice = ""
                log(Tr.t("rigsession.power_off_done"), LogLevel.INFO)
            } else {
                powerOffNotice = refusalOf(msg)
                log(Tr.t("rigsession.power_off_refused", "detail" to powerOffNotice), LogLevel.WARN)
            }
            return
        }
        val run = powerRun ?: return
        if (msg.ok) {
            val done = if (text("result") == "already_on") Tr.t("rigsession.power_already_on")
                       else Tr.t("rigsession.power_on_done", "rig" to text("rig").take(120))
            powerRun = run.copy(status = "done", done = done)
            log(done, LogLevel.INFO)
        } else {
            val ort = text("ort")
            val detail = if (msg.detail.isNotEmpty() && msg.reason != "power_busy")
                msg.detail.take(300) + (if (ort.isNotEmpty()) " [${ort.take(12)}]" else "") else refusalOf(msg)
            val step = text("step")
            var steps = run.steps
            if (step.isNotEmpty() && steps[step]?.status != "error") steps = steps + (step to PowerStep("error", msg.detail, ort))
            val failed = Tr.t("rigsession.power_on_failed", "detail" to detail)
            powerRun = run.copy(status = "error", error = failed, steps = steps)
            log(failed, LogLevel.BAD)
        }
    }

    /** Allume le poste (opérateur, fonction « power ») ; `how` = "connect" (connexion demandée) ou "button". */
    fun powerOn(now: Long, how: String = "button") {
        if (!connected || !powerOffered || powerRun?.status == "running") return
        powerRun = PowerRun(how = if (how == "connect") "connect" else "button")
        send(now, Command.PowerOn(powerRun!!.how))
        publish(now)
    }

    /** Arrêt du poste à distance, CONFIRMÉ par l'opérateur (STOP maintenu 3 s puis confirmation). */
    fun powerOff(now: Long) {
        if (!connected || !powerOffered) return
        powerOffNotice = ""
        send(now, Command.PowerOff)
        publish(now)
    }

    /** « Masquer » pendant l'allumage (il continue) ; « Continuer sans le poste » ou fermeture après la fin. */
    fun powerHide(now: Long) {
        val run = powerRun ?: return
        powerRun = if (run.status == "running") run.copy(hidden = true) else null
        publish(now)
    }

    /** Refus de l'arrêt lu par sa fenêtre : effacé à la fermeture. */
    fun clearPowerOffNotice(now: Long) {
        if (powerOffNotice.isEmpty()) return
        powerOffNotice = ""
        publish(now)
    }

    // ------------------------------------------------------------------ minuterie (toutes les 400 ms)

    fun tick(now: Long, online: Boolean) {
        if (friendsOffered && (friendsWatching || friendsAlertGroups.isNotEmpty()) && connected && now - friendsAskedAt >= Friends.REFRESH_MS) friendsAsk(now)
        if (monitoringOffered && monitoringWatching && connected && now - monitoringAskedAt >= Monitoring.REFRESH_MS) monitoringAsk(now)
        val r = reconnect
        if (r != null && netOffered && net.reportDue(now)) {          // résumés hors ligne, remis au retour
            val radioNow = radio()
            net.offline(now, wall(), radioNow?.netType ?: netType(), radioNow)
        }
        if (r != null && !attemptActive) {
            if (r.expired(now)) {
                giveUp(now, Tr.t("rigsession.giveup_timeout", "seconds" to r.windowS))
                publish(now)
                return
            }
            if (now - lastReconnectAlert >= LINK_ALERT_REPEAT_MS) {
                lastReconnectAlert = now
                link.alert(LinkAlert.LOST)                       // rappel : la liaison n'est toujours pas revenue
            }
            if (r.due(now, online)) {
                r.attemptStarted()
                attemptActive = true
                link.startAttempt()
            }
        }
        val deadline = helloDeadline
        if (attemptActive && deadline != null && now > deadline) {
            attemptFailed(now, "no_hello")
            return
        }
        if (connected) {
            val mine = mineActive()
            when (watch.check(now, mine)) {
                LinkVerdict.STALE -> { onLinkClosed(now, "silence"); return }
                LinkVerdict.TX_SILENCE -> {
                    silenceAlerted = true
                    log(Tr.t("rigsession.tx_silence"), LogLevel.BAD)
                    link.alert(LinkAlert.LOST)
                }
                LinkVerdict.OK -> Unit
            }
            if (!listener && heartbeat.shouldBeat(now, mine || digitalCal?.running == true ||
                    ft8Tx.armedByMe(state?.ft8, hello?.clientId) || sstvTx.wantsBeats)) link.send(Command.Heartbeat.encode())   // étalonnage, FT8 armé : battements tout du long
            if (netOffered) {                                     // sonde réseau : mesure seulement, jamais l'émission
                net.ping(now, wall())?.let { (seq, t, w) -> link.send(Command.NetPing(seq, t, w).encode()) }
                if (net.reportDue(now)) {
                    val r = radio()
                    net.report(now, wall(), r?.netType ?: netType(), null, true, r)?.let { link.send(Command.NetReport(it).encode()) }
                }
            }
            if (now - lastPing >= PING_EVERY_MS) {
                lastPing = now
                send(now, Command.GetState)
            }
            val expired = pending.filterValues {
                now - it.sentAt > if (it.cmd == "power_on") POWER_ON_TIMEOUT_MS else COMMAND_TIMEOUT_MS
            }
            for ((id, entry) in expired) {
                pending.remove(id)
                if (entry.cmd != "get_state") log(Tr.t("rigsession.no_response", "cmd" to entry.cmd), LogLevel.WARN)
                if (entry.cmd in SSTV_TX_COMMANDS) sstvTx.onTimeout(entry.cmd)   // envoi ou émission débloqués, montré
                if (entry.cmd == "sstv") sstv.onTimeout(entry.tag, sstvSend(now))   // image ou gabarit : file débloquée (étape 638)
                if (entry.cmd == "power_on") powerRun = powerRun?.copy(status = "error",
                    error = Tr.t("rigsession.power_on_no_response"))
            }
        }
        publish(now)
    }

    // ------------------------------------------------------------------ actions de l'utilisateur

    fun setArmed(now: Long, on: Boolean) {
        if (on && connected && !listener) arming.arm() else arming.disarm()
        if (!arming.armed && cw.active) cwDisarm(now)            // « Émission autorisée » retirée : la CW armée se désarme
        if (!arming.armed && ft8Tx.armedByMe(state?.ft8, hello?.clientId)) ft8Stop(now)   // de même pour FT8
        if (!arming.armed && sstvTx.isSending) sstvTxStop(now)                          // et pour une image SSTV
        publish(now)
    }

    /**
     * Origine déclarée de la prise d'émission (`origin`, station 0.412.0+ : mot `tx_origin` de `hello.features`) :
     * statistiques d'usage SEULEMENT, jamais une autorisation ; rien n'est ajouté pour une station plus ancienne
     * (elle refuserait un champ inconnu de `cw_arm`).
     */
    private fun originCommand(command: Command, origin: String): Command = when {
        hello?.offers("tx_origin") != true -> command
        command == Command.Toggle -> Command.ToggleFrom(origin)
        command == Command.SelcallSend -> Command.SelcallSendFrom(origin)
        command is Command.CwArm -> command.copy(origin = origin)
        else -> command
    }

    /** Appui sur PTT (toggle) : prise d'émission si armé et libre, fin de SON émission sinon. [origin] : `app` (écran
     *  du téléphone ou de la tablette) ou `auto` (Android Auto : écran de la voiture, touches reçues pendant qu'il est
     *  branché), pour les statistiques. */
    fun pressPtt(now: Long, origin: String = TX_ORIGIN_APP) {
        if (!connected) return
        if (listener) {                                          // visiteur : réception seule, aucune émission
            send(now, Command.Toggle)                            // refusé (et dit) avant de partir
            publish(now)
            return
        }
        val mine = mineActive()
        val ptt = state?.ptt
        when {
            !protocolOk -> log(Tr.t("rigsession.protocol_unknown_tx"), LogLevel.WARN)
            !mine && !arming.armed -> log(Tr.t("rigsession.arm_first"), LogLevel.WARN)
            !mine && ptt != null && ptt.state != "RX" -> log(Tr.t("rigsession.tx_busy", "owner" to (ptt.owner ?: "?")), LogLevel.WARN)
            else -> {
                heartbeat.onToggleSent(now)                      // battements dès la demande, avant la confirmation
                send(now, originCommand(Command.Toggle, origin))
            }
        }
        publish(now)
    }

    /** STOP : toujours envoyé, armé ou non, quelle que soit la version du protocole. */
    fun stop(now: Long, why: String? = null) {
        if (!connected) return
        why?.let { log(it, LogLevel.WARN) }
        send(now, Command.Stop)
        heartbeat.cancelGrace()
        publish(now)
    }

    /** « Reprendre la main » après une action sur le poste ; la station refuse pendant une émission locale. */
    /** Ligne du journal venue de la couche Android (bouton du casque, routage audio) : utile aux essais. */
    fun note(now: Long, text: String, warn: Boolean = false) {
        log(text, if (warn) LogLevel.WARN else LogLevel.INFO)
        publish(now)
    }

    fun releaseLocal(now: Long) {
        if (!connected) return
        send(now, Command.LocalRelease)
        publish(now)
    }

    /** La station connaît-elle `set_lang` (langue changée sans se reconnecter, station 0.243.0+) ? */
    val stationSetsLang: Boolean get() = connected && hello?.offers("set_lang") == true

    /**
     * Langue choisie dans Réglages > Langue : annoncée tout de suite à une station qui connaît `set_lang` (ses refus,
     * coupures et messages suivent sans reconnexion) ; une station plus ancienne la reçoit à la connexion suivante.
     * Vrai si la commande est partie.
     */
    fun setLang(now: Long, lang: String): Boolean {
        if (!stationSetsLang) return false
        send(now, Command.SetLang(Tr.forStation(lang, hello?.features.orEmpty())))
        return true
    }

    /** « Signaler un problème » : texte complet, montré AVANT l'envoi (même format que la page). */
    fun problemReport(now: Long, description: String, device: String, screen: String): String =
        ProblemReport.format(ProblemReport.Input(now, description, hello, state, connected, device, screen, rttMs, log.toList()))

    /** Envoi du texte RELU par l'utilisateur ; la station le range et le joint au rapport de dépannage (menu 6.3). */
    fun sendProblemReport(now: Long, text: String) {
        if (!connected || hello?.offers("bug_report") != true) return
        send(now, Command.BugReport(text.take(ProblemReport.MAX_CHARS)))
        publish(now)
    }

    // ------------------------------------------------------------------ réglages du poste (la station valide tout)

    fun setFrequency(now: Long, hz: Long) = control(now, Command.SetFrequency(hz.coerceIn(Radio.MIN_HZ, Radio.MAX_HZ)))

    /** Mode du poste choisi par l'opérateur : quitte d'abord un mode numérique de la station (FT8, SSTV ; décision 21). */
    fun setMode(now: Long, mode: String) {
        if (connected && protocolOk && !listener && (state?.ptt?.state ?: "RX") == "RX") leaveDigital(now)
        control(now, Command.SetMode(mode))
    }

    private fun leaveDigital(now: Long) {
        if (state?.ft8?.on == true && ft8.isOffered) send(now, ft8.command(false), "false")
        if (sstv.isWanted) { sstvTx.left(); sstv.setView(false, sstvSend(now)); sstvSawDigital = false }
    }

    /** Bouton « FT8 » : mode FT8 de la station (la station met le poste dans le mode numérique et sur la fréquence). */
    fun ft8Enter(now: Long) {
        if (!connected || !protocolOk || listener || !ft8.isOffered || hello?.ft8 == null) return
        if ((state?.ptt?.state ?: "RX") != "RX") { log(Texts.refusal("tx_active"), LogLevel.WARN); publish(now); return }
        if (sstv.isWanted) { sstvTx.left(); sstv.setView(false, sstvSend(now)); sstvSawDigital = false }
        send(now, ft8.command(true), "true")
        publish(now)
    }

    // ------------------------------------------------------------------ émission FT8 manuelle (lot W2b, § 33)
    private fun ft8TxUsable(): Boolean =
        connected && protocolOk && !listener && hello?.offers("ft8_tx") == true && hello?.ft8?.tx == true && state?.ft8?.on == true

    /** « Armer FT8 » : N'ÉMET RIEN ; la station vérifie et réserve le FT8 pour ce téléphone. Battements dès la demande. */
    fun ft8Arm(now: Long, txHz: Int) {
        if (!ft8TxUsable()) return
        if (!arming.armed) { log(Tr.t("ft8.tx_arm_first"), LogLevel.WARN); publish(now); return }   // même double sécurité que le PTT
        val ptt = state?.ptt
        if (ptt != null && ptt.state != "RX") { log(Tr.t("rigsession.tx_busy", "owner" to (ptt.owner ?: "?")), LogLevel.WARN); publish(now); return }
        ft8Tx.armSent()
        heartbeat.onToggleSent(now)
        send(now, Command.Ft8Arm(txHz.coerceIn(200, 2900), TX_ORIGIN_APP.takeIf { hello?.offers("tx_origin") == true }))
        publish(now)
    }

    /** UN message au prochain créneau de la parité [parity] (remplace le message en attente). */
    fun ft8Send(now: Long, message: String, parity: Int) {
        if (!ft8TxUsable() || !ft8Tx.armedByMe(state?.ft8, hello?.clientId)) return
        val text = Ft8Msgs.normalize(message)
        if (text.isEmpty()) return
        ft8Tx.commandSent()
        send(now, Command.Ft8Send(text, parity.coerceIn(0, 1)))
        publish(now)
    }

    /** STOP du FT8 : émission en cours coupée net, désarmé. Envoyé même sans état connu (fail-safe). */
    fun ft8Stop(now: Long) {
        if (!connected || !protocolOk || listener || hello?.offers("ft8_tx") != true) return
        if (state?.ft8?.tx?.armed != true && !ft8Tx.isArming) return
        send(now, Command.Ft8Stop)
        publish(now)
    }

    /**
     * QSO enchaîné par la station (lot W3b, § 33.1) : appel CQ, sur la parité [parity]. N'émet rien de lui-même :
     * chaque créneau reste une émission vérifiée par la station ; FT8 déjà armé par ce téléphone.
     */
    fun ft8QsoCq(now: Long, parity: Int) {
        if (!ft8TxUsable() || hello?.offers("ft8_qso") != true || !ft8Tx.armedByMe(state?.ft8, hello?.clientId)) return
        if (state?.ft8?.tx?.qso?.done == false) return                              // un QSO à la fois
        ft8Tx.qsoSent()
        send(now, Command.Ft8Qso(cq = "", parity = parity.coerceIn(0, 1)))
        publish(now)
    }

    /** QSO enchaîné en réponse au message [r] (retrouvé par la station dans SES décodages, parité opposée). */
    fun ft8QsoReply(now: Long, r: Ft8Row) {
        if (!ft8TxUsable() || hello?.offers("ft8_qso") != true || !ft8Tx.armedByMe(state?.ft8, hello?.clientId)) return
        if (state?.ft8?.tx?.qso?.done == false) return
        val h = hello?.ft8 ?: return
        if (Ft8Msgs.qsoWith(r, h.callsign, h.locator) == null) return
        ft8Tx.qsoSent()
        send(now, Command.Ft8Qso(replyStartMs = r.startMs, replyMsg = r.msg.take(40)))
        publish(now)
    }

    /** L'émission en cours va à son terme, puis désarmé. */
    fun ft8StopAfter(now: Long) {
        if (!ft8TxUsable() || !ft8Tx.armedByMe(state?.ft8, hello?.clientId)) return
        send(now, Command.Ft8StopAfter)
        publish(now)
    }

    private fun snapshotQsoEnd(): String = ft8Tx.view(hello, state?.ft8)?.let { v ->
        listOf(v.qsoEnd, v.qsoRecord).filter { it.isNotEmpty() }.joinToString(" — ")                       // i18n-ok
    }.orEmpty()

    private fun onFt8Tx(now: Long, msg: com.rfdiy.openremotetrx.protocol.Ft8TxMessage) {
        ft8Tx.onMessage(msg.type, msg.raw) { reason, detail -> Texts.refusal(reason, detail) }
        val armedFalse = (msg.raw["armed"] as? JsonPrimitive)?.contentOrNull == "false"
        when {
            msg.type == "ft8_tx_state" && armedFalse -> {
                heartbeat.cancelGrace()
                val why = (msg.raw["reason"] as? JsonPrimitive)?.contentOrNull.orEmpty()
                log(Tr.t("ft8.tx_disarmed", "reason" to Texts.cut(why)), LogLevel.INFO)
            }
            msg.type == "ft8_tx_refused" -> log(Tr.t("ft8.tx_refused_log", "detail" to
                Texts.refusal((msg.raw["reason"] as? JsonPrimitive)?.contentOrNull.orEmpty(),
                    (msg.raw["detail"] as? JsonPrimitive)?.contentOrNull.orEmpty())), LogLevel.WARN)
            msg.type == "ft8_tx_alert" -> log((msg.raw["alert"] as? JsonPrimitive)?.contentOrNull.orEmpty().take(300), LogLevel.WARN)
            msg.type == "ft8_qso" -> log(snapshotQsoEnd(), LogLevel.INFO)
        }
        publish(now)
    }

    /** Bouton « SSTV » : poste mis dans le mode numérique par une commande de mode ORDINAIRE, puis mode SSTV (Q12). */
    fun sstvEnter(now: Long) {
        if (!connected || !protocolOk || listener || !sstv.isOffered) return
        if ((state?.ptt?.state ?: "RX") != "RX") { log(Texts.refusal("tx_active"), LogLevel.WARN); publish(now); return }
        if (state?.ft8?.on == true && ft8.isOffered) send(now, ft8.command(false), "false")
        val digital = DigitalModes.rigMode(hello)
        if (digital.isNotEmpty() && digital != state?.rig?.mode) send(now, Command.SetMode(digital))
        sstvSawDigital = digital.isNotEmpty() && digital == state?.rig?.mode
        sstv.setView(true, sstvSend(now))
        publish(now)
    }

    fun recallMemory(now: Long, id: String) = control(now, Command.MemoryRecall(id))

    /** Bande : dernière fréquence et dernier mode utilisés, sinon le point de départ ; mode données si l'émission l'exige. */
    fun selectBand(now: Long, key: String) {
        val h = hello ?: return
        val (hz, mode) = Radio.bandTarget(bands.spots, key, h.txModes, h.capabilities?.modes.orEmpty()) ?: return
        val commands = buildList {                                  // comme la page : le mode d'abord, puis la fréquence
            if (mode != null && mode != state?.rig?.mode) add(Command.SetMode(mode))
            add(Command.SetFrequency(hz))
        }
        control(now, *commands.toTypedArray())
    }

    /** Vue du spectre HF ouverte (`on`) ou fermée : abonnement aux balayages, gardé pour les reconnexions. */
    fun watchSpectrum(now: Long, on: Boolean) {
        spectrumWanted = on
        spotBook.clear()                                             // la station rejoue les spots à l'ouverture (page : idem)
        if (connected && protocolOk && hello?.spectrum != null) send(now, Command.SpectrumWatch(on))
        publish(now)
    }

    /** Vue du waterfall du SDR ouverte ou fermée (lot S1c-1) : la station n'envoie les lignes qu'aux opérateurs qui regardent. */
    fun sdrWatch(now: Long, on: Boolean) {
        sdrWanted = on
        sdrStatus = sdrStatus?.copy(watching = on, notice = if (on) sdrStatus?.notice.orEmpty() else "")
        if (connected && sdrOffered) send(now, Command.Sdr("watch", JsonObject(mapOf("on" to JsonPrimitive(on)))), "watch")
        publish(now)
    }

    /** Son du SDR (seconde piste de la connexion) ; la station le coupe pendant toute émission (lot S1c-2). */
    fun sdrListen(now: Long, on: Boolean) {
        sdrListenWanted = on
        val st = sdrStatus ?: return
        if (!connected || !st.audioOffered) return
        if (!on) sdrStatus = st.copy(listening = false)
        send(now, Command.Sdr("listen", JsonObject(mapOf("on" to JsonPrimitive(on)))), "listen")
        publish(now)
    }

    fun sdrClearNotice(now: Long) { sdrStatus = sdrStatus?.copy(notice = ""); publish(now) }

    /** Réglage du SDR (`set` : centre, fréquence écoutée, mode, zoom…) ; n'agit JAMAIS sur le poste. */
    fun sdrSet(now: Long, args: JsonObject) {
        if (!connected || !sdrOffered || args.isEmpty()) return
        send(now, Command.Sdr("set", args), "set")
    }

    /** Réglage du spectre du poste : `mode`, `span`, `ref`, `speed`, `filter` (refusé hors réception, comme la page). */
    fun spectrumSet(now: Long, name: String, value: JsonPrimitive) = control(now, Command.SpectrumSet(name, value))

    /** Fenêtre FIL ouverte (Icom) : la station relit les largeurs des trois préréglages (étape 395). */
    fun readFilterWidths(now: Long) {
        if (Controls.filterPreset(state) != null) control(now, Command.SpectrumSet("filter_widths", kotlinx.serialization.json.JsonNull))
    }

    /** Largeur choisie dans la fenêtre FIL : préréglage `filter` (Icom, port B) ou palier le plus proche (paliers imposés). */
    fun setFilterWidth(now: Long, filter: Int?, hz: Int) {
        val rig = state?.rig ?: return
        if (Controls.filterPreset(state) != null && filter != null) {
            control(now, Command.SpectrumSet("filter_width", kotlinx.serialization.json.buildJsonObject {
                put("filter", JsonPrimitive(filter)); put("hz", JsonPrimitive(hz))
            }))
            return
        }
        val steps = Filters.steps(hello?.rigSpec, rig.mode) ?: return
        control(now, Command.SetMode(rig.mode!!, Filters.nearest(steps, hz)))
    }

    /** QSY sur un spot : son mode (adapté à ce poste, mode données si l'émission l'exige) puis sa fréquence. */
    fun qsySpot(now: Long, id: Long) {
        val spot = spotBook.get(id) ?: return
        val h = hello ?: return
        val (hz, mode) = Spots.qsyTarget(spot) { Radio.adaptMode(it, h.txModes, h.capabilities?.modes.orEmpty()) }
        val commands = buildList {
            if (mode != null && mode != state?.rig?.mode) add(Command.SetMode(mode))
            add(Command.SetFrequency(hz))
        }
        control(now, *commands.toTypedArray())
    }

    /** Décalage du clarifieur (RIT ou XIT = ΔTX), arrondi à 10 Hz ; refusé pendant l'émission. */
    /**
     * Bips de fin (réglage commun de la station) : `roger_enabled`, `link_lost_enabled`, `roger_tone`, `roger_pattern`.
     * La station répond par le message `beeps` diffusé à tous.
     */
    fun setBeeps(now: Long, changes: Map<String, JsonPrimitive>) {
        if (!connected || !protocolOk || hello?.beeps == null || changes.isEmpty()) return
        send(now, Command.BeepsSet(changes))
        publish(now)
    }

    /** Appel reçu (veille -> ouvert) : noté au journal et bip discret (le son de la station revient). */
    private fun onSelcall(status: SelcallStatus?) {
        val before = selcall
        selcall = status ?: return
        if (before?.state == SelcallStatus.STANDBY && status.open) {
            val c = status.lastCall
            val code = c?.code ?: status.code
            log(c?.let {
                val offset = (if (it.deltaHz > 0) "+" else "") + it.deltaHz
                Tr.t("rigsession.selcall_call_detail", "code" to code, "offset" to offset, "snr" to it.snrDb)
            } ?: Tr.t("rigsession.selcall_call", "code" to code), LogLevel.INFO)
            link.alert(LinkAlert.SELCALL_CALL)
        }
    }

    /** SELCALL de la station : n'agit que sur le son reçu (jamais sur l'émission) ; permis même pendant une émission. */
    private fun selcallCommand(now: Long, command: Command) {
        if (!connected || !protocolOk || hello?.offers("selcall") != true) return
        send(now, command)
        publish(now)
    }

    fun selcallActivate(now: Long, code: String) {
        if (!SelcallTones.validCode(code)) {
            log(Tr.t("rigsession.selcall_code_invalid"), LogLevel.WARN)
            publish(now)
            return
        }
        selcallCommand(now, Command.SelcallActivate(code))
    }

    fun selcallRearm(now: Long) = selcallCommand(now, Command.SelcallRearm)

    fun selcallDeactivate(now: Long) = selcallCommand(now, Command.SelcallDeactivate)

    fun selcallOptions(now: Long, filterMode: String? = null, attenuationDb: Int? = null, sendOnTxEnd: Boolean? = null,
                       txLevelDbfs: Double? = null) =
        selcallCommand(now, Command.SelcallOptions(filterMode, attenuationDb, sendOnTxEnd, txLevelDbfs))

    /** Réglage automatique du niveau de la trame d'après l'ALC : une ÉMISSION (mêmes conditions que l'appel manuel). */
    fun selcallCalibrate(now: Long) = selcallTransmit(now, "selcall_calibrate", Command.SelcallCalibrate)

    /**
     * Appel SELCALL manuel : c'est une ÉMISSION de ce téléphone, mêmes conditions que le PTT (« Émission autorisée »,
     * personne d'autre en émission) ; battements dès la demande. Annuler = `stop`.
     */
    fun selcallSend(now: Long) = selcallTransmit(now, "selcall_send", Command.SelcallSend)

    private fun selcallTransmit(now: Long, feature: String, command: Command) {
        if (!connected || hello?.offers("selcall") != true) return
        if (hello?.offers(feature) != true) {
            log(Tr.t("rigsession.selcall_update_station"), LogLevel.WARN)
            publish(now)
            return
        }
        val ptt = state?.ptt
        when {
            !protocolOk -> log(Tr.t("rigsession.protocol_unknown_tx"), LogLevel.WARN)
            !arming.armed -> log(Tr.t("rigsession.selcall_arm_first"), LogLevel.WARN)
            ptt != null && ptt.state != "RX" -> log(Tr.t("rigsession.selcall_tx_busy", "owner" to (ptt.owner ?: "?")), LogLevel.WARN)
            command == Command.SelcallSend && selcall?.disabled != false -> log(Tr.t("rigsession.selcall_not_armed"), LogLevel.WARN)
            else -> {
                heartbeat.onToggleSent(now)
                send(now, originCommand(command, TX_ORIGIN_APP))
            }
        }
        publish(now)
    }

    fun setOffset(now: Long, name: String, hz: Int) = control(now, Command.SetOffset(name, Math.round(hz / 10.0).toInt() * 10))

    /** Squelch du poste, 0 (ouvert) à 1. */
    fun setSquelch(now: Long, value: Double) = control(now, Command.SetSquelch(value.coerceIn(0.0, 1.0)))

    /** Niveau d'une fonction (NR, NB) : la station vérifie la plage déclarée par le poste. */
    fun setLevel(now: Long, name: String, value: Double) = control(now, Command.SetLevel(name, value))

    /**
     * Mémoire partagée de la station : création (`id` null) ou modification. Ne touche pas au poste : permis aussi
     * pendant une émission (comme la page). La station renvoie la liste à jour (message `memories`).
     */
    fun saveMemory(now: Long, name: String, hz: Long, mode: String, favorite: Boolean, id: String? = null) =
        memoryCommand(now, Command.MemorySave(name.trim().take(MEMORY_NAME_MAX), hz, mode, favorite, id))

    fun deleteMemory(now: Long, id: String) = memoryCommand(now, Command.MemoryDelete(id))

    private fun memoryCommand(now: Long, command: Command) {
        if (!connected) return
        if (!protocolOk) log(Tr.t("rigsession.protocol_unknown_memories"), LogLevel.WARN) else send(now, command)
        publish(now)
    }

    /** Bouton d'une fonction du poste (Controls.chips) : NR, NB, P.AMP, ATT, NOTCH, IP+, AGC, COMP, FIL, TUNER, PWR. */
    fun pressControl(now: Long, key: String) {
        val commands = Controls.press(key, hello, state)
        if (commands.isNotEmpty()) control(now, *commands.toTypedArray())
    }

    /**
     * Réglage du poste : jamais pendant une émission (page : « tx_active » ; la station refuse aussi), ni avec un
     * protocole inconnu. Plusieurs commandes partent dans l'ordre (canal ordonné).
     */
    private fun control(now: Long, vararg commands: Command) {
        if (!connected) return
        when {
            !protocolOk -> log(Tr.t("rigsession.protocol_unknown_settings"), LogLevel.WARN)
            (state?.ptt?.state ?: "RX") != "RX" -> log(Texts.refusal("tx_active"), LogLevel.WARN)
            else -> for (command in commands) send(now, command)
        }
        publish(now)
    }

    // ------------------------------------------------------------------ interne

    // ------------------------------------------------------------------ présence de groupe « Amis » (opérateurs)

    private fun friendsAsk(now: Long) {
        friendsAskedAt = now
        send(now, Command.Friends("view"))
    }

    /** L'interface montre (ou ne montre plus) les amis : vue relue toutes les 30 s tant qu'elle est visible. */
    fun friendsWatch(now: Long, on: Boolean) {
        val was = friendsWatching
        friendsWatching = on
        if (on && !was && friendsOffered && connected) friendsAsk(now)
    }

    /** Groupes dont l'opérateur veut être prévenu des arrivées : la vue est alors relue aussi écran fermé. */
    fun friendsAlerts(now: Long, groups: Set<String>) {
        val was = friendsAlertGroups
        friendsAlertGroups = groups.toSet()
        if (friendsAlertGroups != was) friendsArrivals.reset()         // groupe ajouté : ses amis déjà là ne sonnent pas
        if (was.isEmpty() && groups.isNotEmpty() && friendsOffered && connected) friendsAsk(now)
    }

    fun friendsRefresh(now: Long) {
        if (friendsOffered && connected) friendsAsk(now)
        publish(now)
    }

    /** Action de l'opérateur (create, invite, leave, share, pseudo, shack_for…) ; vue relue après un succès. */
    fun friendsAction(now: Long, action: String, args: JsonObject = JsonObject(emptyMap())) {
        if (!friendsOffered || !connected) return
        friendsNotice = ""
        if (action == "invite") friendsInviteGroup = (args["g"] as? JsonPrimitive)?.contentOrNull.orEmpty()
        send(now, Command.Friends(action, args))
        publish(now)
    }

    /** Rejoindre avec une invitation, APRÈS le consentement ; `level` : partage choisi pour ce groupe. */
    fun friendsJoin(now: Long, url: String, name: String, level: String) {
        friendsJoinLevel = level
        friendsAction(now, "join", JsonObject(mapOf("url" to JsonPrimitive(url), "name" to JsonPrimitive(name))))
    }

    fun friendsDismiss(now: Long) {
        friendsStats = null; friendsInvite = null; friendsNotice = ""
        publish(now)
    }

    /**
     * QSY vers un ami, APRÈS confirmation de l'opérateur : jamais pendant l'émission ; la station retient d'abord la
     * fréquence et le mode actuels (« Retour »), puis mode et fréquence partent comme pour un spot. Jamais d'émission.
     */
    fun friendsQsy(now: Long, hz: Long, mode: String) {
        if (!friendsOffered || !connected) return
        if ((state?.ptt?.state ?: "RX") != "RX") {
            log(Texts.refusal("tx_active"), LogLevel.WARN)
            publish(now)
            return
        }
        friendsTarget = hz to mode
        send(now, Command.Friends("qsy_mark"))
        publish(now)
    }

    /** « Retour » : fréquence et mode d'avant le premier QSY vers un ami (rendus une fois par la station). */
    fun friendsBack(now: Long) {
        if (!friendsOffered || !connected) return
        if ((state?.ptt?.state ?: "RX") != "RX") {
            log(Texts.refusal("tx_active"), LogLevel.WARN)
            publish(now)
            return
        }
        send(now, Command.Friends("qsy_back"))
        publish(now)
    }

    private fun qsyTo(now: Long, hz: Long, mode: String?) {
        control(now, *buildList {
            if (!mode.isNullOrEmpty() && mode != state?.rig?.mode) add(Command.SetMode(mode))
            add(Command.SetFrequency(hz))
        }.toTypedArray())
    }

    private fun onFriendsResult(now: Long, action: String, msg: Result) {
        val data = msg.raw["data"] as? JsonObject
        if (!msg.ok) {
            if (action == "qsy_mark") friendsTarget?.let { (hz, mode) -> friendsTarget = null; qsyTo(now, hz, mode) }   // sans point de retour
            if (action == "view" && msg.reason == "timeout") return
            friendsNotice = refusalOf(msg)
            log(Tr.t("rigsession.friends_refused", "detail" to friendsNotice), LogLevel.WARN)
            return
        }
        when (action) {
            "view" -> {
                friendsData = data; friendsAt = wall()
                val arrived = friendsArrivals.onView(data, friendsAlertGroups, wall())
                if (arrived.isNotEmpty()) onFriendsArrivals?.invoke(arrived)
            }
            "qsy_mark" -> {
                (data?.get("back") as? JsonObject)?.let { friendsBackPoint = it }
                friendsTarget?.let { (hz, mode) -> friendsTarget = null; qsyTo(now, hz, mode) }
            }
            "qsy_back" -> {
                val back = data?.get("back") as? JsonObject
                friendsBackPoint = null
                val hz = (back?.get("freq") as? JsonPrimitive)?.longOrNull
                if (hz == null) log(Texts.refusal("no_back"), LogLevel.WARN)
                else qsyTo(now, hz, (back["mode"] as? JsonPrimitive)?.contentOrNull)
            }
            "stats" -> {
                val g = (data?.get("g") as? JsonPrimitive)?.contentOrNull
                val s = data?.get("stats") as? JsonObject
                if (g != null && s != null) friendsStats = g to s
            }
            "invite" -> {
                val url = (data?.get("url") as? JsonPrimitive)?.contentOrNull
                if (url != null) friendsInvite = friendsInviteGroup to url
                friendsAsk(now)
            }
            "join" -> {
                val g = (data?.get("g") as? JsonPrimitive)?.contentOrNull
                val level = friendsJoinLevel
                friendsJoinLevel = null
                if (g != null && level != null && level != "o") {
                    send(now, Command.Friends("share", JsonObject(mapOf("g" to JsonPrimitive(g), "level" to JsonPrimitive(level)))))
                }
                friendsNotice = Tr.t("rigsession.friends_join_sent")
                friendsAsk(now)
            }
            else -> friendsAsk(now)                                     // action réussie : vue relue
        }
    }

    // ------------------------------------------------------------------ monitoring inter-stations (opérateurs)

    /** Texte d'un refus, avec le code du catalogue joint par la station (« [ORT-5116] », station 0.163.0+). */
    private fun refusalOf(msg: Result): String =
        Texts.withCode(Texts.refusal(msg.reason, msg.detail), (msg.raw["ort"] as? JsonPrimitive)?.contentOrNull)

    // ------------------------------------------------------------------ réception SSTV (opérateurs, lot SS1c)
    private fun sstvSend(now: Long): (Command, String) -> Unit = { c, t -> if (connected && protocolOk) send(now, c, t) }

    fun sstvView(now: Long, on: Boolean) { if (!on) sstvTx.left(); sstv.setView(on, sstvSend(now)); publish(now) }

    // ------------------------------------------------------------------ émission SSTV (lot SS2b, protocole § 30.1)
    private fun sstvTxUsable(): Boolean =
        connected && protocolOk && !listener && sstvTx.isOffered && sstv.isWanted && hello?.offers("sstv_tx") == true

    /** Photo préparée (PNG à la taille du mode) : envoyée à la station, N'ÉMET RIEN. */
    fun sstvTxPrepare(now: Long, mode: SstvTxMode, png: ByteArray) {
        if (!sstvTxUsable()) return
        sstvTx.prepare(mode, png, sstvSend(now))
        publish(now)
    }

    /** « Autoriser » dans la fenêtre du TOT réservé (une fois au passage en mode SSTV). */
    fun sstvTxAck(now: Long) {
        if (!sstvTxUsable()) return
        sstvTx.ackSent()
        send(now, Command.SstvTotAck)
        publish(now)
    }

    fun sstvTxDecline(now: Long) { sstvTx.declineAck(); publish(now) }
    fun sstvTxAskAgain(now: Long) { sstvTx.askAgain(); publish(now) }

    /** « Émettre l'image » : UNE prise d'émission normale, vérifiée par la station. Battements dès la demande. */
    fun sstvTxSend(now: Long, mode: String) {
        if (!sstvTxUsable() || sstvTx.isSending) return
        if (!arming.armed) { log(Tr.t("sstvtx.arm_first"), LogLevel.WARN); publish(now); return }   // même double sécurité que le PTT
        val ptt = state?.ptt
        if (ptt != null && ptt.state != "RX") { log(Tr.t("rigsession.tx_busy", "owner" to (ptt.owner ?: "?")), LogLevel.WARN); publish(now); return }
        sstvTx.sendSent()
        heartbeat.onToggleSent(now)
        send(now, Command.SstvSend(mode, TX_ORIGIN_APP.takeIf { hello?.offers("tx_origin") == true }))
        publish(now)
    }

    /** STOP de l'image : coupée net. Envoyé même sans état connu (fail-safe). */
    fun sstvTxStop(now: Long) {
        if (!connected || !protocolOk || listener || hello?.offers("sstv_tx") != true) return
        send(now, Command.SstvStop)
        publish(now)
    }

    private fun onSstvTx(now: Long, msg: com.rfdiy.openremotetrx.protocol.SstvTxMessage) {
        sstvTx.onMessage(msg.raw)
        when (msg.event) {
            "start" -> log(Tr.t("sstvtx.start_log", "mode" to (sstvTx.view()?.sendingLabel ?: "")), LogLevel.INFO)
            "alert" -> log((msg.raw["alert"] as? JsonPrimitive)?.contentOrNull.orEmpty().take(300), LogLevel.WARN)
            "end" -> log(sstvTx.lastEnd(), LogLevel.INFO)
        }
        publish(now)
    }
    fun sstvRefresh(now: Long) { sstv.refresh(sstvSend(now)) }
    fun sstvTemplates(now: Long) { sstv.loadTemplates(sstvSend(now)) }
    fun sstvTemplateFetch(now: Long, t: SstvTemplate) { sstv.fetchTemplate(t, sstvSend(now)); publish(now) }
    fun sstvOpen(now: Long, e: SstvImage) { sstv.open(e, sstvSend(now)); publish(now) }
    fun sstvSave(now: Long, e: SstvImage) { sstv.save(e, sstvSend(now)); publish(now) }
    fun sstvClose(now: Long) { sstv.closeShown(); publish(now) }
    fun sstvSaved(now: Long, e: SstvImage, ok: Boolean) {
        sstv.saved(e, ok)
        log(Tr.t(if (ok) "sstv.photos_saved" else "sstv.photos_failed", "name" to Sstvs.fileName(e)), if (ok) LogLevel.INFO else LogLevel.WARN)
        publish(now)
    }
    fun sstvKeep(now: Long, e: SstvImage) { sstv.keep(e, sstvSend(now)) }
    fun sstvDelete(now: Long, e: SstvImage) { sstv.delete(e, sstvSend(now)); publish(now) }

    // ------------------------------------------------------------------ journal de trafic (opérateurs, lot J2)
    private fun journalSend(now: Long): (Command, String) -> Unit = { c, t -> if (connected && protocolOk) send(now, c, t) }

    fun journalSelect(now: Long, activity: String) { journal.select(activity, journalSend(now)); publish(now) }
    fun journalRefresh(now: Long) { journal.refresh(journalSend(now)) }
    fun journalOpen(now: Long, q: JournalQso) { journal.open(q.id, q.activity, journalSend(now)) }
    fun journalClose(now: Long) { journal.close(); publish(now) }
    /** « Marquer QSO » : la station fige l'heure, la fréquence et le mode du poste dans un brouillon. */
    fun journalMark(now: Long) { journal.mark(journalSend(now)) }
    fun journalSave(now: Long, activity: String, id: String?, revision: Int?, fields: JsonObject, validate: Boolean) {
        journal.save(activity, id, revision, fields, validate, journalSend(now))
    }
    fun journalDelete(now: Long, q: JournalQso) { journal.delete(q, journalSend(now)) }
    fun journalHistory(now: Long, activity: String, call: String) { journal.askHistory(activity, call, journalSend(now)) }
    fun journalLookup(now: Long, activity: String, call: String) { journal.askLookup(activity, call, journalSend(now)) }
    fun journalSuggest(now: Long, activity: String, text: String) { journal.askSuggest(activity, text, journalSend(now)) }
    fun journalNote(now: Long, activity: String, call: String, note: String) { journal.note(activity, call, note, journalSend(now)) }

    // ------------------------------------------------------------------ diffusion en direct (opérateurs)
    private fun diffusionOk() = diffusionOffered && connected && protocolOk && !listener

    /** Lancer une diffusion (arguments de [Diffusions.startArgs]) ; avertissement au premier lancement (`confirm`). */
    fun diffusionStart(now: Long, args: JsonObject) {
        if (!diffusionOk()) return
        diffusionStartArgs = args
        diffusionNotice = ""
        send(now, Command.Diffusion("start", args), "start")
        publish(now)
    }

    /** Même chose depuis le formulaire de l'écran (vérifié par [Diffusions.startArgs] ; rien n'est envoyé s'il est faux). */
    fun diffusionStart(now: Long, form: Diffusions.Form) {
        Diffusions.startArgs(form).first?.let { diffusionStart(now, it) }
    }

    /** Réponse à l'avertissement de responsabilité : oui = même lancement avec `confirm`, non = rien n'est lancé. */
    fun diffusionConfirm(now: Long, yes: Boolean) {
        val args = diffusionStartArgs
        diffusionStartArgs = null
        diffusionConfirm = false
        if (yes && args != null && diffusionOk()) {
            send(now, Command.Diffusion("start", JsonObject(args + ("confirm" to JsonPrimitive(true)))), "start")
        } else {
            diffusionNotice = Tr.t("rigsession.diffusion_not_started")
            diffusionNoticeBad = false
        }
        publish(now)
    }

    fun diffusionStop(now: Long) {
        if (!diffusionOk()) return
        send(now, Command.Diffusion("stop"), "stop")
    }

    /** Identifiant et mot de passe des auditeurs (réponse seulement, jamais dans state). */
    fun diffusionReveal(now: Long) {
        if (!diffusionOk()) return
        send(now, Command.Diffusion("reveal"), "reveal")
    }

    /** Nouveau mot de passe des auditeurs (ceux qui écoutent ne sont pas coupés). */
    fun diffusionNewPassword(now: Long) {
        if (!diffusionOk()) return
        send(now, Command.Diffusion("listener", JsonObject(mapOf("generate" to JsonPrimitive(true)))), "listener")
    }

    /** La fenêtre se ferme : le mot de passe révélé n'est plus gardé. */
    fun diffusionForget(now: Long) {
        if (diffusionPassword == null && diffusionNotice.isEmpty()) return
        diffusionPassword = null; diffusionNotice = ""
        publish(now)
    }

    private fun onDiffusionResult(action: String, msg: Result) {
        if (!msg.ok) {
            if (action == "start" && msg.reason == "diffusion_confirm_required") {   // la fenêtre pose la question
                diffusionNotice = ""
                diffusionConfirm = true
                return
            }
            diffusionStartArgs = null
            val who = (msg.raw["who"] as? JsonPrimitive)?.takeIf { it.isString }?.content.orEmpty()
            diffusionNotice = refusalOf(msg) + (if (who.isNotEmpty()) Tr.t("diffusion.sdr_by", "who" to who) else "")
            diffusionNoticeBad = true
            log(Tr.t("rigsession.diffusion_refused", "detail" to diffusionNotice), LogLevel.WARN)
            return
        }
        diffusionStartArgs = null
        diffusionNoticeBad = false
        val data = msg.raw["data"] as? JsonObject
        when (action) {
            "start" -> { diffusionNotice = Tr.t("rigsession.diffusion_started"); log(diffusionNotice, LogLevel.INFO) }
            "stop" -> { diffusionNotice = Tr.t("rigsession.diffusion_stopped"); log(diffusionNotice, LogLevel.INFO) }
            "reveal", "listener" -> {
                diffusionUser = (data?.get("listener_user") as? JsonPrimitive)?.contentOrNull?.take(64)
                diffusionPassword = (data?.get("listener_password") as? JsonPrimitive)?.contentOrNull?.take(64)
                diffusionNotice = if (action == "listener") Tr.t("rigsession.diffusion_new_password") else ""
            }
        }
    }

    private fun monitoringAsk(now: Long) {
        monitoringAskedAt = now
        send(now, Command.Monitoring("view"))
    }

    /** L'écran du monitoring est ouvert (ou fermé) : vue relue toutes les 15 s tant qu'il l'est. */
    fun monitoringWatch(now: Long, on: Boolean) {
        val was = monitoringWatching
        monitoringWatching = on
        if (on && !was && monitoringOffered && connected) monitoringAsk(now)
    }

    fun monitoringRefresh(now: Long) {
        if (monitoringOffered && connected) monitoringAsk(now)
        publish(now)
    }

    /** Action de l'opérateur (mêmes actions que le menu 6.5) ; vue relue après un succès. Jamais vers le poste. */
    fun monitoringAction(now: Long, action: String, args: JsonObject = JsonObject(emptyMap())) {
        if (!monitoringOffered || !connected) return
        monitoringNotice = ""
        send(now, Command.Monitoring(action, args))
        publish(now)
    }

    /** Dernier rapport reçu de `peer` : morceaux demandés l'un après l'autre, puis `onMonitoringReport`. */
    fun monitoringReport(now: Long, peer: String) {
        if (!monitoringOffered || !connected || monitoringReport != null) return
        monitoringReport = Triple(peer, "", java.io.ByteArrayOutputStream())
        monitoringNotice = Tr.t("rigsession.monitoring_report_downloading")
        send(now, Command.Monitoring("report_part", JsonObject(mapOf("peer" to JsonPrimitive(peer), "part" to JsonPrimitive(0)))))
        publish(now)
    }

    fun monitoringDismiss(now: Long) {
        monitoringCode = null; monitoringJoined = null; monitoringEvents = null; monitoringNotice = ""
        publish(now)
    }

    private fun onMonitoringResult(now: Long, action: String, msg: Result) {
        val data = msg.raw["data"]
        if (!msg.ok) {
            if (action == "report_part") monitoringReport = null
            if (action == "view" && msg.reason == "timeout") return
            monitoringNotice = refusalOf(msg)
            log(Tr.t("rigsession.monitoring_refused", "detail" to monitoringNotice), LogLevel.WARN)
            return
        }
        when (action) {
            "view" -> monitoringData = data as? JsonObject
            "invite" -> {
                monitoringCode = ((data as? JsonObject)?.get("code") as? JsonPrimitive)?.contentOrNull
                monitoringAsk(now)
            }
            "join" -> {
                monitoringJoined = data as? JsonObject
                monitoringAsk(now)
            }
            "received" -> {
                val list = (data as? kotlinx.serialization.json.JsonArray).orEmpty().mapNotNull { it as? JsonObject }
                monitoringEvents = monitoringEvents?.first.orEmpty() to list
            }
            "report_part" -> {
                val current = monitoringReport ?: return
                val part = data as? JsonObject ?: return
                val chunk = (part["data"] as? JsonPrimitive)?.contentOrNull ?: return
                current.third.write(java.util.Base64.getUrlDecoder().decode(chunk))
                val index = (part["part"] as? JsonPrimitive)?.longOrNull ?: 0
                val parts = (part["parts"] as? JsonPrimitive)?.longOrNull ?: 1
                val name = (part["name"] as? JsonPrimitive)?.contentOrNull?.replace(Regex("[^\\w.-]"), "_") ?: "rapport.zip"
                if (index + 1 < parts && index < 99) {
                    monitoringReport = Triple(current.first, name, current.third)
                    send(now, Command.Monitoring("report_part", JsonObject(mapOf("peer" to JsonPrimitive(current.first),
                                                                                  "part" to JsonPrimitive(index + 1)))))
                } else {
                    monitoringReport = null
                    monitoringNotice = Tr.t("rigsession.monitoring_report_received", "name" to name)
                    onMonitoringReport?.invoke(name, current.third.toByteArray())
                }
            }
            else -> monitoringAsk(now)                                    // action réussie : vue relue
        }
    }

    /** Derniers événements reçus de `peer` (station qui aide). */
    fun monitoringEvents(now: Long, peer: String) {
        if (!monitoringOffered || !connected) return
        monitoringEvents = peer to emptyList()
        send(now, Command.Monitoring("received", JsonObject(mapOf("peer" to JsonPrimitive(peer), "limit" to JsonPrimitive(20)))))
        publish(now)
    }

    // ------------------------------------------------------------------ visiteurs (opérateur seulement)

    /** Déconnecter un visiteur (il peut revenir ; pour l'en empêcher : désactiver son compte sur la station). */
    fun kickListener(now: Long, account: String) {
        if (!connected) return
        send(now, Command.ListenerKick(account))
        publish(now)
    }

    /** Rouvrir l'écoute suspendue par une surcharge (la station refuse tant qu'elle n'est pas revenue à la normale). */
    fun reopenListeners(now: Long) {
        if (!connected) return
        send(now, Command.ListenersReopen)
        publish(now)
    }

    // ---- mesure de TOS (opérateur) : chaque point est une prise d'émission NORMALE de ce téléphone (battements envoyés
    // comme pour le PTT tant que l'émission est la sienne) ; la station décide de tout et coupe à la moindre anomalie
    fun swrPlan(now: Long, lowHz: Long, highHz: Long, points: Int, powerPct: Double) {
        if (!connected || listener || hello?.offers("swr") != true) return
        send(now, Command.SwrPlan(lowHz, highHz, points, powerPct))
    }

    fun swrStart(now: Long, lowHz: Long, highHz: Long, points: Int, powerPct: Double) {
        if (!connected || listener || hello?.offers("swr") != true) return
        if (!arming.armed) { log(Tr.t("rigsession.swr_arm_first"), LogLevel.WARN); publish(now); return }
        swr = SwrProgress("preparing", 0, emptyList(), null)
        send(now, Command.SwrStart(lowHz, highHz, points, powerPct))
        publish(now)
    }

    // ---- étalonnage du niveau d'émission numérique (opérateur, lot N2b) : UNE émission de ce téléphone (battements comme
    // pour le PTT) ; la station règle la puissance, émet la tonalité, mesure et remet tout ; annuler = stop
    fun digitalCalibrate(now: Long) {
        if (!connected || listener || hello?.offers("digital_calibrate") != true) return
        val ptt = state?.ptt
        when {
            !protocolOk -> log(Tr.t("rigsession.protocol_unknown_tx"), LogLevel.WARN)
            !arming.armed -> log(Tr.t("digitalcal.arm_first"), LogLevel.WARN)
            ptt != null && ptt.state != "RX" -> log(Tr.t("digitalcal.tx_busy", "owner" to (ptt.owner ?: "?")), LogLevel.WARN)
            digitalCal?.running == true -> Unit
            else -> {
                heartbeat.onToggleSent(now)
                digitalCal = DigitalCalProgress("sending")
                send(now, Command.DigitalCalibrate)
            }
        }
        publish(now)
    }

    /** Contrôle des réglages du poste avant une émission numérique (lecture seule à la station, lot N3b). */
    fun digitalCheck(now: Long) {
        if (!connected || listener || hello?.offers("digital_check") != true) return
        if (digitalCal?.running == true || digitalCheck?.checking == true) return
        digitalCheck = DigitalCheckResult(checking = true)
        send(now, Command.DigitalCheck)
        publish(now)
    }

    /** « Mettre USB MOD Level à 50 % » (étape 609) : bouton EXPRÈS, après confirmation ; en réception seulement (la
     *  station le revérifie sous le verrou de l'émission) ; jamais pendant un étalonnage. */
    fun digitalModLevelSet(now: Long) {
        if (!connected || listener || hello?.offers("digital_mod_level") != true) return
        if (hello?.digital?.modLevel?.writable != true || (state?.ptt?.state ?: "RX") != "RX") return
        if (digitalCal?.running == true || modLevelSet?.sending == true) return
        modLevelSet = ModLevelSetResult(sending = true)
        send(now, Command.DigitalModLevelSet)
        publish(now)
    }

    /** Résultat lu : l'écran revient à l'état de la station. */
    fun digitalCalDismiss(now: Long) {
        if (digitalCal?.running == true) return
        digitalCal = null
        publish(now)
    }

    fun swrCancel(now: Long) {
        if (!connected || listener) return
        send(now, Command.SwrCancel)
    }

    fun swrLast(now: Long) {
        if (!connected || listener || hello?.offers("swr") != true) return
        send(now, Command.SwrLast)
    }

    /** Profils d'égaliseur (opérateur) : enregistrer (remplace le même nom) ou supprimer ; la liste revient dans `voiceProfiles`. */
    fun saveVoiceProfile(now: Long, name: String, settings: JsonObject) {
        if (!connected || listener || voiceProfiles == null) return
        send(now, Command.VoiceProfileSave(name.trim(), settings))
        publish(now)
    }

    fun deleteVoiceProfile(now: Long, name: String) {
        if (!connected || listener || voiceProfiles == null) return
        send(now, Command.VoiceProfileDelete(name))
        publish(now)
    }

    private fun parseVoiceProfiles(raw: kotlinx.serialization.json.JsonElement?): List<VoiceProfile>? =
        (raw as? kotlinx.serialization.json.JsonArray)?.mapNotNull { item ->
            val obj = item as? JsonObject ?: return@mapNotNull null
            val name = (obj["name"] as? JsonPrimitive)?.contentOrNull ?: return@mapNotNull null
            VoiceProfile(name, obj["settings"] as? JsonObject ?: JsonObject(emptyMap()))
        }

    /** Réveil Wake-on-LAN d'un équipement de la liste, paquet envoyé PAR LA STATION (étape 428) ; résultat dans `wolNotice`. */
    fun wolWake(now: Long, mac: String) {
        val devices = wolDevices ?: return
        if (!connected || listener || devices.none { it.mac == mac }) return
        wolNotice = ""; wolNoticeBad = false
        send(now, Command.WolWake(mac))
        publish(now)
    }

    /** État des équipements sondé par la station (fenêtre « Réveiller » ouverte, toutes les 5 s). */
    fun wolProbe(now: Long) {
        if (!connected || listener || wolDevices == null) return
        if (now - wolProbeAt < 4_000) return                     // une sonde à la fois (la station garde 3 s)
        wolProbeAt = now
        send(now, Command.WolProbe)
    }

    /** Banc du SQLvox (lot SV1) : la station garde les 10 dernières secondes REÇUES ; résultat dans `sqlvoxNotice`. */
    fun sqlvoxSample(now: Long, label: String) {
        if (!connected || listener || !sqlvoxBench || label !in setOf("voice", "other")) return     // i18n-ok
        sqlvoxNotice = ""; sqlvoxNoticeBad = false
        send(now, Command.SqlvoxSample(label), label)
        publish(now)
    }

    /** Arrêt du PC de la station (administrateurs) : la station vérifie tout ; résultat dans `hostShutdownNotice`. */
    fun hostShutdown(now: Long) {
        if (!connected || listener || !hostShutdownOffered) return
        hostShutdownNotice = ""; hostShutdownBad = false
        send(now, Command.HostShutdown)
        publish(now)
    }

    fun clearHostShutdownNotice(now: Long) {
        hostShutdownNotice = ""; hostShutdownBad = false
        publish(now)
    }

    /** Synthèse du matériel de la station (opérateurs) ; la réponse arrive dans `hostSections`. N'agit sur rien. */
    fun hostInfo(now: Long) {
        if (!connected || listener) return
        hostSections = null
        send(now, Command.HostInfo)
        publish(now)
    }

    /** Commutateur « Écoute des visiteurs » ; fermer déconnecte les visiteurs présents. */
    fun setListenersOpen(now: Long, on: Boolean) {
        if (!connected) return
        send(now, Command.ListenersOpen(on))
        publish(now)
    }

    // ---- Breizh Audio Box (opérateur, fonction « breizh ») : réglages pris à la PROCHAINE émission, jamais pendant
    private fun breizhOffered() = connected && protocolOk && !listener && hello?.offers("breizh") == true

    /** Volume retour (−20 à +6 dB, pas de 0,5) et/ou « Direct ». */
    fun breizhSet(now: Long, returnGainDb: Double? = null, bypass: Boolean? = null) {
        if (!breizhOffered() || (returnGainDb == null && bypass == null)) return
        send(now, Command.BreizhSet(returnGainDb?.let { Breizhs.snapGain(it) }, bypass))
        publish(now)
    }

    // ---- FreeDV (opérateur, fonction « freedv ») : mode de la station en RÉCEPTION ; la station le refuse en émission
    fun freedvSet(now: Long, on: Boolean) {
        if (!connected || !protocolOk || listener || hello?.offers("freedv") != true) return
        freedvNotice = ""
        send(now, Command.FreedvSet(on))
        publish(now)
    }

    /**
     * Toucher une ligne de la liste « Activité FreeDV » (OPÉRATEUR) : QSY IMMÉDIAT, sans confirmation (décision de
     * l'utilisateur) ; USB d'abord si le poste n'est ni en USB ni en PKTUSB, puis la fréquence (comme client.freedvQsy).
     * Refusé pendant l'émission, ici et par la station ; un refus s'affiche dans la fenêtre FreeDV.
     */
    fun freedvActivityQsy(now: Long, hz: Long) {
        if (!connected || listener || freedvActivity == null || hz <= 0) return
        if (!protocolOk) { control(now); return }
        if ((state?.ptt?.state ?: "RX") != "RX") {
            freedvActivityNotice = Texts.refusal("tx_active")
            log(freedvActivityNotice, LogLevel.WARN)
            publish(now)
            return
        }
        freedvActivityNotice = ""
        fdvaTargetText = FreeDvActivities.freqText(hz)
        FreeDvActivities.qsyMode(state?.rig?.mode)?.let { send(now, Command.SetMode(it, 0), FDVA_TAG) }
        send(now, Command.SetFrequency(hz), FDVA_TAG)
        publish(now)
    }

    fun breizhReactivate(now: Long) {
        if (!breizhOffered()) return
        send(now, Command.BreizhReactivate)
    }

    // ---- sonde de qualité réseau (fonction « netprobe ») : mesure et affiche, n'agit jamais sur l'émission
    private fun netOperator() = connected && protocolOk && !listener && netOffered

    /** La couche Android sonde /health toutes les 5 s tant que c'est vrai (connecté ou en reconnexion). */
    val netProbing: Boolean get() = netOffered && (connected || reconnect != null)

    /** Réponse (ou échec) de GET /health. */
    fun netHealth(ok: Boolean) { if (netOffered) net.health(ok) }

    fun netStats(now: Long, days: Int = 30) {
        if (!netOperator()) return
        netStatus = Tr.t("rigsession.net_reading")
        send(now, Command.NetStats(days))
        publish(now)
    }

    fun netClear(now: Long) { if (netOperator()) { send(now, Command.NetClear); publish(now) } }

    fun netThresholds(now: Long, netType: String, rttWarn: Double, rttAlert: Double, lossWarn: Double, lossAlert: Double) {
        if (!netOperator() || rttWarn >= rttAlert || lossWarn >= lossAlert) return
        send(now, Command.NetThresholds(netType, rttWarn, rttAlert, lossWarn, lossAlert))
    }

    fun netThresholdsReset(now: Long, netType: String) { if (netOperator()) send(now, Command.NetThresholds(netType, reset = true)) }

    fun netVpnIgnore(now: Long, address: String) { if (netOperator()) send(now, Command.NetVpnIgnore(address)) }

    /** Export anonyme : morceaux demandés l'un après l'autre, puis `onNetExport`. */
    fun netExport(now: Long) {
        if (!netOperator() || netExport != null) return
        netExport = "" to java.io.ByteArrayOutputStream()
        netStatus = Tr.t("rigsession.net_exporting")
        send(now, Command.NetExport(0))
        publish(now)
    }

    fun breizhLog(now: Long) {
        if (!breizhOffered()) return
        send(now, Command.BreizhLog)
    }

    private val listener: Boolean get() = hello?.listener == true

    private fun send(now: Long, command: Command, tag: String? = null) {
        if (listener && command.name !in Command.LISTENER) {      // visiteur : rien d'autre ne part vers la station
            if (now - lastForbiddenLog > 2000) {
                lastForbiddenLog = now
                log(Texts.refusal("forbidden", ""), LogLevel.WARN)
            }
            return
        }
        val id = nextId++
        if (link.send(command.encode(id))) pending[id] = Pending(command.name, now,
            tag ?: (command as? Command.Friends)?.action ?: (command as? Command.Monitoring)?.action
                ?: (command as? Command.FreedvSet)?.on?.toString().orEmpty())
    }

    private fun mineActive(): Boolean {
        val p = state?.ptt ?: return false
        val me = hello?.clientId ?: return false
        return p.state in Protocol.ACTIVE_STATES && p.owner == me
    }

    private fun mineTx(): Boolean {
        val p = state?.ptt ?: return false
        return p.state == "TX" && p.owner != null && p.owner == hello?.clientId
    }

    private fun giveUp(now: Long, why: String) {
        teardown()
        reconnect = null
        status = LinkStatus.DISCONNECTED
        log(Tr.t("rigsession.giveup", "why" to why), LogLevel.BAD, Depanneur.connection())
        link.alert(LinkAlert.FAILED)
    }

    /** Ferme tout : micro d'abord, puis la liaison ; oublie l'état de la station (rien n'est supposé ensuite). */
    private fun teardown() {
        link.setMicOpen(false)
        if (status != LinkStatus.DISCONNECTED || attemptActive) link.close()
        attemptActive = false
        helloDeadline = null
        heartbeat.onDisconnected()
        watch.reset()
        arming.onConnected()
        silenceAlerted = false
        bye = null
        hello = null
        state = null
        memories = emptyList()
        spotBook.clear()
        clusterHealth = null
        clusterStatus = null
        beeps = null
        recentSpots = emptyList()
        selcall = null
        hostSections = null
        voiceProfiles = null
        swr = null; swrPlan = null; swrChoices = null; swrLast = null
        digitalCal = null; digitalCalState = null; digitalCheck = null; modLevelSet = null
        breizhEvents = emptyList()
        freedvNotice = ""
        freedvActivity = null; freedvActivityNotice = ""
        rigNotice = ""; rigNoticeBad = false; rigTotOff = false
        serviceNotice = ""
        rigSettingsOffered = false; rigSettings = null; rigSettingsAsked = false; rigSettingsDialog = false
        scanOffered = false; scanMsg = null; scanNotice = ""
        powerRun = null; powerOffNotice = ""; powerOffered = false
        wolDevices = null; wolNotice = ""; wolNoticeBad = false; wolStates = null
        hostShutdownOffered = false; hostShutdownNotice = ""; hostShutdownBad = false
        sqlvoxBench = false; sqlvoxNotice = ""; sqlvoxNoticeBad = false
        cw.forget(""); cw.offered(false)
        powerOnConnect = false                                    // une reconnexion automatique n'allume jamais le poste
        protocolOk = true
        net.stop(wall())                                         // les résumés restent : remis à la reconnexion
        netStats = null; netExport = null; netStatus = ""
        pending.clear()
        rttMs = null
        status = LinkStatus.DISCONNECTED
    }

    private fun log(text: String, level: LogLevel, help: String = "") {
        log.addLast(LogLine(wall(), text, level, help))
        while (log.size > MAX_LOG) log.removeFirst()
    }

    private fun publish(now: Long = -1) {
        val r = reconnect
        val next = RigState(
            status = status,
            hello = hello,
            state = state,
            ptt = state?.let { s -> hello?.let { PttView.of(s.ptt, it.clientId) } },
            armed = arming.armed,
            protocolOk = protocolOk,
            reconnect = r?.let {
                ReconnectInfo(
                    remainingS = if (now >= 0) maxOf(0, ((it.deadline - now + 999) / 1000).toInt()) else it.windowS,
                    attempts = it.attempts, windowS = it.windowS, lastError = lastAttemptError,
                )
            },
            rttMs = rttMs,
            log = log.toList(),
            memories = memories,
            bandSpots = bands.spots,
            spots = spotBook.all().sortedBy { it.hz },
            clusterHealth = clusterHealth,
            clusterStatus = clusterStatus,
            clusterStatusAtMs = clusterStatusAt,
            beeps = beeps,
            recentSpots = recentSpots,
            selcall = selcall,
            listener = listener,
            presence = PresenceUi.of(state?.presence, listener),
            host = HostHealth.of(state?.host, listener),
            hostSections = hostSections,
            voiceProfiles = voiceProfiles,
            swr = swr, swrPlan = swrPlan, swrChoices = swrChoices, swrLast = swrLast,
            wol = if (listener) null else wolDevices, wolNotice = wolNotice, wolNoticeBad = wolNoticeBad,
            wolStates = wolStates, hostShutdownOffered = hostShutdownOffered && !listener,
            hostShutdownNotice = hostShutdownNotice, hostShutdownBad = hostShutdownBad,
            sqlvoxBench = sqlvoxBench && !listener, sqlvoxNotice = sqlvoxNotice, sqlvoxNoticeBad = sqlvoxNoticeBad,
            breizh = if (listener) null else Breizhs.view(state?.breizh),
            breizhEvents = if (listener) emptyList() else breizhEvents,
            net = NetUi.view(state?.net),
            netStats = netStats, netStatus = netStatus,
            monitoring = if (monitoringOffered && !listener) MonitoringState(monitoringData, monitoringCode, monitoringJoined,
                                                                             monitoringEvents, monitoringNotice) else null,
            diffusion = if (diffusionOffered && !listener) DiffusionState(state?.diffusion, diffusionNotice, diffusionNoticeBad,
                                                                          diffusionUser ?: state?.diffusion?.listenerUser,
                                                                          diffusionPassword, diffusionConfirm,
                                                                          diffusionSdrOffered, diffusionAnalysisOffered) else null,
            journal = if (listener) null else journal.view(),
            sstv = if (listener) null else sstv.view()?.copy(tx = if (sstv.isWanted) sstvTx.view() else null),
            sdr = if (connected && sdrOffered && !listener) sdrStatus else null,
            ft8 = ft8.view(state?.ft8)?.copy(tx = ft8Tx.view(hello, state?.ft8)),
            digitalChips = if (connected && protocolOk) DigitalModes.chips(hello) else emptyList(),
            digitalCalState = if (connected && protocolOk && !listener) digitalCalState else null,
            digitalCal = if (connected && !listener) digitalCal else null,
            digitalCheck = if (connected && !listener) digitalCheck else null,
            digitalModLevel = if (connected && protocolOk && !listener) hello?.digital?.modLevel else null,
            digitalModLevelOffered = connected && protocolOk && !listener && hello?.offers("digital_mod_level") == true,
            modLevelSet = if (connected && !listener) modLevelSet else null,
            maxPowerW = hello?.maxPowerW ?: 0,
            friends = if (friendsOffered && !listener) FriendsState(friendsData, friendsAt, friendsBackPoint != null,
                                                                    friendsStats, friendsInvite, friendsNotice) else null,
            freedv = if (hello?.offers("freedv") == true) FreeDvs.view(state?.freedv ?: hello?.freedv, wall() / 1000.0) else null,
            freedvNotice = freedvNotice,
            freedvActivity = FreeDvActivities.view(freedvActivity, state?.rig?.frequencyHz, wall() / 1000.0),
            freedvActivityNotice = freedvActivityNotice,
            rigNotice = rigNotice,
            rigNoticeBad = rigNoticeBad,
            serviceNotice = if (connected && serviceNotice != serviceNoticeClosed) serviceNotice else "",
            rigTotOff = rigTotOff && !listener,
            rigSettingsDialog = rigSettings?.takeIf { rigSettingsDialog && !listener },
            rigSettingsStatus = if (connected && !listener) rigSettings?.statusText.orEmpty() else "",
            scan = if (connected) Scan.view(scanMsg, hello?.clientId, scanSilence) else null,
            scanHeard = scanHeard.filter { it.hz > 0 && !Scan.excluded(scanExcludes, it.hz, it.mode) }.take(30).map { Scan.heardRow(it) },
            scanExcludes = scanExcludes,
            scanTemplates = scanTemplates.sortedBy { it.name.lowercase() },
            scanTemplateOffered = connected && scanOffered && !listener && hello?.offers("scan_template") == true,   // i18n-ok
            scanExcludeOffered = connected && scanOffered && !listener && hello?.offers("scan_exclude") == true,   // i18n-ok
            scanHeardSince = scanHeardSince,
            scanOffered = connected && scanOffered && !listener,
            scanSpectrumOffered = connected && scanOffered && !listener && hello?.offers("scan_spectrum") == true,   // i18n-ok
            scanZones = if (connected && scanOffered && !listener && hello?.offers("scan_zone") == true)   // i18n-ok
                Scan.zones(hello?.scanZones.orEmpty(), state?.rig?.frequencyHz) else emptyList(),
            scanNotice = scanNotice,
            powerDialog = if (listener) null else Power.dialog(powerRun),
            powerBanner = if (connected) Power.banner(state?.rig?.power, hello, powerRun?.status == "running") else null,
            stopHold = Power.stopHold(hello, state?.rig?.power),
            powerOffNotice = powerOffNotice,
            powerCarTitle = if (connected) Power.carTitle(state?.rig?.power, powerRun) else null,
            safeLockout = if (connected) null else safeLockout,
            cw = if (listener) CwUi() else cw.ui,
        )
        if (next != snapshot) {
            snapshot = next
            onChange?.invoke(next)
        }
    }

    companion object {
        /** Étiquette des commandes d'un QSY de la liste d'activité FreeDV (refus montré dans la fenêtre FreeDV). */
        private const val FDVA_TAG = "fdva"
        const val PING_EVERY_MS = 2000L
        const val COMMAND_TIMEOUT_MS = 5000L
        /** Allumage du poste : ports, ordre (20 s), attente (120 s au plus), relecture. */
        const val POWER_ON_TIMEOUT_MS = 150_000L
        /** Connexion manuelle : le canal doit s'ouvrir dans ce délai après la réponse de la station. */
        const val HELLO_TIMEOUT_MS = 15_000L
        const val LINK_ALERT_REPEAT_MS = 3000L
        const val MAX_LOG = 60
        /** Nom d'une mémoire : 40 caractères au plus (station : memories.MAX_NAME). */
        const val MEMORY_NAME_MAX = 40
    }
}
