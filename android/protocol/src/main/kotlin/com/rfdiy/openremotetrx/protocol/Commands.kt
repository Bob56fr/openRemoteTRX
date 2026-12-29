// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.protocol

import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonObjectBuilder
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.put

/**
 * Commandes envoyées à la station (docs/protocole.md § 6). « cmd » est TOUJOURS écrit en premier : la station
 * reconnaît layout_save et bug_report à leur début, avant toute analyse JSON. `id` = numéro de la REQUÊTE
 * (repris dans result) ; l'identifiant d'une mémoire s'appelle memory_id.
 *
 * Le PTT n'existe qu'en toggle (aucune commande « émettre tant que »), et `Stop` coupe toujours.
 */
sealed class Command(val name: String) {
    protected open fun JsonObjectBuilder.params() {}

    fun toJson(id: Int? = null): JsonObject = buildJsonObject {
        put("cmd", name)
        if (id != null) put("id", id)
        params()
    }

    fun encode(id: Int? = null): String = toJson(id).toString()

    data object Toggle : Command("toggle")

    /** `toggle` qui dit d'où vient la prise (`app`, `auto`, `web`) : statistiques d'usage SEULEMENT (station 0.411.0+,
     *  champ ignoré par une station plus ancienne) ; jamais une autorisation. */
    data class ToggleFrom(val origin: String) : Command("toggle") {
        override fun JsonObjectBuilder.params() { put("origin", origin) }
    }
    data object Stop : Command("stop")
    data object Heartbeat : Command("heartbeat")
    data object GetState : Command("get_state")
    data object LocalRelease : Command("local_release")
    data object LayoutGet : Command("layout_get")
    data object LayoutReset : Command("layout_reset")

    /** Langue des textes que la station envoie à ce client, changée sans se reconnecter (station 0.243.0+). */
    data class SetLang(val lang: String) : Command("set_lang") {
        override fun JsonObjectBuilder.params() { put("lang", lang) }
    }

    data class SetFrequency(val hz: Long) : Command("set_frequency") {
        override fun JsonObjectBuilder.params() { put("hz", hz) }
    }

    /** passband 0 = largeur par défaut du mode. */
    data class SetMode(val mode: String, val passband: Int = 0) : Command("set_mode") {
        override fun JsonObjectBuilder.params() { put("mode", mode); if (passband != 0) put("passband", passband) }
    }

    data class SetSquelch(val value: Double) : Command("set_squelch") {
        override fun JsonObjectBuilder.params() { put("value", value) }
    }

    data class SetFunction(val function: String, val on: Boolean) : Command("set_function") {
        override fun JsonObjectBuilder.params() { put("name", function); put("on", on) }
    }

    /** Décalage du clarifieur : `RIT` (réception) ou `XIT` (ΔTX, émission), en Hz. Refusé pendant l'émission. */
    data class SetOffset(val offset: String, val hz: Int) : Command("set_offset") {
        override fun JsonObjectBuilder.params() { put("name", offset); put("hz", hz) }
    }

    /** Entier pour AGC, PREAMP, ATT ; nombre pour RFPOWER, NR, NB : la station distingue les deux. */
    data class SetLevel(val level: String, val value: Number) : Command("set_level") {
        override fun JsonObjectBuilder.params() { put("name", level); put("value", JsonPrimitive(value)) }
    }

    data class MemorySave(
        val memoryName: String, val hz: Long, val mode: String, val favorite: Boolean = false, val memoryId: String? = null,
    ) : Command("memory_save") {
        override fun JsonObjectBuilder.params() {
            put("name", memoryName); put("hz", hz); put("mode", mode)
            if (favorite) put("favorite", true)              // absent = non (défaut de la station)
            if (memoryId != null) put("memory_id", memoryId)
        }
    }

    data class MemoryDelete(val memoryId: String) : Command("memory_delete") {
        override fun JsonObjectBuilder.params() { put("memory_id", memoryId) }
    }

    data class MemoryRecall(val memoryId: String) : Command("memory_recall") {
        override fun JsonObjectBuilder.params() { put("memory_id", memoryId) }
    }

    data class LayoutSave(val profile: JsonObject) : Command("layout_save") {
        override fun JsonObjectBuilder.params() { put("profile", profile) }
    }

