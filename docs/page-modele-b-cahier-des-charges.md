# Page web, modèle B (grand écran en paysage) : cahier des charges

Version 2 (2026-12-15, sans numéro d'étape : rédigée pendant qu'une autre conversation travaillait dans le dépôt ;
le numéro est pris au commit). Aucun code. Demande et décisions de l'utilisateur du 2026-12-15 (§ 2).
Historique : v1 (même jour, nom de travail « Façade », 8 questions) ; v2 = réponses de l'utilisateur intégrées.

Maquette de travail (artefact privé de l'utilisateur) : https://claude.ai/artifact/48FWJBhhd9ukQmjU1dd6z4 (elle
porte encore le nom de travail « Façade » et le choix « Classique / Façade » : lire « modèle A / modèle B »).
**La maquette invente des éléments** (indicatifs, réglages du SDR, voyants de l'écran de connexion, contenu du
bandeau d'état…). Elle fixe la DISPOSITION et l'HABILLAGE, pas le contenu : le contenu de chaque zone est celui de
la page actuelle (`trxstation/gateway/api/static/index.html`), inventorié au § 4 et réparti au § 7.

## 1. But

En paysage sur un grand écran, la page actuelle fait « fouillis » et ne ressemble pas à l'interface d'un appareil
semi-professionnel (avis de l'utilisateur, capture du 2026-12-15) :

- tous les boutons allumés sont en cyan plein : on ne voit pas d'un coup d'œil ce qui est en service ;
- 25 rubriques dépliantes en une seule colonne mélangent le trafic (mémoires, journal, cluster) et les réglages
  (connexion, audio, spatialisation, diagnostic) ; la rubrique « Connexion » est perdue au milieu des autres ;
- abréviations obscures (« VIT RAP », « COUL. S », « CENT ») ;
- la fenêtre rouge du STOP maintenu est d'un rouge trop sombre.

Le **modèle B** est une seconde disposition de la MÊME page, pensée pour les écrans de 1440 × 900 à 2560 × 1600 et
au-delà : trois zones fixes comme la face avant d'un appareil, un écran multifonction, des réglages rangés à part.

## 2. Décisions de l'utilisateur (2026-12-15)

1. **Noms des modèles de page** : des noms simples, d'autres modèles viendront peut-être. **Modèle A** = la page
   actuelle ; **modèle B** = celui de ce cahier. Quand le designer permettra à l'opérateur de créer son propre
   modèle, il lui donnera le nom qu'il veut, de longueur limitée (§ 6.3). Le nom de travail « Façade » est
   abandonné (il était déjà pris par la façade reconstituée du traceur CAT).
2. **Colonne de gauche inchangée** : elle garde l'architecture ACTUELLE, dans le même ordre (§ 7.2). Seul
   l'habillage change.
3. **Centre** : spectre et waterfall HF du poste en haut ; en bas, à la place du waterfall du SDR, un **écran
   multifonction à onglets** (§ 7.4). Liste et ordre du § 7.4 validés, FreeDV et SELCALL compris.
4. **Droite** : listes courtes et **panneau de commande du SDR** (§ 7.5).
5. **Plusieurs modèles sur la même URL**, choisis au moment de la connexion (§ 6).
6. **Écran de connexion dédié, comme sur Android**, juste après l'image de démarrage, au lieu de la rubrique
   « Connexion » au milieu des autres (§ 6.1) ; il **affiche l'état de la station avant l'authentification**
   (joignable, version, poste allumé) (§ 6.1.1).
7. **Fenêtre du STOP maintenu d'un rouge plus vif** (§ 9).
8. **Écrans d'au moins 2560 × 1600** à prendre en compte (§ 10).
9. **On se concentre sur la page web** : l'application Android n'est pas concernée par ce cahier (habillage, STOP
   maintenu, écran de connexion : la page seulement).
10. **Fonctions masquables** : dans les réglages, l'opérateur choisit les fonctions affichées ou masquées (§ 7.7).
11. **STOP de la barre du spectre HF** masqué quand le spectre est ancré dans le modèle B, le STOP de gauche restant
    visible (§ 7.3).
12. **Bandeau d'état en bas de l'écran** : oui (§ 7.8).
13. **Ordre des lots** : F0 et F1 d'abord (utiles à tous les modèles), puis F2 à F5 ; FT8 (F6) quand ce mode sera
    codé, avec son propre cahier (§ 12, § 14).
14. **FT8 décodé sur la station, comme FreeDV** (§ 12).

## 3. Points à signaler (avis de Claude)

- **Une seule page, un seul client.js.** Le modèle B NE DOIT PAS être une seconde page : il déplace les éléments
  existants (mêmes identifiants, mêmes gestionnaires) dans une autre grille, par une classe sur `#app` et du CSS,
  comme le font déjà `#app.landscape` (client.css) et les étapes 517-518 (bandes, modes et accord fin déplacés en
  paysage large). PTT, STOP, battements, refus, TOT, « Émission autorisée » restent donc UN SEUL code dans tous les
  modèles. Une page dupliquée serait un risque pour la sécurité d'émission et pour la parité.
- **Le designer existe déjà** (`static/layout.js`, `trxstation/layout/`, `docs/mises-en-page.md`) : il déplace lui
  aussi les éléments de la page dans une grille, avec des widgets de sécurité verrouillés (PTT, état d'émission,
  liaison, « Émission autorisée »). Le modèle B en reprend le principe et les garde-fous (écran de sécurité si un
  widget verrouillé manque). À terme, les modèles A et B et ceux de l'opérateur sont des entrées d'une même liste
  (§ 6.3).
- **Le réglage existe déjà** : rubrique « Affichage », choix « Disposition » (`index.layout_select_*` : auto,
  portrait, paysage). Le choix du modèle s'y range ; l'écran de connexion n'en est qu'un raccourci.
- **État de la station avant l'authentification** (décision 6) : c'est une information donnée à QUICONQUE atteint
  la page, y compris depuis Internet quand le port est exposé. La version permet de savoir quelle faille connue
  viser ; « poste allumé » dit si la station est occupée. Mesures proposées au § 6.1.1 (réponse minimale, réglage
  pour la couper, rien d'autre que les trois informations).
- **Aucune règle de sécurité d'émission ne change** (§ 11). Aucune commande du protocole client ne change, sauf
  pour FT8 (fonction nouvelle, cahier à part, § 12) ; seule addition côté station : la route d'état publique
  (§ 6.1.1).
- **Le STOP de la barre du spectre HF est un vrai STOP d'émission** (`hf-stop`, « Coupe l'émission (toujours
  possible) ») : il reste OBLIGATOIRE en plein écran et dans le modèle A ; masqué seulement quand le spectre est
  ancré dans le modèle B, où le STOP de gauche est toujours visible (décision 11).
- **Masquer une fonction n'est pas l'arrêter** (§ 7.7) : une diffusion en direct ou une rediffusion lancée puis
  masquée continue ; son état doit rester visible ailleurs.

## 4. Existant : la page actuelle, modèle A (relevé du 2026-12-15, station 0.381.0)

### 4.1 Partie haute (`header#top`, toujours visible)

Dans l'ordre du fichier :

| Bloc | Contenu réel |
| --- | --- |
| `.line1` | `#tx-flag`, `#mode-pill` (touche USB-D ⇄ LSB-D), `#passband`, lien `#site-link`, `#net-bar` (liaison), `#host-bar` (machine de la station), `#status`, `#presence` (visiteurs), `#version` |
| `#net-detail` | détail de la liaison, statistiques 30 jours |
| `#blk-freq` | bandeaux (`#listener-badge`, `#presence-banner`, `#replay-banner`, `#rig-alert`, `#rigsettings-line`), `#freq` (touche = saisie, glisser un chiffre = réglage), `#sdr-line` (fréquence écoutée par le SDR), `#mixvu` (niveaux TRX / SDR), `#freq-steps` (accord fin, étape 518), `#voyants`, `#reconnect` |
| `#blk-smeter` | S-mètre, marque du squelch, crête ; `#ssdr-row` (S-mètre du SDR) |
| `#txzone` | Po, SWR, ALC (touche = waterfall de l'audio reçu) |
| `#waterfall` | waterfall de l'audio reçu et ses boutons (VIT, LARG, GAIN, PIC) |
| `.chips` | NR, NB, P.AMP, ATT, IP+, NOTCH, AGC, COMP, FIL, TUNER, PWR (selon le poste) |
| `.pttrow` | `#ptt`, `#stop` (maintenu 3 s : déconnexion ou arrêt du TRX), `#stop-countdown` |
| `.subrow` | `#blk-armed` « Émission autorisée », WF, SEL, EQ, ST, SCRAMBLER, BZH, FDV, DIFFUSION, `#blk-sql`, `#blk-clar` (ΔTX / RIT) |
| `#sqlvox-bench` | banc du SQLvox (si la station l'offre) |
| `.statusline` | `#ptt-state` (RÉCEPTION / ÉMISSION), `#tot` |
| bandeaux | `#local-banner` (opérateur sur place, « Reprendre la main »), `#temp-banner`, `#power-banner` (« Allumer le poste ») |
| docks paysage | `#blk-hfdock` « Waterfall HF permanent », `#blk-audiodock` « Spectre audio permanent », `#audio-dock`, `#tune-dock` (bandes et modes, étape 517), `#rc-dock` « Ouvrir la console » |
| fin | `#mode-hint`, `#fault` |

Hors de `#top` : `#safe-screen` (interface non disponible), `#hf-dock` (spectre HF ancré en paysage large).

### 4.2 Partie basse (`main#bottom`, défile) : 25 rubriques

`sec-connect` Connexion · `sec-console` openRemoteTRX Console · `sec-tune` Accord (petit waterfall, bandes, pas,
saisie de fréquence, modes) · `sec-memories` Mémoires · `sec-sdr` SDR (dont `sdr-calib` Étalonnage) ·
`sec-journal` Journal de trafic · `sec-friends` Amis · `sec-monitoring` Monitoring · `sec-diffusion` Diffusion en
direct · `sec-audio` Audio · `sec-spatial` Spatialisation (stéréo) · `sec-voice` Égaliseur paramétrique ·
`sec-replay` Rediffusion d'un enregistrement · `sec-selcall` SELCALL · `sec-freedv` FreeDV · `sec-breizh` Breizh
Audio Box · `sec-scrambler` Scrambler · `sec-swr` Mesure de TOS · `sec-net` Qualité du réseau ·
`sec-instruments` Mesures du poste · `sec-display` Affichage · `sec-cluster` Cluster DX · `sec-diag` Diagnostic et
journal · `sec-cattrace` Traceur CAT · `sec-bug` Signaler un problème.

Classes à respecter partout : `listener-off` / `listener-hide` (visiteurs en réception seule), `hidden` posé par
ui.js selon `hello.features` (une fonction absente de la station ne s'affiche jamais).

## 5. Principe technique

1. `index.html` reste la seule page ; le modèle B = attribut `data-model="b"` sur `#app` (fait au lot F2 : une classe aurait cassé les tests `className === "landscape"` de hfscope.js) + grille CSS à zones nommées
   (`top-bar`, `left`, `scope`, `tools`, `right`, `status-bar`) + déplacement des blocs au démarrage et au
   changement de modèle (fonction pure testée sous Node, comme `buildPlan` de layout.js).
2. Un élément de commande n'existe qu'UNE fois : on le déplace, on ne le copie jamais (ui.js le met à jour par son
   identifiant). Seul le bandeau d'état (§ 7.8) est un nouvel affichage, en lecture seule.
3. Les rubriques deviennent des **onglets** (§ 7.4) ou des **panneaux** (§ 7.5, § 7.6) : même `<details>` /
   même contenu, présentés autrement (en-tête d'onglet au lieu du `<summary>`).
4. Retour au modèle A = remise des éléments à leur place d'origine, sans recharger la page, sans couper la
   connexion, sans toucher à l'émission.
5. Les flux coûteux (spectre HF, waterfall du SDR) suivent la règle actuelle : ils ne sont demandés que lorsqu'ils
   sont affichés (onglet visible, case « permanent » cochée).
6. Identifiants techniques : `trx.model` = `auto` / `a` / `b` (localStorage), `data-model="b"`, zones `#mb-*`,
   script `modelb.js`, clés i18n `modelb.*`. Jamais `facade` (pris par le traceur CAT).

## 6. Écran de connexion et choix du modèle

### 6.1 Écran de connexion (tous les modèles)

Affiché juste après l'image de démarrage (`splash.webp`), avant la page, comme l'écran « Stations » de l'application
Android. Il reprend le contenu RÉEL de `sec-connect`, trié :

| Sur l'écran de connexion | Ailleurs (Réglages, § 7.6) |
| --- | --- |
| État de la station (§ 6.1.1) | Micro (`use-mic`, `mic-select`), sortie audio (`out-select`), profil micro, écho, bruit (`mic-*`) |
| Identifiant (`client-id`), mot de passe (`password`) et la mention « mot de passe non enregistré » | « Écran toujours allumé » (`keep-awake`) |
| Langue (`lang-select`) | Alertes sonores (`alert-select`, `alert-test`) |
| **Modèle de page : A / B** (puis ceux de l'opérateur, § 6.2) | Bandes favorites (`fav-bands`) |
| Reconnexion automatique (`reconnect-select`) | « Ignorer l'avertissement du poste » (`ignore-rig-warning`) |
| Aide au certificat (`ca-hint`, `ca-link`) et avertissement « page non sécurisée » (`insecure`) | Visiteurs (`blk-listeners`) : rubrique d'administration |
| Bouton Connecter (`connect`) ; dernière perte de liaison (`loss-last`, `loss-open`) | |

- Bouton « Se déconnecter » (`disconnect`) : dans la barre du haut (modèle B) ou dans « Réglages » (modèle A), et
  toujours par le STOP maintenu. Après déconnexion, retour à l'écran de connexion.
- La reconnexion automatique (`#reconnect`) ne repasse PAS par l'écran de connexion.
- Visiteurs : même écran ; les modèles s'y appliquent avec les mêmes classes `listener-*`.
- La rubrique « Connexion » (`sec-connect`) devient « Micro, son et liaison » (réglages restants, Se déconnecter)
  dans le modèle A ; elle ira dans Réglages au modèle B.
- Micro, sortie et profil du micro sont lus AU MOMENT de la connexion : un bouton « Micro et son… » de l'écran de
  connexion l'écarte le temps de régler (rubrique ouverte), un bouton « Retour à la connexion » le rappelle.
- Pendant une reconnexion automatique, l'écran reste caché (la page et son bandeau « RECONNEXION… » restent
  visibles) ; reconnexion abandonnée ou annulée : l'écran revient, avec la dernière perte de liaison.
- Erreurs de connexion (identifiants refusés, accès refusé…) : affichées sur l'écran (`#login-msg`), en plus du
  journal.

#### 6.1.1 État de la station avant l'authentification (décision 6)

Trois voyants, rafraîchis toutes les ~10 s tant que l'écran est affiché :

| Voyant | Source | Valeurs |
| --- | --- | --- |
| Station joignable | la réponse elle-même (et sa durée) | joignable / injoignable |
| Version | version de la station | `v0.388.0` (la page est servie par la station : pas de comparaison) |
| Poste | état d'alimentation connu de la passerelle (`gateway/power.py`) | allumé / éteint / inconnu |

- Route nouvelle, en lecture seule, sans authentification : `GET /public-status`, réponse JSON minimale
  `{"version", "rig"}` (`rig` = `on` / `off` / `unknown`). RIEN d'autre : ni indicatif, ni fréquence, ni mode, ni nom
  de la machine, ni utilisateur connecté, ni « en émission ». Erreur interne = `{"version": "", "rig": "unknown"}`.
- Réglage de la station (Pi uniquement) `[network] public_status = true` (défaut, décision de l'utilisateur) ; à
  `false`, la route répond 404 et l'écran n'affiche que « joignable » (la station a répondu).
- Réponse lue dans l'état déjà tenu par la passerelle (`CatLink.state`), sans commande au poste : aucun calcul, donc
  pas de freinage propre (comme `/health` et `/config`) ; aucun journal ni alerte par appel.
- À documenter dans `docs/acces-distant.md`, `docs/protocole.md` et la notice de `station.toml` (nouveau réglage).
- Voyants affichés avec du texte (jamais la couleur seule).

### 6.2 Choix du modèle

- Valeurs : **modèle A** (page actuelle, portrait ou paysage selon « Disposition ») et **modèle B** ; plus tard,
  les modèles de l'opérateur (§ 6.3).
- Mémorisé dans le navigateur (localStorage), un choix par appareil ; modifiable à tout moment dans « Affichage ».
- Proposition par défaut : B si la fenêtre fait au moins ~1400 × 860 px CSS en paysage et que l'appareil est
  un ordinateur (`detectDevice` = `desktop`) ; sinon A. Le choix de l'opérateur l'emporte.
- Fenêtre devenue trop petite (redimensionnement, échelle d'affichage) : repli automatique sur A tant qu'elle est
  petite, retour à B ensuite ; jamais pendant une émission (le repli attend le retour en réception, la page reste
  utilisable entre-temps).

### 6.3 Modèles créés par l'opérateur (plus tard, avec le designer)

- A et B sont fournis, non modifiables, non effaçables. L'opérateur peut en dériver un modèle à lui (designer).
- **Nom libre** choisi par l'opérateur : 1 à 24 caractères affichés, espaces en tête et en fin retirés, caractères
  de contrôle refusés, unique dans sa liste (sans tenir compte de la casse) ; « A » et « B » réservés. Affiché tel
  quel (échappé), jamais interprété.
- Mêmes garde-fous que le designer aujourd'hui : widgets de sécurité verrouillés, écran de sécurité si l'un manque.
- Ce point n'est PAS dans les lots F0 à F5 : il viendra avec une évolution du designer (cahier ou lot à part).

## 7. Les zones du modèle B

### 7.1 Barre du haut (fine)

Nom de la station et poste, heure UTC, **Réglages** (§ 7.6), **Se déconnecter**. Rien d'autre : l'état de la
liaison reste dans la colonne de gauche (décision 2).

### 7.2 Colonne de gauche : `#top` TEL QUEL

Même contenu, même ordre qu'au § 4.1 (dont les docks des étapes 517-518 : bandes, modes, accord fin, cases
« permanent », spectre audio, « Ouvrir la console »). Largeur 400 à 520 px selon l'écran ; elle défile seule si
l'écran est bas. Seul l'habillage change (§ 8).

### 7.3 Centre haut : spectre et waterfall HF du poste

Le contenu de `#hf-dock` (hfscope.js, waterfall.js, spots.js) avec sa barre réelle : SPOTS, LISTE, VFO, GAIN,
PLAGE, COUL. S, et la ligne « Poste : » (CENT, largeur, REF −/+, vitesse). Libellés en clair (§ 8). La hauteur suit
l'écran (§ 10). **STOP de la barre (`hf-stop`) masqué** quand le spectre est ancré dans le modèle B (le STOP de
gauche est toujours visible) ; il revient dès que le spectre passe en plein écran ou dans le modèle A.

### 7.4 Centre bas : écran multifonction

Une barre d'onglets ; un seul onglet affiché (deux côte à côte au-delà de ~2200 px, § 10). Onglet choisi mémorisé
par appareil. Chaque onglet est une rubrique EXISTANTE, déplacée. Liste et ordre validés par l'utilisateur :

| Onglet | Rubrique(s) réelle(s) | Repère sur l'onglet |
| --- | --- | --- |
| SDR | `sec-sdr` : waterfall et écoute (la partie réglages va à droite, § 7.5) | `#sdr-badge` |
| TOS | `sec-swr` | pastille rouge : peut émettre |
| FT8 | **nouveau** (§ 12) ; onglet absent tant que FT8 n'existe pas | nombre de décodés |
| Journal | `sec-journal` | `#jr-badge` |
| Cluster | `sec-cluster` | `#cluster-dot` |
| Audio TX | `sec-voice` (égaliseur et effets de voix) ; bips de fin et SELCALL de fin s'ils ont un réglage dans la page | — |
| Enregistrements | `sec-replay` (rediffusion d'un enregistrement) ; enregistrement HIFI quand il existera (`docs/enregistrement-hifi-cahier-des-charges.md`) | pastille rouge : peut émettre |
| Diffusion | `sec-diffusion` | `#dif-badge` ; rouge vif en direct |
| FreeDV | `sec-freedv` | — |
| SELCALL | `sec-selcall` | pastille rouge : peut émettre |

- Un onglet n'apparaît que si sa rubrique est offerte par la station (`hidden` / `hello.features`), permise au
  rôle (visiteur, opérateur, administrateur) et non masquée par l'opérateur (§ 7.7).
- **Pastille rouge** = l'outil peut lancer une émission. C'est TOUJOURS une prise d'émission normale du client, déjà
  écrite pour chaque outil (TOS : `docs/tos-cahier-des-charges.md` ; SELCALL ; rediffusion) ; l'onglet ne change
  rien à ces règles.
- Changer d'onglet n'émet rien, n'arrête rien : une mesure de TOS ou une rediffusion en cours continue (son état
  reste visible par `#ptt-state`, `#tot` et une pastille clignotante sur son onglet) ; le STOP de gauche coupe tout.
- Les indicateurs de la `.subrow` (SEL, BZH, FDV, DIFFUSION, SCRAMBLER) ouvrent l'onglet ou le panneau voulu au lieu
  de dérouler une rubrique.

### 7.5 Colonne de droite

En haut, onglets courts : **Mémoires** (`sec-memories`), **Amis** (`sec-friends`), **Monitoring**
(`sec-monitoring`), **Scan** (quand la page du scan existera, lot SC5). En bas, le **panneau de commande du SDR** :
les réglages RÉELS de `sec-sdr` (ceux que la station expose aujourd'hui ; la maquette en invente), affiché quand le
module SDR est en marche. Largeur 300 à 420 px.

### 7.6 Réglages (panneau latéral ouvert depuis la barre du haut)

Rubriques rangées par thème, même contenu qu'aujourd'hui :

- **Audio** : `sec-audio`, `sec-spatial`, et les réglages micro / sortie retirés de l'écran de connexion (§ 6.1).
- **Fonctions** : `sec-breizh`, `sec-scrambler`, et le choix des fonctions affichées (§ 7.7).
- **Affichage** : `sec-display` (avec le choix du modèle), `sec-instruments`.
- **Station** : `sec-console`, visiteurs (`blk-listeners`), alertes, bandes favorites, « Écran toujours allumé ».
- **Dépannage** : `sec-net`, `sec-diag`, `sec-cattrace` (administrateurs), `sec-bug`.

`sec-tune` (Accord) disparaît dans le modèle B : ses éléments sont déjà dans la colonne de gauche depuis l'étape 517
(bandes, modes, pas) ; la saisie directe se fait en touchant la fréquence (`#freq`) ; le petit waterfall
(`blk-miniwf`) n'a pas lieu d'être à côté du grand.

### 7.7 Fonctions affichées ou masquées (décision 10, modèles A et B)

- Liste de cases dans Réglages › Fonctions : une par fonction FACULTATIVE offerte par la station (onglets du § 7.4,
  Mémoires, Amis, Monitoring, Scan, Breizh Audio Box, Scrambler, Spatialisation, Cluster, Console…), avec
  « Tout afficher ». Mémorisé par appareil (localStorage), comme le choix du modèle.
- Masquée = onglet, rubrique et indicateur de la `.subrow` retirés de l'affichage, dans le modèle A (rubrique de la
  partie basse) comme dans le modèle B.
- **Jamais masquables** : PTT, STOP, `#ptt-state`, `#tot`, `#status`, « Émission autorisée », les bandeaux d'alerte
  (§ 11), l'écran de connexion, Réglages, Se déconnecter, Signaler un problème.
- **Masquer n'arrête rien** et ne change aucun réglage de la station : une fonction en marche (diffusion en direct,
  rediffusion, Breizh Audio Box, scrambler, mesure de TOS…) reste signalée par son indicateur de la `.subrow` ou
  par le bandeau d'état, même masquée ; une fonction en émission reste coupée par le STOP de gauche.
- Une fonction absente de la station n'apparaît pas dans la liste (`hello.features`).

### 7.8 Bandeau d'état en bas (décision 12)

Ligne fine, en lecture seule, toujours visible dans le modèle B. Contenu = des états que la page REÇOIT DÉJÀ
(inventaire exact au lot F2 ; la maquette en invente) : liaison (latence), machine de la station (`#host-bar` :
charge, température), superviseur, rigctld / CAT, SDR, fonctions en marche (diffusion, rediffusion…), heure UTC.
Un état qui n'existe pas aujourd'hui côté station n'est PAS inventé pour l'occasion (lot à part si besoin). Clic sur
un élément = ouvre le panneau correspondant (Dépannage, SDR…). N'émet rien.

## 8. Habillage (page web ; modèle B)

Fait pour le modèle B (décision 9 : page web seulement, pas l'application). Le modèle A garde son aspect ; un
élément de la colonne de gauche est le MÊME dans les deux modèles, son habillage est donc posé par la classe
`#app.model-b` (pas de changement visible dans le modèle A).

- **Un code couleur** : ambre = en service (voyant + texte), gris = arrêt, **rouge réservé à l'émission et au
  STOP**, vert = état sain. Plus de bouton en couleur pleine pour un simple « en service ». L'état ne repose jamais
  sur la couleur seule (voyant + graisse du texte).
- Passer par les rôles de couleur du thème existant (`theme.js`, rôles du designer : `accent`, `measure`, `alert`,
  `emission`) pour que les chartes Icom / Yaesu / Kenwood suivent ; contraste 4,5:1 pour le texte, 3:1 pour le
  reste (règle du designer).
- Chiffres en police à chasse fixe (fréquence, mesures, tableaux).
- **Libellés en clair**, dans les quatre langues : « VIT RAP » → « Vitesse », « COUL. S » → « Couleurs S »,
  « CENT » → « Centré », « LARG 5k » → « Largeur 5k », etc. Nouvelles clés propres au modèle B dans
  `page.<langue>.json` (les libellés courts du modèle A et de l'application restent).
- Groupes titrés là où la place le permet (« Réception », « Émission »…), sans changer l'ordre de la colonne de
  gauche.

## 9. Fenêtre du STOP maintenu (page web, tous les modèles)

`#stop-countdown` : fond **rouge vif #DC2626**, texte blanc (contraste 4,8:1), compte à rebours en grand, barre de
progression, textes existants (`powerviews.hold_question`, `hold_left`, `hold_release`, `hold_disconnect`,
`hold_power`). Correction indépendante du modèle B : premier lot (§ 14). L'équivalent Android n'est pas dans ce
cahier (décision 9) ; à noter dans `docs/en-attente.md` si l'utilisateur le veut aussi pour l'application.

## 10. Tailles d'écran

| Fenêtre (px CSS) | Comportement |
| --- | --- |
| < ~1400 × 860 | modèle A proposé ; B possible si l'opérateur le force, colonne de droite repliée en onglets |
| 1440 × 900 (référence) | gauche ~400, droite ~300, centre le reste ; la colonne de gauche peut défiler |
| 1920 × 1080 | tout visible sans défilement |
| 2560 × 1600 (échelle 100 %) | gauche ~520, droite ~420 ; fréquence plus grande ; chaque waterfall ~2 fois plus haut ; deux onglets côte à côte possibles |

- Les hauteurs des waterfalls suivent la hauteur restante (jamais de hauteur fixe) ; échelle Windows 125 % / 150 %
  comprise (2560 × 1600 à 150 % ≈ 1707 × 1067 px CSS).
- Taille du texte : réglage existant « Taille du texte » (`text_size_*`).

## 11. Sécurité (rien ne change)

- PTT en bascule, état tenu par la station, battements, TOT, verrou mono-client, opérateur sur place, retour en
  réception à la déconnexion : inchangés, mêmes éléments, même code.
- PTT, STOP, `#ptt-state`, `#status`, « Émission autorisée » visibles en permanence dans le modèle B (comme les
  widgets verrouillés du designer) et jamais masquables (§ 7.7) ; sinon, écran de sécurité.
- Changer de modèle, d'onglet, masquer une fonction ou ouvrir les Réglages ne fait aucune action sur le poste.
- Toutes les alertes (`#rig-alert`, `#local-banner`, `#power-banner`, `#temp-banner`, `#fault`, `#mode-hint`,
  `#reconnect`, `#safe-screen`) gardent leur place dans la colonne de gauche ou par-dessus la page.
- La route d'état publique (§ 6.1.1) est en lecture seule et ne touche ni au poste ni à la passerelle au-delà de la
  lecture d'un état déjà connu.

## 12. FT8 (fonction nouvelle, cahier à part, quand elle sera codée)

- Décodé **sur la station**, comme FreeDV (`trxstation/freedv/`) : la page et l'application en profitent toutes
  les deux, sans calcul dans le navigateur.
- Première version en **réception seule** : décodés par cycle de 15 s (UTC, dB, DT, Hz, message), filtres « CQ » /
  « mon indicatif », clic sur un CQ = QSO préparé dans le journal de trafic.
- Répondre en émission : plus tard ; ce sera une prise d'émission normale du client (mêmes règles que SELCALL / TOS).
- Points à traiter dans `docs/ft8-cahier-des-charges.md` : bibliothèque de décodage et sa licence (compatible
  AGPL), charge processeur sur un Raspberry Pi, mode DATA du poste, module du bus, commandes du protocole,
  `hello.features`, parité Android.
- L'onglet FT8 du modèle B n'apparaît que lorsque la station offre FT8.

## 13. Tests

- Fonction de placement pure (Node) : chaque élément placé une fois, retour au modèle A identique à l'origine.
- Fonctions masquées : un élément de sécurité n'est jamais masqué (test sur la liste) ; une fonction masquée en
  marche reste signalée.
- Nom d'un modèle de l'opérateur (quand il existera) : longueur, caractères, unicité, échappement.
- Route d'état publique : réponse limitée aux deux champs, 404 quand `public_status = false`, aucune
  authentification requise, aucune écriture.
- Playwright (vrai Chromium) aux tailles du § 10, modèles A et B, connecté (station de test) et visiteur :
  PTT / STOP / état visibles, aucun débordement horizontal, onglets selon `hello.features`, `hf-stop` masqué
  seulement quand le spectre est ancré dans B.
- Cliquet i18n de la page (`tests/test_i18n_page.py`) : tous les nouveaux textes dans les quatre langues.
- Tests de panne existants inchangés et verts (aucune logique d'émission ne bouge).

## 14. Lots (ordre décidé par l'utilisateur)

| Lot | Contenu |
| --- | --- |
| F0 | Fenêtre du STOP maintenu en rouge vif (page web) |
| F1 | Écran de connexion après l'image de démarrage, tous les modèles (§ 6.1), état de la station avant l'authentification (§ 6.1.1, route et réglage), rubrique « Connexion » retirée |
| F2 | Modèle B : choix du modèle, placement des zones gauche / centre haut / droite, barre du haut, bandeau d'état, panneau Réglages, `hf-stop` masqué une fois ancré |
| F3 | Écran multifonction : onglets à partir des rubriques existantes, repères, mémoire de l'onglet ; fonctions affichées ou masquées (§ 7.7, modèles A et B) |
| F4 | Habillage du modèle B : code couleur, libellés en clair, police des chiffres |
| F5 | Grands écrans : hauteurs souples, deux onglets côte à côte, essais 1440 / 1920 / 2560 |
| F6 | FT8 : quand ce mode sera codé (cahier à part, module, onglet du modèle B, application) |
| F7 | Guide de l'opérateur (4 langues), notice de `station.toml` (`public_status`), `changes.toml`, parité |
| — | Modèles de l'opérateur nommés (§ 6.3) : avec une évolution du designer, plus tard |

## 15. Questions restantes

Aucune question bloquante. À vérifier pendant les lots :

- F1 : la passerelle connaît-elle l'état d'alimentation du poste quand aucun client n'est connecté (sinon
  « inconnu ») ?
- F2 : inventaire exact des états disponibles pour le bandeau d'état (§ 7.8).
- F2 : réglages réels de `sec-sdr` à placer dans le panneau de droite (§ 7.5).

## 16. Retours du premier essai sur la vraie station (étape 535, 2026-12-16)

### 16.1 Faits (modèle B seulement ; modèle A et application inchangés)

| Demande de l'utilisateur | Réalisation |
| --- | --- |
| Fréquence sur une ligne, jusqu'à 144.500.00 | taille calculée d'après la largeur de la colonne (`container-type`, `cqi`), jamais de retour à la ligne |
| − / + et sélecteur de pas plus beaux | commande segmentée sous la fréquence, couleurs du thème |
| Hauteur du waterfall HF réglable | séparateur glissant entre spectre et onglets (`mb-split`), part mémorisée (`trx.mbsplit`), flèches, double clic = d'origine |
| Signal d'essai dans Diffusion | `sec-testsig` déplacé dans `dif-extra` (n'apparaît plus sous tous les onglets) |
| Réglages du SDR seulement avec l'onglet SDR ; onglets à droite | `RIGHT_TABS` : Mémoires, Amis, Monitoring, SDR (offert avec l'onglet SDR du centre, choisi de lui-même quand on l'affiche) |
| Diffusion moins fouillie | deux colonnes : lancer / pages, captures, auditeurs |
| Égaliseur vertical | potentiomètres verticaux, une colonne par bande |
| Déconnecter inutile (appui long sur STOP) | retiré de la barre (reste dans Réglages, rubrique Audio) ; à sa place le zoom de la page, 50 à 200 % (`trx.zoom`) |
| Fenêtre du STOP maintenu au centre, cerclée | centrée, filet de la couleur du texte |
| « Ouvrir la console » en haut | déplacé dans la barre du haut |
| Bouton Roger bip à droite d'EQ | `roger-direct` : même réglage de la station que la case des bips (`beeps_set`), affiché quand la station a les bips |
| Cadenas à la place de la case « Émission autorisée » | fermé rouge / ouvert vert ; la case reste la commande (clavier, lecteurs d'écran), règle inchangée |

Zoom : valeurs retenues 50, 70, 80, 90, 100, 110, 120, 130, 150, 170, 180, 200 % (« 10 20 30 50 70 80 100 en + et en
− » ; en dessous de 50 % la page ne se lit plus). Le nombre d'onglets côte à côte suit la largeur APRÈS zoom.

### 16.2 Proposé, en attente de la décision de l'utilisateur : fenêtres détachées

Demande : détacher le waterfall du SDR et ses réglages, et le Cluster, dans une autre fenêtre du navigateur (très grand
écran, deux écrans). Proposition : la page ouvre une fenêtre (clic sur « Détacher ») et y DÉPLACE les éléments existants
(même mécanisme que le modèle B) : une seule connexion à la station, pas de second flux du SDR ; fermer la fenêtre les
remet à leur place ; fermer la page ferme la fenêtre ; rien de l'émission ne se détache. Points à surveiller : dessin
ralenti quand la page principale est recouverte (dessiner au rythme de la fenêtre détachée), position sur le second écran
(taille retenue ; placement exact = autorisation de Chrome, plus tard), bloqueur de fenêtres (clic obligatoire).
Lots : D1 mécanisme + SDR, D2 Cluster. DÉCIDÉ par l'utilisateur le 2026-12-16 (« oui, fais D1 puis D2 ») ; D1 fait à l'étape 536, D2 (Cluster) à l'étape 537 (`DETACHABLE`, `cleanGeom`, `detachFeatures` de modelb.js ; `detach` / `attach` d'ui.js).

## 17. Retours du deuxième essai (étape 538, 2026-12-16 ; modèle B seulement)

| Demande | Fait |
|---|---|
| Gain du micro et seuil de la porte, coupe-bas et coupe-haut : gagner de la place | deux colonnes ; nom et valeur au-dessus de chaque curseur |
| Chorus, réverbération, écoute au casque encadrés ; objets du chorus alignés | cadres (`voice-fx`) ; quatre colonnes communes au chorus et à la réverbération |
| Une seule charte (« Ouvrir la console », Réglages, Zoom différents) | boutons de la barre identiques ; texte des boutons au niveau du texte (`--bouton-texte`) ; boutons sans classe des onglets et de la colonne de droite comme les autres |
| − / 1 kHz / + pas esthétique | trois boutons séparés, comme les bandes et les modes ; le pas s'affiche comme un bouton |
| SDR comme le TRX : fréquence dans la même police, double clic = pavé, modes en boutons, FIL | `sdrb-freq` (police de l'afficheur, violette : tout ce qui est SDR), pavé du poste réutilisé avec une cible (`kp-target`), `sdrb-modes`, `sdrb-fil` |
| Fenêtre du waterfall : centre dans la même police, largeur et lignes/s par appuis, antenne A/B/Z en bascule | `sdrb-center`, `sdrb-fs`, `sdrb-rate`, `sdrb-ant` (`cycleNext`) ; Z (Hi-Z du RSP2) pas encore offerte par la station |
| Filets plus lumineux | `--ligne` du modèle B mêlée à `--texte-secondaire` (d'après le thème) |

Les champs d'origine du SDR restent la source des valeurs et la présentation du modèle A. Corrigé au passage (A et B) : la
règle du bouton `#sdr-line` s'appliquait aussi aux lignes de réglages du SDR (`.sdr-line`).

## 18. Réglages en onglets, Journal détachable, grandes fenêtres (étape 539, 2026-12-16 ; modèle B seulement)

- Panneau Réglages : les rubriques deviennent des onglets, une rangée par groupe (titre du groupe à gauche), plusieurs
  lignes si besoin ; une seule rubrique affichée, toute la hauteur du panneau pour elle.
- Journal : se détache comme le SDR et le Cluster (⧉ de l'onglet).
- Qualité du réseau et Traceur CAT : ⧉ dans le panneau, grande fenêtre à part (1500 × 950 et 1600 × 1000 par défaut,
  taille et position retenues).
- Barre d'adresse de la fenêtre détachée : Chrome ne permet pas de la cacher ; décision de l'utilisateur : elle montre
  l'adresse de la station (`detache.html`) au lieu de « about:blank ». (Autre voie écartée : page installable comme
  application.)

## 19. Retours sur les étapes 538-539 (étape 540, 2026-12-16)

- − / 1 kHz / + : même taille que les boutons du spectre HF.
- 145.500.00 : vérifié dans Chromium, une ligne avec les vu-mètres TRX / SDR, de 1400 à 2560 points, zoom jusqu'à 200 %.
- Largeur du waterfall du SDR : la largeur du SDRplay ne descend pas sous 2 MHz (2, 6, 8 MHz) ; pour le détail d'une
  station, bouton « Vue » = zoom de la station (×1 à ×16 : 2 MHz, 1 MHz, 500, 250, 125 kHz autour de la fréquence écoutée ; ×32 et ×64 depuis l'étape 542).
- Filtre audio du SDR en BLU : 1,8 / 2,4 / 2,7 / 3 / 3,5 / 4 kHz. Il commence à 300 Hz (bord bas fixe de sdr-core) ; le
  nombre affiché est le bord haut. CW : centré sur la note de 700 Hz ; AM / FM : ± la moitié de la largeur.

- Étape 541 : fréquences du SDR (écoutée, centre du waterfall) au simple toucher ou clic, comme la fréquence du poste : le
  double toucher d'une tablette n'arrive pas toujours en double clic.

- Étape 542 : vrai zoom du SDR (sdr-core 1.5) jusqu'à ×64, FFT plus fine à chaque cran ; le bouton « Vue » montre la
  largeur puis la résolution (« Vue 31,3 kHz · 7,6 Hz »). Détail : `docs/sdr-cahier-des-charges.md` § 17.

- Étape 543 : contour jaune des boutons allumés et de l'onglet actif ramené à un filet de 1 px (sans ombre intérieure),
  comme « Émission autorisée ».

- Étape 545 : curseur « Volume » à gauche du SQL (volume général de la page, TRX et SDR ensemble ; modèle B seulement) ;
  fréquence choisie sur le waterfall du SDR calée au kHz le plus proche.

- Étape 546 (essai réel de la 0.408.0) : Volume et SQL sur une même ligne, sans valeur affichée ; NB du SDR après FIL ;
  « Écouter le SDR » avec un filet jaune pendant l'écoute ; onglets à la taille des titres des rubriques (.8rem) ;
  pavé de saisie des fréquences au centre de la fenêtre.

- Étape 547 : icône plein écran à droite du zoom (API Fullscreen, masquée si absente) ; sans plein écran, la barre
  d'adresse et les favoris ne se masquent que par la fenêtre d'application du navigateur (expliquée dans le guide).
