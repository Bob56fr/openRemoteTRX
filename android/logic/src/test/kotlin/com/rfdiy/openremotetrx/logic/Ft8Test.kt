// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

private class Ft8Link : SessionLink {
    val sent = mutableListOf<String>()
    var mic = false
    override fun startAttempt() {}
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) { mic = open }
    override fun close() {}
    override fun alert(kind: LinkAlert) {}

    fun cmds(): List<String> = sent.mapNotNull { Regex("\"cmd\":\"([a-z0-9_]+)\"").find(it)?.groupValues?.get(1) }
    fun idOf(cmd: String): Int = Regex("\"cmd\":\"$cmd\",\"id\":(\\d+)").find(sent.last { it.contains("\"$cmd\"") })!!.groupValues[1].toInt()
}

/** Mode FT8 de l'application (lot W1c) : exemples du contrat (tests/protocol/messages.json), boutons des modes. */
class Ft8Test {
    private val messages: JsonObject =
        Json.parseToJsonElement(File(System.getProperty("trx.repo"), "tests/protocol/messages.json").readText()).jsonObject
    private val decodes = messages.getValue("ft8_decodes").jsonArray.map { it.jsonObject }
    private val stateFt8 = messages.getValue("state_ft8").jsonObject.getValue("ft8").toString()
    private val helloFt8 = messages.getValue("hello_ft8").jsonObject.getValue("ft8").toString()

    private fun hello(listener: Boolean = false, features: String = "\"ft8\",\"sstv\"") =
        """{"type":"hello","protocol":1,"client_id":"phone","role":"${if (listener) "listener" else "operator"}",""" +
            """"version":"0.451.0","features":[$features],"ft8":${if (listener) "null" else helloFt8},""" +
            """"digital":${if (listener) "null" else "{\"mode\":\"PKTUSB\"}"}}"""

    private fun state(mode: String, ft8On: Boolean?, ptt: String = "RX"): String {
        val ft8 = when (ft8On) {
            null -> ""
            true -> ""","ft8":$stateFt8"""
            false -> ""","ft8":${stateFt8.replace("\"on\":true", "\"on\":false").replace("\"reason\":\"\"", "\"reason\":\"mode_left\"")}"""
        }
        return """{"type":"state","ptt":{"state":"$ptt","owner":null},"rig":{"connected":true,"mode":"$mode","frequency_hz":14074000}$ft8}"""
    }

    private fun session(listener: Boolean = false, mode: String = "USB", ft8On: Boolean? = false): Pair<RigSession, Ft8Link> {
        val link = Ft8Link()
        val s = RigSession(link) { 0L }
        s.begin(0, 30); s.answered(0)
        s.onMessage(0, hello(listener))
        s.onMessage(0, state(mode, ft8On))
        return s to link
    }

    @Test
    fun `passe 1 puis passe 2 - ajouts et nouveaux SNR, creneau renvoye remplace`() {
        val book = Ft8Book()
        assertTrue(book.add(decodes[0]))
        assertEquals(listOf("F4ABC EA3XYZ JN11", "CQ K1ABC FN42"), book.all.map { it.msg })      // SNR décroissant
        assertTrue(book.add(decodes[1]))
        assertEquals(3, book.all.size)
        assertEquals(-14, book.all.first { it.msg == "CQ K1ABC FN42" }.db)                       // SNR de jt9
        val jt9 = book.all.first { it.msg.startsWith("CQ DX") }
        assertTrue(jt9.cq); assertEquals(2, jt9.pass); assertEquals("Japan", jt9.country)
        assertTrue(book.add(decodes[0]))                                                         // renvoi : liste remplacée
        assertEquals(2, book.all.size)
        assertFalse(book.add(JsonObject(emptyMap())))
    }

    @Test
    fun `filtres, lignes et textes`() {
        val book = Ft8Book(); book.add(decodes[0])
        assertEquals(listOf("CQ K1ABC FN42"), Ft8s.filter(book.all, Ft8Filter.CQ).map { it.msg })
        assertEquals(listOf("F4ABC EA3XYZ JN11"), Ft8s.filter(book.all, Ft8Filter.ME).map { it.msg })
        val cq = book.all.first { it.cq }
        val line = Ft8s.rowText(cq)
        assertTrue(line.startsWith(Ft8s.utc(1797590100000L)) && line.endsWith("CQ K1ABC FN42") && "-10" in line && "1200" in line, line)
        assertTrue("5165 km" in Ft8s.whereText(cq))
        assertEquals(Ft8ClockLevel.UNKNOWN, Ft8s.level(null))
        assertEquals(7, Ft8s.slotSecond(1797590107500L))
    }

