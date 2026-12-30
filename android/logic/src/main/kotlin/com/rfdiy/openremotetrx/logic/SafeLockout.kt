// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

/**
 * Station mise en sécurité (lot 3 de « l'opérateur présent », étape 649) : la page de secours du superviseur répond
 * 503 `safe_mode` (ORT-8008) à `POST /offer` ; un compte opérateur reçoit en plus la cause et l'heure (station
 * 0.504.0+). L'application montre alors un écran rouge plein écran, et Android Auto un titre explicite.
 * Affichage seul : aucune commande n'est envoyée, la réactivation se fait sur la station (menu 1.4).
 */
data class SafeLockoutView(
    val title: String,
    /** Texte de la station (langue demandée par `/offer`), ou texte de l'application si la station n'en donne pas. */
    val message: String,
    val code: String,
    /** Nouvel essai automatique : « encore N s » ; vide hors reconnexion. */
    val retry: String,
)

object SafeLockout {
    const val CODE = "ORT-8008"                     // i18n-ok : code du catalogue

    /** Écran rouge : seulement hors liaison et après un refus `safe_mode` ; null sinon. */
    fun view(rig: RigState): SafeLockoutView? {
        val said = rig.safeLockout ?: return null
        if (rig.status == LinkStatus.CONNECTED) return null
        val retry = rig.reconnect?.let { Tr.t("safelockout.retry", "s" to it.remainingS) } ?: ""
        return SafeLockoutView(Tr.t("safelockout.title"), said.ifBlank { Tr.t("safelockout.text") }, CODE, retry)
    }

    /** Titre d'Android Auto (jamais « mode sûr » : vocabulaire de la mise en sécurité). */
    fun carTitle(rig: RigState): String? = view(rig)?.let { Tr.t("car.safe_lockout") }
}
