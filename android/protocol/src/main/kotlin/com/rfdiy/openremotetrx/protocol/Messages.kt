// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.protocol

import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.SerializationException
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.decodeFromJsonElement
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonObject

/** Messages reçus de la station (docs/protocole.md § 8). Un champ ou un type inconnu est ignoré, jamais une erreur. */
sealed interface ServerMessage

@Serializable
data class Capabilities(
    val model: Int = 0,
    @SerialName("model_name") val modelName: String = "",
    val manufacturer: String = "",
    val modes: List<String> = emptyList(),
    @SerialName("can_set_frequency") val canSetFrequency: Boolean = true,
    @SerialName("can_get_frequency") val canGetFrequency: Boolean = true,
    @SerialName("can_set_mode") val canSetMode: Boolean = true,
    @SerialName("can_get_mode") val canGetMode: Boolean = true,
    @SerialName("can_get_ptt") val canGetPtt: Boolean = false,
    @SerialName("has_s_meter") val hasSMeter: Boolean = false,
    val functions: List<String> = emptyList(),
    val levels: List<String> = emptyList(),
    val complete: Boolean = false,
    val filters: Map<String, List<Int>> = emptyMap(),
    val preamps: List<Int> = emptyList(),
    val attenuators: List<Int> = emptyList(),
    @SerialName("level_ranges") val levelRanges: Map<String, List<Double>> = emptyMap(),
    /** Split lisible (« Can get Split VFO ») ; null = non déclaré. */
    @SerialName("can_get_split") val canGetSplit: Boolean? = null,
    /** Décalage relais lisible (« Can get Repeater Duplex / Offset », station 0.290.0+) ; null = non déclaré. */
    @SerialName("can_get_rptr_shift") val canGetRptrShift: Boolean? = null,
    @SerialName("can_get_rptr_offs") val canGetRptrOffs: Boolean? = null,
    /** Décalages maximaux du clarifieur (Hz) ; 0 = inconnu. */
    @SerialName("max_rit_hz") val maxRitHz: Int = 0,
    @SerialName("max_xit_hz") val maxXitHz: Int = 0,
    /** Allumage et extinction par la CAT (« Can set / get Power Stat », station 0.222.0+). */
    @SerialName("can_set_power") val canSetPower: Boolean = false,
    @SerialName("can_get_power") val canGetPower: Boolean = false,
)

@Serializable
data class Memory(
    val id: String,
    val name: String,
    val hz: Long,
    val mode: String,
    val favorite: Boolean = false,
)

@Serializable
data class SpectrumCapability(
    val source: String = "",
    @SerialName("level_max") val levelMax: Int = 0,
    @SerialName("max_fps") val maxFps: Int = 0,
)

@Serializable
data class Hello(
    val protocol: Int,
    @SerialName("client_id") val clientId: String,
    /** « operator » ou « listener » (visiteur en réception seule, station 0.71.0+) : décidé par la station. */
    val role: String = "operator",
    /** Nom montré aux autres connectés (jamais l'identifiant) ; vide sur une station ancienne. */
    val pseudo: String = "",
    val version: String = "",
    val capabilities: Capabilities? = null,
    @SerialName("tx_modes") val txModes: List<String> = emptyList(),
    @SerialName("max_power_w") val maxPowerW: Int = 0,
    val memories: List<Memory> = emptyList(),
    val layouts: Boolean = false,
    val spectrum: SpectrumCapability? = null,
    val beeps: JsonObject? = null,
    /** État du SELCALL de la station (comme le message `selcall`), null si la station ne l'offre pas. */
    val selcall: JsonObject? = null,
    /** Rediffusion d'un enregistrement de l'audio reçu, accordée sur la station (station 0.91.0+) ; null sinon. */
    val replay: ReplayInfo? = null,
    /** FreeDV RADE V1 en réception (station 0.122.0+, comme `state.freedv`) ; null sans `[freedv] enabled`. */
    val freedv: FreedvStatus? = null,
    /** openRemoteTRX Console sur le réseau (station 0.178.0+) : `{port}` pour un opérateur ADMINISTRATEUR, sinon null. */
    /** Mode FT8 de la station (station 0.449.0+, opérateurs, docs/protocole.md § 31) ; null sans `[ft8] enabled`. */
    val ft8: Ft8Hello? = null,
    /** Mode du poste en numérique (station 0.451.0+, opérateurs) : bouton SSTV de la rangée des modes ; null sinon. */
    val digital: DigitalInfo? = null,
    @SerialName("remote_console") val remoteConsole: RemoteConsoleInfo? = null,
    /** Mises à jour connues de la station (station 0.283.0+, opérateurs) : null pour un visiteur ou une station ancienne. */
    val updates: UpdatesInfo? = null,
    /** Fiche technique du poste (station 0.284.0+) : délais, filtres, source du squelch ; null sur une station ancienne. */
    @SerialName("rig_spec") val rigSpec: RigSpecInfo? = null,
    /** Étalonnage du squelch (station 0.299.0+, menu 2.10) : repère et valeur « S5,4 » ; null = repère estimé. */
    @SerialName("squelch_cal") val squelchCal: SquelchCalInfo? = null,
    val cw: CwInfo? = null,
    /** Équipements à réveiller par Wake-on-LAN (étape 428, opérateurs) : station en tête ; null pour un visiteur. */
    val wol: WolInfo? = null,
    /** Zones du scan (station 0.347.0+, opérateurs) : « Zone DX » du 27 MHz… ; vide sur une station ancienne. */
    @SerialName("scan_zones") val scanZones: List<ScanZone> = emptyList(),
    /** Fréquences sautées par le scan guidé (station 0.350.0+, opérateurs), gardées sur la station. */
    @SerialName("scan_excludes") val scanExcludes: List<ScanExclude> = emptyList(),
    /** Modèles de scan nommés (station 0.351.0+, opérateurs), gardés sur la station. */
    @SerialName("scan_templates") val scanTemplates: List<ScanTemplate> = emptyList(),
    /** Langue retenue par la station pour ses textes (`detail`, `message`) ; vide sur une station antérieure à 0.236.0. */
    val lang: String = "",
    val features: List<String> = emptyList(),
    /** Message du service d'accès par Internet (station 0.516.0+, opérateurs) : texte brut, vide ou null = aucun. */
    @SerialName("service_notice") val serviceNotice: String? = null,
) : ServerMessage {
    fun offers(feature: String): Boolean = feature in features
    val listener: Boolean get() = role == "listener"
}

