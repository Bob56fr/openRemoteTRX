// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import com.rfdiy.openremotetrx.protocol.PttStatus
import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive
import java.io.File
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertTrue

/** Liens du dépanneur de l'application (lot D3b, étape 574) : même table que la station et la page. */
class DepanneurTest {
    private val repo = File(System.getProperty("trx.repo") ?: "../..")

    @Test
    fun `the copied table is the one built for the station and the page`() {
        val built = Json.parseToJsonElement(File(repo, "trxstation/depanneur_nodes.json").readText()).jsonObject
        assertEquals(built.getValue("url").jsonPrimitive.content, Depanneur.URL)
        assertEquals(built.getValue("liens").jsonObject.mapValues { it.value.jsonPrimitive.content }, Depanneur.links)
        assertTrue(Depanneur.links.containsKey("connexion.android"))
    }

    @Test
    fun `refusals cuts and connection open the matching conclusion in the app language`() {
        assertEquals(Depanneur.URL + "#s=cli:and&n=c-tx-bandes", Depanneur.link("refus.out_of_band", "fr"))
        assertEquals(Depanneur.URL + "#s=cli:and&n=c-tx-tot&l=de", Depanneur.link("coupure.tot", "de"))
        assertEquals(Depanneur.URL + "#s=cli:and&n=cx-android&l=es", Depanneur.connection("es"))
        assertEquals(Depanneur.URL + "#s=cli:and&n=cx-android&l=en", Depanneur.connection("pt"))   // pas encore en portugais
        assertEquals("", Depanneur.link("coupure.toggle", "fr"))          // coupure voulue : rien à dépanner
        assertEquals("", Depanneur.link("refus.inconnu", "en"))
    }

    @Test
    fun `the last cut carries its help link`() {
        val old = Tr.lang
        try {
            Tr.lang = "en"
            val cut = PttView.of(PttStatus(state = "RX", lastCutReason = "tot"), "phone")
            assertEquals(Depanneur.URL + "#s=cli:and&n=c-tx-tot&l=en", cut.lastCutHelp)
            assertEquals("", PttView.of(PttStatus(state = "RX", lastCutReason = "stop"), "phone").lastCutHelp)
            assertEquals("", PttView.of(PttStatus(state = "RX"), "phone").lastCutHelp)
        } finally {
            Tr.lang = old
        }
    }

    @Test
    fun `the page builds the same link with its own client`() {
        val page = File(repo, "trxstation/gateway/api/static/client.js").readText()
        // langue de la page pas encore traduite dans le dépanneur (pt) : l'anglais, comme Depanneur.link (étape 576)
        assertTrue(page.contains("""d.url + "#s=cli:web&n=" + node + (["en", "de", "es"].includes(l) ? "&l=" + l : I18N.LANGS.includes(l) && l !== "fr" ? "&l=en" : "")"""))
    }
}