    data class SpectrumSet(val setting: String, val value: JsonElement) : Command("spectrum_set") {
        override fun JsonObjectBuilder.params() { put("name", setting); put("value", value) }
    }

    data class SpectrumWatch(val on: Boolean) : Command("spectrum_watch") {
        override fun JsonObjectBuilder.params() { put("on", on) }
    }

    /** Réglages des bips de fin : roger_enabled, link_lost_enabled, roger_tone, roger_pattern (liste fermée). */
    data class BeepsSet(val changes: Map<String, JsonPrimitive>) : Command("beeps_set") {
        override fun JsonObjectBuilder.params() { changes.forEach { (k, v) -> put(k, v) } }
    }

    /** SELCALL de la station (squelch numérique par appel de groupe) : n'agit que sur le son reçu, jamais sur l'émission. */
    data class SelcallActivate(val code: String) : Command("selcall_activate") {
        override fun JsonObjectBuilder.params() { put("code", code) }
    }

    data object SelcallRearm : Command("selcall_rearm")

    data object SelcallDeactivate : Command("selcall_deactivate")

    /** `filterMode` : mute, attenuate, chime ; `attenuationDb` : 6 à 60 ; `sendOnTxEnd` : trame en fin d'émission. */
    data class SelcallOptions(
        val filterMode: String? = null, val attenuationDb: Int? = null, val sendOnTxEnd: Boolean? = null, val txLevelDbfs: Double? = null,
    ) : Command("selcall_options") {
        override fun JsonObjectBuilder.params() {
            filterMode?.let { put("filter_mode", it) }
            txLevelDbfs?.let { put("tx_level_dbfs", it) }
            attenuationDb?.let { put("attenuation_db", it) }
            sendOnTxEnd?.let { put("send_on_tx_end", it) }
        }
    }

    /** Appel SELCALL manuel : une ÉMISSION de ce client (micro fermé, trame du code armé N fois) ; annuler = Stop. */
    data object SelcallSend : Command("selcall_send")

    /** Appel SELCALL manuel avec l'origine de la prise (comme [ToggleFrom]). */
    data class SelcallSendFrom(val origin: String) : Command("selcall_send") {
        override fun JsonObjectBuilder.params() { put("origin", origin) }
    }

    /** Réglage automatique du niveau de la trame d'après l'ALC : une ÉMISSION (ton par paliers) ; annuler = Stop. */
    data object SelcallCalibrate : Command("selcall_calibrate")

    /** Étalonnage du niveau d'émission numérique (station 0.455.0+, `hello.features` « digital_calibrate ») : UNE
     *  émission de la station (tonalité par paliers, micro fermé) ; battements pendant l'émission ; annuler = stop. */
    data object DigitalCalibrate : Command("digital_calibrate")

    /** Contrôle des réglages avant une émission numérique (station 0.457.0+, « digital_check ») : LECTURE seule, en
     *  réception ; refus avec `changed` (réglages qui diffèrent de l'étalonnage). */
    data object DigitalCheck : Command("digital_check")

    /** Niveau d'entrée du poste mis à la valeur conseillée, 50 % (station 0.466.0+, « digital_mod_level ») : bouton
     *  EXPRÈS de l'opérateur, en réception ; jamais d'émission ; l'étalonnage est ensuite à refaire. */
    data object DigitalModLevelSet : Command("digital_mod_level_set")

    /** Visiteurs : déconnecter un visiteur (OPÉRATEUR seulement ; `account` = identifiant du compte visiteur). */
    data class ListenerKick(val account: String) : Command("listener_kick") {
        override fun JsonObjectBuilder.params() { put("account", account) }
    }

    /** Visiteurs : commutateur « Écoute des visiteurs » de l'OPÉRATEUR (mémorisé sur la station). */
    data class ListenersOpen(val on: Boolean) : Command("listeners_open") {
        override fun JsonObjectBuilder.params() { put("on", on) }
    }

    /** Visiteurs : rouvrir l'écoute après une surcharge de la station (acceptée seulement au vert). */
    data object ListenersReopen : Command("listeners_reopen")

    /** Synthèse du matériel de la station (opérateurs, fonction « host ») : réponse `sections`. */
    data object HostInfo : Command("host_info")

