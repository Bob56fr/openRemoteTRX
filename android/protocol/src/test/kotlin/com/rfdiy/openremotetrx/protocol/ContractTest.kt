// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.protocol

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertIs
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlin.test.fail
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.boolean
import kotlinx.serialization.json.double
import kotlinx.serialization.json.int
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long

/**
 * Contrat avec la station : les exemples de tests/protocol/ (validés par pytest contre le vrai code de la station)
 * sont produits À L'IDENTIQUE par les commandes de l'application, et ses messages d'exemple se décodent.
 */
class ContractTest {
    private val folder = File(System.getProperty("trx.repo") ?: "../..", "tests/protocol")
    private fun load(name: String): JsonObject = Json.parseToJsonElement(File(folder, name).readText(Charsets.UTF_8)).jsonObject
    private val commands = load("commands.json")["commands"]!!.jsonObject
    private val messages = load("messages.json")

    @Test
    fun `l'application connait exactement les commandes de la station`() {
        assertEquals(commands.keys, Command.NAMES)
    }

    @Test
    fun `chaque exemple valide est reproduit a l'identique par la commande de l'application`() {
        for ((name, case) in commands) {
            for (example in case.jsonObject["valid"]!!.jsonArray) {
                val expected = example.jsonObject
                val id = expected["id"]?.jsonPrimitive?.intOrNull
                val built = fromExample(name, expected).toJson(id)
                assertEquals(expected, built, "commande $name")
                assertEquals("cmd", built.keys.first(), "« cmd » doit venir en premier")
            }
        }
    }

    @Test
    fun `hello d'exemple`() {
        val hello = assertIs<Hello>(ServerMessages.decode(messages["hello"].toString()))
        assertEquals(Protocol.VERSION, hello.protocol)
        assertEquals("IC-7300MK2", hello.capabilities?.modelName)
        assertEquals(listOf(3000, 2400, 1800), hello.capabilities?.filters?.get("USB"))
        assertTrue(hello.offers("memories") && hello.offers("ptt"))
        assertTrue((Protocol.BASE_FEATURES + Protocol.OPTIONAL_FEATURES).containsAll(hello.features))
        assertEquals("a1b2c3", hello.memories.single().id)
        assertEquals(10, hello.spectrum?.maxFps)
        assertEquals("fr", hello.lang)                                         // langue des textes de la station (lot T1)
        assertEquals(98, hello.updates?.app?.code); assertEquals("0.283.0", hello.updates?.station?.version)   // étape 392
        assertNull(hello.remoteConsole)
        assertEquals("presets", hello.rigSpec?.filters?.kind); assertEquals(3, hello.rigSpec?.filters?.presets)   // étape 393
    }

    @Test
    fun `state d'exemple`() {
        val state = assertIs<State>(ServerMessages.decode(messages["state"].toString()))
        assertEquals("TX", state.ptt.state)
        assertEquals("phone", state.ptt.owner)
        assertEquals(74.6, state.ptt.totRemainingS)
        assertNull(state.ptt.localRemainingS)
        assertEquals(14_074_000L, state.rig.frequencyHz)
        assertEquals(true, state.rig.functions["NB"])
        assertEquals(10.0, state.rig.levels["PREAMP"])
        assertEquals(0.487, state.host?.load)                                       // santé de la machine (0.83.0+)
        assertEquals("ok", state.host?.level)
        assertEquals(46, state.host?.tempC)
    }

