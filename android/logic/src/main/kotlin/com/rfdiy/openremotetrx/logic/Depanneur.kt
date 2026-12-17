// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlinx.serialization.json.Json
import kotlinx.serialization.json.jsonObject
import kotlinx.serialization.json.jsonPrimitive

/**
 * Dépanneur ouvert sur l'explication d'un refus, d'une coupure ou d'un échec de connexion (lot D3b, étape 574 ;
 * docs/depanneur-cahier-des-charges.md). Table `depanneur_nodes.json` fabriquée par scripts/build_depanneur.py d'après
 * la table [station] de l'arbre, copiée dans les ressources à la compilation (MÊME table que la station et la page).
 * Paramètres après « # » seulement (jamais envoyés au site) : `s=cli:and`, `n=<nœud>`, `l=<langue>`.
 */
object Depanneur {
    const val URL = "https://rf-diy.com/assistance-depannage-pour-openremotetrxwan/"
    private val NODE = Regex("^[a-z][a-z0-9-]{1,40}$")
    private val LANGS = setOf("en", "de", "es", "pt")

    /** « refus.<code> », « coupure.<code> », « connexion.android »… -> nœud ; vide si la ressource manque. */
    val links: Map<String, String> by lazy {
        runCatching {
            val text = Depanneur::class.java.getResourceAsStream("/depanneur_nodes.json")!!.use { it.readBytes().decodeToString() }
            Json.parseToJsonElement(text).jsonObject.getValue("liens").jsonObject
                .mapValues { it.value.jsonPrimitive.content }.filterValues { NODE.matches(it) }
        }.getOrDefault(emptyMap())
    }

    /** Lien du dépanneur pour `key`, dans la langue de l'application ; "" quand le dépanneur n'en dit rien. */
    fun link(key: String, lang: String = Tr.stationLang): String {
        val node = links[key] ?: return ""
        // langue pas encore traduite dans le dépanneur (pt, étape 576) : l'anglais plutôt que le français
        val l = if (lang in LANGS) lang else if (lang in Tr.LANGS && lang != "fr") "en" else ""
        return URL + "#s=cli:and&n=" + node + (if (l.isNotEmpty()) "&l=$l" else "")
    }

    /** Dépanneur ouvert sur l'échec de connexion de l'application (écran de connexion). */
    fun connection(lang: String = Tr.stationLang): String = link("connexion.android", lang).ifEmpty { URL }
}
