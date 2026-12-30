// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonObject
import java.util.Base64
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

private class SdrLink : SessionLink {
    val sent = mutableListOf<String>()
    override fun startAttempt() {}
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) {}
    override fun close() {}
    override fun alert(kind: LinkAlert) {}
    fun idOfLast(): Int = Regex("\"id\":(\\d+)").find(sent.last())!!.groupValues[1].toInt()
}

/** Waterfall du SDR dans l'application (lot S1c-1) : mêmes règles que la page (static/sdr.js). */
class SdrTest {
    private fun obj(text: String): JsonObject = Json.parseToJsonElement(text).jsonObject

    private fun session(features: String, role: String = "operator"): Pair<RigSession, SdrLink> {
        val link = SdrLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"$role","features":[$features]}""")
        return s to link
    }

    private val state = """{"kind":"sdr_state","retain":"snapshot","scope":"operators","state":"running","serial":"E910",
        "fs":2000000,"center":14130000,"dfreq":14230000,"mode":"USB","zoom":1,"zoom_off":0,"cpu_total":40.5,
        "channels":[{"id":2,"freq_hz":14230000,"mode":"usb","bw_hz":3000,"agc":"slow","usage":"sstv","retune":true,
        "state":"actif","reason":"","frames":10}]}"""

    @Test
    fun `ligne du waterfall - cases, fenetre, niveau`() {
        val b64 = Base64.getEncoder().encodeToString(byteArrayOf(0, 128.toByte(), 255.toByte()))
        val l = Sdrs.parseLine(obj("""{"kind":"sdr_line","scope":"sdr_view","c":7100000,"s":2000000,"d":"$b64","t":1,"l":-80.5}"""))!!
        assertEquals(3, l.size)
        assertEquals(255, l.value(2))
        assertEquals(6_100_000, l.lowHz)
        assertEquals(-80.5, l.levelDb)
        assertEquals(-150.0, Sdrs.levelDb(0)); assertEquals(-22.5, Sdrs.levelDb(255))   // comme frames.py et sdr.js
        assertNull(Sdrs.parseLine(obj("""{"kind":"sdr_line","c":7100000,"s":0,"d":"$b64"}""")))
        assertNull(Sdrs.parseLine(obj("""{"kind":"sdr_line","c":7100000,"s":2000000,"d":"%%"}""")))
        assertEquals(7_100_000, Sdrs.frequencyAt(0.5f, l))
        assertEquals(6_100_000, Sdrs.frequencyAt(-1f, l))                                  // borné au bord
    }

    @Test
    fun `canaux de fond - memes reperes et textes que la page`() {
        val st = Sdrs.parseState(obj(state), null)!!
        val marks = Sdrs.channelMarks(st, 14_130_000, 2_000_000)
        assertEquals(1, marks.size)
        assertEquals("SSTV", marks[0].label)
        assertTrue(marks[0].active)
        assertEquals(0.55f, marks[0].left, 1e-6f)                                          // tests/js/sdr_test.js
        assertEquals(0.0015f, marks[0].width, 1e-6f)
        val lsb = SdrChannel(3_735_000, "lsb", 3000, "sstv", "suspendu", "source_reservee")
        assertEquals((3_732_000 - 2_700_000) / 2e6f, Sdrs.channelMarks(st.copy(channels = listOf(lsb)), 3_700_000, 2_000_000)[0].left, 1e-6f)
        assertTrue(Sdrs.channelMarks(st, 3_700_000, 2_000_000).isEmpty())                  // hors de la fenêtre
        assertEquals("Canaux de fond : SSTV 14,230 MHz USB en service", Sdrs.channelsText(st))
        assertEquals("SSTV 3,735 MHz LSB en attente (SDR réservé par une analyse, une diffusion ou un étalonnage)", Sdrs.chanText(lsb))
        assertEquals("LISTEN", Sdrs.chanLabel(lsb.copy(usage = "listen:bob")))
        assertEquals("?", Sdrs.chanLabel(lsb.copy(usage = "")))
        for (k in listOf("sdr.chan_title", "sdr.chan_active", "sdr.chan_waiting", "sdr.chan_opening", "sdr.chan_why_other"))
            assertTrue(k in PageI18n.shared, k)                                            // même clé que la page
    }

    @Test
    fun `reglages - accord, zoom, mode comme la page`() {
        assertEquals(obj("""{"dfreq_hz":14200000}"""), Sdrs.tuneArgs(14_200_000, 14_130_000, 2_000_000))
        assertEquals(obj("""{"center_hz":7100000,"dfreq_hz":7100000}"""), Sdrs.tuneArgs(7_100_000, 14_130_000, 2_000_000))
        assertEquals(obj("""{"center_hz":7100000,"dfreq_hz":7100000}"""), Sdrs.tuneArgs(7_100_000, null, null))
        assertEquals(2, Sdrs.zoomStep(1, 1)); assertNull(Sdrs.zoomStep(1, -1)); assertNull(Sdrs.zoomStep(64, 1))
        assertEquals("LSB", Sdrs.nextMode("usb")); assertEquals("USB", Sdrs.nextMode("CW"))
    }

    @Test
    fun `session - vue, etat, lignes hors publication, refus`() {
        val (s, link) = session("\"ptt\",\"sdr\"")
        assertNotNull(s.snapshot.sdr)
        var lines = 0
        s.onSdrLine = { lines++ }
        s.sdrWatch(1, true)
        assertTrue(link.sent.last().contains("\"cmd\":\"sdr\"") && link.sent.last().contains("\"action\":\"watch\"") &&
                   link.sent.last().contains("\"on\":true"))
        s.onMessage(2, """{"type":"module","module":"sdr","data":$state}""")
        val st = s.snapshot.sdr!!
        assertEquals("running", st.state); assertEquals(14_230_000, st.dfreqHz); assertTrue(st.watching)
        assertEquals(1, st.channels.size)
        val b64 = Base64.getEncoder().encodeToString(ByteArray(8) { 40 })
        val before = s.snapshot
        s.onMessage(3, """{"type":"module","module":"sdr","data":{"kind":"sdr_line","c":14130000,"s":2000000,"d":"$b64"}}""")
        assertEquals(1, lines)
        assertTrue(before === s.snapshot)                                                  // ligne : pas de publication
        s.sdrSet(4, Sdrs.tuneArgs(3_700_000, st.centerHz, st.fsHz))
        assertTrue(link.sent.last().contains("\"action\":\"set\"") && link.sent.last().contains("\"center_hz\":3700000"))
        s.onMessage(5, """{"type":"result","id":${link.idOfLast()},"ok":false,"reason":"sdr_channels","detail":"sstv 14.230 MHz"}""")
        assertTrue(s.snapshot.sdr!!.notice.contains("sstv 14.230 MHz"), s.snapshot.sdr!!.notice)
        s.sdrClearNotice(6)
        assertEquals("", s.snapshot.sdr!!.notice)
        s.sdrWatch(7, false)
        assertTrue(link.sent.last().contains("\"on\":false"))
        s.onMessage(8, """{"type":"module","module":"sdr","data":{"kind":"sdr_line","c":14130000,"s":2000000,"d":"$b64"}}""")
        assertEquals(1, lines)                                                             // vue fermée : ligne ignorée
        assertFalse(s.snapshot.sdr!!.watching)
    }

    @Test
    fun `session - sans fonction sdr ou visiteur, rien`() {
        assertNull(session("\"ptt\"").first.snapshot.sdr)
        val (v, link) = session("\"ptt\",\"sdr\"", role = "listener")
        assertNull(v.snapshot.sdr)
        v.sdrWatch(1, true)
        assertFalse(link.sent.any { it.contains("\"cmd\":\"sdr\"") })
    }

    @Test
    fun `priorite TRX - SDR baisse de 12 dB quand le squelch du poste est ouvert, comme la page`() {
        assertEquals(0.25, Sdrs.PRIORITY_GAIN, 0.0)                                            // sdr.js PRIORITY_GAIN
        assertEquals(0.25, Sdrs.priorityFactor(true, true), 0.0)
        assertEquals(1.0, Sdrs.priorityFactor(true, false), 0.0)
        assertEquals(1.0, Sdrs.priorityFactor(true, null), 0.0)                                // squelch non lu : rien
        assertEquals(1.0, Sdrs.priorityFactor(false, true), 0.0)
        assertEquals("", Sdrs.priorityText(false, true))
        assertEquals("", Sdrs.priorityText(true, false))
        assertTrue(Sdrs.priorityText(true, true).contains("12 dB"))
        assertTrue(Sdrs.priorityText(true, null).contains("sans effet"))
    }

    @Test
    fun `son du SDR - balance comme la page, ecoute confirmee par la station`() {
        assertEquals(Pair(1.0, 1.0), Sdrs.balanceGains(0))                                  // sdr.js balanceGains
        assertEquals(Pair(0.5, 1.0), Sdrs.balanceGains(50))
        assertEquals(Pair(1.0, 0.0), Sdrs.balanceGains(-100))
        assertEquals(Pair(0.0, 1.0), Sdrs.balanceGains(500))                                 // borné
        val (plain, plainLink) = session("\"ptt\",\"sdr\"")                                  // station sans son du SDR
        assertFalse(plain.snapshot.sdr!!.audioOffered)
        assertEquals("", Sdrs.listenLabel(plain.snapshot.sdr))
        plain.sdrListen(1, true)
        assertFalse(plainLink.sent.any { it.contains("\"listen\"") })
        val (s, link) = session("\"ptt\",\"sdr\",\"sdr_audio\"")
        assertEquals("Écouter le SDR", Sdrs.listenLabel(s.snapshot.sdr))
        s.sdrListen(2, true)
        assertTrue(link.sent.last().contains("\"action\":\"listen\"") && link.sent.last().contains("\"on\":true"))
        assertFalse(s.snapshot.sdr!!.listening)                                              // pas avant la réponse
        s.onMessage(3, """{"type":"result","id":${link.idOfLast()},"ok":true,"action":"listen","on":true}""")
        assertTrue(s.snapshot.sdr!!.listening)
        assertEquals("Couper le son du SDR", Sdrs.listenLabel(s.snapshot.sdr))
        s.onMessage(4, """{"type":"module","module":"sdr","data":$state}""")                 // état : écoute gardée
        assertTrue(s.snapshot.sdr!!.listening)
        s.onMessage(5, """{"type":"module","module":"sdr","data":${state.replace("\"cpu_total\":40.5", "\"cpu_total\":40.5,\"audio\":false")}}""")
        assertTrue(Sdrs.audioNote(s.snapshot.sdr).isNotEmpty())                             // bridé : son suspendu
        s.sdrListen(6, false)
        assertFalse(s.snapshot.sdr!!.listening)
        assertTrue(link.sent.last().contains("\"on\":false"))
        s.sdrListen(7, true)
        s.onMessage(8, """{"type":"result","id":${link.idOfLast()},"ok":false,"reason":"sdr_audio_unavailable"}""")
        assertFalse(s.snapshot.sdr!!.listening)
        assertTrue(s.snapshot.sdr!!.notice.isNotEmpty())
    }

    @Test
    fun `etat - textes`() {
        assertEquals("En attente du SDR…", Sdrs.stateText(null))
        val st = Sdrs.parseState(obj(state), null)!!
        assertEquals("SDR E910 : centre 14,130 MHz, largeur 2,0 MHz — CPU 41 %", Sdrs.stateText(st))
        assertEquals("écoute 14,2300 MHz USB", Sdrs.listenText(st))
        assertEquals("SDR en panne : absent", Sdrs.stateText(st.copy(state = "error", code = "absent")))
        assertEquals(JsonPrimitive("sdr_state"), Sdrs.stateOfResult(obj("""{"data":{"state":"running"}}"""))!!["kind"])
    }
}
