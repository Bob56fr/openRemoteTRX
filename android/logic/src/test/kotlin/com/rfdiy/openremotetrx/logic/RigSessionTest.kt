// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertFalse
import kotlin.test.assertTrue

/** Liaison factice : enregistre ce que la session demande (rien ne part sur le réseau). */
private class FakeLink : SessionLink {
    val sent = mutableListOf<String>()
    val alerts = mutableListOf<LinkAlert>()
    var attempts = 0
    var closes = 0
    var mic = false
    override fun startAttempt() { attempts += 1 }
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) { mic = open }
    override fun close() { closes += 1 }
    override fun alert(kind: LinkAlert) { alerts += kind }

    fun cmds(): List<String> = sent.map { Regex("\"cmd\":\"([a-z_]+)\"").find(it)!!.groupValues[1] }
    fun idOf(cmd: String): Int = Regex("\"cmd\":\"$cmd\",\"id\":(\\d+)").find(sent.last { it.contains("\"$cmd\"") })!!.groupValues[1].toInt()
}

private const val ME = "phone"

private fun hello(protocol: Int = 1) = """{"type":"hello","protocol":$protocol,"client_id":"$ME","version":"0.52.0"}"""
private fun state(ptt: String, owner: String? = null) =
    """{"type":"state","ptt":{"state":"$ptt","owner":${owner?.let { "\"$it\"" } ?: "null"}},"rig":{"connected":true}}"""

/** Session connectée à t = 0 (fenêtre de reconnexion de 30 s). */
private fun connected(windowS: Int = 30): Pair<RigSession, FakeLink> {
    val link = FakeLink()
    val s = RigSession(link) { 0L }
    s.begin(0, windowS)
    s.answered(0)
    s.onMessage(0, hello())
    s.onMessage(0, state("RX"))
    return s to link
}

/** Émission de ce téléphone confirmée par la station à t = 100. */
private fun transmitting(): Pair<RigSession, FakeLink> {
    val (s, link) = connected()
    s.setArmed(0, true)
    s.pressPtt(0)
    s.onMessage(100, state("TX", ME))
    return s to link
}

class RigSessionTest {
    @Test
    fun `portugais demande en anglais a une station sans lang_pt`() {
        assertEquals("en", Tr.forStation("pt", listOf("set_lang")))
        assertEquals("pt", Tr.forStation("pt", listOf("set_lang", "lang_pt")))
        assertEquals("de", Tr.forStation("de", emptyList()))
        val old = Tr.lang
        try {
            Tr.lang = "pt"
            fun connect(features: String, lang: String): FakeLink {
                val link = FakeLink()
                val s = RigSession(link) { 0L }
                s.begin(0, 30)
                s.answered(0)
                s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"$ME","version":"0.438.0","lang":"$lang","features":[$features]}""")
                s.onMessage(0, state("RX"))
                assertTrue(s.setLang(0, "pt"))
                return link
            }
            // station d'avant l'étape 576 : elle a pris le français pour « pt » ; l'anglais à la connexion et au changement
            val older = connect("\"set_lang\"", "fr").sent.filter { it.contains("\"set_lang\"") }
            assertEquals(2, older.size)
            assertTrue(older.all { it.contains("\"lang\":\"en\"") }, older.toString())
            // station qui annonce lang_pt : rien à la connexion (déjà en portugais), « pt » au changement
            val newer = connect("\"set_lang\",\"lang_pt\"", "pt").sent.filter { it.contains("\"set_lang\"") }
            assertEquals(1, newer.size)
            assertTrue(newer.single().contains("\"lang\":\"pt\""), newer.toString())
        } finally {
            Tr.lang = old
        }
    }

    @Test
    fun `origine de la prise envoyee seulement si la station annonce tx_origin`() {
        val (old, oldLink) = connected()                     // station sans tx_origin : commande inchangée
        old.setArmed(0, true)
        old.pressPtt(0, TX_ORIGIN_AUTO)
        assertFalse(oldLink.sent.last().contains("origin"))
        val link = FakeLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"$ME","version":"0.412.0","features":["ptt","tx_origin"]}""")
        s.onMessage(0, state("RX"))
        s.setArmed(0, true)
        s.pressPtt(0, TX_ORIGIN_AUTO)
        assertTrue(link.sent.last().contains("\"cmd\":\"toggle\"") && link.sent.last().contains("\"origin\":\"auto\""))
        s.onMessage(100, state("TX", ME))
        s.pressPtt(200)                                       // fin de SON émission : origine par défaut, sans effet
        assertTrue(link.sent.last().contains("\"origin\":\"app\""))
    }

