// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
package com.rfdiy.openremotetrx.app

import android.content.Context
import android.graphics.Bitmap
import android.graphics.ImageDecoder
import android.net.Uri
import com.google.zxing.client.android.Intents
import com.journeyapps.barcodescanner.ScanOptions
import com.rfdiy.openremotetrx.logic.QrImage

/** Plus grand côté décodé : une photo de 50 Mpx est réduite (mémoire, temps) ; un QR code reste lisible bien en dessous. */
private const val QR_IMAGE_MAX = 2000

/** Texte du QR code d'une image de la bibliothèque, null si illisible ou sans QR code. Hors du fil principal.
 *  Commun à l'appairage d'une station (écran de connexion) et à « Rejoindre un groupe » (étape 425). */
internal fun qrFromImage(context: Context, uri: Uri): String? = runCatching {
    val source = ImageDecoder.createSource(context.contentResolver, uri)
    val bitmap = ImageDecoder.decodeBitmap(source) { decoder, info, _ ->
        decoder.allocator = ImageDecoder.ALLOCATOR_SOFTWARE                      // pixels lisibles (getPixels)
        val big = maxOf(info.size.width, info.size.height)
        if (big > QR_IMAGE_MAX) {
            val k = QR_IMAGE_MAX.toFloat() / big
            decoder.setTargetSize((info.size.width * k).toInt().coerceAtLeast(1), (info.size.height * k).toInt().coerceAtLeast(1))
        }
    }
    val argb = if (bitmap.config == Bitmap.Config.ARGB_8888) bitmap else bitmap.copy(Bitmap.Config.ARGB_8888, false)
    val px = IntArray(argb.width * argb.height)
    argb.getPixels(px, 0, argb.width, 0, 0, argb.width, argb.height)
    QrImage.decode(argb.width, argb.height, px)
}.getOrNull()

/** Réglages du lecteur de QR code à la caméra : QR seul, sans bip, terminal sombre (inversé) ou clair. */
internal fun qrScanOptions(prompt: String): ScanOptions = ScanOptions()
    .setDesiredBarcodeFormats(ScanOptions.QR_CODE)
    .setPrompt(prompt)
    .setBeepEnabled(false)
    .setOrientationLocked(false)
    .addExtra(Intents.Scan.SCAN_TYPE, Intents.Scan.MIXED_SCAN)