/** Visiteurs (docs/visiteurs-cahier-des-charges.md) : `state.presence`. */
@Serializable
data class PresencePerson(val pseudo: String = "", val role: String = "", @SerialName("since_s") val sinceS: Int = 0, val count: Int = 1)

@Serializable
data class PresenceConnection(
    val id: String = "", val pseudo: String = "", val role: String = "", val source: String = "",
    @SerialName("since_s") val sinceS: Int = 0,
)

@Serializable
data class PresenceSuspended(
    val reason: String = "", val message: String = "", @SerialName("since_s") val sinceS: Int = 0,
    val locked: Boolean = false, @SerialName("reopen_in_s") val reopenInS: Int? = null,
)

@Serializable
data class Presence(
    val operators: Int = 0,
    val listeners: Int = 0,
    @SerialName("max_listeners") val maxListeners: Int = 0,
    /** Commutateur de l'opérateur (station 0.74.0+) ; null = station sans commutateur. */
    val open: Boolean? = null,
    val suspended: PresenceSuspended? = null,
    @SerialName("grace_remaining_s") val graceRemainingS: Double? = null,
    val people: List<PresencePerson> = emptyList(),
    /** Pour un OPÉRATEUR seulement : identifiants et origines. */
    val connections: List<PresenceConnection> = emptyList(),
)

/** État de l'émission, tel que la station le publie : c'est LUI qui s'affiche, jamais un état supposé. */
@Serializable
data class PttStatus(
    val state: String = "RX",
    val owner: String? = null,
    @SerialName("tot_remaining_s") val totRemainingS: Double? = null,
    @SerialName("tot_warning") val totWarning: Boolean = false,
    @SerialName("last_cut_reason") val lastCutReason: String = "",
    val fault: String = "",
    @SerialName("local_remaining_s") val localRemainingS: Double? = null,
    @SerialName("local_reason") val localReason: String = "",
    @SerialName("local_tx") val localTx: Boolean = false,
    @SerialName("temp_alert") val tempAlert: String = "",
    @SerialName("temp_c") val tempC: Double? = null,
    /** Seulement dans les réponses (result.ptt) ; indicatif. */
    val event: String = "",
)

@Serializable
data class RigStatus(
    val connected: Boolean = false,
    @SerialName("frequency_hz") val frequencyHz: Long? = null,
    val mode: String? = null,
    @SerialName("passband_hz") val passbandHz: Int? = null,
    @SerialName("strength_db") val strengthDb: Double? = null,
    val functions: Map<String, Boolean> = emptyMap(),
    val levels: Map<String, Double> = emptyMap(),
    /** Split en service ; null = inconnu (poste qui ne le dit pas). */
    val split: Boolean? = null,
    /** Fréquence d'ÉMISSION en split ; null hors split. */
    @SerialName("tx_frequency_hz") val txFrequencyHz: Long? = null,
    /** Décalages du clarifieur : « RIT », « XIT » (ΔTX) en Hz. */
    val offsets: Map<String, Int> = emptyMap(),
    /** VFO actif tel que Hamlib le nomme (VFOA, VFOB, MEM, Main, Sub) ; null = non lisible (IC-7300MK2). Station 0.65.0+. */
    val vfo: String? = null,
    /** Alimentation (station 0.222.0+) : "on", "off" (éteint ou muet), null = inconnue ; visiteurs compris. */
    val power: String? = null,
    /** Squelch ouvert d'après le POSTE (station 0.286.0+, fiche du poste) ; null = non lu ou en émission. Affichage seul. */
    val dcd: Boolean? = null,
)

/** Allumage et extinction du poste (fonction « power », opérateurs ; docs/protocole.md § 21) : `state.power`. */
@Serializable
data class PowerStatus(
    /** on, off, starting, stopping, unknown. */
    val state: String = "unknown",
    val available: Boolean = false,
    val by: String = "",
    /** stop_hold, connect, button, idle. */
    val how: String = "",
    /** Dernier ordre réussi : "on" ou "off". */
    val last: String = "",
    val since: Double? = null,
)

/** Rediffusion permise par la station : durée maximale de l'enregistrement (TOT - 5 s). */
@Serializable
data class ReplayInfo(@SerialName("max_s") val maxS: Int = 0)

/** `hello.remote_console` : port HTTPS de la console sur le réseau (même adresse que la station). */
@Serializable
data class RemoteConsoleInfo(val port: Int = 0)

/** Version publiée (station : `{version, page_url}` ; application : avec `code` = versionCode Android). */
@Serializable
data class PublishedVersion(val version: String = "", val code: Int = 0, @SerialName("page_url") val pageUrl: String = "")

/** `hello.rig_spec` (étape 393, trxstation/rigspec) : ce que Hamlib ne dit pas du modèle. Donnée seulement. */
@Serializable
data class RigSpecInfo(
    val model: Int = 0,
    val name: String = "",
    val receivers: Int = 1,
    val verified: Boolean = false,
    val timing: RigSpecTiming = RigSpecTiming(),
    val filters: RigSpecFilters = RigSpecFilters(),
    val squelch: RigSpecSquelch = RigSpecSquelch(),
    /** Mode du poste conseillé en numérique (station 0.450.0+, FT8, SSTV, CW de la station) ; `[digital] mode` de station.toml l'emporte. */
    val digital: RigSpecDigital = RigSpecDigital(),
)

