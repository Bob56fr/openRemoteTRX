// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import android.content.Context
import android.net.Uri
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.result.PickVisualMediaRequest
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.text.KeyboardOptions
import androidx.compose.foundation.verticalScroll
import androidx.compose.material3.Button
import androidx.compose.material3.Checkbox
import androidx.compose.material3.FilterChip
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.OutlinedButton
import androidx.compose.material3.OutlinedTextFieldDefaults
import androidx.compose.material3.TextButton
import androidx.compose.foundation.interaction.MutableInteractionSource
import androidx.compose.foundation.layout.PaddingValues
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.text.BasicTextField
import androidx.compose.ui.graphics.SolidColor
import androidx.compose.ui.text.input.VisualTransformation
import com.rfdiy.openremotetrx.logic.LogLevel
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.rememberCoroutineScope
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.platform.LocalConfiguration
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.input.PasswordVisualTransformation
import androidx.compose.ui.unit.dp
import com.rfdiy.openremotetrx.core.AccountStore
import com.journeyapps.barcodescanner.ScanContract
import com.rfdiy.openremotetrx.protocol.Fingerprint
import com.rfdiy.openremotetrx.protocol.PairingCode
import com.rfdiy.openremotetrx.core.RigUi
import com.rfdiy.openremotetrx.core.StationAccount
import com.rfdiy.openremotetrx.logic.Depanneur
import com.rfdiy.openremotetrx.logic.Tr
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.launch
import kotlinx.coroutines.withContext
import com.rfdiy.openremotetrx.protocol.StationAddress

private val WINDOWS = listOf(0, 30, 60, 120, 300)

/**
 * Choix ou appairage d'une station : adresse, identifiant, mot de passe et empreinte du certificat
 * (openRemoteTRX Console menu 4.1). La dernière cause de déconnexion reste affichée.
 */
