// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import android.Manifest
import android.content.pm.PackageManager
import android.media.AudioManager
import android.os.Build
import android.os.Bundle
import androidx.activity.ComponentActivity
import androidx.activity.compose.rememberLauncherForActivityResult
import androidx.activity.compose.setContent
import androidx.activity.enableEdgeToEdge
import androidx.activity.result.contract.ActivityResultContracts
import androidx.compose.animation.AnimatedVisibility
import androidx.compose.animation.fadeOut
import androidx.compose.foundation.Image
import androidx.compose.foundation.background
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.fillMaxSize
import android.content.Intent
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.key
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.saveable.rememberSaveable
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.draw.clip
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.ui.layout.ContentScale
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.unit.dp
import kotlinx.coroutines.delay
import androidx.compose.foundation.layout.padding
import androidx.compose.material3.MaterialTheme
import androidx.compose.material3.Scaffold
import androidx.compose.material3.Typography
import androidx.compose.runtime.Composable
import androidx.compose.runtime.getValue
import androidx.compose.ui.Modifier
import androidx.compose.ui.text.TextStyle
import androidx.core.content.ContextCompat
import androidx.lifecycle.compose.collectAsStateWithLifecycle
import com.rfdiy.openremotetrx.core.AccountStore
import com.rfdiy.openremotetrx.core.AppLang
import com.rfdiy.openremotetrx.core.RigHub
import com.rfdiy.openremotetrx.logic.LinkStatus
import com.rfdiy.openremotetrx.logic.SafeLockout

/**
 * Police plus petite que celle de Material (environ 85 %), proche de la page web : il faut placer beaucoup
 * d'informations sur un écran de téléphone (demande de l'utilisateur).
 */
private fun compactTypography(factor: Float = 0.85f): Typography {
    val t = Typography()
    fun TextStyle.small() = copy(fontSize = fontSize * factor, lineHeight = lineHeight * factor)
    return Typography(
        displayLarge = t.displayLarge.small(), displayMedium = t.displayMedium.small(), displaySmall = t.displaySmall.small(),
        headlineLarge = t.headlineLarge.small(), headlineMedium = t.headlineMedium.small(), headlineSmall = t.headlineSmall.small(),
        titleLarge = t.titleLarge.small(), titleMedium = t.titleMedium.small(), titleSmall = t.titleSmall.small(),
        bodyLarge = t.bodyLarge.small(), bodyMedium = t.bodyMedium.small(), bodySmall = t.bodySmall.small(),
        labelLarge = t.labelLarge.small(), labelMedium = t.labelMedium.small(), labelSmall = t.labelSmall.small(),
    )
}

class MainActivity : ComponentActivity() {
    /**
     * Clavier physique (tablette, housse-clavier, ChromeOS ; lot A5) : Échap = STOP, comme le bouton (couper est toujours
     * permis ; la session n'envoie rien sans liaison). AUCUNE touche ne fait émettre (décision de l'utilisateur, 2026-11-09).
     */
    override fun onKeyDown(keyCode: Int, event: android.view.KeyEvent): Boolean {
        if (keyCode == android.view.KeyEvent.KEYCODE_ESCAPE) {
            RigHub.stop()
            return true
        }
        return super.onKeyDown(keyCode, event)
    }

    override fun onCreate(savedInstanceState: Bundle?) {
        super.onCreate(savedInstanceState)
        AppLang.apply(this)                                       // langue choisie, sinon celle du téléphone
        com.rfdiy.openremotetrx.core.VoiceHub.txScramblerAllowed = BuildConfig.SCRAMBLER   // Google Play : débrouillage seul
        enableEdgeToEdge()
        volumeControlStream = AudioManager.STREAM_MUSIC          // touches de volume = volume de la réception
        val store = AccountStore(this)
        handleLaunch(intent)
        Launchers.refresh(this)
        // Invitation à poser le widget (étape 477) : une fois par version (premier lancement, mise à jour), seulement si
        // aucun widget n'est posé et que le lanceur sait le poser ; « Ne plus demander » est définitif.
        val ui = getSharedPreferences("ui", MODE_PRIVATE)
        inviteWidget = !ui.getBoolean(WIDGET_NEVER, false) && ui.getInt(WIDGET_ASKED, 0) < BuildConfig.VERSION_CODE &&
            Launchers.canPinWidget(this) && !Launchers.widgetPlaced(this)
        setContent {
            MaterialTheme(
                colorScheme = Page.scheme,                         // couleurs de la page web (thème par défaut)
                typography = compactTypography(),
            ) {
                Box(Modifier.fillMaxSize()) {
                    Scaffold(modifier = Modifier.fillMaxSize()) { padding ->
                        App(store, Modifier.padding(padding))
                    }
                    Splash()
                }
            }
        }
    }