    /** Profils d'égaliseur du compte rangés sur la station (opérateurs, fonction « voice_profiles ») : réponse `profiles`. */
    data object VoiceProfiles : Command("voice_profiles")

    /** Crée ou remplace (même nom) un profil d'égaliseur ; `settings` : format de VoiceEq.toJson, compact (< 2 048 octets). */
    data class VoiceProfileSave(val profile: String, val settings: JsonObject) : Command("voice_profile_save") {
        override fun JsonObjectBuilder.params() { put("name", profile); put("settings", settings) }
    }

    data class VoiceProfileDelete(val profile: String) : Command("voice_profile_delete") {
        override fun JsonObjectBuilder.params() { put("name", profile) }
    }

    /** Mesure de TOS (opérateurs, fonction « swr ») : plan affiché avant le lancement, n'émet rien. */
    data class SwrPlan(val lowHz: Long, val highHz: Long, val points: Int, val powerPct: Double) : Command("swr_plan") {
        override fun JsonObjectBuilder.params() { put("low_hz", lowHz); put("high_hz", highHz); put("points", points); put("power_pct", powerPct) }
    }

    /** Lance la mesure : chaque point est une prise d'émission NORMALE de ce téléphone (battements, TOT, STOP). */
    data class SwrStart(val lowHz: Long, val highHz: Long, val points: Int, val powerPct: Double) : Command("swr_start") {
        override fun JsonObjectBuilder.params() { put("low_hz", lowHz); put("high_hz", highHz); put("points", points); put("power_pct", powerPct) }
    }

    data object SwrCancel : Command("swr_cancel")

    data object SwrLast : Command("swr_last")

    /** Breizh Audio Box (opérateurs, fonction « breizh ») : volume retour (−20 à +6 dB, pas de 0,5) et/ou « Direct ».
     *  Pris à la PROCHAINE émission ; au moins un des deux. */
    data class BreizhSet(val returnGainDb: Double? = null, val bypass: Boolean? = null) : Command("breizh_set") {
        override fun JsonObjectBuilder.params() {
            if (returnGainDb != null) put("return_gain_db", returnGainDb)
            if (bypass != null) put("bypass", bypass)
        }
    }

    /** Reprendre Breizh après un repli (à la prochaine émission) : réponse `pending`. */
    data object BreizhReactivate : Command("breizh_reactivate")

    /** Journal de la liaison avec Breizh : réponse `entries` (50 derniers événements). */
    data object BreizhLog : Command("breizh_log")

    /** Sonde de qualité réseau (fonction « netprobe », docs/protocole.md § 15) : mesure et affiche, n'agit jamais sur
     *  l'émission. net_ping / net_pong / net_report : sans réponse. `t`, `tr` : horloge monotone en ms ; `w` : heure Unix. */
    data class NetPing(val seq: Int, val t: Long, val w: Long? = null) : Command("net_ping") {
        override fun JsonObjectBuilder.params() { put("seq", seq); put("t", t); if (w != null) put("w", w) }
    }

    data class NetPong(val seq: Int, val t: Long, val tr: Long) : Command("net_pong") {
        override fun JsonObjectBuilder.params() { put("seq", seq); put("t", t); put("tr", tr) }
    }

    /** Résumé de 10 s (champs : docs/protocole.md § 15). */
    data class NetReport(val report: JsonObject) : Command("net_report") {
        override fun JsonObjectBuilder.params() { put("report", report) }
    }

    /** 10 dernières minutes après une reconnexion (opérateurs ; message long reconnu à son début). */
    data class NetBacklog(val reports: JsonArray) : Command("net_backlog") {
        override fun JsonObjectBuilder.params() { put("reports", reports) }
    }

    data class NetStats(val days: Int = 30, val device: String? = null) : Command("net_stats") {
        override fun JsonObjectBuilder.params() { put("days", days); if (device != null) put("device", device) }
    }

    data object NetClear : Command("net_clear")

