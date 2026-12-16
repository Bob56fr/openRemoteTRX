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

## 2026-12-15 (F2)

- `git merge main` avant F2. ATTENTION : une fusion réécrit les fichiers reçus en CRLF (core.autocrlf=true du
  poste) ; après chaque fusion, réextraire en LF (`git -c core.autocrlf=false -c core.eol=lf rm --cached -rq .`
  puis `… reset --hard`, arbre propre), sinon les tests des pages générées échouent.
- **Lot F2 fait** (modèle B lui-même, sans habillage ni onglets) :
  - `modelb.js` (nouveau, `WEB_FILES`) : `chooseModel` pur (auto = B sur un ordinateur ≥ 1400 × 860 ; choix de
    l'opérateur ; mise en page du designer = A ; changement automatique retenu pendant une émission), `MOVES`
    (éléments déplacés et leur zone), `LOCKED` (PTT, STOP, état, TOT, liaison, « Émission autorisée », #top : jamais
    déplacés, test), `Placement` (déplace, puis remet chaque élément exactement à sa place, ordre inverse).
  - Page : `data-model="b"` sur `#app` + grille CSS (barre du haut, gauche = #top tel quel, centre haut = spectre HF
    toujours ancré, centre bas = rubriques d'outils de #bottom, droite = Mémoires / Amis / Monitoring, bandeau
    d'état) ; centre haut replié sans spectre (déconnecté, station sans spectre) ; Accord masqué ; STOP du spectre
    masqué une fois ancré ; panneau Réglages (Audio, Fonctions, Affichage, Station, Dépannage) ; Déconnecter dans
    la barre ; choix « Modèle de page » sur l'écran de connexion et dans « Affichage » (`trx.model`).
  - Bandeau d'état : lecture seule de ce que la page affiche déjà (#status, #net-bar, #host-bar, #version, heure
    UTC) ; superviseur, rigctld, CI-V NON montrés : la page ne les reçoit pas (rien d'inventé, cahier § 7.8).
  - Tests : `tests/js/modelb_test.js` (+ test_webclient), étape « modèle B » d'ui_test.js (faux pointeur fin :
    `coarseOverride`), suite complète. Rendu vérifié dans Chromium à 1440 / 1920 / 2560, DÉCONNECTÉ seulement :
    rendu connecté (spectre au centre, rubriques à droite) à voir sur une vraie station.
  - Instable connu (antérieur, vu dès F0) : ui_test.js « boutons de commande », « Retour en réception. » écrit par
    client.js quand un état arrive pendant l'étape ; non corrigé ici (client.js : autre conversation).
- RESTE pour F3 : onglets de l'écran multifonction (centre bas), panneau SDR à droite, fonctions masquables.

## 2026-12-15 (F3)

- `git merge main` avant F3.
- **Lot F3 fait** :
  - Écran multifonction : barre d'onglets `#mb-tabs` (zone de grille « tabs » au-dessus des outils), `TABS` de
    modelb.js dans l'ordre validé (SDR, TOS, Journal, Cluster, Audio TX, Enregistrements, Diffusion, FreeDV,
    SELCALL ; FT8 quand il existera) ; un onglet = la rubrique EXISTANTE ouverte (`open`, ses flux suivent comme
    avant), les autres fermées et cachées (`data-mb-tab`) ; titre de la rubrique caché ; pastille rouge sur les
    outils qui peuvent émettre (TOS, Enregistrements, SELCALL) ; onglet mémorisé (`trx.mbtab`) ; une rubrique
    ouverte ailleurs (indicateurs SEL, FDV, DIFFUSION) sélectionne son onglet (événement `toggle`) ; l'état
    ouvert / fermé des rubriques du modèle A est retenu et rendu au retour.
  - Panneau SDR à droite : les réglages réels de la rubrique SDR regroupés dans `#sdr-controls` (index.html),
    déplacé dans `#mb-right-sdr`, affiché seulement quand la rubrique SDR est offerte ; le waterfall reste dans
    l'onglet SDR.
  - Fonctions masquables (modèles A et B) : `MASKABLE` (rubriques des onglets + Mémoires, Amis, Monitoring,
    Breizh, Scrambler, Spatialisation, Console ; jamais l'émission, les alertes, les réglages, Signaler un
    problème : test), liste de cases dans « Affichage » (libellé = titre de la rubrique, aucun texte nouveau par
    fonction), `trx.masked` (JSON nettoyé), `data-masked` = display: none ; masquer n'arrête rien ; les
    indicateurs de la ligne sous le PTT restent visibles (une fonction en marche reste signalée).
  - Test instable corrigé : ui_test.js « boutons de commande » lisait la DERNIÈRE ligne du journal ; un « Retour en
    réception. » (get_state de client.js ~1 s après l'émission de l'étape précédente) peut s'écrire après le refus
    selon la charge ; sur cette branche (étapes plus longues) il échouait une fois sur deux, sur main 0 sur 3.
    L'assertion cherche le refus dans les 3 dernières lignes. Diagnostic par instrumentation provisoire (retirée).
  - Tests : modelb_test.js (onglets, onglet choisi, masquables), étape « modèle B » d'ui_test.js (onglets, onglet
    mémorisé, case décochée = rubrique masquée et onglet retiré, Tout afficher), suite complète. Rendu vérifié dans
    Chromium (déconnecté, rubriques offertes simulées).