@Composable
fun StationScreen(
    store: AccountStore,
    ui: RigUi,
    modifier: Modifier,
    typedPassword: String,
    onTyped: (String) -> Unit,
    onConnect: (StationAccount, String) -> Unit,
) {
    var accounts by remember { mutableStateOf(store.list()) }
    val context = LocalContext.current
    val version = remember { runCatching { context.packageManager.getPackageInfo(context.packageName, 0).versionName }.getOrNull() ?: "?" }
    val initial = accounts.firstOrNull { it.id == store.lastId } ?: accounts.firstOrNull()
    var editing by remember { mutableStateOf(initial) }
    var name by remember { mutableStateOf(initial?.name ?: "") }
    var address by remember { mutableStateOf(initial?.url ?: "") }
    var user by remember { mutableStateOf(initial?.user ?: "") }
    // Mot de passe non mémorisé : gardé en mémoire tant que l'application est ouverte (comme la page), pour réessayer.
    var password by remember { mutableStateOf(initial?.let { store.password(it) } ?: typedPassword) }
    var keepPassword by remember { mutableStateOf(initial?.secret?.isNotEmpty() ?: false) }
    var fingerprint by remember { mutableStateOf(initial?.fingerprint ?: "") }
    // Clé épinglée (accès par Internet, QR code du menu 4.7) : liée à l'adresse qui l'a apportée ; une autre adresse
    // saisie à la main la fait oublier (le certificat d'une autre adresse porte une autre clé).
    var keyPin by remember { mutableStateOf(initial?.keyPin ?: "") }
    var keyPinUrl by remember { mutableStateOf(initial?.url ?: "") }
    var window by remember { mutableStateOf(initial?.reconnectWindowS ?: 60) }
    var error by remember { mutableStateOf("") }
    var detailsOpen by remember { mutableStateOf(false) }

    fun select(a: StationAccount?) {
        editing = a
        name = a?.name ?: ""; address = a?.url ?: ""; user = a?.user ?: ""
        password = a?.let { store.password(it) } ?: ""; keepPassword = a?.secret?.isNotEmpty() ?: false
        fingerprint = a?.fingerprint ?: ""; window = a?.reconnectWindowS ?: 60; error = ""
        keyPin = a?.keyPin ?: ""; keyPinUrl = a?.url ?: ""
    }

    // QR code du menu 4.1 d'openRemoteTRX Console : adresse, identifiant, empreinte. Le mot de passe reste à saisir.
    // Lu par l'appareil photo, ou dans une image de la bibliothèque (photo, capture d'écran reçue par message…).
    var notice by remember { mutableStateOf("") }
    fun applyPairing(text: String) {
        val pairing = PairingCode.parse(text)
        if (pairing == null) {
            notice = ""
            error = Tr.t("stationscreen.not_pairing_qr")
            return
        }
        val known = accounts.firstOrNull { it.url == pairing.url && (pairing.user.isEmpty() || it.user == pairing.user) }
        select(known)
        notice = when {
            known == null -> Tr.t("stationscreen.qr_read")
            known.fingerprint != pairing.fingerprint -> Tr.t("stationscreen.qr_fingerprint_updated")
            known.keyPin != pairing.keyPin -> Tr.t("stationscreen.qr_keypin_updated")
            else -> Tr.t("stationscreen.qr_unchanged")
        }
        name = known?.name ?: pairing.name
        address = pairing.url
        if (pairing.user.isNotEmpty()) user = pairing.user
        fingerprint = pairing.fingerprint
        keyPin = pairing.keyPin
        keyPinUrl = pairing.url
    }
    val scan = rememberLauncherForActivityResult(ScanContract()) { result ->
        result.contents?.let { applyPairing(it) }
    }
    val scope = rememberCoroutineScope()
    val pickImage = rememberLauncherForActivityResult(ActivityResultContracts.PickVisualMedia()) { uri ->
        if (uri == null) return@rememberLauncherForActivityResult
        notice = Tr.t("stationscreen.reading_image")
        error = ""
        scope.launch {
            val text = withContext(Dispatchers.Default) { qrFromImage(context, uri) }
            if (text == null) {
                notice = ""
                error = Tr.t("stationscreen.no_qr_in_image")
            } else {
                applyPairing(text)
            }
        }
    }

    Column(
        modifier.fillMaxWidth().verticalScroll(rememberScrollState()).padding(horizontal = 16.dp, vertical = 10.dp),
        verticalArrangement = Arrangement.spacedBy(8.dp),
    ) {
        Row(verticalAlignment = Alignment.Bottom, horizontalArrangement = Arrangement.spacedBy(8.dp)) {
            Text("openRemoteTRX", style = MaterialTheme.typography.headlineSmall)
            Text(Tr.t("stationscreen.version", "version" to version), color = MaterialTheme.colorScheme.onSurfaceVariant, style = MaterialTheme.typography.bodySmall)
        }
        // Tablette ou grande fenêtre (≥ 840 dp) : boutons QR côte à côte, champs sur deux colonnes, sans défilement
        val wide = LocalConfiguration.current.screenWidthDp >= com.rfdiy.openremotetrx.logic.ScreenLayouts.WIDE_MIN_DP
        val qrButtons: @Composable (Modifier) -> Unit = { m ->
            OutlinedButton(modifier = m, contentPadding = PaddingValues(horizontal = 8.dp), onClick = {
                scan.launch(qrScanOptions(Tr.t("stationscreen.scan_prompt")))
            }) { Text(if (wide) Tr.t("stationscreen.scan_wide") else Tr.t("stationscreen.scan")) }
            OutlinedButton(modifier = m, contentPadding = PaddingValues(horizontal = 8.dp), onClick = {
                pickImage.launch(PickVisualMediaRequest(ActivityResultContracts.PickVisualMedia.ImageOnly))
            }) { Text(if (wide) Tr.t("stationscreen.image_wide") else Tr.t("stationscreen.image")) }
        }
        Row(horizontalArrangement = Arrangement.spacedBy(if (wide) 12.dp else 8.dp)) {
            qrButtons(if (wide) Modifier else Modifier.weight(1f))
        }
        if (notice.isNotEmpty()) Text(notice, color = MaterialTheme.colorScheme.primary, style = MaterialTheme.typography.bodySmall)
        if (accounts.isNotEmpty()) {
            Row(Modifier.horizontalScroll(rememberScrollState()), horizontalArrangement = Arrangement.spacedBy(8.dp),
                verticalAlignment = Alignment.CenterVertically) {
                Text(Tr.t("stationscreen.stations"), style = MaterialTheme.typography.titleSmall)
                for (a in accounts) FilterChip(selected = editing?.id == a.id, onClick = { select(a) }, label = { Text(a.name) })
                FilterChip(selected = editing == null, onClick = { select(null) }, label = { Text(Tr.t("stationscreen.new")) })
            }
        }
        // Champs compacts (demande de l'utilisateur, étape 297) : « Connecter » et le message d'erreur restent visibles
        // sans défilement sur un téléphone ; l'empreinte et la reconnexion, rarement changées, sont repliées.
        val identity: @Composable () -> Unit = {
            CompactField(name, { name = it }, Tr.t("stationscreen.name"))
            CompactField(address, { address = it }, Tr.t("stationscreen.address"),
                         keyboard = KeyboardOptions(keyboardType = KeyboardType.Uri))
            CompactField(user, { user = it }, Tr.t("stationscreen.user"))
            CompactField(password, { password = it; onTyped(it) }, Tr.t("stationscreen.password"), password = true,
                         keyboard = KeyboardOptions(keyboardType = KeyboardType.Password))
            Row(verticalAlignment = Alignment.CenterVertically) {
                Checkbox(keepPassword, { keepPassword = it }, modifier = Modifier.size(32.dp))
                Text(Tr.t("stationscreen.keep_password"), style = MaterialTheme.typography.bodySmall)
            }
        }
        val details: @Composable () -> Unit = {
            CompactField(fingerprint, { fingerprint = it }, Tr.t("stationscreen.fingerprint"), singleLine = false)
            Text(Tr.t("stationscreen.fingerprint_hint"), style = MaterialTheme.typography.bodySmall,
                 color = MaterialTheme.colorScheme.onSurfaceVariant)
            if (keyPin.isNotEmpty() && fingerprint.isBlank()) {
                Text(Tr.t("stationscreen.keypin", "fingerprint" to keyPin), style = MaterialTheme.typography.bodySmall)
            }
            Text(Tr.t("stationscreen.reconnect_title"), style = MaterialTheme.typography.titleSmall)
            Row(horizontalArrangement = Arrangement.spacedBy(6.dp)) {
                for (w in WINDOWS) FilterChip(selected = window == w, onClick = { window = w }, label = { Text(if (w == 0) Tr.t("stationscreen.reconnect_off") else Tr.t("stationscreen.reconnect_seconds", "seconds" to w)) })
            }
        }
        val connect: @Composable () -> Unit = {
            // Erreur de saisie et dernier message de la connexion AU-DESSUS du bouton : toujours vus après un échec
            if (error.isNotEmpty()) Text(error, color = MaterialTheme.colorScheme.error)
            val last = ui.rig.log.lastOrNull()
            if (last != null && error.isEmpty()) {
                Text(Tr.t("stationscreen.last_message", "message" to last.text), style = MaterialTheme.typography.bodyMedium,
                     color = if (last.level == LogLevel.BAD) MaterialTheme.colorScheme.error else MaterialTheme.colorScheme.onSurface)
                HelpLink(last.help)                                     // dépanneur ouvert sur l'échec (lot D3b)
            }
            Row(horizontalArrangement = Arrangement.spacedBy(8.dp)) {
                Button(onClick = {
                    val url = StationAddress.normalize(address)
                    val pin = if (fingerprint.isBlank()) "" else Fingerprint.normalize(fingerprint)
                    error = when {
                        name.isBlank() -> Tr.t("stationscreen.err_name")
                        url == null -> Tr.t("stationscreen.err_address")
                        user.isBlank() -> Tr.t("stationscreen.err_user")
                        password.isEmpty() -> Tr.t("stationscreen.err_password")
                        pin == null -> Tr.t("stationscreen.err_fingerprint")
                        else -> ""
                    }
                    if (error.isEmpty()) {
                        val base = editing ?: StationAccount(name = name.trim(), url = url!!, user = user.trim())
                        val account = store.save(
                            base.copy(name = name.trim(), url = url!!, user = user.trim(), fingerprint = pin!!,
                                      keyPin = if (pin.isEmpty() && url == StationAddress.normalize(keyPinUrl)) keyPin else "",
                                      reconnectWindowS = window),
                            if (keepPassword) password else "",
                        )
                        store.lastId = account.id
                        accounts = store.list()
                        editing = account
                        onConnect(account, password)
                    }
                }) { Text(Tr.t("stationscreen.connect")) }
                val current = editing
                if (current != null) OutlinedButton(border = Frames.BUTTON, onClick = {
                    store.delete(current.id)
                    UpdateNotes.forget(context, current.id)
                    com.rfdiy.openremotetrx.core.WolStore(context).forget(current.id)
                    accounts = store.list()
                    select(accounts.firstOrNull())
                }) { Text(Tr.t("common.delete")) }
            }
            if (last?.help.isNullOrEmpty()) HelpLink(Depanneur.connection(), Tr.t("depanneur.login"))   // lot D3b
            UpdatesBlock(editing?.id)              // nouvelles versions (application, station) vues à la dernière connexion
            WolBlock(editing)                      // Wake-on-LAN : rallumer la station (liste gardée, étape 428)
        }
        if (wide) {
            Row(horizontalArrangement = Arrangement.spacedBy(24.dp)) {
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) { identity(); connect() }
                Column(Modifier.weight(1f), verticalArrangement = Arrangement.spacedBy(8.dp)) { details() }
            }
        } else {
            identity()
            connect()
            // Détails ouverts d'office quand il faut les remplir : nouvelle station sans QR code, empreinte refusée
            val needed = (editing == null && fingerprint.isBlank() && keyPin.isBlank()) || error == Tr.t("stationscreen.err_fingerprint")
            TextButton(onClick = { detailsOpen = !detailsOpen }, enabled = !needed,
                       contentPadding = PaddingValues(horizontal = 0.dp, vertical = 0.dp)) {
                Text((if (detailsOpen || needed) "▾ " else "▸ ") + Tr.t("stationscreen.details"))
            }
            if (detailsOpen || needed) details()
        }
    }
}