    @Test
    fun `reponses, erreurs et diffusions d'exemple`() {
        val results = messages["result"]!!.jsonArray.map { ServerMessages.decode(it.toString()) as Result }
        assertTrue(results[0].ok); assertEquals("KEYING", results[0].ptt?.state)
        assertEquals("local_active", results[1].reason); assertTrue(!results[1].ok)
        val error = assertIs<ErrorMessage>(ServerMessages.decode(messages["error"]!!.jsonArray[0].toString()))
        assertEquals("unknown_command", error.code)
        assertEquals("FT8 20 m", assertIs<Memories>(ServerMessages.decode(messages["memories"].toString())).items.single().name)
        assertIs<Beeps>(ServerMessages.decode(messages["beeps"].toString()))
        assertIs<Selcall>(ServerMessages.decode(messages["selcall"].toString()))
        assertEquals("cluster", assertIs<ModuleMessage>(ServerMessages.decode(messages["module"].toString())).module)
        assertEquals("operator_absent", assertIs<Bye>(ServerMessages.decode(messages["bye"].toString())).reason)
    }

    @Test
    fun `visiteurs - role, pseudo et presence de l exemple`() {
        val hello = assertIs<Hello>(ServerMessages.decode(messages["hello"].toString()))
        assertEquals("operator", hello.role); assertEquals("Kriss F4ABC", hello.pseudo); assertTrue(!hello.listener)
        val presence = assertIs<State>(ServerMessages.decode(messages["state"].toString())).presence!!
        assertEquals(2, presence.listeners); assertEquals(true, presence.open)
        assertEquals(2, presence.people[1].count); assertEquals("club1", presence.connections[1].id)
        val old = assertIs<State>(ServerMessages.decode("""{"type":"state","ptt":{"state":"RX"}}"""))
        assertNull(old.presence)                                         // station d'avant 0.71.0
    }

    @Test
    fun `Wake-on-LAN - liste du hello, liste changee et reponse d exemple`() {      // étape 428
        val hello = assertIs<Hello>(ServerMessages.decode(messages["hello"].toString()))
        val first = hello.wol!!.devices.first()
        assertTrue(first.station); assertEquals(false, first.wifi); assertEquals("AA:BB:CC:DD:EE:01", first.mac)
        assertNull(hello.wol!!.devices[1].wifi)
        assertEquals(true, first.wolArmed); assertEquals(false, hello.wol!!.devices[1].ping)      // étape 429
        val settings = assertIs<RigSettingsMessage>(ServerMessages.decode(messages["rig_settings"].toString()))
        assertEquals("ask", settings.mode)
        assertEquals("local_mic", settings.items.first().currentClass)
        assertEquals("to_change", settings.items.first().state)
        val scan = assertIs<ScanMessage>(ServerMessages.decode(messages["scan"].toString()))       // scan (étape 447)
        assertEquals("40m", scan.range?.name); assertEquals(7_122_000L, scan.hz); assertEquals("searching", scan.phase)
        val rx = messages["sstv_rx"]!!.jsonArray.map { assertIs<SstvRx>(ServerMessages.decode(it.toString())) }   // SSTV (SS1c)
        for (k in listOf("sstv_tx_start", "sstv_tx_progress", "sstv_tx_alert", "sstv_tx_end")) {           // émission SSTV (SS2b)
            val m = assertIs<SstvTxMessage>(ServerMessages.decode(messages[k].toString()))
            assertEquals(k.removePrefix("sstv_tx_"), m.event)
        }
        assertEquals(listOf("start", "rows", "end", "end", "state"), rx.map { it.event })
        val changed = assertIs<WolDevices>(ServerMessages.decode(messages["wol_devices"].toString()))
        assertEquals("", changed.devices[1].ip); assertEquals("NAS", changed.devices[1].name)
        val r = assertIs<Result>(ServerMessages.decode(messages["wol_wake_result"].toString()))
        assertTrue(r.ok); assertEquals("tour-radio", r.raw["name"]!!.jsonPrimitive.content)
        assertNull(assertIs<Hello>(ServerMessages.decode("""{"type":"hello","protocol":1,"client_id":"x"}""")).wol)   // station ancienne
    }