    /** Seuils de l'indicateur choisis pour un type de réseau, ou `reset` = retour aux valeurs de station.toml. */
    data class NetThresholds(val netType: String, val rttWarn: Number? = null, val rttAlert: Number? = null,
                             val lossWarn: Number? = null, val lossAlert: Number? = null, val reset: Boolean = false) : Command("net_thresholds") {
        override fun JsonObjectBuilder.params() {
            put("net_type", netType)
            if (reset) { put("reset", true); return }
            put("rtt_warn", rttWarn); put("rtt_alert", rttAlert); put("loss_warn", lossWarn); put("loss_alert", lossAlert)
        }
    }

    data class NetVpnIgnore(val address: String) : Command("net_vpn_ignore") {
        override fun JsonObjectBuilder.params() { put("address", address) }
    }

    /** Export anonyme (zip) par morceaux : part = 0 fabrique un nouvel export ; réponse name, part, parts, size, data. */
    data class NetExport(val part: Int = 0) : Command("net_export") {
        override fun JsonObjectBuilder.params() { put("part", part) }
    }

    /** Présence de groupe « Amis » (fonction « friends », docs/protocole.md § 16) : relayée au module « presence » de
     *  la station, qui n'agit JAMAIS sur le poste ; `args` vérifié par le module. Réponse `action`, `data`. */
    data class Friends(val action: String, val args: JsonObject? = null) : Command("friends") {
        override fun JsonObjectBuilder.params() { put("action", action); if (args != null) put("args", args) }
    }

    /** Mode FreeDV de la station en réception (fonction « freedv », docs/protocole.md § 17) : voix décodée vers tous les
     *  clients ; refusé pendant toute émission ; n'agit jamais sur le poste. Réponse `freedv`. */
    data class FreedvSet(val on: Boolean) : Command("freedv_set") {
        override fun JsonObjectBuilder.params() { put("on", on) }
    }

    /** Module SDR (fonction « sdr », docs/protocole.md § 18) : `watch` traité par la passerelle, `state` et `set`
     *  relayés au module « sdr », qui n'agit JAMAIS sur le poste. Interface de l'application : lot S1c. */
    data class Sdr(val action: String, val args: JsonObject? = null) : Command("sdr") {
        override fun JsonObjectBuilder.params() { put("action", action); if (args != null) put("args", args) }
    }

    /** Monitoring inter-stations (fonction « monitoring », docs/protocole.md § 19) : relayé au module « monlink » de la
     *  station, qui n'agit JAMAIS sur le poste ; `args` vérifié par le module. Réponse `action`, `data`. */
    /** Diffusion en direct (fonction « diffusion », docs/protocole.md § 20) : relayée au module « diffusion » de la
     *  station (aucun droit sur le poste) ; actions status, start, stop, listener, reveal. Opérateurs seulement. */
    data class Diffusion(val action: String, val args: JsonObject? = null) : Command("diffusion") {
        override fun JsonObjectBuilder.params() { put("action", action); if (args != null) put("args", args) }
    }

    data class Monitoring(val action: String, val args: JsonObject? = null) : Command("monitoring") {
        override fun JsonObjectBuilder.params() { put("action", action); if (args != null) put("args", args) }
    }

    /** Journal de trafic (fonction « journal », docs/protocole.md § 26, docs/protocole-journal.md) : relayé au module
     *  « journal » de la station (aucun droit sur le poste) ; `args` vérifié par le module. Opérateurs seulement. */
    data class Journal(val action: String, val args: JsonObject? = null) : Command("journal") {
        override fun JsonObjectBuilder.params() { put("action", action); if (args != null) put("args", args) }
    }

    /** Traceur CAT (fonction « cattrace », docs/protocole.md § 27) : lecture seule de la capture des échanges avec
     *  rigctld et des traces figées ; administrateurs seulement. L'application n'a pas encore d'écran (lot T2 : page). */
    data class Cattrace(val action: String, val args: JsonObject? = null) : Command("cattrace") {
        override fun JsonObjectBuilder.params() { put("action", action); if (args != null) put("args", args) }
    }

    /** Installation express (docs/protocole.md § 29, lot E3) : `action` = "view" ou "ack" (avec `item`, point de la
     *  liste de fin lu). N'agit jamais sur le poste ; opérateurs seulement. L'application n'a pas encore d'écran. */
    data class Express(val action: String, val item: String? = null) : Command("express") {
        override fun JsonObjectBuilder.params() { put("action", action); if (item != null) put("item", item) }
    }

