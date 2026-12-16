// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.jsonObject
import java.time.ZoneOffset
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

private class ArLink : SessionLink {
    val sent = mutableListOf<String>()
    override fun startAttempt() {}
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) {}
    override fun close() {}
    override fun alert(kind: LinkAlert) {}
    fun lastId(): String = Json.parseToJsonElement(sent.last { it.contains("\"cmd\":\"friends\"") }).jsonObject["id"].toString()
    fun views() = sent.count { it.contains("\"cmd\":\"friends\"") && it.contains("\"action\":\"view\"") }
}

/** Alerte « un ami arrive » (étape 554) : arrivée seulement, groupes suivis, une fois par heure et par ami. */
class FriendsArrivalsTest {
    private val utc = ZoneOffset.UTC

    /** Vue de la station : `members` = (groupe, id, pseudo, code). */
    private fun view(vararg members: List<String>, station: String = "me", groups: List<String> = listOf("g1", "g2")): JsonObject {
        val gs = groups.joinToString(",") { g ->
            val ms = members.filter { it[0] == g }.joinToString(",") { (_, id, pseudo, code) ->
                """{"id":"$id","pseudo":"$pseudo","code":"$code","age":${if (code == "O") 999 else 10},"lv":"f","f":14200000,"m":"USB"}"""
            }
            """{"g":"$g","name":"Groupe $g","role":"m","status":"member","members":[$ms]}"""
        }
        return Json.parseToJsonElement("""{"station":"$station","pseudo":"F4ME","groups":[$gs]}""").jsonObject
    }

    @Test
    fun `premiere vue = reference, puis arrivee seulement, groupe suivi seulement, jamais soi-meme`() {
        val a = FriendsArrivals()
        val g1 = setOf("g1")
        assertEquals(emptyList(), a.onView(view(listOf("g1", "x", "F4X", "R"), listOf("g1", "y", "F4Y", "O")), g1, 0, utc))
        // y arrive (hors ligne -> En RX) ; x reste là : seul y est signalé
        val one = a.onView(view(listOf("g1", "x", "F4X", "R"), listOf("g1", "y", "F4Y", "R")), g1, 1_000, utc)
        assertEquals(listOf("y"), one.map { it.id })
        assertEquals("Groupe g1", one[0].group)
        assertTrue(one[0].detail.endsWith("MHz USB"))
        // absent -> au shack = arrivée ; présent -> absent = rien
        a.onView(view(listOf("g1", "x", "F4X", "A"), listOf("g1", "y", "F4Y", "R")), g1, 2_000, utc)
        assertEquals(listOf("x"), a.onView(view(listOf("g1", "x", "F4X", "S"), listOf("g1", "y", "F4Y", "R")), g1, 3_000, utc).map { it.id })
        // groupe non suivi : rien ; sa propre station : rien
        a.onView(view(listOf("g2", "z", "F4Z", "O"), listOf("g1", "me", "F4ME", "O")), g1, 4_000, utc)
        assertEquals(emptyList(), a.onView(view(listOf("g2", "z", "F4Z", "Q"), listOf("g1", "me", "F4ME", "Q")), g1, 5_000, utc))
    }

    @Test
    fun `un meme ami une fois par heure, reconnexion sans alerte, plusieurs groupes une seule fois`() {
        val a = FriendsArrivals()
        val both = setOf("g1", "g2")
        a.onView(view(listOf("g1", "y", "F4Y", "O")), both, 0, utc)
        assertEquals(1, a.onView(view(listOf("g1", "y", "F4Y", "R")), both, 10_000, utc).size)
        a.onView(view(listOf("g1", "y", "F4Y", "O")), both, 20_000, utc)
        assertEquals(0, a.onView(view(listOf("g1", "y", "F4Y", "R")), both, 30_000, utc).size)           // liaison qui saute
        a.onView(view(listOf("g1", "y", "F4Y", "O")), both, 40_000, utc)
        assertEquals(1, a.onView(view(listOf("g1", "y", "F4Y", "R")), both, 10_000 + FriendsArrivals.COOLDOWN_MS, utc).size)
        // reconnexion : la vue suivante redevient la référence
        a.reset()
        assertEquals(0, a.onView(view(listOf("g1", "w", "F4W", "R")), both, 2 * FriendsArrivals.COOLDOWN_MS, utc).size)
        // membre de deux groupes suivis : signalé une fois
        a.onView(view(listOf("g1", "v", "F4V", "O"), listOf("g2", "v", "F4V", "O")), both, 3 * FriendsArrivals.COOLDOWN_MS, utc)
        val v = a.onView(view(listOf("g1", "v", "F4V", "R"), listOf("g2", "v", "F4V", "R")), both, 3 * FriendsArrivals.COOLDOWN_MS + 1, utc)
        assertEquals(listOf("v"), v.map { it.id })
        assertEquals("F4V est là", FriendsArrivals.title(v))
        assertEquals("2 amis sont là", FriendsArrivals.title(v + v))
        assertTrue(FriendsArrivals.text(v).startsWith("F4V (Groupe g1) : "))
    }

    @Test
    fun `session - vue relue ecran ferme si un groupe est suivi, arrivees remontees, reference a la connexion`() {
        val link = ArLink()
        var wall = 0L
        val s = RigSession(link) { wall }
        val got = mutableListOf<List<FriendsArrivals.Arrival>>()
        s.onFriendsArrivals = { got += it }
        s.begin(0, 30); s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","features":["ptt","friends"]}""")
        assertEquals(1, link.views())
        val alive = """{"type":"state","ptt":{"state":"RX","owner":null},"rig":{"connected":true}}"""
        // aucun groupe suivi, écran fermé : pas de relecture
        for (t in 1_000L..Friends.REFRESH_MS + 1_000 step 1_000L) { s.onMessage(t, alive); s.tick(t, true) }
        assertEquals(1, link.views())
        // groupe suivi : vue demandée aussitôt, puis toutes les 30 s
        s.friendsAlerts(40_000, setOf("g1"))
        assertEquals(2, link.views())
        s.onMessage(40_001, """{"type":"result","id":${link.lastId()},"ok":true,"action":"view","data":${view(listOf("g1", "y", "F4Y", "R"))}}""")
        assertEquals(0, got.size)                                                   // référence : F4Y déjà là
        for (t in 41_000L..40_000 + Friends.REFRESH_MS step 1_000L) { s.onMessage(t, alive); s.tick(t, true) }
        assertEquals(3, link.views())
        wall = 100_000
        s.onMessage(70_001, """{"type":"result","id":${link.lastId()},"ok":true,"action":"view","data":${view(listOf("g1", "y", "F4Y", "R"), listOf("g1", "z", "F4Z", "Q"))}}""")
        assertEquals(listOf("z"), got.single().map { it.id })
        // groupe retiré : plus de relecture écran fermé
        s.friendsAlerts(71_000, emptySet())
        for (t in 72_000L..72_000 + Friends.REFRESH_MS step 1_000L) { s.onMessage(t, alive); s.tick(t, true) }
        assertEquals(3, link.views())
    }
}