    @Test
    fun `une station plus recente ne casse rien`() {
        assertIs<Unknown>(ServerMessages.decode("""{"type":"nouveau","x":1}"""))
        val state = assertIs<State>(ServerMessages.decode("""{"type":"state","ptt":{"state":"RX","inconnu":3},"futur":true}"""))
        assertEquals("RX", state.ptt.state)
        try {
            ServerMessages.decode("[1,2]"); fail("un tableau n'est pas un message")
        } catch (_: ProtocolException) {
        }
    }

    /** Construit la commande de l'application qui correspond à un exemple (les paramètres sont relus de l'exemple). */
    @Test
    fun `Breizh - etat et evenement d exemple`() {
        val wrapped = buildString {
            append("{\"type\":\"state\",\"breizh\":"); append(messages["state_breizh"]!!.jsonObject["breizh"].toString()); append("}")
        }
        val b = assertIs<State>(ServerMessages.decode(wrapped)).breizh!!
        assertEquals("ready", b.state); assertEquals("breizh", b.route); assertEquals(3, b.rttMs); assertEquals("Breizh 2.1.0", b.peer)
        assertNull(b.reactivateInS)
        assertNull(assertIs<State>(ServerMessages.decode(messages["state"].toString())).breizh)    // station sans Breizh
        val e = assertIs<BreizhEvent>(ServerMessages.decode(messages["breizh_event"].toString()))
        assertEquals("fallback", e.event); assertTrue(e.detail.startsWith("Breizh ne répond plus"))
        val n = assertIs<RigNotice>(ServerMessages.decode(messages["rig_notice"].toString()))
        assertEquals("vox_off", n.event); assertEquals("ORT-5034", n.ort); assertTrue(n.detail.contains("VOX"))
        val notice = assertIs<ServiceNotice>(ServerMessages.decode(messages["service_notice"].toString()))   // étape 669
        assertTrue(notice.text.startsWith("Maintenance du relais"))
        assertNull(assertIs<Hello>(ServerMessages.decode(messages["hello"].toString())).serviceNotice)
    }

    @Test
    fun `FreeDV - etat, hello, evenements et reponses d exemple`() {
        val wrapped = "{\"type\":\"state\",\"freedv\":" + messages["state_freedv"]!!.jsonObject["freedv"].toString() + "}"
        val f = assertIs<State>(ServerMessages.decode(wrapped)).freedv!!
        assertEquals(true, f.on); assertEquals("ecoute", f.engine); assertEquals("sync", f.sync); assertTrue(f.confirmed)
        assertEquals(7.5, f.snrDb); assertNull(f.fault); assertEquals("W6GOK", f.calls.single().callsign)
        assertEquals(5.0, f.sequences.single().note); assertEquals(listOf("W6GOK"), f.sequences.single().callsigns)
        assertNull(assertIs<State>(ServerMessages.decode(messages["state"].toString())).freedv)      // station sans FreeDV
        val hello = assertIs<Hello>(ServerMessages.decode(messages["hello"].toString())).freedv!!
        assertEquals(false, hello.on); assertEquals("arret", hello.engine); assertNull(hello.snrDb)
        val events = messages["freedv_event"]!!.jsonArray.map { assertIs<FreedvEvent>(ServerMessages.decode(it.toString())) }
        assertEquals(listOf("callsign", "sequence", "fault"), events.map { it.kind })
        assertEquals("W6GOK", events[0].callsign); assertEquals(9.0, events[0].snrDb); assertTrue(events[2].cause.startsWith("radae_rx"))
        val results = messages["freedv_set_result"]!!.jsonArray.map { assertIs<Result>(ServerMessages.decode(it.toString())) }
        assertTrue(results[0].ok); assertEquals(listOf("freedv_tx", "freedv_missing"), results.drop(1).map { it.reason })
    }