- RESTE : F4 (habillage), F5 (grands écrans, deux onglets côte à côte), F7, puis fusion.

## 2026-12-15 (F4)

- `git merge main` avant F4.
- **Lot F4 fait** (habillage, modèle B seulement : tout est sous `data-model="b"`, le modèle A et l'application ne
  changent pas) :
  - Code couleur : « en service » = teinte `--favori` du thème (ambre pour défaut / Icom / Yaesu, jaune pâle pour
    Kenwood) avec un voyant allumé, au lieu du bouton plein cyan ; arrêt = voyant gris ; voyants sur les boutons
    de la colonne de gauche (NR, NB, P.AMP…, EQ, ST…) ; onglet choisi souligné en ambre ; rouge toujours réservé
    à l'émission et au STOP ; état jamais par la couleur seule (voyant + texte).
  - Libellés en clair : variante d'i18n.js (`I18N.setVariant("modelb.alt.")`) : une clé `modelb.alt.<clé>`
    remplace la clé d'origine quand elle existe (« VIT RAP » → « Vitesse rapide », « LARG 5k » → « Largeur 5 kHz »,
    « PIC » → « Crête », « PLAGE » → « Plage », « COUL. S » → « Couleurs S », « CENT » → « Centré »…), 4 langues ;
    textes de la page réappliqués et libellés calculés redessinés au changement de modèle ; `hfscope.modeSettingLabel`
    passe par le catalogue quand il a `hfscope.mode_<m>` (variante seulement : en modèle A, CENT / FIX restent).
  - Chiffres à chasse fixe (`tabular-nums`) dans la colonne de gauche, la barre du haut, le bandeau, la barre du
    spectre.
  - Pas fait : groupes titrés « Réception » / « Émission » dans la colonne de gauche (il faudrait des éléments
    nouveaux dans #top, que la décision 2 garde tel quel) ; à proposer à l'utilisateur.
  - À signaler (antérieur) : dans le thème par défaut, `--erreur` = `--tx` (#e5484d) : une erreur s'affiche dans le
    rouge de l'émission ; le contrôle des thèmes ne l'interdit que pour les thèmes de marque.
  - Tests : i18n_test.js (variante : clés identiques dans les 4 langues, chaque variante remplace une vraie clé,
    retour aux libellés habituels), pages ; rendu vérifié dans Chromium.

## 2026-12-15 (F5)

- **Lot F5 fait** (grands écrans, modèle B seulement) :
  - Deux onglets côte à côte au-delà de 2200 px CSS (`modelb.WIDE_WIDTH`, `tabCount`, `pickTabs`, `chooseTab`) :
    l'onglet choisi et le précédent (mémorisé par appareil, `trx.mbtab2`) ; cliquer un onglet déjà affiché ne
    change rien, un autre remplace le plus ancien des deux ; jamais deux fois le même ; en réduisant la fenêtre,
    retour à un seul (le dernier choisi). Recalculé au redimensionnement.
  - Hauteurs souples : l'onglet affiché occupe toute la zone du centre bas et défile seul ; le waterfall du SDR prend
    la hauteur restante et dessine une ligne par pixel affiché (`sdrRows`, entre 200 = hauteur du modèle A et 800 ;
    l'historique est gardé au redimensionnement) au lieu d'étirer 200 lignes.
  - Fréquence plus grande au-delà de 2200 px : RETIRÉE le 2026-12-16 (coupée sur deux lignes dans la colonne de
    510 px, vu sur la station de démonstration) ; elle garde la taille du modèle A.
  - Mesures dans Chromium (déconnecté, spectre simulé) : 1440 × 900, 1707 × 1067 (2560 × 1600 à 150 %),
    1920 × 1080, 2560 × 1600 : jamais de défilement de la page ; colonnes 389 / 302, 461 / 358, 510 / 403, 510 / 405
    px ; spectre 421 → 795 px de haut et waterfall du SDR 184 → 488 px entre 1440 et 2560 (≈ 2 fois, cahier § 10).
    À 1440 × 900, avec le spectre, l'onglet SDR défile (waterfall à sa hauteur mini 12 rem).
  - Tests : modelb_test.js (onglets côte à côte, lignes du SDR), ui_test.js (2560 → deux onglets, 1920 → un).

## 2026-12-16 (groupes titrés, complément de F4)

- Demande de l'utilisateur : groupes titrés « Réception » / « Émission » dans la colonne de gauche (modèle B).
- Fait sans déplacer aucun élément dans le document (PTT, STOP, autorisation, état restent où ils sont, LOCKED
  inchangé) : deux titres `#mb-group-rx` / `#mb-group-tx` dans #top (masqués en modèle A, clés `modelb.group_rx` /
  `group_tx`, 4 langues) ; en modèle B, #top devient une suite de lignes (flex qui passe à la ligne) et chaque élément
  reçoit un ordre d'affichage ; les rangées de boutons s'ouvrent (`display: contents`) pour que chaque bouton rejoigne
  son groupe.
  - Réception : S-mètre, waterfall audio, NR, NB, P.AMP, ATT, IP+, NOTCH, AGC, FIL, WF, ST, FDV, BZH, diffusion,
    SQL, clarifieur en RIT, banc SQLvox.
  - Émission (repère rouge) : Po / SWR / ALC, COMP, TUNER, PWR, PTT et STOP, « Émission autorisée », EQ, SEL,
    clarifieur en XIT (ΔTX ; décision de l’utilisateur du 2026-12-16, repère `data-clar` posé par ui.js),
    scrambler, état RX/TX et TOT ; alertes et bandeaux ensuite.
  - Visiteur (réception seule) : rangées gardées telles quelles (leur grisé `listener-off` tient à la rangée).
  - Test : modelb_test.js (ordre des groupes dans client.css, PTT / état dans le groupe Émission, titres jamais
    déplacés, masqués en A). Rendu vérifié dans Chromium (1440, 1920).

## 2026-12-16 (F7)

- **Lot F7 fait** pour ce qui ne dépend pas d'une version :
  - Guide de l'opérateur (4 langues), § 4.2 « La page web » : sous-sections « L'écran de connexion » et « Deux
    présentations : modèle A et modèle B » (choix du modèle, disposition du B, onglets, deux côte à côte, groupes
    Réception / Émission, fonctions masquées, jamais de changement pendant une émission, designer = modèle A) ;
    `build_user_guide.py` relancé. Libellés repris des catalogues de la page.
  - `docs/parite-web-android.md` : trois lignes (modèle de page, disposition du B, fonctions masquées) ; Android
    absent volontairement (décision du 2026-12-15).
- **À LA FUSION** (la fusion prend un numéro d'étape et une version) : ajouter en tête de
  `trxstation/changes/changes.toml` l'entrée ci-dessous (version et date de l'étape), puis `build_changes_doc.py` ;
  `depuis` de `network.public_status` ; notice de station.toml, console, `build_changes_doc.py` après le changement
  de version ; `docs/historique.md`, CLAUDE.md (État actuel, ligne « PAGE WEB MODÈLE B » dans En attente si
  besoin) ; suite complète.

```toml
[[change]]
date = "AAAA-MM-JJ"
version = "X.Y.Z"
type = "nouveaute"
postes = ["*"]
fr = "Page web : écran de connexion qui montre l'état de la station avant le mot de passe, et nouveau modèle B pour les grands écrans d'ordinateur en paysage (spectre au centre, outils en onglets, groupes Réception / Émission, fonctions masquables). Choix Automatique / A / B dans « Modèle de page » ; le modèle A reste la page habituelle. Le compte à rebours du STOP maintenu passe en rouge vif."
en = "Web page: login screen showing the station status before the password, and a new model B for large landscape computer screens (spectrum in the centre, tools in tabs, Receive / Transmit groups, functions that can be hidden). Choose Automatic / A / B in \"Page model\"; model A stays the usual page. The held-STOP countdown is now bright red."
de = "Webseite: Anmeldebildschirm mit dem Zustand der Station vor dem Passwort und neues Modell B für große Computerbildschirme im Querformat (Spektrum in der Mitte, Werkzeuge in Registerkarten, Gruppen Empfang / Senden, ausblendbare Funktionen). Wahl Automatisch / A / B unter „Seitenmodell“; Modell A bleibt die gewohnte Seite. Der Countdown des gehaltenen STOP ist jetzt leuchtend rot."
es = "Página web: pantalla de conexión que muestra el estado de la estación antes de la contraseña, y nuevo modelo B para pantallas grandes de ordenador en horizontal (espectro en el centro, herramientas en pestañas, grupos Recepción / Transmisión, funciones que se pueden ocultar). Elección Automático / A / B en «Modelo de página»; el modelo A sigue siendo la página habitual. La cuenta atrás del STOP mantenido pasa a rojo vivo."
```

## 2026-12-16 (station de démonstration)

- Démonstration avant la fusion : passerelle de la branche sur le faux rigctld (`trxstation.devtools.fake_rigctld`,
  aucun poste réel), en 127.0.0.1:18443 (HTTP, `localhost` = contexte sûr), dossier à part (TRX_REMOTE_HOME), lancée
  sur le PC de travail (le tunnel SSH vers la tour radio était coupé à chaque connexion de la page). Ni spectre HF ni
  SDR (pas de source factice) : centre haut replié, pas d'onglet SDR.
- Vu connecté : écran de connexion avec les voyants réels (station, version, poste allumé) ; groupes Réception /
  Émission ; deux onglets côte à côte à 2560. Corrigé : fréquence coupée à 2560 (grossissement retiré), spectre de
  l'audio reçu (`blk-audiodock`, `audio-dock`) rangé dans Réception.
- Bandes et modes (`tune-dock`) : restent en bas de la colonne, après le groupe Émission (décision de l’utilisateur du
  2026-12-16).
