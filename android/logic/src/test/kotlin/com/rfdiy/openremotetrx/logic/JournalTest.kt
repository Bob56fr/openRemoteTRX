// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.Command
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonArray
import kotlinx.serialization.json.JsonElement
import kotlinx.serialization.json.JsonNull
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.booleanOrNull
import kotlinx.serialization.json.contentOrNull
import kotlinx.serialization.json.intOrNull
import kotlinx.serialization.json.jsonArray
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import kotlinx.serialization.json.long
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Journal de trafic (lot J2) : mêmes calculs que la station (tests/protocol/journal_vectors.json) et client de session. */
class JournalTest {
    private val v: JsonObject =
        Json.parseToJsonElement(File(System.getProperty("trx.repo"), "tests/protocol/journal_vectors.json").readText()).jsonObject

    private fun JsonElement?.s(): String? = (this as? JsonPrimitive)?.contentOrNull
    private fun JsonElement?.i(): Int? = (this as? JsonPrimitive)?.intOrNull

    @Test
    fun `locators, distance et azimut comme la station`() {
        val loc = v.getValue("locators").jsonObject
        val from = loc.getValue("depuis").jsonPrimitive.content
        for (c in loc.getValue("cas").jsonArray.map { it.jsonObject }) {
            val g = c.getValue("locator").jsonPrimitive.content
            assertEquals(c.getValue("normalise").jsonPrimitive.content, Journals.normalizeLocator(g), g)
            assertEquals(c["distance_km"].i(), Journals.distanceKm(from, g), g)
            assertEquals(c["azimut"].i(), Journals.azimuthDeg(from, g), g)
        }
    }

    @Test
    fun `activite d'une frequence comme la station`() {
        for (c in v.getValue("frequences").jsonArray.map { it.jsonObject }) {
            val hz = c.getValue("freq_hz").jsonPrimitive.long
            assertEquals(c.getValue("activite").jsonPrimitive.content, Journals.activityOf(hz), hz.toString())
        }
    }

    @Test
    fun `modes ADIF et reports par defaut comme la station`() {
        for (c in v.getValue("modes").jsonArray.map { it.jsonObject }) {
            val got = Journals.adifMode(c.getValue("mode_poste").jsonPrimitive.content, c["decode"].s())
            val want = (c["adif"] as? JsonArray)?.let { it[0].s()!! to it[1].s() }
            assertEquals(want, got, c.toString())
            assertEquals(c["report"].s(), Journals.defaultRst(got?.first), c.toString())
        }
    }

    @Test
    fun `indicatifs RA et CB comme la station`() {
        for (c in v.getValue("indicatifs").jsonArray.map { it.jsonObject }) {
            val text = c.getValue("saisie").jsonPrimitive.content
            val act = c.getValue("activite").jsonPrimitive.content
            val got = Journals.normalizeCall(text, act)
            assertEquals(c["enregistre"].s(), got, text)
            if (got != null) {
                assertEquals(c["base"].s(), Journals.baseCall(got, act), text)
                (c["forme_ra"] as? JsonPrimitive)?.booleanOrNull?.let { assertEquals(it, Journals.raLooksValid(got), text) }
            }
        }
    }

    @Test
    fun `reports moins et plus`() {
        assertEquals("58", Journals.rstStep("59", "SSB", -1))
        assertEquals("59", Journals.rstStep("59", "SSB", 1))
        assertEquals("579", Journals.rstStep("599", "CW", -2))
        assertEquals("51", Journals.rstStep("51", "FM", -1))
        assertEquals("-13", Journals.rstStep("-12", "FT8", -1))
        assertEquals("+1", Journals.rstStep("0", "FT8", 1))
        assertEquals("59", Journals.rstStep("", "AM", 0))
        assertEquals("14.195", Journals.mhz(14_195_000))
        assertEquals("14.1955", Journals.mhz(14_195_500))
        assertEquals("7.100", Journals.mhz(7_100_000))
    }

    @Test
    fun `champs de la fiche, vides effaces`() {
        val f = Journals.formFields(mapOf("call" to "EA8XYZ", "name" to " ", "gridsquare" to "il18", "rx_pwr_w" to "100,5",
                                          "AMP_W" to "500", "ANTENNA" to ""))
        assertEquals("EA8XYZ", f["call"].s())
        assertEquals(JsonNull, f["name"])
        assertEquals("IL18", f["gridsquare"].s())
        assertEquals("100.5", f["rx_pwr_w"].s())
        assertEquals(JsonObject(mapOf("AMP_W" to JsonPrimitive("500"))), f["app"])
        assertNull(f["qth"])
    }

