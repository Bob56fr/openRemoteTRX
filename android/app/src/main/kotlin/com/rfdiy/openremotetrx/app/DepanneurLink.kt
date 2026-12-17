// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import androidx.compose.material3.Text
import androidx.compose.material3.TextButton
import androidx.compose.runtime.Composable
import androidx.compose.ui.platform.LocalContext
import com.rfdiy.openremotetrx.logic.Tr

/**
 * Bouton qui ouvre le dépanneur dans le navigateur, sur l'explication d'un refus, d'une coupure ou d'un échec de
 * connexion (lot D3b, étape 574 ; lien fabriqué par logic.Depanneur). Rien quand `url` est vide.
 */
@Composable
internal fun HelpLink(url: String, label: String = Tr.t("depanneur.what")) {
    if (url.isEmpty()) return
    val context = LocalContext.current
    TextButton(onClick = { runCatching { context.startActivity(Launchers.web(url)) } }) { Text(label) }
}