    @Test
    fun `SELCALL - etat du hello, appel recu = un bip, commandes envoyees seulement si la station l'offre`() {
        val link = FakeLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        fun status(state: String) = """{"state":"$state","code":"4721","history":["4721"],"filter_mode":"attenuate","attenuation_db":20,""" +
            """"last_call":{"code":"4721","delta_hz":-42.5,"snr_db":11.3,"at":1.0}}"""
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"$ME","features":["ptt","selcall","selcall_send"],"selcall":${status("standby")}}""")
        s.onMessage(0, state("RX"))
        assertEquals("SEL 4721", s.snapshot.selcall!!.indicator)
        s.onMessage(10, """{"type":"selcall","status":${status("open")}}""")
        assertEquals(listOf(LinkAlert.SELCALL_CALL), link.alerts)
        assertTrue(s.snapshot.log.last().text.startsWith("SELCALL : appel 4721 reçu (décalage -42.5 Hz"))
        s.onMessage(20, """{"type":"selcall","status":${status("open")}}""")
        assertEquals(1, link.alerts.size)                                    // déjà ouvert : pas de second bip
        s.selcallActivate(30, "12")                                          // code invalide : rien n'est envoyé
        s.selcallActivate(30, "1234")
        s.selcallRearm(31)
        s.selcallOptions(32, filterMode = "chime")
        assertEquals(listOf("selcall_activate", "selcall_rearm", "selcall_options"), link.cmds().filter { it.startsWith("selcall") })
        s.selcallSend(40)                                                     // pas armé : rien
        assertTrue(link.cmds().none { it == "selcall_send" })
        s.setArmed(41, true)
        s.selcallSend(42)
        assertEquals("selcall_send", link.cmds().last())
        val (plain, plainLink) = connected()                                  // station sans SELCALL
        plain.selcallActivate(0, "1234")
        assertTrue(plainLink.cmds().none { it.startsWith("selcall") })
        assertNull(plain.snapshot.selcall)
    }

    @Test
    fun `connexion - desarme, reception, micro ferme`() {
        val (s, link) = connected()
        assertEquals(LinkStatus.CONNECTED, s.snapshot.status)
        assertFalse(s.snapshot.armed)
        assertFalse(link.mic)
        assertEquals("RÉCEPTION", s.snapshot.ptt!!.label)
    }

    @Test
    fun `PTT refuse sans armement, et quand un autre emet - seul STOP part`() {
        val (s, link) = connected()
        s.pressPtt(10)
        assertFalse("toggle" in link.cmds())
        s.setArmed(10, true)
        s.onMessage(20, state("TX", "pc"))
        s.pressPtt(30)
        assertFalse("toggle" in link.cmds())
        s.stop(40)
        assertTrue("stop" in link.cmds())
    }

    @Test
    fun `battements des le toggle, micro ouvert seulement en TX confirme`() {
        val (s, link) = connected()
        s.setArmed(0, true)
        s.pressPtt(0)
        assertFalse(link.mic)                                       // pas encore confirmé
        s.onMessage(50, state("KEYING", ME))
        assertFalse(link.mic)
        s.tick(400, true)
        assertTrue("heartbeat" in link.cmds())
        s.onMessage(100, state("TX", ME))
        assertTrue(link.mic)
        assertTrue(s.snapshot.ptt!!.mine)
    }

    @Test
    fun `toggle refuse par la station - plus de battements, motif affiche`() {
        val (s, link) = connected()
        s.setArmed(0, true)
        s.pressPtt(0)
        s.onMessage(50, """{"type":"result","id":${link.idOf("toggle")},"ok":false,"reason":"out_of_band"}""")
        link.sent.clear()
        s.onMessage(400, state("RX"))
        s.tick(400, true)
        assertFalse("heartbeat" in link.cmds())
        assertEquals("Fréquence hors des bandes d'émission autorisées.", s.snapshot.log.last().text)
    }

    @Test
    fun `fin d'emission - micro ferme et battements arretes`() {
        val (s, link) = transmitting()
        s.pressPtt(1000)
        s.onMessage(1100, state("RX"))
        assertFalse(link.mic)
        link.sent.clear()
        s.tick(4500, true)
        assertFalse("heartbeat" in link.cmds())
        assertTrue(s.snapshot.armed)                                // reste armé après une fin normale
    }

    @Test
    fun `panne - silence de la station pendant mon emission - alerte puis coupure et reconnexion en RX`() {
        val (s, link) = transmitting()
        s.tick(1700, true)                                          // 1,6 s sans message
        assertEquals(listOf(LinkAlert.LOST), link.alerts)
        s.tick(5200, true)                                          // 5,1 s : liaison perdue
        assertFalse(link.mic)
        assertEquals(LinkStatus.RECONNECTING, s.snapshot.status)
        assertTrue(link.closes >= 1)
        link.sent.clear()
        s.tick(5600, true)                                          // premier essai à +400 ms
        assertEquals(2, link.attempts)
        assertTrue(link.sent.isEmpty())                             // plus aucun battement ni commande
        s.answered(5700)
        s.onMessage(5800, hello())
        s.onMessage(5800, state("RX"))
        assertEquals(LinkStatus.CONNECTED, s.snapshot.status)
        assertFalse(s.snapshot.armed)                               // réarmement obligatoire
        assertFalse(link.mic)
        assertEquals(LinkAlert.RESTORED, link.alerts.last())
        assertFalse("toggle" in link.cmds())                        // jamais de reprise d'émission automatique
    }

    @Test
    fun `panne - canal ferme pendant l'emission - micro ferme tout de suite`() {
        val (s, link) = transmitting()
        assertTrue(link.mic)
        s.onLinkClosed(200, "datachannel_closed")
        assertFalse(link.mic)
        assertFalse(s.connected)
        assertTrue(s.snapshot.log.last().text.contains("Ton émission est coupée par la station"))
    }

    @Test
    fun `panne - sans fenetre de reconnexion - perdue pour de bon`() {
        val (s, link) = connected(windowS = 0)
        s.onLinkClosed(10, "ice_failed")
        assertEquals(LinkStatus.DISCONNECTED, s.snapshot.status)
        assertEquals(listOf(LinkAlert.FAILED), link.alerts)
        s.tick(5000, true)
        assertEquals(1, link.attempts)
    }

    @Test
    fun `reconnexion - identifiants refuses - abandon immediat`() {
        val (s, link) = connected()
        s.onLinkClosed(0, "connection_failed")
        s.tick(400, true)
        s.attemptFailed(500, "auth")
        assertEquals(LinkStatus.DISCONNECTED, s.snapshot.status)
        assertEquals(LinkAlert.FAILED, link.alerts.last())
        s.tick(10_000, true)
        assertEquals(2, link.attempts)
    }

    @Test
    fun `reconnexion - pas de reseau, puis fenetre ecoulee`() {
        val (s, link) = connected(windowS = 5)
        s.onLinkClosed(0, "connection_failed")
        s.tick(400, online = false)
        assertEquals(1, link.attempts)                              // sans réseau : on attend
        s.tick(800, online = true)
        assertEquals(2, link.attempts)
        s.tick(900, true)
        s.answered(1000)
        s.tick(7100, true)                                          // canal jamais ouvert en 6 s
        s.tick(7200, true)                                          // fenêtre de 5 s écoulée
        assertEquals(LinkStatus.DISCONNECTED, s.snapshot.status)
        assertEquals(LinkAlert.FAILED, link.alerts.last())
    }

    @Test
    fun `canal jamais ouvert en connexion manuelle`() {
        val link = FakeLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(100)
        s.tick(15_000, true)
        assertEquals(LinkStatus.CONNECTING, s.snapshot.status)
        s.tick(15_200, true)
        assertEquals(LinkStatus.DISCONNECTED, s.snapshot.status)
        assertTrue(s.snapshot.log.last().text.startsWith("Connexion impossible : Canal de contrôle jamais ouvert"))
    }

    @Test
    fun `protocole inconnu - reception et STOP seulement`() {
        val link = FakeLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.onMessage(0, hello(protocol = 2))
        s.setArmed(0, true)
        s.pressPtt(0)
        assertFalse("toggle" in link.cmds())
        assertFalse(s.snapshot.protocolOk)
        s.stop(10)
        assertTrue("stop" in link.cmds())
    }

    @Test
    fun `deconnexion voulue - jamais de reconnexion, micro ferme`() {
        val (s, link) = transmitting()
        s.disconnect(500)
        assertFalse(link.mic)
        s.tick(5000, true)
        assertEquals(1, link.attempts)
        assertEquals(LinkStatus.DISCONNECTED, s.snapshot.status)
    }

    @Test
    fun `sondage get_state - temps de reponse, sans message au journal`() {
        val (s, link) = connected()
        s.tick(2000, true)
        s.onMessage(2040, """{"type":"result","id":${link.idOf("get_state")},"ok":true}""")
        assertEquals(40, s.snapshot.rttMs)
    }

    @Test
    fun `messages illisibles ou inconnus ignores`() {
        val (s, _) = connected()
        s.onMessage(10, "pas du json")
        s.onMessage(10, """{"type":"futur","x":1}""")
        assertEquals(LinkStatus.CONNECTED, s.snapshot.status)
    }
}

class RigSessionRadioTest {
    private val helloTx = """{"type":"hello","protocol":1,"client_id":"phone","tx_modes":["PKTUSB","PKTLSB"],""" +
        """"capabilities":{"modes":["USB","LSB","PKTUSB","PKTLSB"]},""" +
        """"memories":[{"id":"m1","name":"FT8","hz":14074000,"mode":"PKTUSB"},{"id":"m2","name":"Fav","hz":28400000,"mode":"USB","favorite":true}]}"""

    private fun session(spots: Map<String, BandSpot> = emptyMap()): Pair<RigSession, FakeLink> {
        val link = FakeLink()
        val s = RigSession(link, spots) { 0L }
        s.begin(0, 30)
        s.onMessage(0, helloTx)
        s.onMessage(0, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true,"frequency_hz":7100000,"mode":"LSB"}}""")
        return s to link
    }

    @Test
    fun `bande - frequence puis mode donnees exige par l'emission`() {
        val (s, link) = session()
        s.selectBand(10, "20")
        assertTrue(link.sent.any { it.contains("\"set_frequency\"") && it.contains("14200000") })
        assertTrue(link.sent.any { it.contains("\"set_mode\"") && it.contains("PKTUSB") })
    }

    @Test
    fun `bande - le mode part AVANT la frequence, comme la page`() {
        val (s, link) = session()
        s.selectBand(10, "20")
        val cmds = link.cmds()
        assertTrue(cmds.indexOf("set_mode") in 0 until cmds.indexOf("set_frequency"))
    }

    @Test
    fun `reglages refuses pendant une emission, STOP toujours permis`() {
        val (s, link) = session()
        s.onMessage(20, """{"type":"state","ptt":{"state":"TX","owner":"pc"},"rig":{"connected":true,"frequency_hz":7100000,"mode":"LSB"}}""")
        link.sent.clear()
        s.setFrequency(30, 7_074_000)
        s.selectBand(30, "20")
        s.pressControl(30, "NR")
        assertTrue(link.sent.isEmpty())
        assertEquals("Impossible pendant l'émission (fréquence, mode et réglages du poste sont verrouillés).", s.snapshot.log.last().text)
        s.stop(40)
        assertEquals(listOf("stop"), link.cmds())
    }

    @Test
    fun `memoires de la station triees, mise a jour par le message memories`() {
        val (s, _) = session()
        assertEquals(listOf("m2", "m1"), s.snapshot.memories.map { it.id })
        s.onMessage(5, """{"type":"memories","items":[{"id":"m3","name":"X","hz":3700000,"mode":"LSB"}]}""")
        assertEquals(listOf("m3"), s.snapshot.memories.map { it.id })
    }

    @Test
    fun `memoire des bandes enregistree apres 1,5 s sur une frequence`() {
        val (s, _) = session()
        var saved: Map<String, BandSpot>? = null
        s.onBandSpots = { saved = it }
        s.onMessage(2000, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true,"frequency_hz":7100000,"mode":"LSB"}}""")
        assertEquals(BandSpot(7_100_000, "LSB"), saved?.get("40"))
        assertEquals(BandSpot(7_100_000, "LSB"), s.snapshot.bandSpots["40"])
    }
}

class RigSessionMemoryTest {
    @Test
    fun `memoires - creation, modification, suppression, permises meme en emission`() {
        val link = FakeLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone"}""")
        s.onMessage(0, """{"type":"state","ptt":{"state":"TX","owner":"phone"},"rig":{"connected":true}}""")
        s.saveMemory(1, "  FT8 20 m  ", 14_074_000, "PKTUSB", favorite = true)
        s.saveMemory(2, "Balise", 28_200_000, "CW", favorite = false, id = "m1")
        s.deleteMemory(3, "m2")
        assertEquals(listOf("memory_save", "memory_save", "memory_delete"), link.cmds())
        assertTrue(link.sent[0].contains("\"name\":\"FT8 20 m\"") && link.sent[0].contains("\"favorite\":true"))
        assertTrue(link.sent[1].contains("\"memory_id\":\"m1\"") && !link.sent[1].contains("favorite"))
        s.setSquelch(4, 0.3)                                       // réglage du poste : refusé pendant l'émission
        assertEquals(3, link.sent.size)
    }
}