    private fun qso(id: String, call: String?) = JsonObject(mapOf(
        "id" to JsonPrimitive(id), "status" to JsonPrimitive("draft"), "origin" to JsonPrimitive("probable"),
        "call" to (call?.let { JsonPrimitive(it) } ?: JsonNull), "time_on_ms" to JsonPrimitive(1_788_000_000_000),
        "freq_hz" to JsonPrimitive(14_195_000), "mode" to JsonPrimitive("SSB"), "submode" to JsonPrimitive("USB"),
        "revision" to JsonPrimitive(2), "name" to JsonPrimitive("Juan"), "app" to JsonObject(mapOf("AMP_W" to JsonPrimitive("500"))),
    ))

    @Test
    fun `client du journal, info puis listes, brouillons pousses, validation`() {
        val sent = mutableListOf<Pair<String, String>>()
        val send: (Command, String) -> Unit = { c, t -> sent += (c as Command.Journal).action to t }
        val client = JournalClient()
        client.reset(false, send)
        assertNull(client.view())
        assertTrue(sent.isEmpty())
        client.reset(true, send)
        assertEquals(listOf("info" to "info"), sent)
        val info = JsonObject(mapOf("enabled" to JsonPrimitive(true), "activities" to JsonArray(listOf(JsonPrimitive("ra"), JsonPrimitive("cb"))),
                                    "activity" to JsonPrimitive("cb"), "locator" to JsonPrimitive("IN87kq")))
        client.onResult("info", true, info, { "" }, send)
        assertEquals(listOf("list" to "drafts:ra", "list" to "drafts:cb", "list" to "recent"), sent.drop(1))
        assertEquals("cb", client.view()!!.activity)
        client.onModule(JsonObject(mapOf("kind" to JsonPrimitive("journal"), "activity" to JsonPrimitive("ra"),
                                         "drafts" to JsonArray(listOf(qso("a".repeat(32), null))))), send)
        val view = client.view()!!
        assertEquals(1, view.drafts.size)
        val q = view.drafts[0]
        assertEquals("ra", q.activity); assertNull(q.call); assertEquals("Juan", q.text("name")); assertEquals("500", q.app("AMP_W"))
        client.onResult("open", true, JsonObject(mapOf("qso" to qso("b".repeat(32), "EA8XYZ"))), { "" }, send)
        assertNotNull(client.view()!!.editing)
        client.onResult("validate", true, JsonObject(mapOf("qso" to qso("b".repeat(32), "EA8XYZ"))), { "" }, send)
        assertNull(client.view()!!.editing)
        assertEquals(1, client.view()!!.saved)
        client.onResult("save", false, null, { "refus" }, send)
        assertEquals("refus", client.view()!!.notice)
        assertTrue(client.view()!!.noticeBad)
        client.onResult("suggest:F4AB", false, null, { "refus" }, send)        // station 0.356.0 : ignoré
        assertEquals("refus", client.view()!!.notice)
        client.onResult("suggest:F4AB", true, JsonObject(mapOf("calls" to JsonArray(listOf(JsonPrimitive("F4ABC"))),
                                                               "country" to JsonPrimitive("France"))), { "" }, send)
        assertEquals(JournalSuggest("F4AB", listOf("F4ABC"), "France"), client.view()!!.suggest)
        val card = JsonObject(mapOf("call" to JsonPrimitive("EA8XYZ/P"), "call_key" to JsonPrimitive("EA8XYZ"),
                                    "found" to JsonPrimitive(false), "pending" to JsonPrimitive(true),
                                    "fields" to JsonObject(emptyMap()), "sources" to JsonObject(emptyMap()),
                                    "problems" to JsonArray(emptyList())))
        client.onResult("lookup:EA8XYZ/P", true, card, { "" }, send)
        assertTrue(client.view()!!.card!!.pending)
        client.onModule(JsonObject(mapOf("kind" to JsonPrimitive("lookup"), "card" to JsonObject(card + mapOf(
            "found" to JsonPrimitive(true), "pending" to JsonPrimitive(false),
            "fields" to JsonObject(mapOf("name" to JsonPrimitive("Juan"), "email" to JsonPrimitive("x"))),
            "sources" to JsonObject(mapOf("name" to JsonPrimitive("hamqth"))),
            "problems" to JsonArray(listOf(JsonObject(mapOf("source" to JsonPrimitive("qrz"), "kind" to JsonPrimitive("auth"))))))))), send)
        val c = client.view()!!.card!!
        assertEquals(mapOf("name" to "Juan"), c.fields)
        assertEquals(listOf("qrz" to "auth"), c.problems)
        assertTrue(!c.pending && c.found)
        assertEquals("15:30", JournalCard.localTime("5.5", 1_788_000_000_000 - 1_788_000_000_000 % 86_400_000 + 10 * 3_600_000))
        assertNull(JournalCard.localTime("abc", 0))
        client.onResult("history:EA8XYZ", true, JsonObject(mapOf("count" to JsonPrimitive(3), "note" to JsonPrimitive("Juan"))), { "" }, send)
        assertEquals(3, client.view()!!.history!!.count)
    }
}