@Serializable
data class RigSpecDigital(val mode: String = "PKTUSB", val verified: Boolean = false)

@Serializable
data class RigSpecTiming(
    @SerialName("read_delay_s") val readDelayS: Double = 0.0,
    @SerialName("tuner_delay_s") val tunerDelayS: Double = 0.0,
    @SerialName("linked_changes") val linkedChanges: Boolean = false,
)

/** `kind` : unknown, presets (FIL1/2/3), steps (paliers imposés), none. */
@Serializable
data class RigSpecFilters(
    val kind: String = "unknown",
    val presets: Int = 0,
    /** Paliers permis par mode Hamlib (Hz croissants), `kind` = steps ; mode absent = paliers inconnus. */
    val steps: Map<String, List<Int>> = emptyMap(),
    /** Liste courte de l'appui bref sur FIL (steps), dans un mode dont les paliers la contiennent toute. */
    val quick: List<Int> = emptyList(),
    /** Largeur envoyée avec un mode sans largeur choisie : 0 = normale (Hamlib), -1 = inchangée (station 0.291.0+). */
    @SerialName("mode_width") val modeWidth: Int = 0,
)

/** `source` : estimate (repère comparé au S-mètre), busy (état « occupé » du poste), dcd (Hamlib). */
@Serializable
data class RigSpecSquelch(
    val source: String = "estimate",
    /** Source busy : lecture brute du poste (ex. « BY; »), expression à un groupe, valeur « ouvert » (station 0.291.0+). */
    val query: String = "",
    val reply: String = "",
    @SerialName("open_value") val openValue: String = "",
)

/** Équipement du réseau local de la station (Wake-on-LAN, étape 428) : `ip` = dernière adresse connue ("" inconnue),
 *  `station` = la station elle-même, `wifi` (station seulement) = carte Wi-Fi, réveil rarement possible. */
@Serializable
data class WolDevice(
    val name: String = "", val mac: String = "", val ip: String = "", val station: Boolean = false,
    val wifi: Boolean? = null,
    /** Répond au ping (false = le bloque, null = jamais vérifié) ; station 0.319.0+. */
    val ping: Boolean? = null,
    /** Station seulement (0.319.0+) : Wake-on-LAN armé sur sa carte réseau ; null = illisible. */
    @SerialName("wol_armed") val wolArmed: Boolean? = null,
)

/** `hello.scan_zones` (étape 462) : zone `id` de la plage `range` (bornes en Hz). */
@Serializable
data class ScanZone(
    val id: String = "", val range: String = "",
    @SerialName("range_low_hz") val rangeLowHz: Long = 0, @SerialName("range_high_hz") val rangeHighHz: Long = 0,
    @SerialName("low_hz") val lowHz: Long = 0, @SerialName("high_hz") val highHz: Long = 0,
)

/** `hello.wol` (étape 428). */
@Serializable
data class WolInfo(val devices: List<WolDevice> = emptyList())

/** `hello.cw` (étape 413) : mode du poste exigé par la manipulation CW et variante du PTT (`hang`, `hold`). */
@Serializable
data class CwInfo(val mode: String = "", val variant: String = "")

/** `hello.squelch_cal` (étape 411) : 10 valeurs SQL (0 à 1) quand le poste affiche 1… 9, 9+10 ; `source` = station ou model. */
@Serializable
data class SquelchCalInfo(
    val points: List<Double> = emptyList(),
    @SerialName("levels_db") val levelsDb: List<Int> = emptyList(),
    val source: String = "",
)

/** `hello.updates` (étape 392) : version plus récente de la station, dernière APK publiée de l'application. */
@Serializable
data class UpdatesInfo(val station: PublishedVersion? = null, val app: PublishedVersion? = null)

/** Santé de la machine de la station (station 0.83.0+, opérateurs seulement ; null pour un visiteur). */
@Serializable
data class Host(
    @SerialName("cpu_pct") val cpuPct: Int? = null,
    @SerialName("mem_pct") val memPct: Int? = null,
    @SerialName("disk_pct") val diskPct: Int? = null,
    @SerialName("temp_c") val tempC: Int? = null,
    /** Raspberry Pi ralenti EN CE MOMENT (alimentation, chaleur) ; null ailleurs. */
    val throttled: Boolean? = null,
    /** 0 à 1 : mesure la plus proche de son seuil rouge (rouge à 0,9). */
    val load: Double? = null,
    val level: String = "ok",
    val worst: String = "",
)

/** Breizh Audio Box dans la chaîne d'émission (station 0.100.0+, opérateurs, docs/protocole.md § 14) ; absent sinon. */
@Serializable
data class BreizhStatus(
    /** connecting, ready, active (émission par Breizh), fallback (repli), refused. */
    val state: String = "connecting",
    /** Route de l'émission EN COURS, sinon de la prochaine : « breizh » ou « direct ». */
    val route: String = "direct",
    val bypass: Boolean = false,
    @SerialName("return_gain_db") val returnGainDb: Double = 0.0,
    @SerialName("rtt_ms") val rttMs: Int? = null,
    val late: Int = 0,
    val lost: Int = 0,
    val peer: String = "",
    @SerialName("reactivate_in_s") val reactivateInS: Int? = null,
)

/** Dernier arrêt d'une diffusion : cause (operator, duration, overload, gateway_restart, auth, disabled,
 *  station_stop) et heure (s). */
@Serializable
data class DiffusionStop(val cause: String = "", val at: Double? = null)

/**
 * Diffusion en direct (station 0.189.0+, fonction « diffusion », opérateurs seulement, docs/protocole.md § 20) ;
 * absent pour un visiteur ou sans le module. `silence` (0.191.0+) : raison d'un silence voulu pour les auditeurs.
 */
