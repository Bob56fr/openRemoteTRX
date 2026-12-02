// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertFalse
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject

private class ScanLink : SessionLink {
    val sent = mutableListOf<String>()
    override fun startAttempt() {}
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) {}
    override fun close() {}
    override fun alert(kind: LinkAlert) {}
}

/** Scan de fréquences dans l'application (docs/scan-cahier-des-charges.md, lot SC4) : télécommande seulement. */
class ScanTest {
    private val example: String = run {
        val root = generateSequence(File("").absoluteFile) { it.parentFile }.first { File(it, "tests/protocol").isDirectory }
        Json.parseToJsonElement(File(root, "tests/protocol/messages.json").readText()).jsonObject["scan"].toString()
    }

    private fun session(role: String = "operator", features: String = "\"ptt\",\"scan\"", me: String = "phone"): Pair<RigSession, ScanLink> {
        val link = ScanLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"$me","role":"$role","features":[$features]}""")
        return s to link
    }

    @Test
    fun `bandeau du scan de cet operateur, son coupe pendant la recherche`() {
        val (s, _) = session()
        assertTrue(s.snapshot.scanOffered)
        s.onMessage(1, example)
        val view = assertNotNull(s.snapshot.scan)
        assertTrue(view.active && view.mine && view.mute)
        assertEquals("SCAN 40m · ${Radio.formatIcom(7_122_000)} · recherche", view.banner)
        assertTrue(view.sideband.contains("LSB"))                         // poste en USB sur 40 m
        assertFalse(view.canSkip)
    }

    @Test
    fun `signal entendu - son rendu et bouton passer`() {
        val (s, _) = session()
        s.onMessage(1, example.replace("\"searching\"", "\"listening\""))
        val view = assertNotNull(s.snapshot.scan)
        assertFalse(view.mute)
        assertTrue(view.canSkip)
    }

    @Test
    fun `scan d'un autre operateur - bandeau avec son nom, visiteur sans bouton`() {
        val (s, _) = session(me = "car")
        s.onMessage(1, example)
        val view = assertNotNull(s.snapshot.scan)
        assertFalse(view.mine)
        assertTrue(view.banner.startsWith("SCAN de phone"))
        val (v, _) = session(role = "listener", features = "\"ptt\"")
        v.onMessage(1, example)
        assertFalse(v.snapshot.scanOffered)
        assertNotNull(v.snapshot.scan)                                   // le visiteur voit le bandeau
    }

    @Test
    fun `fin du scan - raison et reglages pas remis`() {
        val (s, _) = session()
        s.onMessage(1, """{"type":"scan","active":false,"owner":null,"phase":"stopped","reason":"ptt","differences":["coupleur relu coupé"]}""")
        val view = assertNotNull(s.snapshot.scan)
        assertFalse(view.active)
        assertTrue(view.ended.startsWith("Scan arrêté : PTT appuyé"))
        assertTrue(view.ended.contains("coupleur relu coupé"))
    }

    @Test
    fun `lancement - commande avec les choix, pas omis pour les memoires`() {
        val (s, link) = session(features = "\"ptt\",\"scan\",\"scan_spectrum\"")
        s.scanStart(1, ScanChoice(source = "range", stepHz = 5000, resume = "stop", hangS = 8.0))
        val cmd = link.sent.last { it.contains("scan_start") }
        assertTrue(cmd.contains("\"source\":\"range\"") && cmd.contains("\"step_hz\":5000") && cmd.contains("\"resume\":\"stop\""))
        s.scanStart(2, ScanChoice(source = "memories", favoritesOnly = true, stepHz = 5000))
        val mem = link.sent.last { it.contains("scan_start") }
        assertTrue(mem.contains("\"favorites_only\":true") && !mem.contains("step_hz"))
        s.scanStop(3)
        assertTrue(link.sent.last().contains("scan_stop"))
    }

    @Test
    fun `scan guide par le waterfall - veille sans QSY, case seulement si la station l'annonce`() {
        val watching = run {
            val root = generateSequence(File("").absoluteFile) { it.parentFile }.first { File(it, "tests/protocol").isDirectory }
            Json.parseToJsonElement(File(root, "tests/protocol/messages.json").readText()).jsonObject["scan_watching"].toString()
        }
        val (s, link) = session(features = "\"ptt\",\"scan\",\"scan_spectrum\"")
        assertTrue(s.snapshot.scanSpectrumOffered)
        s.onMessage(1, watching)
        val view = assertNotNull(s.snapshot.scan)
        assertEquals("watching", view.phase)
        assertFalse(view.mute)                                          // veille : le son n'est pas coupé
        assertTrue(view.banner.contains("bande calme") && view.banner.contains("waterfall : 0 station"))
        s.scanStart(2, ScanChoice(source = "range", spectrum = true))
        assertTrue(link.sent.last { it.contains("scan_start") }.contains("\"spectrum\":true"))
        val (old, oldLink) = session()                                  // station sans scan guidé
        assertFalse(old.snapshot.scanSpectrumOffered)
        old.scanStart(1, ScanChoice(source = "range", spectrum = true))
        assertFalse(oldLink.sent.last { it.contains("scan_start") }.contains("spectrum"))
        assertTrue(oldLink.sent.last { it.contains("scan_start") }.contains("\"source\":\"memories\""))   // sans waterfall : mémoires
    }

    @Test
    fun `scan guide - analyse puis mode reconnu dans le bandeau`() {
        val (s, _) = session()
        s.onMessage(1, example.replace("\"searching\"", "\"identifying\"").replace("\"spectrum\":false", "\"spectrum\":true"))
        assertTrue(assertNotNull(s.snapshot.scan).banner.contains("analyse du signal"))
        s.onMessage(2, example.replace("\"searching\"", "\"listening\"").replace("\"spectrum\":false", "\"spectrum\":true,\"signal_mode\":\"AM\""))
        assertTrue(assertNotNull(s.snapshot.scan).banner.endsWith("· AM"))
    }

    @Test
    fun `cycle guide - acquisition son coupe, presentation son ouvert avec Rester`() {
        val (s, link) = session(features = "\"ptt\",\"scan\",\"scan_spectrum\"")
        s.onMessage(1, example.replace("\"searching\"", "\"acquiring\"").replace("\"spectrum\":false", "\"spectrum\":true,\"acquired_s\":12,\"acquire_s\":20,\"window_index\":0,\"windows\":2"))
        val acq = assertNotNull(s.snapshot.scan)
        assertTrue(acq.mute && acq.banner.contains("acquisition 12/20 s (1/2)"))
        assertFalse(acq.presenting)
        s.onMessage(2, example.replace("\"searching\"", "\"listening\"").replace("\"spectrum\":false", "\"spectrum\":true,\"signal_mode\":\"USB\",\"present_left\":7"))
        val shown = assertNotNull(s.snapshot.scan)
        assertFalse(shown.mute)
        assertTrue(shown.presenting && shown.banner.endsWith("· USB · 7 s"))
        s.scanStart(3, ScanChoice(source = "range", spectrum = true, acquireS = 30, presentS = 15))
        val cmd = link.sent.last { it.contains("scan_start") }
        assertTrue(cmd.contains("\"acquire_s\":30") && cmd.contains("\"present_s\":15"))
    }

    @Test
    fun `sans la fonction ou visiteur - aucune commande, oubli a la deconnexion`() {
        val (old, link) = session(features = "\"ptt\"")
        old.scanStart(1, ScanChoice())
        assertTrue(link.sent.none { it.contains("scan_start") })
        val (s, _) = session()
        s.onMessage(1, example)
        s.disconnect(2)
        assertNull(s.snapshot.scan)
        assertFalse(s.snapshot.scanOffered)
    }

    @Test
    fun `zone DX proposee sur le 27 MHz seulement et envoyee au lancement`() {
        val link = ScanLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"operator","features":["ptt","scan","scan_zone"],
            "scan_zones":[{"id":"dx","range":"CB","range_low_hz":27150000,"range_high_hz":27970000,"low_hz":27400000,"high_hz":27800000}]}""")
        s.onMessage(1, """{"type":"state","rig":{"frequency_hz":14200000}}""")
        assertTrue(s.snapshot.scanZones.isEmpty())                        // 20 m : pas de zone DX
        s.onMessage(2, """{"type":"state","rig":{"frequency_hz":27205000}}""")
        val zone = s.snapshot.scanZones.single()
        assertEquals("dx", zone.id)
        assertTrue(Scan.zoneText(zone).contains("DX") && Scan.zoneText(zone).contains("27"))
        s.scanStart(3, ScanChoice(source = "range", zone = "dx"))
        assertTrue(link.sent.last { it.contains("scan_start") }.contains("\"zone\":\"dx\""))
        val (old, oldLink) = session()                                  // station sans zones : jamais envoyée
        old.onMessage(1, """{"type":"state","rig":{"frequency_hz":27205000}}""")
        assertTrue(old.snapshot.scanZones.isEmpty())
        old.scanStart(2, ScanChoice(source = "range", zone = "dx"))
        assertFalse(oldLink.sent.last { it.contains("scan_start") }.contains("zone"))
    }

    @Test
    fun `stations entendues - lignes, etoiles, anciennes grisees, toucher = QSY`() {
        val heardMsg = run {
            val root = generateSequence(File("").absoluteFile) { it.parentFile }.first { File(it, "tests/protocol").isDirectory }
            Json.parseToJsonElement(File(root, "tests/protocol/messages.json").readText()).jsonObject["scan_watching"].toString()
        }
        val (s, link) = session(features = "\"ptt\",\"scan\",\"scan_spectrum\"")
        s.onMessage(1, heardMsg)
        val rows = assertNotNull(s.snapshot.scan).heard
        assertEquals(2, rows.size)
        assertEquals("${Radio.formatIcom(7_122_000)}  LSB  S7", rows[0].text)
        assertEquals("★★", rows[0].stars)
        assertTrue(rows[0].fresh && !rows[1].fresh && rows[1].stars.isEmpty())
        assertEquals("S9+10", Scan.sLabel(10.0))
        assertEquals("S0", Scan.sLabel(-80.0))
        s.scanQsy(2, rows[0].hz, rows[0].mode)
        assertTrue(link.sent.any { it.contains("set_frequency") && it.contains("7122000") })
    }

    @Test
    fun `liste des stations entendues gardee apres l'arret et effacee au scan suivant`() {
        val heardMsg = run {
            val root = generateSequence(File("").absoluteFile) { it.parentFile }.first { File(it, "tests/protocol").isDirectory }
            Json.parseToJsonElement(File(root, "tests/protocol/messages.json").readText()).jsonObject["scan_watching"].toString()
        }
        val (s, _) = session(features = "\"ptt\",\"scan\",\"scan_spectrum\"")
        s.onMessage(1, heardMsg)
        assertEquals(2, s.snapshot.scanHeard.size)
        assertNotNull(s.snapshot.scanHeardSince)
        s.onMessage(2, """{"type":"scan","active":false,"phase":"stopped","reason":"qsy","heard":[]}""")
        assertEquals(2, s.snapshot.scanHeard.size)                     // arrêt ou QSY : la liste reste
        s.onMessage(3, """{"type":"scan","active":true,"phase":"preparing","heard":[]}""")
        assertTrue(s.snapshot.scanHeard.isEmpty())                       // nouveau scan : effacée
        assertEquals("", Scan.heardAge(null, 0))
        assertTrue(Scan.heardAge(0, 180_000).contains("3"))
        assertEquals(listOf(1_000, 2_000, 3_000), Scan.DWELLS)
        assertEquals(1_000, ScanChoice().dwellMs)
    }

    @Test
    fun `frequences sautees - liste de la station, exclure pendant la presentation, lignes masquees`() {
        val heardMsg = run {
            val root = generateSequence(File("").absoluteFile) { it.parentFile }.first { File(it, "tests/protocol").isDirectory }
            Json.parseToJsonElement(File(root, "tests/protocol/messages.json").readText()).jsonObject["scan_watching"].toString()
        }
        val link = ScanLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"operator","features":["ptt","scan","scan_spectrum","scan_exclude"],
            "scan_excludes":[{"hz":7122300,"mode":"LSB"}]}""")
        assertTrue(s.snapshot.scanExcludeOffered)
        s.onMessage(1, heardMsg)
        assertEquals(listOf(7_160_500L), s.snapshot.scanHeard.map { it.hz })        // 7 122 LSB sautée : masquée
        s.onMessage(2, """{"type":"scan","active":true,"phase":"listening","spectrum":true,"hz":27430000,"signal_mode":"LSB","excludes":[]}""")
        assertTrue(s.snapshot.scanExcludes.isEmpty())                               // liste changée par la station
        val view = assertNotNull(s.snapshot.scan)
        assertEquals(27_430_000L, view.presentHz)
        assertEquals("LSB", view.presentMode)
        s.scanExclude(3, view.presentHz!!, view.presentMode!!, skip = true)
        assertTrue(link.sent.any { it.contains("scan_exclude_add") && it.contains("27430000") && it.contains("LSB") })
        assertTrue(link.sent.last().contains("scan_skip"))
        val (old, oldLink) = session()                                            // station sans la fonction
        old.scanExclude(1, 27_430_000, "LSB")
        assertFalse(oldLink.sent.any { it.contains("scan_exclude") })
    }

    @Test
    fun `modeles de scan - charges, plage et modes envoyes, enregistrer sous et mettre a jour`() {
        val link = ScanLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"operator","features":["ptt","scan","scan_spectrum","scan_template"],
            "scan_templates":[{"name":"CB DX haut","low_hz":27500000,"high_hz":27700000,"modes":["USB","LSB"],"acquire_s":30,"present_s":15,"resume":"resume","silence":true}]}""")
        assertTrue(s.snapshot.scanTemplateOffered)
        val tpl = s.snapshot.scanTemplates.single()
        val c = Scan.fromTemplate(tpl, ScanChoice())
        assertEquals(27_500L, c.lowKhz)
        assertEquals(setOf("USB", "LSB"), c.modes)
        assertEquals("range", c.source)
        s.scanStart(1, c)
        val cmd = link.sent.last { it.contains("scan_start") }
        assertTrue(cmd.contains("\"low_hz\":27500000") && cmd.contains("\"high_hz\":27700000") && cmd.contains("\"modes\":[\"USB\",\"LSB\"]"))
        s.scanStart(2, c.copy(modes = Scan.MODES.toSet(), lowKhz = null, highKhz = null))
        val all = link.sent.last { it.contains("scan_start") }
        assertFalse(all.contains("modes") || all.contains("low_hz"))                // tous les modes, toute la bande
        assertFalse(Scan.rangeOk(c.copy(highKhz = 27_502)))                          // moins de 5 kHz
        s.scanTemplateSave(3, Scan.toTemplate("Copie", c), replace = false)
        assertTrue(link.sent.last().contains("scan_template_save") && link.sent.last().contains("\"replace\":false"))
        s.onMessage(4, """{"type":"scan","active":false,"phase":"stopped","templates":[]}""")
        assertTrue(s.snapshot.scanTemplates.isEmpty())                               // liste changée par la station
        s.scanTemplateDelete(5, "CB DX haut")
        assertTrue(link.sent.last().contains("scan_template_delete"))
    }
}
