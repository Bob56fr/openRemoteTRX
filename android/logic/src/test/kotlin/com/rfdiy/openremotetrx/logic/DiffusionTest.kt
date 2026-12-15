// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.DiffusionAnalysis
import com.rfdiy.openremotetrx.protocol.DiffusionCaptureSend
import com.rfdiy.openremotetrx.protocol.DiffusionKept
import com.rfdiy.openremotetrx.protocol.DiffusionStatus
import com.rfdiy.openremotetrx.protocol.DiffusionStop
import com.rfdiy.openremotetrx.protocol.SdrOwnerInfo
import com.rfdiy.openremotetrx.protocol.SdrUseInfo
import com.rfdiy.openremotetrx.protocol.SdrUserInfo
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.jsonArray
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNull
import kotlin.test.assertTrue

private class DifLink : SessionLink {
    val sent = mutableListOf<String>()
    override fun startAttempt() {}
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) {}
    override fun close() {}
    override fun alert(kind: LinkAlert) {}
    fun last(): String = sent.last()
    fun idOfLast(): Int = Regex("\"id\":(\\d+)").find(sent.last())!!.groupValues[1].toInt()
}

class DiffusionTest {
    private val page = File(System.getProperty("trx.repo") ?: "../..",
                            "trxstation/gateway/api/static/diffusion.js").readText()

    /** Textes d'un objet JS « const NOM = { cle: "texte", … }; » de diffusion.js. */
    private fun jsMap(name: String): Map<String, String> {
        val body = Regex("const $name = \\{(.*?)\\};", RegexOption.DOT_MATCHES_ALL).find(page)!!.groupValues[1]
        return Regex("([a-z_]+): \"([^\"]*)\"").findAll(body).associate { it.groupValues[1] to it.groupValues[2] }
    }