    /**
     * Sortie de l'application (autre application, écran verrouillé), hors simple rotation : retour en réception si CE
     * téléphone émet, sauf réglage « Rester en émission en quittant l'application » (désactivé par défaut).
     */
    override fun onStop() {
        super.onStop()
        if (isChangingConfigurations) return
        RigHub.leaving(getSharedPreferences("ui", MODE_PRIVATE).getBoolean("keep_tx_background", false))
        Launchers.refresh(this)                                   // raccourcis et widget : stations, dernière utilisée
    }

    override fun onNewIntent(intent: Intent) {
        super.onNewIntent(intent)
        setIntent(intent)
        handleLaunch(intent)
    }

    /**
     * Ouverture par un raccourci de l'icône ou par le widget (étape 476). « Connecter à … » choisit cette station sur
     * l'écran de connexion et se connecte seul si son mot de passe est mémorisé ; RIEN si une connexion est déjà
     * ouverte (jamais de déconnexion par un raccourci). Une connexion ne fait jamais émettre. « Dépanneur » ouvre la
     * page du dépanneur dans le navigateur. Les extras sont retirés : une rotation ne rejoue rien.
     */
    private fun handleLaunch(intent: Intent?) {
        if (intent == null) return
        val id = intent.getStringExtra(Launchers.EXTRA_STATION)
        val open = intent.getStringExtra(Launchers.EXTRA_OPEN)
        intent.removeExtra(Launchers.EXTRA_STATION)
        intent.removeExtra(Launchers.EXTRA_OPEN)
        if (open == Launchers.OPEN_TROUBLESHOOTER) Launchers.openTroubleshooter(this)
        if (id != null && RigHub.ui.value.rig.status == LinkStatus.DISCONNECTED) {
            val store = AccountStore(this)
            if (store.list().any { it.id == id }) {
                store.lastId = id
                launchKey++                                       // écran de connexion refait sur cette station
                autoConnect = id
            }
        }
    }

    private var inviteWidget by mutableStateOf(false)

    /** Invitation à poser le widget : « Plus tard » = redemandé à la prochaine version, « Ne plus demander » = jamais. */
    @Composable
    private fun WidgetInvite() {
        fun close(never: Boolean) {
            getSharedPreferences("ui", MODE_PRIVATE).edit().putInt(WIDGET_ASKED, BuildConfig.VERSION_CODE)
                .apply { if (never) putBoolean(WIDGET_NEVER, true) }.apply()
            inviteWidget = false
        }
        androidx.compose.material3.AlertDialog(
            onDismissRequest = { close(false) },
            title = { androidx.compose.material3.Text(com.rfdiy.openremotetrx.logic.Tr.t("launchers.invite_title")) },
            text = { androidx.compose.material3.Text(com.rfdiy.openremotetrx.logic.Tr.t("launchers.invite_text")) },
            confirmButton = {
                androidx.compose.material3.TextButton(onClick = { close(false); Launchers.pinWidget(this) }) {
                    androidx.compose.material3.Text(com.rfdiy.openremotetrx.logic.Tr.t("launchers.invite_add"))
                }
            },
            dismissButton = {
                androidx.compose.foundation.layout.Row {
                    androidx.compose.material3.TextButton(onClick = { close(true) }) {
                        androidx.compose.material3.Text(com.rfdiy.openremotetrx.logic.Tr.t("launchers.invite_never"))
                    }
                    androidx.compose.material3.TextButton(onClick = { close(false) }) {
                        androidx.compose.material3.Text(com.rfdiy.openremotetrx.logic.Tr.t("launchers.invite_later"))
                    }
                }
            },
        )
    }

