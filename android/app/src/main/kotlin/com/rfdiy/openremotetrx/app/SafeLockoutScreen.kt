// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import androidx.compose.foundation.background
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.rfdiy.openremotetrx.logic.SafeLockoutView
import com.rfdiy.openremotetrx.logic.Tr

/**
 * Station mise en sécurité (étape 649) : écran rouge plein écran tant que la station répond `safe_mode` (ORT-8008).
 * Affichage seul : « Fermer » arrête les nouveaux essais (déconnexion voulue) ; aucune commande vers la station.
 */
@Composable
internal fun SafeLockoutScreen(view: SafeLockoutView, modifier: Modifier = Modifier, onClose: () -> Unit) {
    Column(
        modifier.fillMaxSize().background(Page.TX).verticalScroll(rememberScrollState()).padding(24.dp),
        verticalArrangement = Arrangement.spacedBy(16.dp, Alignment.CenterVertically),
        horizontalAlignment = Alignment.CenterHorizontally,
    ) {
        Text(view.title, color = Color.White, fontSize = 28.sp, lineHeight = 32.sp, fontWeight = FontWeight.Bold,
             textAlign = TextAlign.Center)
        Text(view.message, color = Color.White, fontSize = 17.sp, textAlign = TextAlign.Center)
        Text(view.code, color = Color.White, fontSize = 14.sp, fontWeight = FontWeight.SemiBold)
        if (view.retry.isNotEmpty()) Text(view.retry, color = Color.White, fontSize = 14.sp, textAlign = TextAlign.Center)
        Text(Tr.t("safelockout.note"), color = Color.White, fontSize = 13.sp, textAlign = TextAlign.Center)
        OutlinedButton(onClick = onClose, modifier = Modifier.fillMaxWidth()) {
            Text(Tr.t("common.close"), color = Color.White, fontWeight = FontWeight.Bold)
        }
    }
}