@Serializable
data class DiffusionStatus(
    val enabled: Boolean = false,
    val active: Boolean = false,
    val accepted: Boolean = false,
    @SerialName("outside_bands") val outsideBands: Boolean = false,
    val codec: String = "",
    val problem: String? = null,
    @SerialName("last_stop") val lastStop: DiffusionStop? = null,
    @SerialName("listen_page") val listenPage: String? = null,
    val access: String? = null,
    val voice: Boolean = false,
    val phase: String? = null,
    val listeners: Int? = null,
    val operator: String? = null,
    @SerialName("remaining_s") val remainingS: Int? = null,
    @SerialName("stream_url") val streamUrl: String? = null,
    @SerialName("listener_user") val listenerUser: String? = null,
    @SerialName("meta_choice") val metaChoice: List<String> = emptyList(),
    val silence: String? = null,
    /** « trx » ou « sdr » (diffusion depuis le SDR, station 0.371.0+, docs/protocole.md § 20.1) ; null avant. */
    val source: String? = null,
    /** Qui utilise le SDR de la station (arbitre, lot AN1) ; null sans SDR. */
    @SerialName("sdr_use") val sdrUse: SdrUseInfo? = null,
    /** Diffusion avec analyse du signal (station 0.378.0+, docs/protocole.md § 20.2) ; null sans analyse. */
    val analysis: DiffusionAnalysis? = null,
)

/**
 * state.diffusion.analysis : mode, gabarits, dernier état du moteur, verdicts par gabarit (`dans`, `hors`, `voisin`,
 * `non_mesurable`), refus du serveur, adresse de la page d'analyse (0.379.0+), capture partagée (0.384.0+), captures
 * gardées par le serveur (0.387.0+).
 */
@Serializable
data class DiffusionAnalysis(
    val mode: String? = null,
    val masks: List<String> = emptyList(),
    val state: String? = null,
    val cause: String? = null,
    val verdicts: Map<String, String?> = emptyMap(),
    val sent: Int = 0,
    val refused: Boolean = false,
    val page: String? = null,
    val capture: DiffusionCaptureSend? = null,
    val kept: DiffusionKept? = null,
)

/** Envoi de la dernière capture au serveur : `state` = envoi, envoyee ou refusee ; `pct` pendant l'envoi. */
@Serializable
data class DiffusionCaptureSend(val name: String? = null, val state: String? = null, val pct: Int? = null,
                                val status: Int? = null)

/** Captures sauvegardées gardées par le serveur : `state` = envoi, ok, refusee ou indisponible ; `n` sur `total`. */
@Serializable
data class DiffusionKept(val state: String? = null, val n: Int? = null, val total: Int? = null, val name: String? = null,
                         val pct: Int? = null, val status: Int? = null)

/** state.diffusion.sdr_use : SDR libre, pris par une diffusion (owner) ou utilisé par des opérateurs (users). */
@Serializable
data class SdrUseInfo(
    val free: Boolean = true,
    val owner: SdrOwnerInfo? = null,
    val users: List<SdrUserInfo> = emptyList(),
)

@Serializable
data class SdrOwnerInfo(val who: String? = null, val purpose: String? = null, val since: Long? = null,
                        val follow: Boolean = false)

/** `what` : « listen » (écoute), « view » (rubrique SDR), « diffusion ». */
@Serializable
data class SdrUserInfo(val who: String? = null, val what: String? = null)

/** FreeDV : indicatif décodé (le plus récent en tête de `calls`). */
@Serializable
data class FreedvCall(val callsign: String? = null, @SerialName("snr_db") val snrDb: Double? = null, val t: Double? = null)

/** FreeDV : séquence de voix reçue, notée de 1 à 5 par la station. */
@Serializable
data class FreedvSequence(
    val start: Double? = null,
    @SerialName("duration_s") val durationS: Double? = null,
    val note: Double? = null,
    val detail: String = "",
    val callsigns: List<String> = emptyList(),
)

/**
 * FreeDV RADE V1 en réception (station 0.122.0+, docs/protocole.md § 17) : `state.freedv` et `hello.freedv`, TOUTES les
 * connexions (visiteurs compris) ; absent sans `[freedv] enabled`. `on` absent = objet illisible (rien à afficher).
 */
@Serializable
data class FreedvStatus(
    val on: Boolean? = null,
    /** demarrage, ecoute, relance, panne, arret. */
    val engine: String = "arret",
    /** search, candidate, sync. */
    val sync: String = "search",
    /** Synchro tenue au moins 2 s : seule « voix » affichée (les fausses synchros du bruit durent ~1 s). */
    val confirmed: Boolean = false,
    @SerialName("snr_db") val snrDb: Double? = null,
    @SerialName("foff_hz") val foffHz: Double? = null,
    val restarts: Int = 0,
    val cause: String? = null,
    /** Cause de l'abandon après les relances (mode quitté tout seul) ; null sinon. */
    val fault: String? = null,
    val calls: List<FreedvCall> = emptyList(),
    val sequences: List<FreedvSequence> = emptyList(),
)

/** `hello.digital` (station 0.451.0+) : mode du poste en numérique (`[digital] mode`, sinon fiche du poste) ;
 *  `calibration` (station 0.455.0+) : état de l'étalonnage de l'émission numérique, null si la station ne l'offre pas. */
@Serializable
data class DigitalInfo(
    val mode: String = "",
    val calibration: DigitalCalibrationState? = null,
    /** Niveau d'entrée du poste (USB MOD Level, station 0.466.0+) ; null si la fiche ne le connaît pas. */
    @SerialName("mod_level") val modLevel: DigitalModLevel? = null,
)

/** `hello.digital.mod_level` : menu du poste, chemin au poste, valeur conseillée ; `writable` = la station sait le
 *  mettre à cette valeur (`digital_mod_level_set`, écriture prouvée à l'afficheur). */
@Serializable
data class DigitalModLevel(
    val label: String = "",
    val path: String = "",
    @SerialName("advised_pct") val advisedPct: Int = 50,
    val writable: Boolean = false,
)

