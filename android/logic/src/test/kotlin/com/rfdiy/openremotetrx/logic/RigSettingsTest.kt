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

private class SettingsLink : SessionLink {
    val sent = mutableListOf<String>()
    override fun startAttempt() {}
    override fun send(text: String): Boolean { sent += text; return true }
    override fun setMicOpen(open: Boolean) {}
    override fun close() {}
    override fun alert(kind: LinkAlert) {}
}

/** Réglages de menu du poste pour le distant (lot 4 du cahier bascule-distant), comme rigSettingsView de la page. */
class RigSettingsTest {
    private val example: String = run {
        val root = generateSequence(File("").absoluteFile) { it.parentFile }.first { File(it, "tests/protocol").isDirectory }
        Json.parseToJsonElement(File(root, "tests/protocol/messages.json").readText()).jsonObject["rig_settings"].toString()
    }

    private fun session(role: String = "operator", features: String = "\"ptt\",\"rig_settings\""): Pair<RigSession, SettingsLink> {
        val link = SettingsLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","role":"$role","features":[$features]}""")
        return s to link
    }

    @Test
    fun `fenetre une fois par connexion, lignes et avertissement du micro du poste`() {
        val (s, _) = session()
        s.onMessage(1, example)
        val view = assertNotNull(s.snapshot.rigSettingsDialog)
        assertEquals(listOf("data_mod"), view.toChange)
        assertTrue(view.canApply && view.micBlocked)
        assertEquals("DATA MOD : MIC → USB", view.lines.single().text)
        s.dismissRigSettings(2)
        assertNull(s.snapshot.rigSettingsDialog)
        s.onMessage(3, example)
        assertNull(s.snapshot.rigSettingsDialog)                 // déjà montrée à cette connexion
    }

    @Test
    fun `regler le poste envoie seulement les reglages modifiables, la station choisit les valeurs`() {
        val (s, link) = session()
        s.onMessage(1, example)
        s.applyRigSettings(2)
        assertNull(s.snapshot.rigSettingsDialog)
        val cmd = link.sent.last { it.contains("rig_settings_apply") }
        assertTrue(cmd.contains("\"ids\":[\"data_mod\"]") && !cmd.contains("value"))
    }

    @Test
    fun `ligne d'etat apres une bascule, et rien pour un visiteur ni sans la fonction`() {
        val (s, _) = session()
        s.onMessage(1, """{"type":"rig_settings","mode":"auto","pending_restore":false,"items":[{"id":"data_mod","role":"modulation_source","label":"DATA MOD","current":"USB","current_class":"remote_ok","remote":"USB","verified":true,"state":"switched"}]}""")
        assertNull(s.snapshot.rigSettingsDialog)
        assertTrue(s.snapshot.rigSettingsStatus.startsWith("Poste réglé pour le distant"))
        val (visitor, _) = session(role = "listener")
        visitor.onMessage(1, example)
        assertNull(visitor.snapshot.rigSettingsDialog)
        assertEquals("", visitor.snapshot.rigSettingsStatus)
        val (old, _) = session(features = "\"ptt\"")
        old.onMessage(1, example)
        assertNull(old.snapshot.rigSettingsDialog)
    }

    @Test
    fun `lecture jamais confirmee - aucun avis, et jamais - avertissement sans bouton regler`() {
        val (s, _) = session()
        s.onMessage(1, """{"type":"rig_settings","mode":"never","pending_restore":false,"items":[{"id":"x","role":"modulation_source","label":"SSB MOD SOURCE","current":"MIC","current_class":"local_mic","remote":"REAR","verified":false,"state":"read_only"}]}""")
        assertNull(s.snapshot.rigSettingsDialog)
        val (n, _) = session()
        n.onMessage(1, """{"type":"rig_settings","mode":"never","pending_restore":false,"items":[{"id":"data_mod","role":"modulation_source","label":"DATA MOD","current":"MIC","current_class":"local_mic","remote":"USB","verified":true,"state":"read_only"}]}""")
        val view = assertNotNull(n.snapshot.rigSettingsDialog)
        assertFalse(view.canApply)
        assertTrue(view.lines.single().note.isNotEmpty())
    }

    @Test
    fun `fenetre oubliee a la deconnexion`() {
        val (s, _) = session()
        s.onMessage(1, example)
        s.disconnect(2)
        assertNull(s.snapshot.rigSettingsDialog)
        assertEquals("", s.snapshot.rigSettingsStatus)
    }
}