    @Test
    fun `FT8 - etat, hello, messages decodes et reponse d exemple`() {
        val wrapped = "{\"type\":\"state\",\"ft8\":" + messages["state_ft8"]!!.jsonObject["ft8"].toString() + "}"
        val f = assertIs<State>(ServerMessages.decode(wrapped)).ft8!!
        assertEquals(true, f.on); assertEquals("PKTUSB", f.mode); assertEquals("ok", f.engine)
        assertEquals("on", f.secondPass!!.state); assertEquals(1797590100000L, f.cycle!!.startMs)
        assertEquals("green", f.clock!!.level); assertEquals(0.1, f.clock!!.offsetS); assertEquals(true, f.clock!!.system!!.synced)
        assertEquals("chronyc", f.clock!!.system!!.tool); assertEquals(3, f.count)
        assertNull(assertIs<State>(ServerMessages.decode(messages["state"].toString())).ft8)          // station sans FT8
        val hwrap = "{\"type\":\"hello\",\"protocol\":1,\"client_id\":\"x\",\"ft8\":" +
            messages["hello_ft8"]!!.jsonObject["ft8"].toString() + "}"
        val h = assertIs<Hello>(ServerMessages.decode(hwrap)).ft8!!
        assertEquals("PKTUSB", h.mode); assertEquals(listOf(7074000L, 14074000L, 21074000L), h.frequencies)
        assertTrue(h.available); assertTrue(h.callsignOk); assertEquals(false, h.tx)
        assertEquals("", h.callsign); assertEquals("", h.locator)                                   // émission non permise
        assertNull(f.tx)
        val txWrap = "{\"type\":\"state\",\"ft8\":{\"on\":true,\"tx\":" + messages["ft8_tx_status"]!!.jsonObject["tx"].toString() + "}}"
        val tx = assertIs<State>(ServerMessages.decode(txWrap)).ft8!!.tx!!
        assertTrue(tx.armed); assertEquals("phone", tx.owner); assertEquals("CQ F4AAA JN18", tx.next!!.message)
        assertEquals(1, tx.next!!.parity); assertNull(tx.sending); assertEquals(-15.0, tx.levelDbfs); assertEquals(2, tx.sent)
        val q = tx.qso!!                                                                             // QSO enchaîné (W3)
        assertEquals("cq", q.kind); assertEquals("EA3XYZ", q.call); assertEquals("-12", q.rstSent)
        assertEquals(listOf("DL1ABC"), q.others); assertEquals(12, q.limits.maxTx)
        val qr = assertIs<Result>(ServerMessages.decode(messages["ft8_qso_result"].toString()))
        assertTrue(qr.ok)
        val done = assertIs<Ft8TxMessage>(ServerMessages.decode(messages["ft8_qso_done"].toString()))
        assertEquals("ft8_qso", done.type)
        for (name in listOf("ft8_tx_sent", "ft8_tx_skipped", "ft8_tx_refused", "ft8_tx_alert", "ft8_tx_state")) {
            assertEquals(name, assertIs<Ft8TxMessage>(ServerMessages.decode(messages[name].toString())).type)
        }
        val hello = assertIs<Hello>(ServerMessages.decode(messages["hello"].toString()))
        assertNull(hello.ft8); assertEquals("PKTUSB", hello.digital!!.mode)
        val d = messages["ft8_decodes"]!!.jsonArray.map { assertIs<Ft8Decodes>(ServerMessages.decode(it.toString())) }
        assertEquals(2, d.size); assertTrue(d[1].raw.containsKey("updates"))
        val r = assertIs<Result>(ServerMessages.decode(messages["ft8_set_result"].toString()))
        assertTrue(r.ok); assertTrue(r.raw.containsKey("ft8"))
    }