/** Réglage qui diffère de l'étalonnage (`changed` du contrôle `digital_check`, docs/protocole.md § 32) : libellé et
 *  valeurs comme l'afficheur du poste les montre ; `kind` = rig (à remettre au poste) ou station (étalonnage à refaire). */
@Serializable
data class DigitalChanged(
    val role: String = "",
    val label: String = "",
    val value: String = "",
    val expected: String = "",
    val kind: String = "",
)

/** État de l'étalonnage numérique (docs/protocole.md, `hello.digital.calibration`) : `state` = none / ok / recalibrate. */
@Serializable
data class DigitalCalibrationState(
    val state: String = "none",
    /** Compte qui étalonne en ce moment, sinon null. */
    val running: String? = null,
    @SerialName("level_dbfs") val levelDbfs: Double? = null,
    @SerialName("knee_dbfs") val kneeDbfs: Double? = null,
    val date: String? = null,
    /** "" ; mod_level_high ; mod_level_low (niveau du poste à régler). */
    val advice: String? = null,
    @SerialName("power_pct") val powerPct: Int? = null,
    /** Baisses de la station pour l'ALC (0 ou négatif, station 0.457.0+). */
    @SerialName("trim_db") val trimDb: Double? = null,
    /** state = recalibrate : réglages qui diffèrent au dernier contrôle. */
    val changed: List<DigitalChanged> = emptyList(),
)

/** `hello.ft8` (station 0.449.0+, opérateurs, docs/protocole.md § 31). */
@Serializable
data class Ft8Hello(
    val mode: String = "",
    val frequencies: List<Long> = emptyList(),
    /** Émission FT8 offerte (false jusqu'au lot W2). */
    val tx: Boolean = false,
    @SerialName("callsign_ok") val callsignOk: Boolean = false,
    /** Décodeur ft8_lib trouvé sur la station. */
    val available: Boolean = false,
    /** Indicatif sous lequel la station émet en FT8 (station 0.462.0+) ; vide sans émission permise. */
    val callsign: String = "",
    /** Locator à 4 caractères des messages proposés (station 0.462.0+) ; vide si inconnu. */
    val locator: String = "",
)

/** Message en attente de `state.ft8.tx` (station 0.461.0+, § 33). */
@Serializable
data class Ft8TxNext(val message: String = "", val parity: Int = 0)

/** Émission en cours de `state.ft8.tx`. */
@Serializable
data class Ft8TxSending(val message: String = "", @SerialName("start_ms") val startMs: Long = 0)

/** `state.ft8.tx` (station 0.461.0+, fonction `ft8_tx`, docs/protocole.md § 33) ; null sans `[ft8] tx_enabled`. */
@Serializable
data class Ft8TxStatus(
    val armed: Boolean = false,
    /** Client qui a armé (`hello.client_id` de sa connexion) ; null si désarmé. */
    val owner: String? = null,
    @SerialName("tx_hz") val txHz: Int = 1500,
    val next: Ft8TxNext? = null,
    val sending: Ft8TxSending? = null,
    @SerialName("stop_after") val stopAfter: Boolean = false,
    val sent: Int = 0,
    val skipped: Int = 0,
    @SerialName("level_dbfs") val levelDbfs: Double? = null,
    /** Dernier désarmement (`ft8_idle`, `heartbeat`…) ; "" sinon. */
    val reason: String = "",
    /** QSO enchaîné en cours ou dernier QSO (station 0.468.0+, fonction `ft8_qso`, § 33.1) ; null sans QSO. */
    val qso: Ft8QsoStatus? = null,
)

/** Limites d'un QSO enchaîné (`[ft8] cq_max`, `retries`, `max_tx`). */
@Serializable
data class Ft8QsoLimits(
    @SerialName("cq_max") val cqMax: Int = 4,
    val retries: Int = 4,
    @SerialName("max_tx") val maxTx: Int = 12,
)

/** `state.ft8.tx.qso` et `qso` du message `ft8_qso` (docs/protocole.md § 33.1). */
@Serializable
data class Ft8QsoStatus(
    /** `cq` (appel CQ) ou `reply` (réponse à un message décodé). */
    val kind: String = "",
    /** Indicatif du correspondant ; "" tant que personne n'a répondu au CQ. */
    val call: String = "",
    val grid: String = "",
    @SerialName("rst_sent") val rstSent: String = "",
    @SerialName("rst_rcvd") val rstRcvd: String = "",
    /** Message du prochain créneau ; "" à la fin. */
    val next: String = "",
    @SerialName("tx_count") val txCount: Int = 0,
    @SerialName("cq_count") val cqCount: Int = 0,
    val repeats: Int = 0,
    /** Autres stations qui ont répondu au CQ (montrées, jamais prises). */
    val others: List<String> = emptyList(),
    val done: Boolean = false,
    val reason: String = "",
    val complete: Boolean = false,
    val limits: Ft8QsoLimits = Ft8QsoLimits(),
)

@Serializable
data class Ft8SecondPass(val state: String = "", val depth: Int = 0)

@Serializable
data class Ft8Cycle(@SerialName("start_ms") val startMs: Long = 0, val parity: Int = 0)

/** Synchronisation de l'heure de l'ordinateur de la station (station 0.450.0+), lecture seule. */
@Serializable
data class Ft8SystemClock(val synced: Boolean? = null, @SerialName("offset_s") val offsetS: Double? = null, val tool: String = "")

@Serializable
data class Ft8Clock(
    @SerialName("offset_s") val offsetS: Double? = null,
    /** green, orange, red, unknown. */
    val level: String = "unknown",
    @SerialName("max_s") val maxS: Double = 1.0,
    val system: Ft8SystemClock? = null,
)

