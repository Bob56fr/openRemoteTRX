# Branche d'essai `exp/modele-b` : journal

Page web, modèle B (grand écran en paysage) : cahier `docs/page-modele-b-cahier-des-charges.md`.
Branche préparée à part (dossier `openRemoteTRX-modele-b`) pendant qu'une autre conversation code sur `main` ;
ni numéro d'étape ni version tant qu'elle n'est pas fusionnée (règle des branches d'essai de CLAUDE.md). Tests sur la
tour radio dans un dossier distant à part (`C:\dev\openRemoteTRX-tests-modeleb`, même venv), pour ne pas écraser
celui de `main`.

## 2026-12-15

- Cahier v2 (décisions de l'utilisateur : modèles A / B, page web seulement, fonctions masquables, état de la station
  avant l'authentification, bandeau d'état, ordre des lots).
- **Lot F0 fait** : fenêtre du STOP maintenu en rouge vif. Deux teintes dérivées nouvelles (`stop-voile`,
  `stop-voile-texte`, `palette.stop_alarm`) : couleur d'émission du thème mêlée de rouge pur puis assombrie juste
  assez pour un texte blanc à 4,5:1 (défaut #e62224, Icom #e61313, Yaesu #e61616, Kenwood #e61426) ; bord blanc ;
  barre qui se vide en 3 s (animation CSS, aucune ligne de JavaScript). Avant : voile sombre `tx-voile`.
  Tests : test_themes, test_webclient, test_i18n_page, test_layout* (81 réussis ; le test de la page chargée par le
  faux navigateur a échoué une fois sous charge puis réussi deux fois : instable, pas lié au changement).
  Rendu vérifié dans Chromium (quatre thèmes).

## 2026-12-15 (suite)

- `git merge main` (étape 524 et statistiques) avant F1.
- **Lot F1 fait** :
  - Station : `GET /public-status` → `{"version", "rig"}` sans authentification (`server.public_rig` : on / off /
    unknown, jamais de 500 ni de détail), réglage `[network] public_status = true` (config, exemple, notice de
    station.toml en 4 langues, `docs/acces-distant.md`, `docs/protocole.md`, parité). Test `tests/test_public_status.py`.
  - Page : `#login-screen` après l'image d'accueil, par-dessus la page (z-index 40, sous les fenêtres .keypad) ; il
    reprend les VRAIS éléments (identifiant, mot de passe, langue, reconnexion automatique, Se connecter, dernière
    perte, notes, certificat, page en HTTP) ; voyants Station / Version / Poste lus toutes les 10 s, onglet visible ;
    vert = sain, ambre = injoignable, gris = éteint ou inconnu, jamais de rouge ; message d'erreur sur l'écran ;
    bouton « Micro et son… » / « Retour à la connexion » ; caché pendant une reconnexion automatique. Rubrique
    « Connexion » devenue « Micro, son et liaison » (clé `index.connect_settings_section`, `index.connect_section`
    retirée). Seul `ui.js` change côté logique (client.js intact : l'autre conversation y travaille).
  - Tests : test_public_status, test_webclient (ui_test.js : voyants, Micro et son, reconnexion), test_i18n_page,
    test_station_toml_doc, test_config, test_webrtc, test_themes, test_i18n_client. Rendu vérifié dans Chromium
    (1440 × 900, téléphone 412 px, « Micro et son »).
  - Instable connu : ui_test.js « boutons de commande » (ligne 345, ordre du journal) a échoué une fois sans lien
    avec F1 ; à surveiller.
- À LA FUSION : `depuis` de `network.public_status` dans la notice (version de l'étape), copies par version de
  station.toml regénérées (la copie 0.387.0 a été regénérée sur la branche : à refaire après le changement de
  version), entrée `changes.toml`, guide de l'opérateur (écran de connexion), suite complète.