    @Test
    fun `boutons FT8 et SSTV pour un operateur, jamais pour un visiteur`() {
        val (s, _) = session()
        assertEquals(listOf(DigitalModes.FT8, DigitalModes.SSTV), s.snapshot.digitalChips)
        assertEquals("PKTUSB", DigitalModes.rigMode(s.snapshot.hello))
        val (v, _) = session(listener = true, ft8On = true)
        assertTrue(v.snapshot.digitalChips.isEmpty())
        assertEquals(true, v.snapshot.ft8?.on)                                                   // visiteur : lecture seule
    }

    @Test
    fun `bouton FT8 - commande, refus montre, etat de la station seul fait foi`() {
        val (s, link) = session()
        s.ft8Enter(10)
        assertEquals("ft8_set", link.cmds().last()); assertTrue(link.sent.last().contains("\"on\":true"))
        assertTrue(s.snapshot.ft8!!.requested); assertFalse(s.snapshot.ft8!!.on)
        s.onMessage(20, """{"type":"result","id":${link.idOf("ft8_set")},"ok":false,"reason":"ft8_busy"}""")
        assertFalse(s.snapshot.ft8!!.requested)
        assertTrue(s.snapshot.ft8!!.notice.isNotEmpty())
        s.onMessage(30, state("PKTUSB", true))
        assertTrue(s.snapshot.ft8!!.on)
        s.onMessage(40, """{"type":"ft8_decodes","source":"trx","cycle":{"start_ms":1,"parity":0},"pass":1,"items":[{"db":-3,"dt":0.1,"hz":900,"msg":"CQ F4XYZ IN88","cq":"","to_me":false}]}""")
        assertEquals("CQ F4XYZ IN88", s.snapshot.ft8!!.rows.single().msg)
    }

    @Test
    fun `un mode de phonie quitte FT8 avant le changement de mode`() {
        val (s, link) = session(mode = "PKTUSB", ft8On = true)
        s.setMode(10, "USB")
        val cmds = link.cmds()
        assertEquals(listOf("ft8_set", "set_mode"), cmds.takeLast(2))
        assertTrue(link.sent[link.sent.size - 2].contains("\"on\":false"))
    }

    @Test
    fun `bouton FT8 refuse pendant une emission, rien n'est envoye`() {
        val (s, link) = session()
        s.onMessage(5, state("USB", false, ptt = "TX"))
        val before = link.sent.size
        s.ft8Enter(10)
        assertEquals(before, link.sent.size)
    }

    @Test
    fun `bouton SSTV - poste mis dans le mode numerique par une commande ordinaire, sortie quand il le quitte`() {
        val (s, link) = session(mode = "USB")
        s.sstvEnter(10)
        val sent = link.sent.takeLast(2)
        assertTrue(sent[0].contains("\"set_mode\"") && sent[0].contains("PKTUSB"), sent[0])
        assertTrue(sent[1].contains("\"sstv\"") && sent[1].contains("\"on\":true"), sent[1])
        assertTrue(s.snapshot.sstv!!.wanted)
        s.onMessage(20, state("PKTUSB", false))
        assertTrue(s.snapshot.sstv!!.wanted)                                                     // toujours en SSTV
        s.onMessage(30, state("LSB", false))                                                     // face avant : sortie
        assertFalse(s.snapshot.sstv!!.wanted)
        assertTrue(link.sent.last().contains("\"sstv\"") && link.sent.last().contains("\"on\":false"))
    }

    @Test
    fun `FT8 puis SSTV - le mode FT8 est quitte d'abord`() {
        val (s, link) = session(mode = "PKTUSB", ft8On = true)
        s.sstvEnter(10)
        val cmds = link.cmds()
        assertEquals(listOf("ft8_set", "sstv"), cmds.takeLast(2))                               // déjà en PKTUSB : pas de set_mode
        assertNotNull(s.snapshot.sstv)
    }

    @Test
    fun `station sans FT8 - ni bouton ni onglet`() {
        val link = Ft8Link()
        val s = RigSession(link) { 0L }
        s.begin(0, 30); s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","version":"0.448.0","features":["sstv"]}""")
        s.onMessage(0, state("USB", null))
        assertNull(s.snapshot.ft8)
        assertEquals(listOf(DigitalModes.SSTV), s.snapshot.digitalChips)
        s.ft8Enter(5)
        assertFalse(link.cmds().contains("ft8_set"))
    }
}
