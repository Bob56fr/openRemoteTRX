// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import android.app.PendingIntent
import android.appwidget.AppWidgetManager
import android.appwidget.AppWidgetProvider
import android.content.ComponentName
import android.content.Context
import android.content.Intent
import android.net.Uri
import android.os.Build
import android.view.View
import android.widget.RemoteViews
import androidx.core.content.pm.ShortcutInfoCompat
import androidx.core.content.pm.ShortcutManagerCompat
import androidx.core.graphics.drawable.IconCompat
import com.rfdiy.openremotetrx.core.AccountStore
import com.rfdiy.openremotetrx.core.AppLang
import com.rfdiy.openremotetrx.core.StationAccount
import com.rfdiy.openremotetrx.logic.StationLinks
import com.rfdiy.openremotetrx.logic.Tr

/**
 * Raccourcis de l'icône (appui long) et widget simple du bureau (décisions de l'utilisateur du 2026-12-02, étapes 476
 * et 477).
 *
 * Android ne laisse aucune application créer un dossier sur le bureau : les raccourcis de l'icône se glissent un par
 * un sur le bureau, le widget regroupe des boutons. RÈGLE DE SÉCURITÉ : aucun raccourci ni bouton n'émet. Ils ouvrent
 * l'application (écran de connexion, station choisie), une page de la station dans le navigateur (App Web, Console Web,
 * tableau de bord) ou une page publique ; l'émission reste un toggle de l'écran de l'application, avec son état
 * confirmé par la station. Le widget n'affiche AUCUN état ni AUCUN nom de station (décisions) : rien en arrière-plan,
 * aucune batterie consommée ; il est remis à jour quand l'application s'ouvre ou se ferme.
 */
object Launchers {
    const val EXTRA_STATION = "com.rfdiy.openremotetrx.STATION"
    const val EXTRA_OPEN = "com.rfdiy.openremotetrx.OPEN"
    const val OPEN_TROUBLESHOOTER = "depanneur"
    const val TROUBLESHOOTER_URL = "https://rf-diy.com/assistance-depannage-pour-openremotetrxwan/"
    const val SITE_URL = "https://www.rf-diy.com/"
    const val DISCORD_URL = "https://discord.gg/Sqfst2p5s7"
    const val GITHUB_URL = "https://github.com/Bob56fr/openRemoteTRX"
    /** Ports par défaut des pages de la station (station.toml : [network], [remote_console], [dashboard]). */
    const val WEBAPP_PORT = 8443
    const val CONSOLE_PORT = 8444
    const val DASHBOARD_PORT = 8450
    /** Raccourcis de stations : les plus utiles d'abord (dernière connectée), le dépanneur en plus. */
    const val MAX_STATIONS = 3

    /** Stations dans l'ordre des raccourcis : la dernière connectée d'abord, puis l'ordre de la liste. */
    fun ordered(list: List<StationAccount>, lastId: String?): List<StationAccount> =
        list.sortedByDescending { it.id == lastId }.take(MAX_STATIONS)

    /** Port de l'App Web : celui de l'adresse de la station, sinon 8443. */
    fun webappPort(stationUrl: String): Int =
        runCatching { java.net.URI(stationUrl.trim()).port }.getOrNull()?.takeIf { it > 0 } ?: WEBAPP_PORT