    private companion object {
        const val WIDGET_ASKED = "widget_invite_code"
        const val WIDGET_NEVER = "widget_invite_never"
    }

    private var launchKey by mutableIntStateOf(0)
    private var autoConnect by mutableStateOf<String?>(null)

    /**
     * Image d'accueil à l'ouverture de l'application (comme la page web : `splash.webp`, 2 s, un toucher la passe) ;
     * pas à chaque rotation de l'écran. Rien n'est bloqué derrière : la connexion se prépare pendant ce temps.
     */
    @Composable
    private fun Splash() {
        var shown by rememberSaveable { mutableStateOf(true) }
        LaunchedEffect(Unit) { delay(2000); shown = false }
        AnimatedVisibility(visible = shown, exit = fadeOut()) {
            Box(
                Modifier.fillMaxSize().background(Page.FOND_ACCUEIL).clickable { shown = false },
                contentAlignment = Alignment.Center,
            ) {
                Image(
                    painterResource(R.drawable.splash), contentDescription = "openremotetrx",
                    contentScale = ContentScale.Fit, modifier = Modifier.padding(12.dp).clip(RoundedCornerShape(16.dp)),
                )
            }
        }
    }

    private fun granted(permission: String) =
        ContextCompat.checkSelfPermission(this, permission) == PackageManager.PERMISSION_GRANTED

    @Composable
    private fun App(store: AccountStore, modifier: Modifier) {
        val ui by RigHub.ui.collectAsStateWithLifecycle()
        // Autorisations demandées à la connexion : micro (sinon réception seule), notifications (Android 13+).
        val ask = rememberLauncherForActivityResult(ActivityResultContracts.RequestMultiplePermissions()) { pending?.invoke() }
        val connectTo: (com.rfdiy.openremotetrx.core.StationAccount, String) -> Unit = { account, password ->
            val connect = {
                pending = null
                RigHub.connect(this, account, password, useMic = granted(Manifest.permission.RECORD_AUDIO))
            }
            val missing = buildList {
                if (!granted(Manifest.permission.RECORD_AUDIO)) add(Manifest.permission.RECORD_AUDIO)
                if (Build.VERSION.SDK_INT >= 33 && !granted(Manifest.permission.POST_NOTIFICATIONS)) add(Manifest.permission.POST_NOTIFICATIONS)
            }
            if (missing.isEmpty()) connect() else {
                pending = connect
                ask.launch(missing.toTypedArray())
            }
        }
        // Raccourci « Connecter à … » : connexion seule si le mot de passe de cette station est mémorisé
        LaunchedEffect(autoConnect) {
            val id = autoConnect ?: return@LaunchedEffect
            autoConnect = null
            val account = store.list().firstOrNull { it.id == id } ?: return@LaunchedEffect
            val password = store.password(account)
            if (password != null && RigHub.ui.value.rig.status == LinkStatus.DISCONNECTED) connectTo(account, password)
        }
        val lockout = SafeLockout.view(ui.rig)
        if (lockout != null) {
            SafeLockoutScreen(lockout, modifier, onClose = { RigHub.disconnect(this) })   // étape 649
        } else if (ui.rig.status == LinkStatus.DISCONNECTED) {
            key(launchKey) {
                StationScreen(store, ui, modifier, typedPassword, { typedPassword = it }, connectTo)
            }
            if (inviteWidget) WidgetInvite()                      // seulement sur l'écran de connexion, jamais en liaison
        } else {
            RigScreen(ui, modifier, onDisconnect = { RigHub.disconnect(this) })
        }
    }

    private var pending: (() -> Unit)? = null

    /** Dernier mot de passe saisi (jamais écrit sur le téléphone s'il n'est pas « mémorisé »). */
    private var typedPassword = ""
}
