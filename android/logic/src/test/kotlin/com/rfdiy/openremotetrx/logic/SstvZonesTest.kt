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
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Zones de texte des gabarits SSTV (lot SS5) : mêmes cas que tests/js/sstv_test.js (règles de la page). */
class SstvZonesTest {
    private val messages: JsonObject =
        Json.parseToJsonElement(File(System.getProperty("trx.repo"), "tests/protocol/messages.json").readText()).jsonObject

    private fun zone(json: String, w: Int = 320, h: Int = 256) = SstvZone.of(Json.parseToJsonElement(json).jsonObject, w, h)

    @Test
    fun `champs remplis comme la page`() {
        val v = mapOf("CALL" to "F4ABC", "TO" to "EA1XYZ", "RST" to "595", "DATE" to "2026-12-29")
        assertEquals("de F4ABC pour EA1XYZ 595", SstvZones.fill("de {CALL} pour {TO} {RST}", v))
        assertEquals("F4ABC {NOM}", SstvZones.fill("{CALL}  {LOC} {NOM}", v))
        assertEquals(20, SstvZones.fill("{TO}", mapOf("TO" to "A\u0007" + "B".repeat(40))).length)
        val f = SstvZones.values("F4ABC", " ea1xyz ", "59", 14_230_000L, "Martin M1", "IN88gs", 1_798_560_000_000L)
        assertEquals("EA1XYZ", f["TO"]); assertEquals("14.230", f["FREQ"]); assertTrue(f.getValue("TIME").endsWith("Z"))
        assertEquals("", SstvZones.values("", "", "", null, "", "", 0)["FREQ"])
    }

    @Test
    fun `taille reduite pour tenir et ancrage comme la page`() {
        val measure: (String, Int) -> Float = { t, s -> t.length * s * 0.6f }       // même règle que sstv_test.js
        val z = zone("""{"x":8,"y":8,"w":104,"h":30,"text":"x","size":24}""")!!
        assertEquals(24, SstvZones.fitSize(z, "F4ABC", measure))
        assertEquals(11, SstvZones.fitSize(z, "F4ABC/P EA1XYZ", measure))
        assertEquals(8, SstvZones.fitSize(z, "x".repeat(60), measure))
        assertEquals(12, SstvZones.fitSize(zone("""{"x":0,"y":0,"w":300,"h":12,"text":"A","size":40}""")!!, "A", measure))
        assertEquals(108f to 35f, SstvZones.anchor(zone("""{"x":10,"y":20,"w":100,"h":30,"text":"a","align":"right"}""")!!))
        assertEquals(12f to 35f, SstvZones.anchor(zone("""{"x":10,"y":20,"w":100,"h":30,"text":"a","align":"left"}""")!!))
        assertEquals(60f to 35f, SstvZones.anchor(zone("""{"x":10,"y":20,"w":100,"h":30,"text":"a"}""")!!))
        assertEquals(2f, SstvZones.outlineWidth(8)); assertEquals(4f, SstvZones.outlineWidth(24))
    }

    @Test
    fun `zones relues sans confiance, gabarit du contrat`() {
        assertNull(zone("""{"x":8,"y":8,"w":400,"h":30,"text":"a"}"""))
        assertNull(zone("""{"x":8,"y":250,"w":30,"h":30,"text":"a"}""", 320, 240))
        assertNull(zone("""{"x":8,"y":8,"w":30,"h":30,"text":"  "}"""))
        val z = zone("""{"x":8,"y":8,"w":30,"h":30,"text":"a","color":"rouge","align":"haut","size":200}""")!!
        assertEquals(0xFFFFFFFF.toInt(), z.color); assertEquals("center", z.align); assertEquals(64, z.size)
        assertTrue(z.bold && z.outline)
        val list = messages.getValue("sstv_templates_result").jsonObject.getValue("templates").jsonArray
        val t = SstvTemplate.of(list[0].jsonObject)!!
        assertEquals(listOf("{CALL}", "{TO} {RST} {DATE} {TIME}"), t.zones.map { it.text })
        assertEquals(0xFFFFFFFF.toInt(), t.zones[0].color)
        assertTrue(SstvZones.uses(t.zones, "TO") && !SstvZones.uses(t.zones, "LOC"))
        assertEquals(emptyList(), SstvTemplate.of(list[1].jsonObject)!!.zones)
    }

    @Test
    fun `indicatif et locator de la station lus dans tx`() {
        val c = SstvTxClient()
        c.reset(true)
        c.onStatus(messages.getValue("sstv_tx_status").jsonObject.getValue("tx").jsonObject, "S25")
        val v = c.view()!!
        assertEquals("F4AAA" to "IN88gs", v.callsign to v.locator)
        c.left()
        assertNull(c.view())
    }
}