/**
 * Champ de saisie compact (environ 40 dp au lieu des 56 dp d'un OutlinedTextField) : même apparence Material,
 * étiquette flottante sur le cadre, marges intérieures réduites.
 */
@Composable
internal fun CompactField(
    value: String, onChange: (String) -> Unit, label: String,
    password: Boolean = false, singleLine: Boolean = true, keyboard: KeyboardOptions = KeyboardOptions.Default,
) {
    val interaction = remember { MutableInteractionSource() }
    val visual = if (password) PasswordVisualTransformation() else VisualTransformation.None
    val colors = MaterialTheme.colorScheme
    BasicTextField(
        value, onChange, singleLine = singleLine, maxLines = if (singleLine) 1 else 3,
        visualTransformation = visual, keyboardOptions = keyboard, interactionSource = interaction,
        textStyle = MaterialTheme.typography.bodyMedium.copy(color = colors.onSurface),
        cursorBrush = SolidColor(colors.primary),
        modifier = Modifier.fillMaxWidth().padding(top = 4.dp),
    ) { inner ->
        OutlinedTextFieldDefaults.DecorationBox(
            value = value, innerTextField = inner, enabled = true, singleLine = singleLine,
            visualTransformation = visual, interactionSource = interaction,
            label = { Text(label) },
            contentPadding = PaddingValues(horizontal = 10.dp, vertical = 8.dp),
        )
    }
}