/** `state.ft8` (station 0.449.0+, TOUTES les connexions, visiteurs compris) : `on` absent = objet illisible. */
@Serializable
data class Ft8Status(
    val on: Boolean? = null,
    /** Dernière sortie : operator, mode_left ; "" sinon. */
    val reason: String = "",
    val mode: String = "",
    /** ok, absent, panne. */
    val engine: String = "",
    @SerialName("second_pass") val secondPass: Ft8SecondPass? = null,
    val cycle: Ft8Cycle? = null,
    val clock: Ft8Clock? = null,
    val count: Int = 0,
    val source: String = "",
    val channel: String? = null,
    /** Émission FT8 (station 0.461.0+) ; null sans `[ft8] tx_enabled`. */
    val tx: Ft8TxStatus? = null,
)

/** Sonde de qualité réseau (station 0.106.0+, docs/protocole.md § 15) : la liaison de CE téléphone. */
@Serializable
data class NetState(
    /** gray, green, orange, red. */
    val level: String = "gray",
    @SerialName("loss_pct") val lossPct: Double? = null,
    @SerialName("loss_pct_10") val lossPct10: Double? = null,
    @SerialName("rtt_ms") val rttMs: Double? = null,
    @SerialName("rtt_mean_ms") val rttMeanMs: Double? = null,
    @SerialName("jitter_ms") val jitterMs: Double? = null,
    val outage: Boolean = false,
    @SerialName("outage_s") val outageS: Int? = null,
    @SerialName("last_outage") val lastOutage: NetLastOutage? = null,
    @SerialName("net_type") val netType: String? = null,
    val thresholds: NetThresholdsInForce? = null,
    /** Avertissements de profil VPN partagé (opérateurs). */
    val vpn: List<NetVpnWarning> = emptyList(),
    /** Sondes de la station : lan (box), internet. */
    val probes: Map<String, NetStationProbe> = emptyMap(),
)

@Serializable
data class NetLastOutage(@SerialName("ago_s") val agoS: Int = 0, @SerialName("duration_s") val durationS: Int = 0,
                         val diagnosis: String? = null)

@Serializable
data class NetThresholdsInForce(
    @SerialName("rtt_warn") val rttWarn: Double = 250.0, @SerialName("rtt_alert") val rttAlert: Double = 600.0,
    @SerialName("loss_warn") val lossWarn: Double = 2.0, @SerialName("loss_alert") val lossAlert: Double = 10.0,
)

@Serializable
data class NetVpnWarning(val address: String = "", val kind: String = "", val agents: List<String> = emptyList(),
                         @SerialName("since_ms") val sinceMs: Long = 0, @SerialName("period_ms") val periodMs: Long? = null)

@Serializable
data class NetStationProbe(val address: String = "", val method: String? = null, val ok: Boolean? = null,
                           @SerialName("loss_pct") val lossPct: Double? = null, @SerialName("rtt_ms") val rttMs: Double? = null)

@Serializable
data class State(
    val ptt: PttStatus = PttStatus(),
    val rig: RigStatus = RigStatus(),
    val audio: JsonObject = JsonObject(emptyMap()),
    val clients: List<String> = emptyList(),
    val spectrum: JsonObject = JsonObject(emptyMap()),
    val presence: Presence? = null,
    val host: Host? = null,
    val breizh: BreizhStatus? = null,
    val net: NetState? = null,
    val freedv: FreedvStatus? = null,
    val diffusion: DiffusionStatus? = null,
    val power: PowerStatus? = null,
    /** Mode FT8 de la station (station 0.449.0+, TOUTES les connexions) ; null sans `[ft8] enabled`. */
    val ft8: Ft8Status? = null,
) : ServerMessage

/** Réponse à une commande ; `raw` garde les champs propres à chaque commande (memory, settings, profile…). */
data class Result(
    val id: Int?,
    val ok: Boolean,
    val reason: String,
    val detail: String,
    val ptt: PttStatus?,
    val raw: JsonObject,
) : ServerMessage

/** Message illisible pour la station (sans id) : too_large, bad_json, unknown_command, invalid_params, rate_limited… */
data class ErrorMessage(val code: String, val detail: String) : ServerMessage

data class Memories(val items: List<Memory>) : ServerMessage

data class Beeps(val settings: JsonObject) : ServerMessage

/** État du SELCALL changé (commande d'un client, appel reçu). */
data class Selcall(val status: JsonObject) : ServerMessage

data class ModuleMessage(val module: String, val data: JsonElement) : ServerMessage

/** Événement de la liaison avec Breizh Audio Box (station 0.100.0+, opérateurs) : `detail` = texte à afficher. */
data class BreizhEvent(val t: String, val event: String, val detail: String) : ServerMessage

/** Avis sur le poste, au seul opérateur concerné (station 0.208.0+) : `event` = vox_off, vox_unknown, vox_still_on
 *  (connexion), tuner_settings, tuner_unverified (0.210.0+), swr_high (pendant SON émission, 0.212.0+) ; `detail` = texte
 *  de la station à afficher ; `ort` = code du catalogue d'erreurs. */
data class RigNotice(val event: String, val detail: String, val ort: String) : ServerMessage

/** Message du service d'accès par Internet changé (station 0.516.0+) : texte brut du relais ; vide = retiré. */
data class ServiceNotice(val text: String) : ServerMessage

/** FreeDV (station 0.122.0+, à TOUS) : `kind` = callsign (`callsign`, `snrDb`), sequence, fault (`cause`). */
data class FreedvEvent(val kind: String, val callsign: String, val snrDb: Double?, val cause: String, val raw: JsonObject) : ServerMessage

/** Sonde réseau : battement de la station (répondre aussitôt par net_pong) et écho de NOS net_ping. */
data class NetPing(val seq: Int, val t: Long) : ServerMessage
data class NetPong(val seq: Int, val t: Long, val tr: Long) : ServerMessage

/** Sonde réseau (opérateurs) : coupure diagnostiquée (`outage`) ou profil VPN partagé (`vpn_shared`). */
data class NetEvent(val event: String, val raw: JsonObject) : ServerMessage

/** Progression de MA mesure de TOS (station 0.90.0+) ; lue par logic/SwrUi. */
data class SwrMessage(val raw: JsonObject) : ServerMessage

