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

private class CalLink : SessionLink {
    val sent = mutableListOf<String>()
    override fun startAttempt() {}
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) {}
    override fun close() {}
    override fun alert(kind: LinkAlert) {}
    fun cmds(): List<String> = sent.mapNotNull { Regex("\"cmd\":\"([a-z0-9_]+)\"").find(it)?.groupValues?.get(1) }
    fun idOf(cmd: String): Int = Regex("\"cmd\":\"$cmd\",\"id\":(\\d+)").find(sent.last { it.contains("\"$cmd\"") })!!.groupValues[1].toInt()
}

/** Étalonnage de l'émission numérique dans l'application (lot N2b) : exemples du contrat, autorisation, battements. */
class DigitalCalTest {
    private val messages: JsonObject =
        Json.parseToJsonElement(File(System.getProperty("trx.repo"), "tests/protocol/messages.json").readText()).jsonObject
    private val progress = messages.getValue("digital_calibration").jsonArray.map { it.jsonObject }
    private val helloDigital = messages.getValue("hello_digital_calibration").jsonObject.getValue("digital").toString()

    private fun session(features: String = "\"ft8\",\"digital_calibrate\",\"digital_check\"", listener: Boolean = false): Pair<RigSession, CalLink> {
        val link = CalLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30); s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"${if (listener) "listener" else "operator"}",""" +
            """"version":"0.455.0","features":[$features],"digital":$helloDigital}""")
        s.onMessage(0, """{"type":"state","ptt":{"state":"RX","owner":null},"rig":{"connected":true,"mode":"PKTUSB","frequency_hz":14074000}}""")
        return s to link
    }

    @Test
    fun `exemples du contrat - rampe puis resultat`() {
        val ramp = DigitalCals.progress(progress[0])
        assertEquals("ramp", ramp.state); assertTrue(ramp.running); assertFalse(ramp.finished)
        assertEquals(2, ramp.steps.size); assertEquals(-29.0, ramp.steps[1].dbfs); assertEquals(100.0, ramp.maxPowerW)
        val done = DigitalCals.progress(progress[1])
        assertTrue(done.finished && done.ok)
        assertEquals(-16.0, done.levelDbfs); assertEquals(-13.0, done.kneeDbfs)
        assertEquals(50, done.modLevelPct); assertEquals("USB MOD Level", done.modLevelLabel)
        assertEquals("ok", done.calibration?.state)
        assertTrue("-16" in DigitalCals.stateText(done) && "-13" in DigitalCals.stateText(done))
        assertEquals("", DigitalCals.adviceText(done))
        assertTrue("50" in DigitalCals.powerText(50, 100.0))
    }

    @Test
    fun `etat de hello, avis et raisons`() {
        val st = DigitalCals.state(Json.parseToJsonElement(helloDigital).jsonObject.getValue("calibration").jsonObject)!!
        assertTrue("2026-12-29 10:15" in DigitalCals.statusText(st))
        assertNull(DigitalCals.state(null))
        val high = DigitalCalProgress("done", advice = "mod_level_high", modLevelLabel = "USB MOD Level", modLevelPath = "MENU > SET")
        assertTrue("MENU > SET" in DigitalCals.adviceText(high) && "50" in DigitalCals.adviceText(high))
        for (r in DigitalCals.REASONS) {
            val text = DigitalCals.reasonText(DigitalCalProgress("failed", reason = r, detail = "x"))
            assertFalse(text.startsWith("digitalcal."), r)                         // chaque raison a son texte
        }
    }

    @Test
    fun `autorisation exigee, commande, battements jusqu'a la fin`() {
        val (s, link) = session()
        assertEquals("ok", s.snapshot.digitalCalState?.state)
        s.digitalCalibrate(10)
        assertFalse("digital_calibrate" in link.cmds())                            // pas armé : rien d'envoyé
        s.setArmed(20, true)
        s.digitalCalibrate(30)
        assertEquals("digital_calibrate", link.cmds().last())
        assertTrue(s.snapshot.digitalCal!!.running)
        s.onMessage(40, progress[0].toString())
        for (t in 1_000L..8_000L step 1_000L) s.onMessage(t, progress[0].toString())   // la station parle
        link.sent.clear()
        s.tick(8_100, true)                                                      // délai de grâce passé, toujours en cours
        assertTrue("heartbeat" in link.cmds())
        s.onMessage(8_200, progress[1].toString())
        assertTrue(s.snapshot.digitalCal!!.finished)
        link.sent.clear()
        s.tick(8_700, true)
        assertFalse("heartbeat" in link.cmds())                                  // fini : plus de battements
        s.digitalCalDismiss(20_100)
        assertNull(s.snapshot.digitalCal)
    }

    @Test
    fun `refus de la station montre, visiteur et station ancienne sans bouton`() {
        val (s, link) = session()
        s.setArmed(0, true); s.digitalCalibrate(10)
        s.onMessage(20, """{"type":"result","id":${link.idOf("digital_calibrate")},"ok":false,"reason":"digital_cal_mode","detail":"PKTUSB"}""")
        val p = assertNotNull(s.snapshot.digitalCal)
        assertTrue(p.finished); assertFalse(p.ok)
        val (old, oldLink) = session(features = "\"ft8\"")
        old.setArmed(0, true); old.digitalCalibrate(10)
        assertFalse("digital_calibrate" in oldLink.cmds()); assertNull(old.snapshot.digitalCalState)
        val (v, vLink) = session(listener = true)
        v.setArmed(0, true); v.digitalCalibrate(10)
        assertFalse("digital_calibrate" in vLink.cmds()); assertNull(v.snapshot.digitalCalState)
    }

    @Test
    fun `controle des reglages - accepte, refuse avec les deux valeurs, etat a refaire`() {
        val (s, link) = session()
        s.digitalCheck(10)
        assertEquals("digital_check", link.cmds().last())
        assertTrue(s.snapshot.digitalCheck!!.checking)
        val ok = messages.getValue("digital_check_result").jsonObject.toString().replace("\"id\":221", "\"id\":${link.idOf("digital_check")}")
        s.onMessage(20, ok)
        val c = s.snapshot.digitalCheck!!
        assertTrue(c.ok && !c.checking); assertEquals(-14.0, c.levelDbfs); assertEquals(1, c.warnings.size)
        assertTrue("-14" in DigitalCals.checkText(c))
        val dated = c.copy(atMs = 1_797_590_100_000L)                                              // la réponse se voit
        assertTrue(DigitalCals.checkedAtText(dated).isNotEmpty() && ":" in DigitalCals.checkedAtText(dated))
        assertEquals("", DigitalCals.checkedAtText(DigitalCheckResult(checking = true)))
        s.digitalCheck(30)
        val refused = messages.getValue("digital_check_refused").jsonObject.toString().replace("\"id\":221", "\"id\":${link.idOf("digital_check")}")
        s.onMessage(40, refused)
        val r = s.snapshot.digitalCheck!!
        assertFalse(r.ok); assertEquals("digital_settings_changed", r.reason); assertFalse(r.reportWanted)
        assertEquals("USB MOD Level", r.changed.single().label)
        assertTrue("60 %" in DigitalCals.changedText(r.changed.single()) && "50 %" in DigitalCals.changedText(r.changed.single()))
        assertEquals("recalibrate", s.snapshot.digitalCalState?.state)
        assertTrue(DigitalCals.statusText(s.snapshot.digitalCalState).isNotEmpty())
        val unknown = DigitalCheckResult(reason = "digital_settings_unknown", detail = "USB MOD Level")
        assertTrue(unknown.reportWanted && "USB MOD Level" in DigitalCals.reportDescription(unknown))
        for (reason in listOf("digital_settings_changed", "digital_recalibrate", "digital_uncalibrated", "digital_settings_unknown"))
            assertFalse(DigitalCals.checkText(DigitalCheckResult(reason = reason)).startsWith("digitalcal."), reason)
        assertTrue("1" in DigitalCals.checkText(DigitalCheckResult(ok = true, levelDbfs = -15.0, trimDb = -1.0)))
    }

    @Test
    fun `controle absent d'une station ancienne et pour un visiteur`() {
        val (old, oldLink) = session(features = "\"ft8\",\"digital_calibrate\"")
        old.digitalCheck(10)
        assertFalse("digital_check" in oldLink.cmds())
        val (v, vLink) = session(listener = true)
        v.digitalCheck(10)
        assertFalse("digital_check" in vLink.cmds()); assertNull(v.snapshot.digitalCheck)
    }

    @Test
    fun `USB MOD Level a 50 pour cent - bouton expres, resultat, refus, jamais sans la fonction ni en emission`() {
        val (s, link) = session(features = "\"ft8\",\"digital_calibrate\",\"digital_check\",\"digital_mod_level\"")
        val info = s.snapshot.digitalModLevel!!
        assertTrue(info.writable && s.snapshot.digitalModLevelOffered); assertEquals(50, info.advisedPct)
        assertEquals("USB MOD Level", info.label)
        assertTrue("50" in DigitalCals.modLevelButton(info) && "USB MOD Level" in DigitalCals.modLevelAsk(info))
        // bouton offert seulement si le niveau est en cause (avis ou contrôle)
        assertFalse(DigitalCals.offerModLevel(info, true, s.snapshot.digitalCalState, null, null))
        assertTrue(DigitalCals.offerModLevel(info, true, null, DigitalCalProgress("done", advice = "mod_level_high"), null))
        assertFalse(DigitalCals.offerModLevel(info.copy(writable = false), true, null, DigitalCalProgress("done", advice = "mod_level_high"), null))
        assertFalse(DigitalCals.offerModLevel(info, false, null, DigitalCalProgress("done", advice = "mod_level_low"), null))
        s.digitalModLevelSet(10)
        assertEquals("digital_mod_level_set", link.cmds().last()); assertTrue(s.snapshot.modLevelSet!!.sending)
        s.digitalModLevelSet(11)                                                         // déjà demandé : rien de plus
        assertEquals(1, link.cmds().count { it == "digital_mod_level_set" })
        val done = messages.getValue("digital_mod_level_set_result").jsonObject.toString()
            .replace("\"id\":222", "\"id\":${link.idOf("digital_mod_level_set")}")
        s.onMessage(20, done)
        val r = s.snapshot.modLevelSet!!
        assertTrue(r.ok && r.changed); assertEquals(45, r.beforePct); assertEquals(50, r.afterPct)
        assertEquals("none", s.snapshot.digitalCalState?.state)                         // étalonnage à refaire
        assertEquals("digital_check", link.cmds().last())                               // contrôle refait aussitôt
        assertTrue("45" in DigitalCals.modLevelSetText(r, "USB MOD Level") && "50" in DigitalCals.modLevelSetText(r, "USB MOD Level"))
        assertTrue(r.recalibrate)                                                        // étalonnage effacé : le dire
        assertTrue(Tr.t("digitalcal.mod_set_recal") in DigitalCals.modLevelSetText(r, "USB MOD Level"))
        val kept = r.copy(recalibrate = false)                                           // étalonnage gardé : pas de conseil
        assertFalse(Tr.t("digitalcal.mod_set_recal") in DigitalCals.modLevelSetText(kept, "USB MOD Level"))
        s.digitalModLevelSet(30)
        val refused = messages.getValue("digital_mod_level_set_refused").jsonObject.toString()
            .replace("\"id\":222", "\"id\":${link.idOf("digital_mod_level_set")}")
        s.onMessage(40, refused)
        val no = s.snapshot.modLevelSet!!
        assertFalse(no.ok); assertEquals("digital_mod_level_manual", no.reason)
        assertFalse(DigitalCals.modLevelSetText(no, "USB MOD Level").startsWith("refus."))
        // émission en cours : rien n'est envoyé
        s.onMessage(50, """{"type":"state","ptt":{"state":"TX","owner":"phone"},"rig":{"connected":true,"mode":"PKTUSB","frequency_hz":14074000}}""")
        val before = link.cmds().count { it == "digital_mod_level_set" }
        s.digitalModLevelSet(60)
        assertEquals(before, link.cmds().count { it == "digital_mod_level_set" })
        val (old, oldLink) = session()                                                   // station sans la fonction
        old.digitalModLevelSet(10)
        assertFalse("digital_mod_level_set" in oldLink.cmds()); assertFalse(old.snapshot.digitalModLevelOffered)
        val (v, vLink) = session(features = "\"ft8\",\"digital_mod_level\"", listener = true)
        v.digitalModLevelSet(10)
        assertFalse("digital_mod_level_set" in vLink.cmds()); assertNull(v.snapshot.digitalModLevel)
    }
}
