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
import android.widget.RemoteViews
import androidx.core.content.pm.ShortcutInfoCompat
import androidx.core.content.pm.ShortcutManagerCompat
import androidx.core.graphics.drawable.IconCompat
import com.rfdiy.openremotetrx.core.AccountStore
import com.rfdiy.openremotetrx.core.AppLang
import com.rfdiy.openremotetrx.core.StationAccount
import com.rfdiy.openremotetrx.logic.Tr

/**
 * Raccourcis de l'icône (appui long) et widget simple du bureau (décision de l'utilisateur du 2026-12-02, étape 476).
 *
 * Android ne laisse aucune application créer un dossier sur le bureau : les raccourcis de l'icône se glissent un par
 * un sur le bureau, le widget regroupe des boutons. RÈGLE DE SÉCURITÉ : aucun raccourci ni bouton n'émet. Ils ouvrent
 * l'application (écran de connexion, station choisie) ou la page du dépanneur ; l'émission reste un toggle de l'écran
 * de l'application, avec son état confirmé par la station. Le widget n'affiche AUCUN état de la station (décision :
 * rien en arrière-plan, aucune batterie consommée) ; il est seulement remis à jour quand l'application s'ouvre ou se
 * ferme (nom de la dernière station).
 */
object Launchers {
    const val EXTRA_STATION = "com.rfdiy.openremotetrx.STATION"
    const val EXTRA_OPEN = "com.rfdiy.openremotetrx.OPEN"
    const val OPEN_TROUBLESHOOTER = "depanneur"
    const val TROUBLESHOOTER_URL = "https://rf-diy.com/assistance-depannage-pour-openremotetrxwan/"
    /** Raccourcis de stations : les plus utiles d'abord (dernière connectée), le dépanneur en plus. */
    const val MAX_STATIONS = 3

    /** Stations dans l'ordre des raccourcis : la dernière connectée d'abord, puis l'ordre de la liste. */
    fun ordered(list: List<StationAccount>, lastId: String?): List<StationAccount> =
        list.sortedByDescending { it.id == lastId }.take(MAX_STATIONS)

    fun stationIntent(context: Context, id: String): Intent =
        Intent(context, MainActivity::class.java).setAction(Intent.ACTION_VIEW)
            .putExtra(EXTRA_STATION, id).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)

    fun troubleshooterIntent(context: Context): Intent =
        Intent(context, MainActivity::class.java).setAction(Intent.ACTION_VIEW)
            .putExtra(EXTRA_OPEN, OPEN_TROUBLESHOOTER).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_CLEAR_TOP)

    fun openTroubleshooter(context: Context) {
        runCatching {
            context.startActivity(Intent(Intent.ACTION_VIEW, Uri.parse(TROUBLESHOOTER_URL)).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
        }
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
}

/** Widget simple du bureau : « Connecter » (dernière station), « Ouvrir », « Dépanneur ». Aucun état, aucune émission. */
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
                views.setTextViewText(R.id.widget_title, "openRemoteTRX")   // i18n-ok : nom du logiciel
                val connect = if (last != null) Launchers.stationIntent(context, last.id)
                    else Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                views.setTextViewText(R.id.widget_connect,
                    if (last != null) Tr.t("launchers.connect", "name" to last.name) else Tr.t("launchers.open"))
                views.setOnClickPendingIntent(R.id.widget_connect, PendingIntent.getActivity(context, 1, connect, flags))
                views.setTextViewText(R.id.widget_open, Tr.t("launchers.open"))
                views.setOnClickPendingIntent(R.id.widget_open, PendingIntent.getActivity(context, 2,
                    Intent(context, MainActivity::class.java).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK), flags))
                views.setTextViewText(R.id.widget_troubleshooter, Tr.t("launchers.troubleshooter_short"))
                views.setOnClickPendingIntent(R.id.widget_troubleshooter,
                    PendingIntent.getActivity(context, 3, Launchers.troubleshooterIntent(context), flags))
                manager.updateAppWidget(ids, views)
            }
        }
    }
}