/** Progression de l'étalonnage numérique (station 0.455.0+, docs/protocole.md § 32) ; lu par logic/DigitalCal.kt. */
data class DigitalCalibrationMessage(val raw: JsonObject) : ServerMessage

/** La station ferme la connexion (motif et texte) : afficher, et NE PAS se reconnecter tout seul. */
data class Bye(val reason: String, val message: String) : ServerMessage

/** Étape de MON allumage du poste (station 0.222.0+) : `step` (ports, check_off, order, wait, readback, done), `status`
 *  (running, ok, error), `detail` (texte de la station), `ort` (en erreur), `remainingS` (pendant `wait`). */
data class PowerProgress(val step: String, val status: String, val detail: String, val ort: String,
                         val remainingS: Double?) : ServerMessage

/** Manipulation CW (étape 413, § 22) : `cw_state`, `cw_fault`, `cw_stats` de MA manipulation ; lus par logic/Cw. */
data class CwMessage(val type: String, val raw: JsonObject) : ServerMessage

/** Réception SSTV (station 0.447.0+, docs/protocole.md § 30) : `event` start / rows / end ; lu par logic/Sstv. */
data class SstvRx(val event: String, val raw: JsonObject) : ServerMessage

/** Émission SSTV au seul propriétaire de l'image (station 0.472.0+, docs/protocole.md § 30.1) : `event` start /
 *  progress / alert / end ; lu par logic/SstvTx. */
data class SstvTxMessage(val event: String, val raw: JsonObject) : ServerMessage

/** Messages FT8 d'un créneau (station 0.449.0+, docs/protocole.md § 31, tous les clients) : lu par logic/Ft8. */
data class Ft8Decodes(val raw: JsonObject) : ServerMessage

/** Messages de l'émission FT8 au seul client armé (station 0.461.0+, § 33) : `ft8_tx_sent`, `ft8_tx_skipped`,
 *  `ft8_tx_refused`, `ft8_tx_alert`, `ft8_tx_state`, et `ft8_qso` (fin d'un QSO enchaîné, 0.468.0+) ; lus par logic/Ft8. */
data class Ft8TxMessage(val type: String, val raw: JsonObject) : ServerMessage

/** Liste Wake-on-LAN changée sur la station (menu 8.6) : REMPLACE la liste reçue dans `hello.wol` (étape 428). */
data class WolDevices(val devices: List<WolDevice>) : ServerMessage

/** Un réglage de menu du poste (message `rig_settings`, station 0.328.0+, docs/protocole.md § 24) : libellés de
 *  l'afficheur reçus de la station, jamais traduits ; aucune marque ni aucun modèle dans l'application. */
@Serializable
data class RigSettingItem(
    val id: String = "", val role: String = "", val label: String = "",
    val current: String? = null, @SerialName("current_class") val currentClass: String? = null,
    val remote: String? = null, val verified: Boolean = false, val state: String = "",
)

/** Plage d'un scan de fréquences (message `scan`). */
@Serializable
data class ScanRange(val name: String = "", @SerialName("low_hz") val lowHz: Long = 0, @SerialName("high_hz") val highHz: Long = 0)

/** État du scan de fréquences piloté par la station (fonction « scan », station 0.333.0+, docs/protocole.md § 25),
 *  envoyé à TOUS les clients à chaque changement : `owner` = identifiant de l'opérateur qui l'a lancé ; `phase` :
 *  preparing, searching, listening, pause, stopped ; `reason` = motif de fin ; `sideband` = bande latérale d'usage
 *  attendue quand le mode BLU du poste ne l'est pas. */
@Serializable
data class ScanMessage(
    val active: Boolean = false, val owner: String? = null, val phase: String = "", val index: Int? = null,
    val total: Int = 0, val hz: Long? = null, val name: String? = null, val reason: String? = null,
    val differences: List<String> = emptyList(), val range: ScanRange? = null, val source: String = "",
    @SerialName("step_hz") val stepHz: Int? = null, val sideband: String? = null,
    @SerialName("dwell_ms") val dwellMs: Int? = null, @SerialName("hang_s") val hangS: Double? = null,
    val resume: String = "",
    /** Scan guidé par le waterfall du poste (fonction « scan_spectrum ») ; stations repérées au dernier passage. */
    val spectrum: Boolean = false, val candidates: Int? = null,
    /** Mode reconnu d'après la forme du signal dans le zoom du waterfall (AM, FM, LSB, USB ; null = ambigu). */
    @SerialName("signal_mode") val signalMode: String? = null,
    /** Cycle du scan guidé : secondes d'acquisition faites / prévues, fenêtre en cours / nombre, présentation restante. */
    @SerialName("acquired_s") val acquiredS: Int? = null, @SerialName("acquire_s") val acquireS: Int? = null,
    @SerialName("window_index") val windowIndex: Int? = null, val windows: Int? = null,
    @SerialName("present_left") val presentLeft: Int? = null,
    /** Stations entendues pendant CE scan (station 0.349.0+) : dernière acquisition d'abord, anciennes ensuite. */
    val heard: List<ScanHeard> = emptyList(),
    /** Fréquences sautées, envoyées à chaque changement de la liste ; null = pas de changement dans ce message. */
    val excludes: List<ScanExclude>? = null,
    /** Modèles de scan, envoyés à chaque changement ; null = pas de changement dans ce message. */
    val templates: List<ScanTemplate>? = null,
) : ServerMessage

/** Modèle de scan nommé (plage facultative = toute la bande ; modes cherchés ; durées ; reprise ; silence). */
@Serializable
data class ScanTemplate(
    val name: String = "", @SerialName("low_hz") val lowHz: Long? = null, @SerialName("high_hz") val highHz: Long? = null,
    val modes: List<String> = listOf("USB", "LSB", "AM", "FM"),
    @SerialName("acquire_s") val acquireS: Int = 20, @SerialName("present_s") val presentS: Int = 10,
    val resume: String = "resume", val silence: Boolean = true,
)

