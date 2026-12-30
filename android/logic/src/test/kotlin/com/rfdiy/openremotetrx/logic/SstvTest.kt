// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.Command
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.buildJsonObject
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.put
import java.io.File
import java.util.Base64
import kotlin.test.Test
import kotlin.test.assertContentEquals
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Réception SSTV de l'application (lot SS1c) : exemples du contrat (tests/protocol/messages.json), comme la page. */
class SstvTest {
    private val messages: JsonObject =
        Json.parseToJsonElement(File(System.getProperty("trx.repo"), "tests/protocol/messages.json").readText()).jsonObject
    private val gallery = messages.getValue("sstv_gallery_result").jsonObject
    private val first = SstvImage.of(gallery.getValue("images").jsonArray[0].jsonObject)!!

    private class Sent {
        val list = mutableListOf<Pair<Command.Sstv, String>>()
        val send: (Command, String) -> Unit = { c, t -> list.add((c as Command.Sstv) to t) }
    }

    private fun result(vararg fields: Pair<String, Any?>): JsonObject = buildJsonObject {
        for ((k, v) in fields) when (v) {
            is Int -> put(k, v)
            is Boolean -> put(k, v)
            is String -> put(k, v)
        }
    }

    @Test
    fun `image de la galerie lue, nom de fichier et texte comme la page`() {
        assertEquals("martin1", first.mode); assertEquals(14_230_000L, first.freqHz); assertEquals(320, first.width)
        val u = Sstvs.utc(first.utcMs)
        assertEquals("${u.date}_${u.compact}_14230kHz_martin1.png", Sstvs.fileName(first))
        assertTrue(Sstvs.fileName(first.copy(source = "sdr")).endsWith("_martin1_SDR.png"))
        assertTrue(!Sstvs.fileName(first.copy(mode = "../x")).contains("/"))
        val line = Sstvs.entryText(first)
        assertTrue("UTC" in line && "14,230 MHz" in line && "Martin M1" in line, line)
        assertTrue("50 %" in Sstvs.entryText(first.copy(status = "incomplete", lines = 128)))
        assertNull(SstvImage.of(buildJsonObject { put("id", "../index.json") }))
        assertEquals("Robot 36 : image jetée (le poste a émis pendant l'image).", Sstvs.endText("discarded", "Robot 36", "emission"))
    }

    @Test
    fun `lignes RGB vers ARGB, message incoherent refuse`() {
        val rgb = Base64.getEncoder().encodeToString(byteArrayOf(1, 2, 3, -1, 0, 0))
        assertContentEquals(intArrayOf(0xFF010203.toInt(), 0xFFFF0000.toInt()), Sstvs.rowsArgb(rgb, 2, 1))
        assertNull(Sstvs.rowsArgb(rgb, 3, 1))
        assertNull(Sstvs.rowsArgb("@@", 2, 1))
        assertNull(Sstvs.rowsArgb(rgb, 2000, 1))
    }