    @Test
    fun `memes textes que la page`() {
        PageI18n.assertSameTexts("diffusion.js", "Diffusion.kt", "diffusion.stop_", "diffusion.phase_", "diffusion.silence_",
            "diffusion.warning")
        val metaKeys = Regex("""const META_KEYS = \[(.*?)\];""", RegexOption.DOT_MATCHES_ALL).find(page)!!.groupValues[1]
        assertEquals(Regex(""""(\w+)"""").findAll(metaKeys).map { it.groupValues[1] }.toList(), Diffusions.META.map { it.first })
        for ((key, _) in Diffusions.META) assertTrue("diffusion.meta_$key" in PageI18n.shared, key)   // page : clé construite
    }

    @Test
    fun `indicateur et etat - memes cas que la page`() {
        assertNull(Diffusions.indicator(null))
        assertNull(Diffusions.indicator(DiffusionStatus(active = false)))
        val live = DiffusionStatus(enabled = true, active = true, access = "prive", phase = "en_direct", listeners = 2,
                                   operator = "BOB", remainingS = 2520, silence = "hors_bandes")
        val ind = Diffusions.indicator(live)!!
        assertEquals("DIFFUSION · 🎧 2 · 42 min · 🔇", ind.text)
        assertTrue(ind.live)
        assertTrue(ind.title.contains("Silence pour les auditeurs : réception hors des bandes autorisées"))
        assertFalse(Diffusions.indicator(live.copy(phase = "nouvel_essai"))!!.live)
        assertEquals("DIFFUSION · sans limite", Diffusions.indicator(DiffusionStatus(active = true, phase = "en_direct"))!!.text)
        assertEquals("1 h 05", Diffusions.remaining(3900))
        assertTrue(Diffusions.status(live).contains("voix émise NON diffusée"))
        assertTrue(Diffusions.status(live).contains("SILENCE pour les auditeurs"))
        assertEquals("Diffusion hors service ([diffusion] de station.toml, menu 8.1).", Diffusions.status(DiffusionStatus()))
        assertTrue(Diffusions.status(DiffusionStatus(enabled = true, lastStop = DiffusionStop("overload"))).contains("surchargée"))
        assertEquals("Diffusion indisponible sur cette station.", Diffusions.status(null))
    }

    @Test
    fun `formulaire - prive, 1 h, tout diffuse, voix coupee par defaut, limites`() {
        val (args, err) = Diffusions.startArgs(Diffusions.Form())
        assertNull(err)
        assertEquals("prive", (args!!["access"] as JsonPrimitive).content)
        assertEquals(1, (args["hours"] as JsonPrimitive).content.toInt())
        assertEquals("false", (args["voice"] as JsonPrimitive).content)
        assertEquals(Diffusions.DEFAULT_META, args["meta"]!!.jsonArray.map { (it as JsonPrimitive).content })
        assertEquals(JsonNull, Diffusions.startArgs(Diffusions.Form(hours = null)).first!!["hours"])
        assertTrue(Diffusions.startArgs(Diffusions.Form(hours = 25)).second!!.startsWith("Durée"))
        assertTrue(Diffusions.startArgs(Diffusions.Form(pseudo = "x".repeat(33))).second!!.startsWith("Pseudo"))
        assertTrue(Diffusions.startArgs(Diffusions.Form(message = "a\u0007b")).second!!.contains("invalide"))
        assertEquals("BOB", (Diffusions.startArgs(Diffusions.Form(pseudo = " BOB ")).first!!["pseudo"] as JsonPrimitive).content)
        assertTrue(Diffusions.passwordOk("Abcd23456789")); assertFalse(Diffusions.passwordOk("court"))
    }

    @Test
    fun `diffusion depuis le SDR - memes cas que la page`() {
        val follow = Diffusions.startArgs(Diffusions.Form(source = "sdr")).first!!
        assertEquals("sdr", (follow["source"] as JsonPrimitive).content)
        assertEquals("""{"follow":true}""", follow["sdr"].toString())
        assertNull(follow["voice"])
        val free = Diffusions.startArgs(Diffusions.Form(source = "sdr", follow = false, sdrKHz = "7074,5", sdrMode = "LSB")).first!!
        assertEquals("""{"follow":false,"dfreq_hz":7074500,"center_hz":${7074500 + Diffusions.FOLLOW_OFFSET_HZ},"mode":"LSB"}""",
                     free["sdr"].toString())
        assertEquals("Fréquence du SDR : de 1 à 2 000 000 kHz.",
                     Diffusions.startArgs(Diffusions.Form(source = "sdr", follow = false, sdrKHz = "x")).second)
        assertEquals("Fréquence du SDR : de 1 à 2 000 000 kHz.",
                     Diffusions.startArgs(Diffusions.Form(source = "sdr", follow = false, sdrKHz = "3000000")).second)
        assertNull(Diffusions.startArgs(Diffusions.Form()).first!!["source"])
        val owner = DiffusionStatus(enabled = true, active = true, source = "sdr",
                                    sdrUse = SdrUseInfo(false, SdrOwnerInfo("BOB", "diffusion", 1L, true)))
        assertEquals("SDR pris par BOB pour la diffusion (suit le TRX).", Diffusions.sdrUse(owner))
        assertTrue(Diffusions.status(owner).contains("source : SDR"))
        assertFalse(Diffusions.status(owner).contains("hors des bandes"))
        val users = DiffusionStatus(sdrUse = SdrUseInfo(false, null, listOf(SdrUserInfo("ANNE", "listen"), SdrUserInfo("BOB", "view"))))
        assertEquals("SDR utilisé par : ANNE (écoute), BOB (rubrique SDR). Il doit être libre pour diffuser depuis le SDR.",
                     Diffusions.sdrUse(users))
        assertEquals("SDR libre.", Diffusions.sdrUse(DiffusionStatus(sdrUse = SdrUseInfo())))
        assertEquals("", Diffusions.sdrUse(DiffusionStatus()))
        val js = Regex("""const SDR_MODES = \[(.*?)\];""").find(page)!!.groupValues[1]
        assertEquals(Regex(""""(\w+)"""").findAll(js).map { it.groupValues[1] }.toList(), Diffusions.SDR_MODES)
        assertTrue(page.contains("FOLLOW_OFFSET_HZ = ${Diffusions.FOLLOW_OFFSET_HZ};"))
    }

    @Test
    fun `session - diffusion depuis le SDR offerte, refus avec qui utilise le SDR`() {
        val (s, link) = session("\"ptt\",\"diffusion\",\"diffusion_sdr\"")
        s.onMessage(1, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true},"diffusion":{"enabled":true,"active":false,"sdr_use":{"free":false,"owner":null,"users":[{"who":"ANNE","what":"listen"}]}}}""")
        val d = s.snapshot.diffusion!!
        assertTrue(d.sdrOffered)
        assertEquals("ANNE", d.status!!.sdrUse!!.users[0].who)
        s.diffusionStart(2, Diffusions.Form(source = "sdr"))
        assertTrue(link.last().contains("\"source\":\"sdr\""))
        s.onMessage(3, """{"type":"result","id":${link.idOfLast()},"ok":false,"reason":"diffusion_sdr_busy","who":"ANNE","what":"listen","ort":"ORT-6109"}""")
        assertTrue(s.snapshot.diffusion!!.notice.contains("(utilisé par ANNE)"))
        val (plain, _) = session("\"ptt\",\"diffusion\"")
        plain.onMessage(1, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true},"diffusion":{"enabled":true}}""")
        assertFalse(plain.snapshot.diffusion!!.sdrOffered)
    }

    @Test
    fun `analyse du signal - memes textes et memes cas que la page`() {
        PageI18n.assertSameTexts("diffusion.js", "Diffusion.kt", "diffusion.analysis_", "diffusion.capture_send",
            "diffusion.capture_sent", "diffusion.kept_")
        val js = Regex("""const ANALYSIS_STATES = \[(.*?)\];""").find(page)!!.groupValues[1]
        for (st in Regex(""""(\w+)"""").findAll(js).map { it.groupValues[1] }) {
            assertTrue("diffusion.analysis_state_$st" in PageI18n.shared, st)
        }
        assertEquals("", Diffusions.analysisText(null))
        val a = DiffusionAnalysis(state = "ok", verdicts = mapOf("uit" to "hors", "iaru" to "voisin", "audio" to "dans"),
                                  page = "https://serveur.example/analyse/essai",
                                  capture = DiffusionCaptureSend(state = "envoi", pct = 40),
                                  kept = DiffusionKept(state = "ok", n = 2, total = 3))
        val txt = Diffusions.analysisText(a)
        assertTrue(txt.startsWith(" Analyse du signal : "), txt)
        assertTrue(txt.contains("envoi à la page d'analyse : 40 %"), txt)
        assertTrue(txt.contains("Captures sauvegardées sur la page d'analyse : 2 / 3"), txt)
        assertTrue(Diffusions.analysisText(a.copy(state = null)).contains("en attente des premières mesures"))
        assertTrue(Diffusions.analysisText(a.copy(kept = DiffusionKept(state = "indisponible"))).contains("ne garde pas encore"))
        val live = DiffusionStatus(enabled = true, active = true, source = "sdr", analysis = a)
        assertTrue(Diffusions.status(live).endsWith(txt))
        assertEquals("https://serveur.example/analyse/essai", Diffusions.analysisPage(live))
        assertNull(Diffusions.analysisPage(live.copy(active = false)))
        assertNull(Diffusions.analysisPage(live.copy(analysis = a.copy(page = "javascript:alert(1)"))))
        val args = Diffusions.startArgs(Diffusions.Form(source = "sdr", analysis = true)).first!!
        assertEquals(JsonPrimitive(true), args["analysis"])
        assertNull(Diffusions.startArgs(Diffusions.Form(analysis = true)).first!!["analysis"])   // pas depuis le TRX
    }

    @Test
    fun `session - analyse offerte seulement avec la diffusion depuis le SDR`() {
        val (s, _) = session("\"ptt\",\"diffusion\",\"diffusion_sdr\",\"analysis\"")
        s.onMessage(1, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true},"diffusion":{"enabled":true,"active":true,"source":"sdr","analysis":{"mode":"B","masks":["uit"],"state":"ok","cause":null,"verdicts":{"uit":"hors"},"sent":4,"refused":false,"page":"https://serveur.example/analyse/essai","kept":{"state":"ok","n":1,"total":1}}}}""")
        val d = s.snapshot.diffusion!!
        assertTrue(d.analysisOffered)
        assertEquals("https://serveur.example/analyse/essai", Diffusions.analysisPage(d.status))
        assertEquals(1, d.status!!.analysis!!.kept!!.n)
        val (plain, _) = session("\"ptt\",\"diffusion\",\"analysis\"")
        plain.onMessage(1, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true},"diffusion":{"enabled":true}}""")
        assertFalse(plain.snapshot.diffusion!!.analysisOffered)
    }

    private fun session(features: String, role: String = "operator"): Pair<RigSession, DifLink> {
        val link = DifLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"$role","features":[$features]}""")
        return s to link
    }

    @Test
    fun `session - etat, avertissement au premier lancement, arret, mot de passe`() {
        val (s, link) = session("\"ptt\",\"diffusion\"")
        s.onMessage(1, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true},"diffusion":{"enabled":true,"active":false,"listener_user":"auditeur","listen_page":"https://d.example.org/ecoute/b"}}""")
        val d = s.snapshot.diffusion!!
        assertEquals("auditeur", d.user)
        assertEquals("https://d.example.org/ecoute/b", d.status!!.listenPage)
        s.diffusionStart(2, Diffusions.startArgs(Diffusions.Form()).first!!)
        assertTrue(link.last().contains("\"cmd\":\"diffusion\"") && link.last().contains("\"action\":\"start\""))
        s.onMessage(3, """{"type":"result","id":${link.idOfLast()},"ok":false,"reason":"diffusion_confirm_required","ort":"ORT-6109"}""")
        assertTrue(s.snapshot.diffusion!!.confirm)                      // la fenêtre pose la question, aucun refus affiché
        assertEquals("", s.snapshot.diffusion!!.notice)
        s.diffusionConfirm(4, true)
        assertTrue(link.last().contains("\"confirm\":true"))
        assertFalse(s.snapshot.diffusion!!.confirm)
        s.onMessage(5, """{"type":"result","id":${link.idOfLast()},"ok":true}""")
        assertEquals("Diffusion lancée.", s.snapshot.diffusion!!.notice)
        s.diffusionReveal(6)
        s.onMessage(7, """{"type":"result","id":${link.idOfLast()},"ok":true,"action":"reveal","data":{"listener_user":"auditeur","listener_password":"Abcdef234567"}}""")
        assertEquals("Abcdef234567", s.snapshot.diffusion!!.password)
        s.diffusionForget(8)                                             // fenêtre fermée : mot de passe oublié
        assertNull(s.snapshot.diffusion!!.password)
        s.diffusionStop(9)
        s.onMessage(10, """{"type":"result","id":${link.idOfLast()},"ok":false,"reason":"diffusion_busy","ort":"ORT-6109"}""")
        assertTrue(s.snapshot.diffusion!!.noticeBad)
        assertTrue(s.snapshot.diffusion!!.notice.contains("ORT-6109"))
        s.diffusionStart(11, Diffusions.startArgs(Diffusions.Form()).first!!)
        s.onMessage(12, """{"type":"result","id":${link.idOfLast()},"ok":false,"reason":"diffusion_confirm_required"}""")
        val sentBefore = link.sent.size
        s.diffusionConfirm(13, false)                                    // « Annuler » : rien n'est lancé
        assertEquals(sentBefore, link.sent.size)
        assertEquals("Diffusion non lancée.", s.snapshot.diffusion!!.notice)
    }

    @Test
    fun `station sans diffusion ou visiteur - rien`() {
        val (s, link) = session("\"ptt\"")
        assertNull(s.snapshot.diffusion)
        s.diffusionStart(1, Diffusions.startArgs(Diffusions.Form()).first!!); s.diffusionStop(1); s.diffusionReveal(1)
        assertTrue(link.sent.none { it.contains("\"diffusion\"") })
        val (v, vlink) = session("\"ptt\",\"diffusion\"", role = "listener")
        v.onMessage(1, """{"type":"state","ptt":{"state":"RX"},"rig":{"connected":true},"diffusion":{"enabled":true}}""")
        assertNull(v.snapshot.diffusion)
        v.diffusionStop(2)
        assertTrue(vlink.sent.none { it.contains("\"cmd\":\"diffusion\"") })
    }
}
