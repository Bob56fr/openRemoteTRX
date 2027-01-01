// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.logic

/** Message du service d'accès par Internet (étape 669) : texte brut venu du relais, comme `serviceNoticeText` de
 *  client.js : 500 caractères au plus, sans caractère de commande (saut de ligne gardé), espaces de bord retirées. */
object ServiceNotices {
    fun clean(raw: String?): String =
        raw.orEmpty().take(500).filter { it == '\n' || !(it.isISOControl()) }.trim()
}
