// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import java.io.File
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

private class SstvLink : SessionLink {
    val sent = mutableListOf<String>()
    var mic = false
    override fun startAttempt() {}
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) { mic = open }
    override fun close() {}
    override fun alert(kind: LinkAlert) {}

    fun cmds(): List<String> = sent.mapNotNull { Regex("\"cmd\":\"([a-z0-9_]+)\"").find(it)?.groupValues?.get(1) }
    fun last(cmd: String): String = sent.last { it.contains("\"cmd\":\"$cmd\"") }
    fun idOf(cmd: String): Int = Regex("\"id\":(\\d+)").find(last(cmd))!!.groupValues[1].toInt()
}

/** Émission SSTV de l'application (lot SS2b) : exemples du contrat (tests/protocol/messages.json). */
class SstvTxTest {
    private val messages: JsonObject =
        Json.parseToJsonElement(File(System.getProperty("trx.repo"), "tests/protocol/messages.json").readText()).jsonObject
    private val tx = messages.getValue("sstv_tx_status").jsonObject.getValue("tx").toString()
    private val state = """{"type":"state","ptt":{"state":"RX","owner":null},"rig":{"connected":true,"mode":"PKTUSB","frequency_hz":14230000}}"""

    @Test
    fun `morceaux base64 et recadrage au centre`() {
        assertNull(SstvTxs.chunks(ByteArray(0)))
        assertNull(SstvTxs.chunks(ByteArray(SstvTxs.PNG_MAX + 1)))
        assertEquals(SstvTxs.PARTS_MAX, SstvTxs.chunks(ByteArray(SstvTxs.PNG_MAX))!!.size)
        assertEquals(3, SstvTxs.chunks(ByteArray(100_000))!!.size)
        assertTrue(SstvTxs.chunks(ByteArray(100_000))!!.all { it.length <= SstvTxs.CHUNK })
        assertContentEquals(intArrayOf(80, 0, 640, 512), SstvTxs.centerCrop(800, 512, 320, 256))   // photo large : côtés coupés
        assertContentEquals(intArrayOf(0, 100, 400, 300), SstvTxs.centerCrop(400, 500, 320, 240))  // photo haute : haut et bas
        assertContentEquals(intArrayOf(0, 0, 320, 256), SstvTxs.centerCrop(320, 256, 320, 256))
    }