    @Test
    fun `connexion, onglet, apercu, fin d'image puis Photos`() {
        val c = SstvClient(); val s = Sent()
        val saved = mutableListOf<Pair<String, ByteArray>>()
        c.wantSave = { it.status == "complete" }
        c.onSave = { e, png -> saved.add(e.id to png) }
        c.reset(true, s.send)
        assertEquals(listOf("gallery"), s.list.map { it.second })              // galerie relue à la connexion
        c.setView(true, s.send)
        assertEquals("set", s.list.last().first.action)
        c.onResult("set", true, messages.getValue("sstv_set_result").jsonObject, { "" }, s.send)
        assertTrue(c.view()!!.viewing)
        val rx = messages.getValue("sstv_rx").jsonArray.map { it.jsonObject }
        c.onRx(rx[0], s.send)
        val live = assertNotNull(c.view()!!.live)
        assertEquals(320 to 256, live.width to live.height)
        val red = Base64.getEncoder().encodeToString(ByteArray(320 * 3) { if (it % 3 == 0) -1 else 0 })
        c.onRx(JsonObject(rx[1] + ("rgb" to JsonPrimitive(red))), s.send)
        assertEquals(0xFFFF0000.toInt(), c.view()!!.live!!.pixels[12 * 320])
        assertEquals(13, c.view()!!.live!!.lines)
        c.onRx(rx[4], s.send)                                                   // lot SS6 : canal du SDR hors de sa bande
        assertEquals(listOf(SstvWait("sdr", "hors_plage", 14_230_000L)), c.view()!!.waiting)
        assertEquals("SDR : 14,230 MHz hors de la bande reçue par le SDR (déplacer le centre du SDR)", Sstvs.waitText(c.view()!!.waiting[0]))
        assertEquals("poste : pas encore disponible sur la station", Sstvs.waitText(SstvWait("rig", "", null)))
        assertEquals("SDR : récepteur arrêté ou injoignable", Sstvs.waitText(SstvWait("sdr", "source_absente", null)))
        assertEquals("SDR : SDR réservé par une analyse, une diffusion ou un étalonnage, reprise ensuite",
            Sstvs.waitText(SstvWait("sdr", "source_reservee", null)))   // lot MC2d
        assertEquals("SDR sur 14,230 MHz", Sstvs.activeText(SstvWait("sdr", "", 14_230_000)))   // étape 628
        assertEquals("poste, sur sa fréquence", Sstvs.activeText(SstvWait("rig", "", null)))
        s.list.clear()
        c.onRx(rx[2], s.send)                                                   // fin : galerie relue
        assertNull(c.view()!!.live)
        assertEquals("Martin M1 : image complète, rangée dans la galerie.", c.view()!!.lastEnd)
        assertEquals("gallery", s.list.single().first.action)
        c.onResult("gallery", true, gallery, { "" }, s.send)                     // image complète manquante : téléchargée
        assertEquals("image:0", s.list.last().second)
        val png = ByteArray(50_000) { it.toByte() }
        val b64 = Base64.getEncoder()
        c.onResult("image:0", true, result("parts" to 2, "data" to b64.encodeToString(png.copyOfRange(0, 36_000))), { "" }, s.send)
        assertEquals("image:1", s.list.last().second)
        c.onResult("image:1", true, result("parts" to 2, "data" to b64.encodeToString(png.copyOfRange(36_000, 50_000))), { "" }, s.send)
        assertEquals(first.id, saved.single().first)
        assertContentEquals(png, saved.single().second)
        c.onResult("gallery", true, gallery, { "" }, s.send)                     // déjà demandée : pas deux fois
        assertEquals(1, s.list.count { it.second == "image:0" })
    }

    @Test
    fun `Voir passe avant les images pour Photos, une demande sans reponse ne bloque plus la file`() {
        val c = SstvClient(); val s = Sent()
        c.wantSave = { it.status == "complete" }
        c.reset(true, s.send)
        c.onResult("gallery", true, gallery, { "" }, s.send)                     // image pour Photos en cours
        assertEquals("image:0", s.list.last().second)
        val other = first.copy(id = "20261218-111111-robot36")
        val third = first.copy(id = "20261218-121212-robot36")
        c.save(third, s.send)                                                   // en file derrière
        c.open(other, s.send)                                                   // « Voir » : en tête de file
        s.list.clear()
        c.onTimeout("image:0", s.send)                                          // réponse perdue : file débloquée
        assertEquals("image:0", s.list.single().second)
        assertEquals(other.id, (s.list.single().first.args!!["image"] as JsonPrimitive).content)
        assertTrue(c.view()!!.noticeBad)
        assertEquals("La station n'a pas répondu à la demande d'image : touche de nouveau « Voir ».", c.view()!!.notice)
        val png = ByteArray(10) { it.toByte() }
        c.onResult("image:0", true, result("parts" to 1, "data" to Base64.getEncoder().encodeToString(png)), { "" }, s.send)
        assertEquals(other.id, c.view()!!.shown!!.first.id)
        assertEquals(third.id, (s.list.last().first.args!!["image"] as JsonPrimitive).content)   // puis l'image pour Photos
        s.list.clear()
        c.onResult("gallery", true, gallery, { "" }, s.send)                     // l'image perdue sera redemandée
        c.onTimeout("image:0", s.send)
        assertTrue(s.list.any { (it.first.args!!["image"] as? JsonPrimitive)?.content == first.id })
    }

