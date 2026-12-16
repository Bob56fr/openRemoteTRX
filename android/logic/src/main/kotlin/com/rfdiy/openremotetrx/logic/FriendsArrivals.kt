// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

import kotlinx.serialization.json.JsonObject
import kotlinx.serialization.json.JsonPrimitive
import kotlinx.serialization.json.contentOrNull
import java.time.ZoneId

/**
 * Alerte « un ami arrive » (demande des bêta-testeurs, décision de l'utilisateur du 2026-12-16, étape 554 ;
 * docs/presence-cahier-des-charges.md § 9.4) : application seule, à l'arrivée seulement, groupe par groupe (choix de
 * l'opérateur, désactivé par défaut).
 *
 * Arrivée = un membre d'un groupe suivi qui est PRÉSENT (En QSO, En RX ou Au shack) dans la vue reçue alors qu'il ne
 * l'était pas dans la vue précédente (hors ligne, absent, ou pas encore dans le groupe). La première vue après une
 * (re)connexion sert de référence : jamais d'alerte pour les amis déjà là. Un même ami n'est signalé qu'une fois
 * par [cooldownMs] (liaison qui saute, station qui redémarre). Sa propre station n'est jamais signalée.
 * Kotlin pur : rien ici n'agit sur le poste.
 */
class FriendsArrivals(private val cooldownMs: Long = COOLDOWN_MS) {
    data class Arrival(val id: String, val pseudo: String, val group: String, val detail: String)

    private var present: Set<String>? = null          // null = pas encore de référence
    private val notifiedAt = HashMap<String, Long>()

    /** Nouvelle connexion : la vue suivante redevient la référence (le délai par ami est gardé). */
    fun reset() { present = null }

    /** Vue reçue (action « view ») : arrivées à signaler, dans l'ordre de la vue. */
    fun onView(data: JsonObject?, groups: Set<String>, nowMs: Long, zone: ZoneId = ZoneId.systemDefault()): List<Arrival> {
        val view = Friends.view(data, nowMs / 1000, 0, zone) ?: return emptyList()
        val self = (data?.get("station") as? JsonPrimitive)?.contentOrNull
        val here = LinkedHashMap<String, Arrival>()
        for (g in view.groups) {
            if (g.g !in groups || g.status != "member") continue
            for (m in g.members) {
                if (m.id.isEmpty() || m.id == self || m.code !in PRESENT || m.id in here) continue
                here[m.id] = Arrival(m.id, m.pseudo, g.name, m.detail)
            }
        }
        val before = present
        present = here.keys.toSet()
        if (before == null) return emptyList()
        return here.values.filter { a ->
            val last = notifiedAt[a.id]
            (a.id !in before && (last == null || nowMs - last >= cooldownMs)).also { if (it) notifiedAt[a.id] = nowMs }
        }
    }

    companion object {
        const val COOLDOWN_MS = 3_600_000L
        val PRESENT = setOf("Q", "R", "S")

        /** Titre et texte de la notification (un ou plusieurs amis). */
        fun title(list: List<Arrival>): String =
            if (list.size == 1) Tr.t("friendsarrivals.one", "pseudo" to list[0].pseudo)
            else Tr.t("friendsarrivals.many", "count" to list.size)

        fun text(list: List<Arrival>): String =
            list.joinToString("\n") { Tr.t("friendsarrivals.line", "pseudo" to it.pseudo, "group" to it.group, "detail" to it.detail) }
    }
}