    /** Réception SSTV (fonction « sstv », docs/protocole.md § 30, lot SS1b) : `action` = set {on}, gallery,
     *  image {image, part}, keep {image, keep}, delete {image}. Réception seule ; opérateurs seulement. Écran de
     *  l'application au lot SS1c. */
    data class Sstv(val action: String, val args: JsonObject? = null) : Command("sstv") {
        override fun JsonObjectBuilder.params() { put("action", action); if (args != null) put("args", args) }
    }

    /** Allumage du poste (fonction « power », docs/protocole.md § 21) : `how` = "connect" (connexion demandée par
     *  l'opérateur) ou "button". Étapes reçues par des messages `power_progress`. Opérateurs seulement ; lot P3. */
    data class PowerOn(val how: String? = "connect") : Command("power_on") {
        override fun JsonObjectBuilder.params() { if (how != null) put("how", how) }
    }

    /** Extinction du poste (fonction « power ») : toujours confirmée par l'opérateur (STOP maintenu 3 s puis choix). */
    data object PowerOff : Command("power_off") {
        override fun JsonObjectBuilder.params() { put("confirm", true) }
    }

    /** Manipulation CW, mode A (étape 413, fonction « cw », docs/protocole.md § 22) : prise d'émission NORMALE,
     *  micro fermé ; les fronts de la clé partent sur le canal « cw ». Champs absents = valeurs de la station. */
    data class CwArm(
        val wpm: Int? = null, val toneHz: Int? = null, val delayMs: Int? = null, val align: Boolean? = null,
        val keyInterface: String? = null, val net: String? = null, val mode: String? = null, val origin: String? = null,
    ) : Command("cw_arm") {
        override fun JsonObjectBuilder.params() {
            if (mode != null) put("mode", mode)
            if (wpm != null) put("wpm", wpm)
            if (toneHz != null) put("tone_hz", toneHz)
            if (delayMs != null) put("delay_ms", delayMs)
            if (align != null) put("align", align)
            if (keyInterface != null) put("interface", keyInterface)
            if (net != null) put("net", net)
            if (origin != null) put("origin", origin)                 // statistiques d'usage seulement (0.411.0+)
        }
    }

    /** Désarmement de MA manipulation CW : fermeture adoucie de la tonalité puis retour en réception (STOP coupe aussi). */
    data object CwDisarm : Command("cw_disarm")

    /** Réveil Wake-on-LAN par la station (étape 428, fonction « wol », docs/protocole.md § 23) : `mac` = une MAC de
     *  la liste reçue (`hello.wol`, `wol_devices`), envoyée telle quelle. Opérateurs seulement ; n'agit pas sur le poste. */
    data class WolWake(val mac: String) : Command("wol_wake") {
        override fun JsonObjectBuilder.params() { put("mac", mac) }
    }

    /** État de chaque équipement de la liste Wake-on-LAN, sondé par la station (étape 429) : réponse `states`. */
    data object WolProbe : Command("wol_probe")

    /** Banc du SQLvox (lot SV1, étape 497, fonction « sqlvox_bench ») : `label` = voice ou other ; la station garde les
     *  10 dernières secondes REÇUES. Opérateurs seulement ; réception seule. Réponse : name, seconds, count, max. */
    data class SqlvoxSample(val label: String) : Command("sqlvox_sample") {
        override fun JsonObjectBuilder.params() { put("label", label) }
    }

    /** Arrêt du PC de la station (étape 429, ADMINISTRATEURS) : toujours confirmé par l'opérateur. */
    data object HostShutdown : Command("host_shutdown") {
        override fun JsonObjectBuilder.params() { put("confirm", true) }
    }

    /** Réglages de menu du poste à régler pour le distant (fonction « rig_settings », docs/protocole.md § 24) : `ids`
     *  reçus dans le message `rig_settings` ; la station choisit les valeurs et les remet comme avant à la fin. */
    data class RigSettingsApply(val ids: List<String>) : Command("rig_settings_apply") {
        override fun JsonObjectBuilder.params() { put("ids", JsonArray(ids.map { JsonPrimitive(it) })) }
    }

