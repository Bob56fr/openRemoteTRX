// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Fenêtre détachée du modèle B (étapes 536-537 et 539, cahier de la page modèle B § 16.2) : chargée dans la fenêtre à part,
// elle la ferme d'elle-même quand la page qui l'a ouverte s'en va (fermée, quittée, rechargée : jeton différent).
// Le navigateur ne laisse pas toujours la page fermer ses fenêtres pendant qu'elle s'en va : la fenêtre s'en charge.
(function () {
  "use strict";   // i18n-ok
  // étape 539 : chargée par detache.html AVANT que la page ne pose son jeton ; 10 s pour le recevoir, sinon fermeture
  let ticks = 0;
  window.setInterval(function () {
    const token = document.documentElement.getAttribute("data-orx-token");
    ticks += 1;
    if (token === null && ticks <= 10) return;
    let alive = false;
    try { alive = token !== null && !!window.opener && !window.opener.closed && window.opener.__orxDetachToken === token; } catch (e) { alive = false; }
    if (!alive) window.close();
  }, 1000);
})();
