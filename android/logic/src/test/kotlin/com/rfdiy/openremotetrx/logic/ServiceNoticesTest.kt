// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlin.test.Test
import kotlin.test.assertEquals

/** Message du service d'accès par Internet (étape 669) : même nettoyage que `serviceNoticeText` de client.js. */
class ServiceNoticesTest {
    @Test
    fun `texte brut borne et sans caractere de commande`() {
        assertEquals("", ServiceNotices.clean(null))
        assertEquals("Maintenance[31m dimanche", ServiceNotices.clean(" Maintenance\u001b[31m dimanche\n "))
        assertEquals("ligne 1\nligne 2", ServiceNotices.clean("ligne 1\nligne 2"))
        assertEquals(500, ServiceNotices.clean("y".repeat(900)).length)
    }
}