    /** Scan de fréquences (fonction « scan », docs/protocole.md § 25) : RÉCEPTION SEULE, piloté par la station dans la
     *  plage de la fréquence du poste. Champs facultatifs omis quand null (valeurs par défaut de la station). */
    data class ScanStart(
        val source: String = "memories", val favoritesOnly: Boolean = false, val stepHz: Int? = null,
        val dwellMs: Int? = null, val hangS: Double = 5.0, val resume: String = "resume",
        val spectrum: Boolean = false, val acquireS: Int? = null, val presentS: Int? = null, val zone: String? = null,
        val lowHz: Long? = null, val highHz: Long? = null, val modes: List<String>? = null,
    ) : Command("scan_start") {
        override fun JsonObjectBuilder.params() {
            put("source", source)
            if (source == "memories") put("favorites_only", favoritesOnly)
            stepHz?.let { put("step_hz", it) }
            dwellMs?.let { put("dwell_ms", it) }
            if (hangS != 5.0) put("hang_s", hangS)
            if (resume != "resume") put("resume", resume)
            if (spectrum) put("spectrum", true)
            acquireS?.let { put("acquire_s", it) }
            presentS?.let { put("present_s", it) }
            zone?.let { put("zone", it) }
            if (lowHz != null && highHz != null) { put("low_hz", lowHz); put("high_hz", highHz) }
            modes?.let { m -> put("modes", JsonArray(m.map { JsonPrimitive(it) })) }
        }
    }
    data object ScanStop : Command("scan_stop")
    data object ScanSkip : Command("scan_skip")
    data object ScanReturn : Command("scan_return")
    /** Modèle de scan nommé (station 0.351.0+, fonction « scan_template ») : `replace` vrai = « Mettre à jour »,
     *  faux = « Enregistrer sous » (refusé si le nom existe). */
    data class ScanTemplateSave(val template: ScanTemplate, val replace: Boolean) : Command("scan_template_save") {
        override fun JsonObjectBuilder.params() {
            put("name", template.name)
            if (template.lowHz != null && template.highHz != null) { put("low_hz", template.lowHz); put("high_hz", template.highHz) }
            put("modes", JsonArray(template.modes.map { JsonPrimitive(it) }))
            put("acquire_s", template.acquireS); put("present_s", template.presentS)
            put("resume", template.resume); put("silence", template.silence); put("replace", replace)
        }
    }
    data class ScanTemplateDelete(val template: String) : Command("scan_template_delete") {
        override fun JsonObjectBuilder.params() { put("name", template) }
    }
    /** Fréquences sautées par le scan guidé (station 0.350.0+, fonction « scan_exclude »), gardées sur la station. */
    /** Mode FT8 de la station (fonction « ft8 », docs/protocole.md § 31, lot W1b) : en entrant, la station met le
     *  poste dans le mode numérique et sur la fréquence FT8 de la bande ; PTT de phonie refusé pendant ce mode.
     *  Écran de l'application au lot W1c. */
    data class Ft8Set(val on: Boolean) : Command("ft8_set") {
        override fun JsonObjectBuilder.params() { put("on", on) }
    }

    /** FT8, lot W2 (docs/protocole.md § 33) : armer n'émet rien (vérifications à la station) ; `txHz` 200 à 2 900 Hz. */
    data class Ft8Arm(val txHz: Int? = null, val origin: String? = null) : Command("ft8_arm") {
        override fun JsonObjectBuilder.params() {
            if (txHz != null) put("tx_hz", txHz)
            if (origin != null) put("origin", origin)                 // statistiques d'usage seulement
        }
    }

    /** UNE émission au prochain créneau de la parité voulue (0 : :00 / :30, 1 : :15 / :45 ; null : créneau suivant). */
    data class Ft8Send(val message: String, val parity: Int? = null) : Command("ft8_send") {
        override fun JsonObjectBuilder.params() {
            put("message", message)
            if (parity != null) put("parity", parity)
        }
    }

    /** FT8 désarmé tout de suite (émission en cours coupée net). */
    data object Ft8Stop : Command("ft8_stop")

    /** L'émission en cours va à son terme, puis FT8 désarmé. */
    data object Ft8StopAfter : Command("ft8_stop_after")

