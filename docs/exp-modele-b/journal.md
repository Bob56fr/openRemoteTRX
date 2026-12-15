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