    @Test
    fun `onglet quitte puis reconnexion, visiteur ou station sans SSTV`() {
        val c = SstvClient(); val s = Sent()
        c.reset(true, s.send)
        c.setView(true, s.send); c.setView(false, s.send)
        assertEquals(listOf(true, false), s.list.filter { it.second == "set" }.map { (it.first.args!!["on"] as JsonPrimitive).content.toBoolean() })
        c.setView(true, s.send); s.list.clear()
        c.reset(true, s.send)                                                   // nouvelle connexion : mode redemandé
        assertEquals(listOf("gallery", "set"), s.list.map { it.second })
        c.reset(false, s.send)
        assertNull(c.view())
    }

    @Test
    fun `gabarits lus puis telecharges par morceaux, cache de huit, rien sans la fonction`() {
        val c = SstvClient(); val s = Sent()
        c.reset(true, s.send)
        c.loadTemplates(s.send)
        assertTrue(s.list.none { it.second == "templates" })                    // station sans sstv_templates : rien
        c.setTemplatesOffered(true)
        c.loadTemplates(s.send)
        assertEquals("templates", s.list.last().second)
        c.onResult("templates", true, messages.getValue("sstv_templates_result").jsonObject, { "" }, s.send)
        val t = c.view()!!.templates.first()
        assertEquals("3f2a9c01b7de" to (320 to 256), t.id to (t.width to t.height))
        assertNull(SstvTemplate.of(buildJsonObject { put("id", "../x"); put("width", 320); put("height", 256) }))
        val b64 = Base64.getEncoder()
        val png = ByteArray(50_000) { (it % 251).toByte() }
        c.fetchTemplate(t, s.send)
        assertEquals("template:0", s.list.last().second)
        c.fetchTemplate(t, s.send)                                               // déjà en cours : pas deux fois
        assertEquals(1, s.list.count { it.second == "template:0" })
        c.onResult("template:0", true, result("parts" to 2, "data" to b64.encodeToString(png.copyOfRange(0, 36_000))), { "" }, s.send)
        assertEquals("template:1", s.list.last().second)
        assertEquals(1, (s.list.last().first.args!!["part"] as JsonPrimitive).content.toInt())
        c.onResult("template:1", true, result("parts" to 2, "data" to b64.encodeToString(png.copyOfRange(36_000, 50_000))), { "" }, s.send)
        assertContentEquals(png, c.view()!!.templatePngs[t.id])
        val n = s.list.size
        c.fetchTemplate(t, s.send)                                               // en cache : rien
        assertEquals(n, s.list.size)
        for (i in 0 until 9) {                                                    // cache limité à huit gabarits
            val o = t.copy(id = "%012x".format(i + 1))
            c.fetchTemplate(o, s.send)
            c.onResult("template:0", true, result("parts" to 1, "data" to b64.encodeToString(byteArrayOf(i.toByte()))), { "" }, s.send)
        }
        assertEquals(8, c.view()!!.templatePngs.size)
        assertTrue(t.id !in c.view()!!.templatePngs)
        c.fetchTemplate(t, s.send)
        c.onResult("template:0", false, result("reason" to "sstv_template"), { "" }, s.send)   // supprimé entre-temps
        assertTrue(c.view()!!.noticeBad)
        assertEquals("templates", s.list.last().second)                          // liste relue
        c.reset(false, s.send)
        assertNull(c.view())
    }
}
