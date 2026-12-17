// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.core

import android.content.ContentValues
import android.content.Context
import android.provider.MediaStore
import com.rfdiy.openremotetrx.logic.SstvImage
import com.rfdiy.openremotetrx.logic.Sstvs

/**
 * Images SSTV reçues rangées dans les Photos du téléphone (lot SS1c ; docs/sstv-cahier-des-charges.md § 5.4) : album
 * « openRemoteTRX SSTV » (MediaStore, Android 10+, aucune autorisation), nom AAAA-MM-JJ_HHMMSS_<fréquence>kHz_<mode>.png,
 * renseignements dans la description. Chaque station (compte) garde la liste des images déjà rangées ; la première
 * fois qu'une station est vue, seules les images reçues APRÈS sont rangées (jamais 100 images d'un coup).
 */
class SstvPhotos(context: Context) {
    private val app = context.applicationContext
    private val prefs = app.getSharedPreferences("sstv", Context.MODE_PRIVATE)

    /** Image complète de la galerie de `station` pas encore rangée (et reçue depuis la première visite). */
    fun wanted(station: String, e: SstvImage): Boolean {
        if (e.status != "complete") return false
        val since = prefs.getLong("$station|since", -1L).let { v ->
            if (v >= 0) v else System.currentTimeMillis().also { prefs.edit().putLong("$station|since", it).apply() }
        }
        val at = e.utcMs ?: return false
        return at >= since && e.id !in saved(station)
    }

    private fun saved(station: String): Set<String> = prefs.getStringSet("$station|saved", null)?.toSet().orEmpty()

    /** Range l'image dans Photos ; vrai si elle y est. Gardée en mémoire même en cas d'échec (pas de boucle). */
    fun save(station: String, e: SstvImage, png: ByteArray): Boolean {
        val kept = (saved(station) + e.id).toList().takeLast(500).toSet()    // ids gardés : la galerie en a 100 au plus
        prefs.edit().putStringSet("$station|saved", kept).apply()
        val values = ContentValues().apply {
            put(MediaStore.Images.Media.DISPLAY_NAME, Sstvs.fileName(e))
            put(MediaStore.Images.Media.MIME_TYPE, "image/png")
            put(MediaStore.Images.Media.RELATIVE_PATH, "Pictures/openRemoteTRX SSTV")   // i18n-ok (nom d'album)
            put(MediaStore.Images.Media.DESCRIPTION, Sstvs.entryText(e))
            e.utcMs?.let { put(MediaStore.Images.Media.DATE_TAKEN, it) }
            put(MediaStore.Images.Media.IS_PENDING, 1)
        }
        val resolver = app.contentResolver
        val uri = try { resolver.insert(MediaStore.Images.Media.EXTERNAL_CONTENT_URI, values) } catch (ex: Exception) { null } ?: return false
        return try {
            resolver.openOutputStream(uri)?.use { it.write(png) } ?: return false
            resolver.update(uri, ContentValues().apply { put(MediaStore.Images.Media.IS_PENDING, 0) }, null, null)
            true
        } catch (ex: Exception) {
            resolver.delete(uri, null, null)
            false
        }
    }
}