    @Test
    fun `Activite FreeDV - message de module d exemple`() {
        val msg = assertIs<ModuleMessage>(ServerMessages.decode(messages["module_freedv_activity"].toString()))
        assertEquals("freedv_activity", msg.module)
        val a = FreedvActivity.of(msg.data)!!
        assertEquals("ok", a.status); assertEquals(61, a.total); assertTrue(a.locator); assertEquals(1794338400.0, a.t)
        assertEquals(listOf(7196000L, 14236000L), a.freqs.map { it.f })
        val tx = a.freqs[0].tx
        assertEquals("DL2GRF", tx[0].c); assertEquals(839, tx[0].km); assertTrue(tx[0].on); assertNull(tx[0].min); assertEquals("RADEV1", tx[0].m)
        assertEquals(1, tx[1].min); assertEquals(8.0, a.freqs[0].rx.single().snr); assertEquals(28.0, a.freqs[0].note)
        assertNull(FreedvActivity.of(messages["module"]!!.jsonObject["data"]))                   // autre module : rien
    }

    private fun fromExample(name: String, e: JsonObject): Command {
        fun p(key: String) = e[key]!!.jsonPrimitive
        return when (name) {
            "toggle" -> e["origin"]?.jsonPrimitive?.content?.let { Command.ToggleFrom(it) } ?: Command.Toggle
            "stop" -> Command.Stop
            "heartbeat" -> Command.Heartbeat
            "get_state" -> Command.GetState
            "local_release" -> Command.LocalRelease
            "layout_get" -> Command.LayoutGet
            "layout_reset" -> Command.LayoutReset
            "set_frequency" -> Command.SetFrequency(p("hz").long)
            "set_mode" -> Command.SetMode(p("mode").content, e["passband"]?.jsonPrimitive?.int ?: 0)
            "set_squelch" -> Command.SetSquelch(p("value").content.toDouble())
            "set_function" -> Command.SetFunction(p("name").content, p("on").boolean)
            "set_level" -> Command.SetLevel(p("name").content, p("value").let { it.intOrNull ?: it.content.toDouble() })
            "memory_save" -> Command.MemorySave(p("name").content, p("hz").long, p("mode").content,
                e["favorite"]?.jsonPrimitive?.boolean ?: false, e["memory_id"]?.jsonPrimitive?.content)
            "memory_delete" -> Command.MemoryDelete(p("memory_id").content)
            "memory_recall" -> Command.MemoryRecall(p("memory_id").content)
            "layout_save" -> Command.LayoutSave(e["profile"]!!.jsonObject)
            "spectrum_set" -> Command.SpectrumSet(p("name").content, p("value"))
            "spectrum_watch" -> Command.SpectrumWatch(p("on").boolean)
            "beeps_set" -> Command.BeepsSet(e.filterKeys { it != "cmd" && it != "id" }.mapValues { it.value.jsonPrimitive })
            "bug_report" -> Command.BugReport(p("text").content)
            "set_offset" -> Command.SetOffset(p("name").content, p("hz").int)
            "selcall_activate" -> Command.SelcallActivate(p("code").content)
            "selcall_rearm" -> Command.SelcallRearm
            "selcall_deactivate" -> Command.SelcallDeactivate
            "selcall_options" -> Command.SelcallOptions(e["filter_mode"]?.jsonPrimitive?.content, e["attenuation_db"]?.jsonPrimitive?.int,
                e["send_on_tx_end"]?.jsonPrimitive?.boolean, e["tx_level_dbfs"]?.jsonPrimitive?.content?.toDouble())
            "selcall_send" -> e["origin"]?.jsonPrimitive?.content?.let { Command.SelcallSendFrom(it) } ?: Command.SelcallSend
            "selcall_calibrate" -> Command.SelcallCalibrate
            "digital_calibrate" -> Command.DigitalCalibrate
            "digital_check" -> Command.DigitalCheck
            "digital_mod_level_set" -> Command.DigitalModLevelSet
            "listener_kick" -> Command.ListenerKick(p("account").content)
            "listeners_reopen" -> Command.ListenersReopen
            "host_info" -> Command.HostInfo
            "voice_profiles" -> Command.VoiceProfiles
            "voice_profile_save" -> Command.VoiceProfileSave(p("name").content, e["settings"]!!.jsonObject)
            "voice_profile_delete" -> Command.VoiceProfileDelete(p("name").content)
            "swr_plan" -> Command.SwrPlan(p("low_hz").long, p("high_hz").long, p("points").int, p("power_pct").double)
            "swr_start" -> Command.SwrStart(p("low_hz").long, p("high_hz").long, p("points").int, p("power_pct").double)
            "swr_cancel" -> Command.SwrCancel
            "swr_last" -> Command.SwrLast
            "listeners_open" -> Command.ListenersOpen(p("on").boolean)
            "freedv_set" -> Command.FreedvSet(p("on").boolean)
            "ft8_set" -> Command.Ft8Set(p("on").boolean)
            "ft8_arm" -> Command.Ft8Arm(e["tx_hz"]?.jsonPrimitive?.intOrNull, e["origin"]?.jsonPrimitive?.content)
            "ft8_send" -> Command.Ft8Send(p("message").content, e["parity"]?.jsonPrimitive?.intOrNull)
            "ft8_stop" -> Command.Ft8Stop
            "ft8_stop_after" -> Command.Ft8StopAfter
            "ft8_qso" -> if (e["cq"] != null) Command.Ft8Qso(cq = p("cq").content, parity = e["parity"]?.jsonPrimitive?.intOrNull)
                         else e["reply_to"]!!.jsonObject.let { r ->
                             Command.Ft8Qso(replyStartMs = r["start_ms"]!!.jsonPrimitive.long, replyMsg = r["msg"]!!.jsonPrimitive.content) }
            "breizh_set" -> Command.BreizhSet(e["return_gain_db"]?.jsonPrimitive?.double,
                                              e["bypass"]?.jsonPrimitive?.boolean)
            "breizh_reactivate" -> Command.BreizhReactivate
            "breizh_log" -> Command.BreizhLog
            "net_ping" -> Command.NetPing(p("seq").int, p("t").long, e["w"]?.jsonPrimitive?.long)
            "net_pong" -> Command.NetPong(p("seq").int, p("t").long, p("tr").long)
            "net_report" -> Command.NetReport(e["report"]!!.jsonObject)
            "net_backlog" -> Command.NetBacklog(e["reports"]!!.jsonArray)
            "net_stats" -> Command.NetStats(e["days"]?.jsonPrimitive?.int ?: 30, e["device"]?.jsonPrimitive?.content)
            "net_clear" -> Command.NetClear
            "net_thresholds" -> {
                fun n(key: String): Number? = e[key]?.jsonPrimitive?.let { it.intOrNull ?: it.double }
                Command.NetThresholds(p("net_type").content, n("rtt_warn"), n("rtt_alert"), n("loss_warn"), n("loss_alert"),
                                      e["reset"]?.jsonPrimitive?.boolean ?: false)
            }
            "net_vpn_ignore" -> Command.NetVpnIgnore(p("address").content)
            "net_export" -> Command.NetExport(p("part").int)
            "friends" -> Command.Friends(p("action").content, e["args"]?.jsonObject)
            "sdr" -> Command.Sdr(p("action").content, e["args"]?.jsonObject)
            "monitoring" -> Command.Monitoring(p("action").content, e["args"]?.jsonObject)
            "diffusion" -> Command.Diffusion(p("action").content, e["args"]?.jsonObject)
            "journal" -> Command.Journal(p("action").content, e["args"]?.jsonObject)
            "cattrace" -> Command.Cattrace(p("action").content, e["args"]?.jsonObject)
            "express" -> Command.Express(p("action").content, e["item"]?.jsonPrimitive?.content)
            "sstv" -> Command.Sstv(p("action").content, e["args"]?.jsonObject)
            "sstv_upload" -> Command.SstvUpload(p("mode").content, p("part").int, p("parts").int, p("data").content)
            "sstv_tot_ack" -> Command.SstvTotAck
            "sstv_send" -> Command.SstvSend(p("mode").content, e["origin"]?.jsonPrimitive?.content)
            "sstv_stop" -> Command.SstvStop
            "power_on" -> Command.PowerOn(e["how"]?.jsonPrimitive?.content)
            "power_off" -> Command.PowerOff
            "set_lang" -> Command.SetLang(p("lang").content)
            "cw_arm" -> Command.CwArm(
                wpm = e["wpm"]?.jsonPrimitive?.intOrNull, toneHz = e["tone_hz"]?.jsonPrimitive?.intOrNull,
                delayMs = e["delay_ms"]?.jsonPrimitive?.intOrNull, align = e["align"]?.jsonPrimitive?.content?.toBooleanStrictOrNull(),
                keyInterface = e["interface"]?.jsonPrimitive?.content, net = e["net"]?.jsonPrimitive?.content,
                mode = e["mode"]?.jsonPrimitive?.content, origin = e["origin"]?.jsonPrimitive?.content,
            )
            "cw_disarm" -> Command.CwDisarm
            "wol_wake" -> Command.WolWake(e["mac"]!!.jsonPrimitive.content)
            "wol_probe" -> Command.WolProbe
            "sqlvox_sample" -> Command.SqlvoxSample(e["label"]!!.jsonPrimitive.content)
            "host_shutdown" -> Command.HostShutdown
            "rig_settings_apply" -> Command.RigSettingsApply(e["ids"]!!.jsonArray.map { it.jsonPrimitive.content })
            "scan_start" -> Command.ScanStart(e["source"]!!.jsonPrimitive.content,
                e["favorites_only"]?.jsonPrimitive?.boolean ?: false, e["step_hz"]?.jsonPrimitive?.int,
                e["dwell_ms"]?.jsonPrimitive?.int, e["hang_s"]?.jsonPrimitive?.double ?: 5.0,
                e["resume"]?.jsonPrimitive?.content ?: "resume", e["spectrum"]?.jsonPrimitive?.boolean ?: false,
                e["acquire_s"]?.jsonPrimitive?.int, e["present_s"]?.jsonPrimitive?.int, e["zone"]?.jsonPrimitive?.content,
                e["low_hz"]?.jsonPrimitive?.long, e["high_hz"]?.jsonPrimitive?.long,
                e["modes"]?.jsonArray?.map { it.jsonPrimitive.content })
            "scan_template_save" -> Command.ScanTemplateSave(ScanTemplate(
                name = e["name"]!!.jsonPrimitive.content, lowHz = e["low_hz"]?.jsonPrimitive?.long,
                highHz = e["high_hz"]?.jsonPrimitive?.long,
                modes = e["modes"]?.jsonArray?.map { it.jsonPrimitive.content } ?: listOf("USB", "LSB", "AM", "FM"),
                acquireS = e["acquire_s"]?.jsonPrimitive?.int ?: 20, presentS = e["present_s"]?.jsonPrimitive?.int ?: 10,
                resume = e["resume"]?.jsonPrimitive?.content ?: "resume", silence = e["silence"]?.jsonPrimitive?.boolean ?: true,
            ), e["replace"]?.jsonPrimitive?.boolean ?: false)
            "scan_template_delete" -> Command.ScanTemplateDelete(e["name"]!!.jsonPrimitive.content)
            "scan_stop" -> Command.ScanStop
            "scan_skip" -> Command.ScanSkip
            "scan_return" -> Command.ScanReturn
            "scan_exclude_add" -> Command.ScanExcludeAdd(e["hz"]!!.jsonPrimitive.long, e["mode"]!!.jsonPrimitive.content)
            "scan_exclude_remove" -> Command.ScanExcludeRemove(e["hz"]!!.jsonPrimitive.long, e["mode"]!!.jsonPrimitive.content)
            else -> fail("commande sans équivalent dans l'application : $name")
        }
    }
}
