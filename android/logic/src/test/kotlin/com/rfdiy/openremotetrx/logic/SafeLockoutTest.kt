// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNull
import kotlin.test.assertTrue

/** Liaison factice : rien ne part sur le réseau. */
private class SilentLink : SessionLink {
    var attempts = 0
    override fun startAttempt() { attempts += 1 }
    override fun send(text: String): Boolean = true
    override fun setMicOpen(open: Boolean) {}
    override fun close() {}
    override fun alert(kind: LinkAlert) {}
}

private const val SAID = "Station mise en sécurité : Cause relevée par le superviseur : passerelle relancée 5 fois (depuis le 2026-12-30 10:12). Sur la station, menu 1.4."

/** Écran rouge de la station mise en sécurité (étape 649). */
class SafeLockoutTest {
    @Test
    fun `refus safe_mode - ecran rouge avec le texte de la station, puis efface a la liaison`() {
        val link = SilentLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 0)
        s.attemptFailed(100, "safe_mode", SAID)
        val view = SafeLockout.view(s.snapshot)!!
        assertEquals("STATION MISE EN SÉCURITÉ", view.title)
        assertEquals(SAID, view.message)
        assertEquals("ORT-8008", view.code)
        assertEquals("", view.retry)
        assertEquals("STATION MISE EN SÉCURITÉ", SafeLockout.carTitle(s.snapshot))
        assertEquals("STATION MISE EN SÉCURITÉ", Car.screen(s.snapshot, "Maison", false, true).title)
        // le journal dit la cause sans recopier tout le message
        assertTrue(s.snapshot.log.last().text.contains("Station mise en sécurité"))
        // une nouvelle connexion demandée efface l'écran ; la liaison établie aussi
        s.begin(200, 0)
        assertNull(SafeLockout.view(s.snapshot))
        s.answered(200)
        s.onMessage(200, """{"type":"hello","protocol":1,"client_id":"phone","version":"0.504.0"}""")
        assertNull(s.snapshot.safeLockout)
    }

    @Test
    fun `sans texte de la station - texte de l application ; deconnexion voulue - ecran ferme`() {
        val s = RigSession(SilentLink()) { 0L }
        s.begin(0, 0)
        s.attemptFailed(100, "safe_mode", "")
        assertTrue(SafeLockout.view(s.snapshot)!!.message.contains("menu 1.4"))
        s.disconnect(200)
        assertNull(SafeLockout.view(s.snapshot))
    }

    @Test
    fun `autre refus - aucun ecran rouge`() {
        val s = RigSession(SilentLink()) { 0L }
        s.begin(0, 0)
        s.attemptFailed(100, "busy", "Station occupée")
        assertNull(SafeLockout.view(s.snapshot))
        assertEquals("Déconnecté", Car.screen(s.snapshot, "Maison", false, true).title)
    }

    @Test
    fun `pendant la reconnexion - temps restant montre, essais continues`() {
        val link = SilentLink()
        val s = RigSession(link) { 0L }
        s.begin(0, 30)
        s.answered(0)
        s.onMessage(0, """{"type":"hello","protocol":1,"client_id":"phone","version":"0.504.0"}""")
        s.onLinkClosed(1000, "connection_failed")
        s.tick(1400, true)
        s.attemptFailed(1500, "safe_mode", SAID)
        assertEquals(LinkStatus.RECONNECTING, s.snapshot.status)
        val view = SafeLockout.view(s.snapshot)!!
        assertTrue(view.retry.startsWith("Nouvel essai automatique"), view.retry)
        assertEquals(2, link.attempts)                               // les essais continuent : la station réactivée reprend
    }
}