    /** Un QSO FT8 complet mené par la station (lot W3) : appel CQ ou réponse à un message décodé. */
    data class Ft8Qso(val cq: String? = null, val parity: Int? = null,
                      val replyStartMs: Long? = null, val replyMsg: String? = null) : Command("ft8_qso") {
        override fun JsonObjectBuilder.params() {
            if (cq != null) {
                put("cq", cq)
                if (parity != null) put("parity", parity)
            } else {
                put("reply_to", buildJsonObject {
                    put("start_ms", replyStartMs ?: 0L)
                    put("msg", replyMsg ?: "")
                })
            }
        }
    }

    /** Un morceau (base64) de l'image PNG à émettre en SSTV (lot SS2a) ; n'émet rien. */
    data class SstvUpload(val mode: String, val part: Int, val parts: Int, val data: String) : Command("sstv_upload") {
        override fun JsonObjectBuilder.params() { put("mode", mode); put("part", part); put("parts", parts); put("data", data) }
    }

    /** L'opérateur autorise le TOT réservé aux images SSTV (pour ce passage en mode SSTV). */
    data object SstvTotAck : Command("sstv_tot_ack")

    /** UNE image SSTV : prise d'émission normale, TOT réservé à l'image. */
    data class SstvSend(val mode: String, val origin: String? = null) : Command("sstv_send") {
        override fun JsonObjectBuilder.params() {
            put("mode", mode)
            if (origin != null) put("origin", origin)
        }
    }

    /** Image SSTV en cours coupée net. */
    data object SstvStop : Command("sstv_stop")

    data class ScanExcludeAdd(val hz: Long, val mode: String) : Command("scan_exclude_add") {
        override fun JsonObjectBuilder.params() { put("hz", hz); put("mode", mode) }
    }
    data class ScanExcludeRemove(val hz: Long, val mode: String) : Command("scan_exclude_remove") {
        override fun JsonObjectBuilder.params() { put("hz", hz); put("mode", mode) }
    }

    /** Texte relu par l'utilisateur, sans mot de passe. */
    data class BugReport(val text: String) : Command("bug_report") {
        override fun JsonObjectBuilder.params() { put("text", text) }
    }

    companion object {
        /** Toutes les commandes connues de l'application : comparées à COMMANDS de la station par les tests. */
        val NAMES = setOf(
            "toggle", "stop", "heartbeat", "get_state", "set_frequency", "set_mode", "set_squelch", "set_function",
            "set_level", "memory_save", "memory_delete", "memory_recall", "layout_get", "layout_save", "layout_reset",
            "spectrum_set", "spectrum_watch", "beeps_set", "local_release", "bug_report", "set_offset",
            "selcall_activate", "selcall_rearm", "selcall_deactivate", "selcall_options", "selcall_send", "selcall_calibrate",
            "listener_kick", "listeners_reopen", "listeners_open", "host_info",
            "voice_profiles", "voice_profile_save", "voice_profile_delete", "swr_plan", "swr_start", "swr_cancel", "swr_last",
            "breizh_set", "breizh_reactivate", "breizh_log",
            "net_ping", "net_pong", "net_report", "net_backlog", "net_stats", "net_clear", "net_thresholds", "net_vpn_ignore",
            "net_export", "friends", "freedv_set", "sdr", "monitoring", "diffusion", "power_on", "power_off",
            "set_lang", "cw_arm", "cw_disarm", "wol_wake", "wol_probe", "sqlvox_sample", "host_shutdown", "rig_settings_apply",
            "scan_start", "scan_stop", "scan_skip", "scan_return", "scan_exclude_add", "scan_exclude_remove",
            "scan_template_save", "scan_template_delete", "journal", "cattrace", "express",
            "sstv", "ft8_set", "digital_calibrate", "digital_check", "digital_mod_level_set",
            "ft8_arm", "ft8_send", "ft8_stop", "ft8_stop_after", "ft8_qso",
            "sstv_upload", "sstv_tot_ack", "sstv_send", "sstv_stop",
        )

        /** Seules commandes qu'un compte VISITEUR envoie (la station refuserait le reste). */
        val LISTENER = setOf("get_state", "spectrum_watch", "net_ping", "net_pong", "net_report", "set_lang")
    }
}