class RigSessionSpectrumTest {
    @Test
    fun `abonnement au spectre - envoye, puis redemande apres une reconnexion`() {
        val link = FakeLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        val hello = """{"type":"hello","protocol":1,"client_id":"phone","spectrum":{"source":"civ_port","level_max":160,"max_fps":25}}"""
        s.onMessage(0, hello)
        s.watchSpectrum(10, true)
        assertEquals(listOf("spectrum_watch"), link.cmds())
        s.onLinkClosed(20, "connection_failed")
        link.sent.clear()
        s.tick(420, true)
        s.answered(500)
        s.onMessage(600, hello)
        assertEquals(listOf("spectrum_watch"), link.cmds())             // la station l'avait oublié
        s.watchSpectrum(700, false)
        assertTrue(link.sent.last().contains("\"on\":false"))
    }

    @Test
    fun `station sans spectre - aucun abonnement envoye`() {
        val link = FakeLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone"}""")
        s.watchSpectrum(10, true)
        assertTrue(link.sent.isEmpty())
    }
}

class RigSessionSpotsTest {
    @Test
    fun `QSY sur un spot - mode adapte a l'emission puis frequence, spots oublies a l'ouverture de la vue`() {
        val link = FakeLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","tx_modes":["PKTUSB"],"spectrum":{"source":"civ_port"},"capabilities":{"modes":["USB","PKTUSB","LSB"]}}""")
        s.onMessage(0, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true,"frequency_hz":7100000,"mode":"LSB"}}""")
        s.onMessage(1, """{"type":"module","module":"cluster","data":{"kind":"spots","op":"snapshot","spots":[{"id":9,"f":14074,"dx":"EA8XYZ","q":"USB"}]}}""")
        assertEquals(listOf("EA8XYZ"), s.snapshot.spots.map { it.dx })
        link.sent.clear()
        s.qsySpot(2, 9)
        assertEquals(listOf("set_mode", "set_frequency"), link.cmds())
        assertTrue(link.sent[0].contains("PKTUSB") && link.sent[1].contains("14074000"))
        s.watchSpectrum(3, true)
        assertTrue(s.snapshot.spots.isEmpty())
    }
}

class RigSessionOffsetTest {
    @Test
    fun `decalage du clarifieur arrondi a 10 Hz, refuse pendant l'emission`() {
        val link = FakeLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone"}""")
        s.onMessage(0, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true}}""")
        s.setOffset(1, "XIT", 247)
        assertTrue(link.sent.last().contains("\"cmd\":\"set_offset\"") && link.sent.last().contains("\"hz\":250"))
        s.onMessage(2, """{"type":"state","ptt":{"state":"TX","owner":"pc"},"rig":{"connected":true}}""")
        link.sent.clear()
        s.setOffset(3, "XIT", 0)
        assertTrue(link.sent.isEmpty())
    }
}

class RigSessionLeaveTest {
    @Test
    fun `STOP avec motif note au journal`() {
        val (s, link) = run {
            val link = FakeLink()
            val s = RigSession(link) { 0L }
            s.begin(0, 30)
            s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone"}""")
            s to link
        }
        s.stop(5, "Application quittée pendant l'émission : retour en réception.")
        assertEquals(listOf("stop"), link.cmds())
        assertEquals("Application quittée pendant l'émission : retour en réception.", s.snapshot.log.last().text)
    }
}
