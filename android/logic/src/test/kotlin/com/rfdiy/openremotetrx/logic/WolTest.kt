// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.WolDevice
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

private class WolLink : SessionLink {
    val sent = mutableListOf<String>()
    override fun startAttempt() {}
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) {}
    override fun close() {}
    override fun alert(kind: LinkAlert) {}
}

/** Réveil Wake-on-LAN (étape 428) : paquet, destinations, liste gardée, liste reçue et changée, réveil par la station. */
class WolTest {
    private val list = """[{"name":"minix","mac":"AA:BB:CC:DD:EE:01","ip":"192.168.1.19","station":true,"wifi":false},
                          {"name":"NAS","mac":"AA:BB:CC:DD:EE:03","ip":"","station":false}]"""

    private fun session(role: String = "operator", features: String = "\"ptt\",\"wol\""): Pair<RigSession, WolLink> {
        val link = WolLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"$role","features":[$features],
            "wol":{"devices":$list}}""")
        return s to link
    }

    @Test
    fun `paquet magique et destinations`() {
        val p = Wol.magicPacket("aa-bb-cc-dd-ee-01")!!
        assertEquals(102, p.size)
        assertTrue(p.take(6).all { it == 0xFF.toByte() })
        assertEquals(0xAA.toByte(), p[6]); assertEquals(0x01.toByte(), p[101])
        assertNull(Wol.magicPacket("FF:FF:FF:FF:FF:FF")); assertNull(Wol.magicPacket("01:00:5E:00:00:01"))
        assertNull(Wol.magicPacket("pas une mac"))
        assertEquals(listOf("255.255.255.255", "192.168.1.255", "192.168.1.30"), Wol.targets("192.168.1.30", "", "8.8.8.8"))
        assertEquals("192.168.1.19", Wol.hostOf("https://192.168.1.19:8443/"))
        assertEquals(true, Wol.sameLan(listOf("192.168.1.57"), "192.168.1.19"))
        assertEquals(false, Wol.sameLan(listOf("192.168.50.132"), "192.168.1.19"))     // autre Wi-Fi joint par le VPN
        assertEquals(null, Wol.sameLan(listOf("192.168.1.57"), "station.example.org"))
        assertEquals("", Wol.hostOf("https://[fd00::1]:8443"))
        assertTrue(Wol.refusedMeansUp("failed to connect to /192.168.1.21 (port 22): connect failed: ECONNREFUSED (Connection refused)"))
        assertTrue(!Wol.refusedMeansUp("failed to connect: connect timed out") && !Wol.refusedMeansUp(null))
    }

    @Test
    fun `liste gardee relue a l identique`() {
        val cache = WolCache(listOf(WolDevice("minix", "AA:BB:CC:DD:EE:01", "192.168.1.19", true, false)), 1_795_000_000_000)
        assertEquals(cache, Wol.decode(Wol.encode(cache)))
        assertNull(Wol.decode("illisible")); assertNull(Wol.decode(null))
    }

    @Test
    fun `liste du hello, liste changee, reveil par la station`() {
        val (s, link) = session()
        assertEquals(listOf("minix", "NAS"), s.snapshot.wol!!.map { it.name })
        s.onMessage(1, """{"type":"wol_devices","devices":[{"name":"PC","mac":"AA:BB:CC:DD:EE:04","ip":"","station":false}]}""")
        assertEquals(listOf("PC"), s.snapshot.wol!!.map { it.name })
        s.wolWake(2, "AA:BB:CC:DD:EE:99")                                     // absente de la liste : rien envoyé
        assertTrue(link.sent.none { "wol_wake" in it })
        s.wolWake(3, "AA:BB:CC:DD:EE:04")
        val cmd = link.sent.last { "wol_wake" in it }
        assertTrue("\"mac\":\"AA:BB:CC:DD:EE:04\"" in cmd)
        val id = Regex("\"id\":(\\d+)").find(cmd)!!.groupValues[1]
        s.onMessage(4, """{"type":"result","id":$id,"ok":true,"name":"PC","sent":2}""")
        assertTrue("PC" in s.snapshot.wolNotice && !s.snapshot.wolNoticeBad)
        s.wolWake(5, "AA:BB:CC:DD:EE:04")
        val id2 = Regex("\"id\":(\\d+)").find(link.sent.last { "wol_wake" in it })!!.groupValues[1]
        s.onMessage(6, """{"type":"result","id":$id2,"ok":false,"reason":"wol_unknown"}""")
        assertTrue(s.snapshot.wolNoticeBad && s.snapshot.wolNotice.isNotEmpty())
    }

    @Test
    fun `arret du PC - permis seulement carte filaire, WoL arme et reveil deja reussi`() {      // étape 429
        val wired = WolDevice("minix", "AA:BB:CC:DD:EE:01", "192.168.1.19", station = true, wifi = false, wolArmed = true)
        assertEquals("wolviews.shutdown_unknown", Wol.shutdownBlock(null, 1))
        assertEquals("wolviews.shutdown_wifi", Wol.shutdownBlock(wired.copy(wifi = true), 1))
        assertEquals("wolviews.shutdown_unarmed", Wol.shutdownBlock(wired.copy(wolArmed = null), 1))
        assertEquals("wolviews.shutdown_unproven", Wol.shutdownBlock(wired, null))
        assertNull(Wol.shutdownBlock(wired, 1_795_000_000_000))
    }

    @Test
    fun `sonde par la station et arret du PC demande`() {
        val (s, link) = session(features = "\"ptt\",\"wol\",\"host_shutdown\"")
        assertTrue(s.snapshot.hostShutdownOffered)
        s.wolProbe(1)
        s.wolProbe(2)                                                          // une sonde à la fois
        assertEquals(1, link.sent.count { "wol_probe" in it })
        val id = Regex("\"id\":(\\d+)").find(link.sent.last { "wol_probe" in it })!!.groupValues[1]
        s.onMessage(3, """{"type":"result","id":$id,"ok":true,"states":{"AA:BB:CC:DD:EE:01":"on","AA:BB:CC:DD:EE:03":"off"}}""")
        assertEquals("off", s.snapshot.wolStates!!["AA:BB:CC:DD:EE:03"])
        s.hostShutdown(4)
        val cmd = link.sent.last { "host_shutdown" in it }
        assertTrue("\"confirm\":true" in cmd)
        val id2 = Regex("\"id\":(\\d+)").find(cmd)!!.groupValues[1]
        s.onMessage(5, """{"type":"result","id":$id2,"ok":false,"reason":"host_wol_unarmed"}""")
        assertTrue(s.snapshot.hostShutdownBad && s.snapshot.hostShutdownNotice.isNotEmpty())
        val (plain, plainLink) = session()
        plain.hostShutdown(1)                                                  // pas administrateur : rien envoyé
        assertTrue(plainLink.sent.none { "host_shutdown" in it } && !plain.snapshot.hostShutdownOffered)
    }

    @Test
    fun `rien pour un visiteur ni une station ancienne`() {
        assertNull(session(role = "listener").first.snapshot.wol)
        assertNull(session(features = "\"ptt\"").first.snapshot.wol)
    }
}