    private fun session(features: String = "\"sstv\",\"sstv_tx\",\"tx_origin\""): Pair<RigSession, SstvLink> {
        val link = SstvLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30); s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"operator","version":"0.472.0",""" +
            """"features":[$features],"digital":{"mode":"PKTUSB"}}""")
        s.onMessage(0, state)
        return s to link
    }

    /** Mode SSTV confirmé par la station, champ `tx` de l'exemple (TOT 90 s, Martin M1 à autoriser). */
    private fun entered(): Pair<RigSession, SstvLink> {
        val (s, link) = session()
        s.sstvEnter(10)
        assertTrue(link.last("sstv").contains("\"on\":true"))
        s.onMessage(20, """{"type":"result","id":${link.idOf("sstv")},"ok":true,"sstv":{"watch":false,"channels":[]},"tx":$tx}""")
        return s to link
    }

    @Test
    fun `fenetre du TOT une fois, refusee = modes courts seulement, autorisee par la station`() {
        val (s, link) = entered()
        var t = s.snapshot.sstv!!.tx!!
        assertTrue(t.askAck)
        assertTrue("Martin M1" in t.ackText && "90" in t.ackText && "120" in t.ackText, t.ackText)
        assertEquals(listOf("robot36"), t.modes.map { it.name })                 // Martin M1 attend l'autorisation
        assertEquals(listOf("martin1"), t.longModes.map { it.name })
        s.sstvTxDecline(30)
        assertFalse(s.snapshot.sstv!!.tx!!.askAck)                                // pas redemandée
        assertFalse("sstv_tot_ack" in link.cmds())
        s.sstvTxAskAgain(40)
        assertTrue(s.snapshot.sstv!!.tx!!.askAck)
        s.sstvTxAck(50)
        assertEquals("sstv_tot_ack", link.cmds().last())
        assertFalse(s.snapshot.sstv!!.tx!!.askAck)
        s.onMessage(60, """{"type":"result","id":${link.idOf("sstv_tot_ack")},"ok":true,"tx":${tx.replace("\"ack\":false", "\"ack\":true")}}""")
        t = s.snapshot.sstv!!.tx!!
        assertTrue(t.ack); assertEquals(listOf("robot36", "martin1"), t.modes.map { it.name }); assertTrue(t.longModes.isEmpty())
    }

    @Test
    fun `photo envoyee par morceaux, un a la fois, puis prete sur la station - rien n'est emis`() {
        val (s, link) = entered()
        val robot = s.snapshot.sstv!!.tx!!.modes.first()
        s.sstvTxPrepare(100, robot, ByteArray(100_000) { 7 })
        assertEquals(1, link.cmds().count { it == "sstv_upload" })
        assertTrue(link.last("sstv_upload").contains("\"part\":0") && link.last("sstv_upload").contains("\"parts\":3"))
        assertNotNull(s.snapshot.sstv!!.tx!!.preview)
        for (part in 0..1) {
            s.onMessage(110L + part, """{"type":"result","id":${link.idOf("sstv_upload")},"ok":true,"mode":"robot36","received":${part + 1},"parts":3,"ready":false}""")
            assertTrue(link.last("sstv_upload").contains("\"part\":${part + 1}"))
        }
        assertEquals(66, s.snapshot.sstv!!.tx!!.uploadPct)
        s.onMessage(120, """{"type":"result","id":${link.idOf("sstv_upload")},"ok":true,"mode":"robot36","received":3,"parts":3,"ready":true,""" +
            """"tx":${tx.replace("\"image\":null", "\"image\":\"robot36\"")}}""")
        val t = s.snapshot.sstv!!.tx!!
        assertEquals("robot36", t.ready); assertNull(t.uploadPct); assertFalse(t.noticeBad)
        assertFalse("sstv_send" in link.cmds()); assertFalse("toggle" in link.cmds())
        assertFalse(link.mic)
    }

    @Test
    fun `morceau de taille reelle - commence par cmd (limite des gros messages de la station), sans reponse = debloque`() {
        val (s, link) = entered()
        val robot = s.snapshot.sstv!!.tx!!.modes.first()
        s.sstvTxPrepare(100, robot, ByteArray(SstvTxs.PNG_MAX) { (it % 251).toByte() })
        val first = link.last("sstv_upload")
        assertTrue(first.startsWith("{\"cmd\":\"sstv_upload\""), first.take(40))      // préfixe reconnu par la station
        assertTrue(first.toByteArray().size in 48_000..49_000, "${first.toByteArray().size}")
        for (t in 1_000L..5_000L step 1_000L) s.onMessage(t, state)
        s.tick(5_200, true)                                                            // 5 s sans réponse
        assertNull(s.snapshot.sstv!!.tx!!.uploadPct); assertTrue(s.snapshot.sstv!!.tx!!.noticeBad)
    }

    @Test
    fun `photo trop lourde ou refusee - montree, rien d'envoye ensuite`() {
        val (s, link) = entered()
        val robot = s.snapshot.sstv!!.tx!!.modes.first()
        s.sstvTxPrepare(100, robot, ByteArray(SstvTxs.PNG_MAX + 1))
        assertFalse("sstv_upload" in link.cmds())
        assertTrue(s.snapshot.sstv!!.tx!!.noticeBad)
        s.sstvTxPrepare(110, robot, ByteArray(1000))
        s.onMessage(120, """{"type":"result","id":${link.idOf("sstv_upload")},"ok":false,"reason":"sstv_upload","detail":"taille"}""")
        assertTrue(s.snapshot.sstv!!.tx!!.noticeBad); assertNull(s.snapshot.sstv!!.tx!!.uploadPct)
    }

    @Test
    fun `emettre - double securite, battements pendant la preparation, progression, fin, plus de battements`() {
        val (s, link) = entered()
        s.sstvTxSend(100, "robot36")
        assertFalse("sstv_send" in link.cmds())                                    // « Émission autorisée » pas mise
        s.setArmed(110, true)
        s.sstvTxSend(120, "robot36")
        assertTrue(link.last("sstv_send").contains("\"mode\":\"robot36\"") && link.last("sstv_send").contains("\"origin\":\"app\""))
        assertTrue(s.snapshot.sstv!!.tx!!.starting)
        s.sstvTxSend(130, "robot36")
        assertEquals(1, link.cmds().count { it == "sstv_send" })                   // une image à la fois
        for (t in 1_000L..6_000L step 1_000L) s.onMessage(t, state)
        link.sent.clear()
        s.tick(6_100, true)                                                         // grâce passée, son en préparation
        assertTrue("heartbeat" in link.cmds())
        s.onMessage(6_200, messages.getValue("sstv_tx_start").toString())
        assertTrue(s.snapshot.sstv!!.tx!!.sending); assertEquals("Martin M1", s.snapshot.sstv!!.tx!!.sendingLabel)
        s.onMessage(6_300, messages.getValue("sstv_tx_progress").toString())
        assertEquals(74.7, s.snapshot.sstv!!.tx!!.leftS)
        s.onMessage(6_400, messages.getValue("sstv_tx_alert").toString())
        assertTrue("ALC" in s.snapshot.sstv!!.tx!!.notice)
        s.onMessage(6_500, messages.getValue("sstv_tx_end").toString())
        val t = s.snapshot.sstv!!.tx!!
        assertFalse(t.sending); assertFalse(t.endBad); assertTrue("Martin M1" in t.endText, t.endText)
        for (n in 7_000L..9_000L step 1_000L) s.onMessage(n, state)
        link.sent.clear()
        s.tick(9_100, true)
        assertFalse("heartbeat" in link.cmds())
        assertFalse(link.mic)                                                       // micro jamais ouvert
    }

    @Test
    fun `refus de la station, coupure montree, Emission autorisee retiree = STOP`() {
        val (s, link) = entered()
        s.setArmed(100, true)
        s.sstvTxSend(110, "robot36")
        s.onMessage(120, """{"type":"result","id":${link.idOf("sstv_send")},"ok":false,"reason":"sstv_no_image","detail":"x"}""")
        assertFalse(s.snapshot.sstv!!.tx!!.starting); assertTrue(s.snapshot.sstv!!.tx!!.noticeBad)
        s.sstvTxSend(130, "robot36")
        s.onMessage(140, messages.getValue("sstv_tx_start").toString())
        s.setArmed(150, false)
        assertEquals("sstv_stop", link.cmds().last())
        s.onMessage(160, """{"type":"sstv_tx","event":"end","status":"cut","reason":"heartbeat"}""")
        assertTrue(s.snapshot.sstv!!.tx!!.endBad)
    }

    @Test
    fun `sortie du mode SSTV - plus de cadre d emission, autorisation oubliee, station sans emission - rien`() {
        val (s, _) = entered()
        s.sstvTxAck(30)
        s.sstvView(40, false)
        assertNull(s.snapshot.sstv!!.tx)
        val (s2, link2) = session("\"sstv\"")
        s2.sstvEnter(10)
        s2.onMessage(20, """{"type":"result","id":${link2.idOf("sstv")},"ok":true,"sstv":{"watch":false,"channels":[]},"tx":$tx}""")
        assertNull(s2.snapshot.sstv!!.tx)
        s2.setArmed(30, true)
        s2.sstvTxSend(40, "robot36")
        assertFalse("sstv_send" in link2.cmds())
    }

    @Test
    fun `cadrage au doigt, zoom borne, jamais de bord vide`() {
        // photo 1600 x 1200 vers 320 x 256 : base 1500 x 1200 centrée
        assertContentEquals(intArrayOf(50, 0, 1500, 1200), SstvCrops.rect(1600, 1200, 320, 256, SstvCrop()))
        assertContentEquals(intArrayOf(425, 300, 750, 600), SstvCrops.rect(1600, 1200, 320, 256, SstvCrop(zoom = 2f)))
        assertContentEquals(intArrayOf(0, 0, 750, 600), SstvCrops.rect(1600, 1200, 320, 256, SstvCrop(2f, 0f, 0f)))
        assertContentEquals(intArrayOf(850, 600, 750, 600), SstvCrops.rect(1600, 1200, 320, 256, SstvCrop(2f, 1e6f, 1e6f)))
        val r8 = SstvCrops.rect(1600, 1200, 320, 256, SstvCrop(zoom = 100f))       // borné à ZOOM_MAX
        assertEquals(1500 / 8, r8[2])
        val start = SstvCrop()
        val z = SstvCrops.gesture(1600, 1200, 320, 256, start, 0f, 0f, 2f, 300f)
        assertEquals(2f, z.zoom); assertEquals(800f, z.cx); assertEquals(600f, z.cy)
        // doigt vers la droite de 30 points sur un cadre de 300 : la photo suit, le centre recule de 75 points de photo
        val p = SstvCrops.gesture(1600, 1200, 320, 256, z, 30f, 0f, 1f, 300f)
        assertEquals(725f, p.cx); assertEquals(600f, p.cy)
        val far = SstvCrops.gesture(1600, 1200, 320, 256, z, -10_000f, -10_000f, 1f, 300f)
        val r = SstvCrops.rect(1600, 1200, 320, 256, far)
        assertEquals(1600, r[0] + r[2]); assertEquals(1200, r[1] + r[3])
        assertEquals(1f, SstvCrops.gesture(1600, 1200, 320, 256, start, 0f, 0f, 0.1f, 300f).zoom)
        val tiny = SstvCrops.rect(10, 10, 320, 256, SstvCrop(zoom = 8f))           // petite photo : au moins 1 point
        assertTrue(tiny[2] >= 1 && tiny[3] >= 1)
    }
}