    fun stationIntent(context: Context, id: String): Intent =
        Intent(context, MainActivity::class.java).setAction(Intent.ACTION_VIEW)
            .putExtra(EXTRA_STATION, id).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)

    fun troubleshooterIntent(context: Context): Intent =
        Intent(context, MainActivity::class.java).setAction(Intent.ACTION_VIEW)
            .putExtra(EXTRA_OPEN, OPEN_TROUBLESHOOTER).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)

    fun web(url: String): Intent = Intent(Intent.ACTION_VIEW, Uri.parse(url)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)

    fun openTroubleshooter(context: Context) {
        runCatching { context.startActivity(web(TROUBLESHOOTER_URL)) }
    }

    /** Raccourcis de l'icône et widgets remis à jour (liste des stations, langue). Jamais d'exception. */
    fun refresh(context: Context) {
        runCatching {
            AppLang.apply(context)
            val store = AccountStore(context)
            val stations = ordered(store.list(), store.lastId)
            val icon = IconCompat.createWithResource(context, R.mipmap.ic_launcher)
            val shortcuts = stations.mapIndexed { rank, a ->
                ShortcutInfoCompat.Builder(context, "station-${a.id}")
                    .setShortLabel(a.name.take(24))
                    .setLongLabel(Tr.t("launchers.connect", "name" to a.name).take(48))
                    .setIcon(icon).setIntent(stationIntent(context, a.id)).setRank(rank).build()
            } + ShortcutInfoCompat.Builder(context, "depanneur")
                .setShortLabel(Tr.t("launchers.troubleshooter_short"))
                .setLongLabel(Tr.t("launchers.troubleshooter"))
                .setIcon(icon).setIntent(troubleshooterIntent(context)).setRank(stations.size).build()
            ShortcutManagerCompat.setDynamicShortcuts(context, shortcuts)
        }
        StationsWidget.update(context)
    }

    /** Un widget est-il déjà posé sur le bureau ? */
    fun widgetPlaced(context: Context): Boolean = runCatching {
        AppWidgetManager.getInstance(context).getAppWidgetIds(ComponentName(context, StationsWidget::class.java)).isNotEmpty()
    }.getOrDefault(true)

    /** Le lanceur sait-il poser un widget à la demande de l'application (Android 8 et plus) ? */
    fun canPinWidget(context: Context): Boolean = Build.VERSION.SDK_INT >= 26 && runCatching {
        AppWidgetManager.getInstance(context).isRequestPinAppWidgetSupported
    }.getOrDefault(false)

    /** Demande au lanceur de poser le widget (il affiche sa propre confirmation). */
    fun pinWidget(context: Context) {
        if (Build.VERSION.SDK_INT < 26) return
        runCatching {
            AppWidgetManager.getInstance(context).requestPinAppWidget(ComponentName(context, StationsWidget::class.java), null, null)
        }
    }
}

/**
 * Widget du bureau : « Se connecter à la station » (dernière station, sans son nom), les pages de la station (App Web,
 * Console Web, tableau de bord : même adresse que la station, ports par défaut) et les liens (dépanneur, rf-diy.com,
 * Discord, GitHub). Aucun état, aucune émission.
 */
class StationsWidget : AppWidgetProvider() {
    override fun onUpdate(context: Context, manager: AppWidgetManager, ids: IntArray) = update(context)

    companion object {
        fun update(context: Context) {
            runCatching {
                val manager = AppWidgetManager.getInstance(context)
                val ids = manager.getAppWidgetIds(ComponentName(context, StationsWidget::class.java))
                if (ids.isEmpty()) return
                AppLang.apply(context)
                val store = AccountStore(context)
                val last = Launchers.ordered(store.list(), store.lastId).firstOrNull()
                val flags = PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT
                val views = RemoteViews(context.packageName, R.layout.widget_stations)
                var code = 0
                fun bind(button: Int, label: Int, text: String, intent: Intent) {
                    views.setTextViewText(label, text)
                    views.setOnClickPendingIntent(button, PendingIntent.getActivity(context, ++code, intent, flags))
                }
                views.setTextViewText(R.id.widget_title, "openRemoteTRX")   // i18n-ok : nom du logiciel
                bind(R.id.widget_connect_button, R.id.widget_connect, Tr.t("launchers.connect_station"),
                    if (last != null) Launchers.stationIntent(context, last.id)
                    else Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                // Pages de la station : seulement si une station est enregistrée (même adresse que l'application)
                val webapp = last?.let { StationLinks.consoleUrl(it.url, Launchers.webappPort(it.url)) }
                if (last != null && webapp != null) {
                    views.setViewVisibility(R.id.widget_station_row, View.VISIBLE)
                    bind(R.id.widget_webapp, R.id.widget_webapp, Tr.t("launchers.webapp"), Launchers.web(webapp))
                    bind(R.id.widget_console, R.id.widget_console, Tr.t("launchers.console"),
                        Launchers.web(StationLinks.consoleUrl(last.url, Launchers.CONSOLE_PORT) ?: webapp))
                    bind(R.id.widget_dashboard, R.id.widget_dashboard, Tr.t("launchers.dashboard"),
                        Launchers.web(StationLinks.consoleUrl(last.url, Launchers.DASHBOARD_PORT) ?: webapp))
                } else {
                    views.setViewVisibility(R.id.widget_station_row, View.GONE)
                }
                bind(R.id.widget_troubleshooter_button, R.id.widget_troubleshooter, Tr.t("launchers.troubleshooter_short"),
                    Launchers.troubleshooterIntent(context))
                bind(R.id.widget_site, R.id.widget_site, "rf-diy.com", Launchers.web(Launchers.SITE_URL))   // i18n-ok : adresse
                bind(R.id.widget_discord, R.id.widget_discord, "Discord", Launchers.web(Launchers.DISCORD_URL))   // i18n-ok : nom
                bind(R.id.widget_github, R.id.widget_github, "GitHub", Launchers.web(Launchers.GITHUB_URL))   // i18n-ok : nom
                manager.updateAppWidget(ids, views)
            }
        }
    }
}
