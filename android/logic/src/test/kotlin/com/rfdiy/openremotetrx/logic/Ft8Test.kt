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
        // « Nouveaux » (lot W3c) : d'après le journal de la station
        assertEquals("country", cq.new); assertTrue(Ft8s.isNew(cq))
        assertTrue(Ft8s.whereText(cq).startsWith(Tr.t("ft8.new_country")))
        assertEquals("", book.all.first { it.toMe }.new)                               // déjà contacté
        assertEquals(listOf("CQ K1ABC FN42"), Ft8s.filter(book.all, Ft8Filter.NEW).map { it.msg })
        assertTrue(Ft8s.newKnown(book.all))
        assertFalse(Ft8s.newKnown(book.all.map { it.copy(new = null) }))             // station sans journal : pas de filtre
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

    // ------------------------------------------------------------------ émission manuelle (lot W2b)
    private fun row(msg: String, from: String, to: String = "", cq: Boolean = false, toMe: Boolean = false,
                    db: Int? = -7, startMs: Long = 1797590115000L) =
        Ft8Row(startMs, db, 0.1, 1200, msg, from, to, "", cq, toMe, "", null, 1)

    @Test
    fun `messages proposes - enchainement habituel, parite opposee, saisie verifiee`() {
        val call = "F4AAA"; val grid = "JN18"
        assertEquals("CQ F4AAA JN18", Ft8Msgs.cq(call, grid))
        assertEquals("CQ F4AAA", Ft8Msgs.cq(call, ""))
        val cq = row("CQ K1ABC FN42", "K1ABC", cq = true)
        assertEquals("K1ABC F4AAA JN18", Ft8Msgs.reply(cq, call, grid))
        assertEquals("K1ABC F4AAA -07", Ft8Msgs.reply(row("F4AAA K1ABC FN42", "K1ABC", "F4AAA", toMe = true), call, grid))
        assertEquals("K1ABC F4AAA R+03", Ft8Msgs.reply(row("F4AAA K1ABC -12", "K1ABC", "F4AAA", toMe = true, db = 3), call, grid))
        assertEquals("K1ABC F4AAA RR73", Ft8Msgs.reply(row("F4AAA K1ABC R-05", "K1ABC", "F4AAA", toMe = true), call, grid))
        assertEquals("K1ABC F4AAA 73", Ft8Msgs.reply(row("F4AAA K1ABC RR73", "K1ABC", "F4AAA", toMe = true), call, grid))
        assertNull(Ft8Msgs.reply(row("F4AAA K1ABC 73", "K1ABC", "F4AAA", toMe = true), call, grid))     // fin du QSO
        assertNull(Ft8Msgs.reply(row("CQ F4AAA JN18", "F4AAA", cq = true), call, grid))                  // notre propre message
        assertNull(Ft8Msgs.reply(cq, "", grid))                                                          // pas d'indicatif
        assertEquals("-30", Ft8Msgs.report(-40)); assertEquals("+49", Ft8Msgs.report(60))
        assertEquals(0, Ft8Msgs.replyParity(row("x", "K1ABC", startMs = 1797590115000L)))               // :15 -> :00 / :30
        assertEquals(1, Ft8Msgs.replyParity(row("x", "K1ABC", startMs = 1797590100000L)))
        assertEquals(1, Ft8Msgs.nextParity(1797590100000L + 3_000))
        assertTrue(Ft8Msgs.freeOk("tnx bob 73")); assertFalse(Ft8Msgs.freeOk("PLUS DE TREIZE CAR"))
        assertFalse(Ft8Msgs.freeOk("BONJOUR!")); assertTrue(Ft8Msgs.sendable("k1abc f4aaa rr73", call))
        assertFalse(Ft8Msgs.sendable("", call)); assertFalse(Ft8Msgs.sendable("K1ABC F5XYZ RR73 EXTRA TEXT", call))
    }

    private val helloTx = helloFt8.replace("\"tx\":false", "\"tx\":true").replace("\"callsign\":\"\"", "\"callsign\":\"F4AAA\"")
        .replace("\"locator\":\"\"", "\"locator\":\"JN18\"")

    private fun txState(armed: Boolean, owner: String? = "phone", next: String? = null, sending: String? = null): String {
        val tx = """{"armed":$armed,"owner":${owner?.let { "\"$it\"" } ?: "null"},"tx_hz":1500,""" +
            """"next":${next?.let { "{\"message\":\"$it\",\"parity\":1}" } ?: "null"},""" +
            """"sending":${sending?.let { "{\"message\":\"$it\",\"start_ms\":1797590115000}" } ?: "null"},""" +
            """"stop_after":false,"sent":1,"skipped":0,"level_dbfs":-15.0,"reason":""}"""
        val ft8 = stateFt8.replace("\"tx\":null", "\"tx\":$tx")
        return """{"type":"state","ptt":{"state":"RX","owner":null},"rig":{"connected":true,"mode":"PKTUSB","frequency_hz":14074000},"ft8":$ft8}"""
    }

    private fun txSession(): Pair<RigSession, Ft8Link> {
        val link = Ft8Link()
        val s = RigSession(link) { 0L }
        s.begin(0, 30); s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"operator","version":"0.462.0",""" +
            """"features":["ft8","ft8_tx","tx_origin"],"ft8":$helloTx,"digital":{"mode":"PKTUSB"}}""")
        s.onMessage(0, txState(armed = false, owner = null))
        return s to link
    }

    @Test
    fun `armer FT8 - double securite, commande, refus montre, rien d'autre n'est envoye`() {
        val (s, link) = txSession()
        val tx = s.snapshot.ft8!!.tx!!
        assertEquals("F4AAA", tx.callsign); assertEquals("JN18", tx.locator); assertFalse(tx.armed)
        s.ft8Arm(10, 1500)
        assertFalse("ft8_arm" in link.cmds())                                   // « Émission autorisée » pas mise
        s.setArmed(20, true)
        s.ft8Arm(30, 5000)
        assertEquals("ft8_arm", link.cmds().last())
        assertTrue(link.sent.last().contains("\"tx_hz\":2900") && link.sent.last().contains("\"origin\":\"app\""), link.sent.last())
        assertTrue(s.snapshot.ft8!!.tx!!.arming)
        s.onMessage(40, """{"type":"result","id":${link.idOf("ft8_arm")},"ok":false,"reason":"ft8_clock","detail":"x"}""")
        assertFalse(s.snapshot.ft8!!.tx!!.arming)
        assertTrue(s.snapshot.ft8!!.tx!!.notice.isNotEmpty() && s.snapshot.ft8!!.tx!!.noticeBad)
        val before = link.sent.size
        s.ft8Send(50, "CQ F4AAA JN18", 0)                                        // pas armé : rien
        s.ft8StopAfter(50)
        assertEquals(before, link.sent.size)
    }

    @Test
    fun `FT8 arme par ce telephone - battements entre les emissions, un message, STOP, desarme par la station`() {
        val (s, link) = txSession()
        s.setArmed(5, true)
        s.ft8Arm(10, 1500)
        s.onMessage(20, """{"type":"result","id":${link.idOf("ft8_arm")},"ok":true}""")
        for (t in 1_000L..8_000L step 1_000L) s.onMessage(t, txState(armed = true))          // la station parle
        assertTrue(s.snapshot.ft8!!.tx!!.armed)
        link.sent.clear()
        s.tick(8_100, true)                                                       // grâce passée : armé = battements
        assertTrue("heartbeat" in link.cmds())
        s.ft8Send(8_200, "  cq f4aaa jn18 ", 1)
        assertTrue(link.sent.last().contains("\"message\":\"CQ F4AAA JN18\"") && link.sent.last().contains("\"parity\":1"), link.sent.last())
        s.onMessage(8_300, txState(armed = true, sending = "CQ F4AAA JN18"))
        assertEquals("CQ F4AAA JN18", s.snapshot.ft8!!.tx!!.sending)
        s.onMessage(8_400, """{"type":"ft8_tx_sent","message":"CQ F4AAA JN18","start_ms":1797590115000}""")
        assertEquals(1, s.snapshot.ft8!!.tx!!.events.size)
        s.ft8Stop(8_500)
        assertEquals("ft8_stop", link.cmds().last())
        s.onMessage(8_600, """{"type":"ft8_tx_state","armed":false,"reason":"ft8_stop"}""")
        s.onMessage(8_700, txState(armed = false, owner = null))
        assertFalse(s.snapshot.ft8!!.tx!!.armed)
        assertTrue(s.snapshot.ft8!!.tx!!.notice.isNotEmpty() && !s.snapshot.ft8!!.tx!!.noticeBad)
        link.sent.clear()
        s.tick(9_000, true)
        assertFalse("heartbeat" in link.cmds())                                   // désarmé : plus de battements
    }

    @Test
    fun `FT8 arme par un autre - ni battements ni commandes, montre, Emission autorisee retiree = STOP`() {
        val (s, link) = txSession()
        for (t in 1_000L..8_000L step 1_000L) s.onMessage(t, txState(armed = true, owner = "tablette"))
        assertEquals("tablette", s.snapshot.ft8!!.tx!!.otherOwner)
        assertFalse(s.snapshot.ft8!!.tx!!.armed)
        link.sent.clear()
        s.tick(8_100, true)
        assertFalse("heartbeat" in link.cmds())
        s.setArmed(8_200, true)
        s.ft8Send(8_300, "CQ F4AAA JN18", 0)
        assertFalse("ft8_send" in link.cmds())
        s.onMessage(8_400, txState(armed = true, owner = "phone"))                // armé par ce téléphone
        s.setArmed(8_500, false)
        assertEquals("ft8_stop", link.cmds().last())
    }

    @Test
    fun `messages de la station - refus avant un creneau, alerte ALC, creneau saute`() {
        val (s, _) = txSession()
        s.onMessage(10, messages.getValue("ft8_tx_refused").toString())
        assertTrue("60 %" in s.snapshot.ft8!!.tx!!.notice || s.snapshot.ft8!!.tx!!.notice.isNotEmpty())
        s.onMessage(20, messages.getValue("ft8_tx_alert").toString())
        assertTrue("ALC" in s.snapshot.ft8!!.tx!!.notice)
        s.onMessage(30, messages.getValue("ft8_tx_skipped").toString())
        assertEquals(3, s.snapshot.ft8!!.tx!!.events.size)
        assertTrue(s.snapshot.ft8!!.tx!!.events.first().bad)
    }

    @Test
    fun `visiteur ou station sans emission FT8 - pas de panneau d'emission`() {
        val (s, _) = session()
        assertNull(s.snapshot.ft8!!.tx)                                          // hello.ft8.tx = false
        val (v, _) = session(listener = true, ft8On = true)
        assertNull(v.snapshot.ft8!!.tx)
    }

    // ------------------------------------------------------------------ QSO enchaîné par la station (lot W3b)
    private fun qsoSession(features: String = "\"ft8\",\"ft8_tx\",\"ft8_qso\",\"tx_origin\""): Pair<RigSession, Ft8Link> {
        val link = Ft8Link()
        val s = RigSession(link) { 0L }
        s.begin(0, 30); s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"operator","version":"0.468.0",""" +
            """"features":[$features],"ft8":$helloTx,"digital":{"mode":"PKTUSB"}}""")
        s.onMessage(0, txState(armed = false, owner = null))
        s.setArmed(5, true)
        s.ft8Arm(10, 1500)
        s.onMessage(20, """{"type":"result","id":${link.idOf("ft8_arm")},"ok":true}""")
        for (t in 1_000L..3_000L step 1_000L) s.onMessage(t, txState(armed = true))
        return s to link
    }

    private fun qsoState(call: String, done: Boolean = false): String {
        val q = """{"kind":"cq","call":"$call","grid":"JN11","rst_sent":"-12","rst_rcvd":"","next":"$call F4AAA -12",""" +
            """"tx_count":2,"cq_count":1,"repeats":1,"others":["DL1ABC"],"done":$done,"reason":"","complete":false,""" +
            """"limits":{"cq_max":4,"retries":4,"max_tx":12}}"""
        return txState(armed = true).replace("\"reason\":\"\"}", "\"reason\":\"\",\"qso\":$q}")
    }

    @Test
    fun `QSO auto - CQ, etapes montrees, un seul a la fois, fin et fiche au journal`() {
        val (s, link) = qsoSession()
        assertTrue(s.snapshot.ft8!!.tx!!.qsoOffered)
        s.ft8QsoCq(3_100, 1)
        assertEquals("ft8_qso", link.cmds().last())
        assertTrue(link.sent.last().contains("\"cq\":\"\"") && link.sent.last().contains("\"parity\":1"), link.sent.last())
        s.onMessage(3_200, qsoState("EA3XYZ"))
        val q = s.snapshot.ft8!!.tx!!.qso!!
        assertTrue("EA3XYZ" in q.title && "JN11" in q.title, q.title)
        assertTrue("-12" in q.reports && "EA3XYZ F4AAA -12" in q.next && "12" in q.counts && "DL1ABC" in q.others)
        val n = link.cmds().count { it == "ft8_qso" }
        s.ft8QsoCq(3_300, 0)                                                     // QSO en cours : rien de plus
        s.ft8QsoReply(3_300, row("CQ DL1ABC JO31", "DL1ABC", cq = true))
        assertEquals(n, link.cmds().count { it == "ft8_qso" })
        s.onMessage(3_400, messages.getValue("ft8_qso_done").toString())
        s.onMessage(3_500, """{"type":"ft8_tx_state","armed":false,"reason":"ft8_qso_done"}""")
        s.onMessage(3_600, txState(armed = false, owner = null))
        val v = s.snapshot.ft8!!.tx!!
        assertNull(v.qso); assertFalse(v.armed)
        assertTrue("EA3XYZ" in v.qsoEnd && !v.qsoEndBad, v.qsoEnd)
        assertTrue("14.0755" in v.qsoRecord && "-08" in v.qsoRecord, v.qsoRecord)
    }

    @Test
    fun `QSO auto - reponse au message touche, arret sans reponse signale, station sans la fonction`() {
        val (s, link) = qsoSession()
        s.ft8QsoReply(3_100, row("CQ EA3XYZ JN11", "EA3XYZ", cq = true))
        assertEquals("ft8_qso", link.cmds().last())
        assertTrue(link.sent.last().contains("\"start_ms\":1797590115000") && link.sent.last().contains("\"msg\":\"CQ EA3XYZ JN11\""), link.sent.last())
        s.onMessage(3_200, """{"type":"ft8_qso","state":"stopped","reason":"ft8_no_answer","qso":{"call":"EA3XYZ","done":true},"record":null}""")
        val v = s.snapshot.ft8!!.tx!!
        assertTrue(v.qsoEnd.isNotEmpty() && v.qsoEndBad); assertEquals("", v.qsoRecord)
        s.onMessage(3_250, """{"type":"ft8_tx_state","armed":false,"reason":"ft8_no_answer"}""")
        assertEquals("", s.snapshot.ft8!!.tx!!.notice)                         // fin du QSO déjà montrée : pas répétée
        s.onMessage(3_260, """{"type":"ft8_qso","state":"stopped","reason":"ft8_stop","qso":{"call":"","done":true},"record":null}""")
        s.onMessage(3_270, """{"type":"ft8_tx_state","armed":false,"reason":"ft8_stop"}""")
        val st = s.snapshot.ft8!!.tx!!
        assertEquals(Tr.t("ft8.qso_stopped_stop"), st.qsoEnd); assertFalse(st.qsoEndBad)
        assertEquals(Texts.cut("ft8_stop"), st.notice)                           // « FT8 désarmé », une seule fois
        val before = link.sent.size
        s.ft8QsoReply(3_300, row("EA3XYZ F4AAA 73", "EA3XYZ", to = "F4AAA", toMe = true))   // 73 reçu : rien à répondre
        assertEquals(before, link.sent.size)
        val (old, oldLink) = qsoSession("\"ft8\",\"ft8_tx\",\"tx_origin\"")
        assertFalse(old.snapshot.ft8!!.tx!!.qsoOffered)
        old.ft8QsoCq(3_100, 0)
        assertFalse("ft8_qso" in oldLink.cmds())
    }
}