/** Une fréquence sautée par le scan guidé : jamais présentée à moins de 1 kHz dans ce mode. */
@Serializable
data class ScanExclude(val hz: Long = 0, val mode: String = "")

/** Une station présentée par le scan guidé : fréquence du poste, mode reconnu, S-mètre le plus fort (dB / S9),
 *  acquisitions où elle a été vue, étoiles (0 à 3), vue à la dernière acquisition. */
@Serializable
data class ScanHeard(
    val hz: Long = 0, val mode: String? = null, @SerialName("s_db") val sDb: Double? = null,
    val seen: Int = 0, val stars: Int = 0, val fresh: Boolean = false,
)

/** Réglages de menu du poste pour le distant (opérateurs) : `mode` de la station (auto, ask, never), réglages,
 *  réglages basculés restant à remettre. */
data class RigSettingsMessage(val mode: String, val items: List<RigSettingItem>, val pendingRestore: Boolean) : ServerMessage

/** Type inconnu de cette version de l'application : ignoré (une station plus récente peut en ajouter). */
data class Unknown(val type: String) : ServerMessage

object ServerMessages {
    val json = Json {
        ignoreUnknownKeys = true      // une station plus récente peut ajouter des champs
        coerceInputValues = true      // null reçu pour un champ non nul : sa valeur par défaut
        isLenient = false
    }

    /** Décode un message du canal « control ». ProtocolException si ce n'est pas un objet JSON avec « type ». */
    fun decode(text: String): ServerMessage {
        val obj = try {
            json.parseToJsonElement(text).jsonObject
        } catch (e: IllegalArgumentException) {
            throw ProtocolException("message illisible de la station", e)
        }
        val type = (obj["type"] as? JsonPrimitive)?.contentOrNull ?: throw ProtocolException("message sans type")
        return try {
            when (type) {
                "hello" -> json.decodeFromJsonElement<Hello>(obj)
                "state" -> json.decodeFromJsonElement<State>(obj)
                "result" -> Result(
                    id = (obj["id"] as? JsonPrimitive)?.intOrNull,
                    ok = (obj["ok"] as? JsonPrimitive)?.contentOrNull == "true",
                    reason = obj.text("reason"),
                    detail = obj.text("detail"),
                    ptt = obj["ptt"]?.takeIf { it !is JsonNull }?.let { json.decodeFromJsonElement<PttStatus>(it) },
                    raw = obj,
                )
                "error" -> ErrorMessage(obj.text("code"), obj.text("detail"))
                "memories" -> Memories(json.decodeFromJsonElement<List<Memory>>(obj["items"] ?: JsonArray(emptyList())))
                "beeps" -> Beeps(obj["settings"]?.jsonObject ?: JsonObject(emptyMap()))
                "selcall" -> Selcall(obj["status"]?.jsonObject ?: JsonObject(emptyMap()))
                "module" -> ModuleMessage(obj.text("module"), obj["data"] ?: JsonNull)
                "bye" -> Bye(obj.text("reason"), obj.text("message"))
                "swr" -> SwrMessage(obj)
                "digital_calibration" -> DigitalCalibrationMessage(obj)
                "cw_state", "cw_fault", "cw_stats" -> CwMessage(type, obj)
                "breizh_event" -> BreizhEvent(obj.text("t"), obj.text("event"), obj.text("detail"))
                "rig_notice" -> RigNotice(obj.text("event"), obj.text("detail"), obj.text("ort"))
                "service_notice" -> ServiceNotice(obj.text("text"))
                "freedv_event" -> FreedvEvent(obj.text("kind"), obj.text("callsign"),
                    (obj["snr_db"] as? JsonPrimitive)?.contentOrNull?.toDoubleOrNull(), obj.text("cause"), obj)
                "net_ping" -> NetPing(obj.long("seq").toInt(), obj.long("t"))
                "net_pong" -> NetPong(obj.long("seq").toInt(), obj.long("t"), obj.long("tr"))
                "net_event" -> NetEvent(obj.text("event"), obj)
                "power_progress" -> PowerProgress(obj.text("step"), obj.text("status"), obj.text("detail"), obj.text("ort"),
                    (obj["remaining_s"] as? JsonPrimitive)?.contentOrNull?.toDoubleOrNull())
                "rig_settings" -> RigSettingsMessage(obj.text("mode"),
                    json.decodeFromJsonElement<List<RigSettingItem>>(obj["items"] ?: JsonArray(emptyList())),
                    (obj["pending_restore"] as? JsonPrimitive)?.contentOrNull == "true")
                "scan" -> json.decodeFromJsonElement<ScanMessage>(JsonObject(obj - "type"))
                "sstv_rx" -> SstvRx(obj.text("event"), obj)
                "sstv_tx" -> SstvTxMessage(obj.text("event"), obj)
                "ft8_decodes" -> Ft8Decodes(obj)
                "ft8_tx_sent", "ft8_tx_skipped", "ft8_tx_refused", "ft8_tx_alert", "ft8_tx_state", "ft8_qso" -> Ft8TxMessage(type, obj)
                "wol_devices" -> WolDevices(json.decodeFromJsonElement<List<WolDevice>>(obj["devices"] ?: JsonArray(emptyList())))
                else -> Unknown(type)
            }
        } catch (e: SerializationException) {
            throw ProtocolException("message « $type » mal formé", e)
        } catch (e: IllegalArgumentException) {
            throw ProtocolException("message « $type » mal formé", e)
        }
    }

    private fun JsonObject.text(key: String): String = (this[key] as? JsonPrimitive)?.contentOrNull ?: ""
    private fun JsonObject.long(key: String): Long =
        (this[key] as? JsonPrimitive)?.contentOrNull?.toLongOrNull() ?: throw IllegalArgumentException("$key manquant")
}

class ProtocolException(message: String, cause: Throwable? = null) : Exception(message, cause)
