# Console web, modèle B (arbre des menus, menu au centre) : cahier des charges (v1.0, étape 640)

Demande de l'utilisateur (2026-12-30) : « ce n'est pas un problème de lenteur mais de mise en page et du volet latéral
qui s'ouvre avec des choix de menu par numéro. En mode WEB il serait plus logique et moderne d'utiliser la souris.
L'idée n'est pas de changer les menus ou leur contenu mais de proposer à l'utilisateur une meilleure ergonomie […]
sans complication où il faut refermer une fenêtre pour en ouvrir une autre. »

Maquette cliquable validée pour écrire ce cahier : `docs/console-web/maquette-modele-b.html` (page autonome, vrais
numéros, libellés et aides des 55 menus ; menus 1.1, 1.3, 3.3, 4.2 et 4.3 simulés ; rien n'est envoyé à une station).
Cahier de la console web actuelle (modèle A) : `docs/console-web-cahier-des-charges.md` (sécurité § 2, formulaires § 5
quater, réseau § 5 ter) : tout ce qui n'est pas dit ici en reste inchangé.

## 1. Décisions de l'utilisateur (2026-12-30)

1. **Ni les menus ni leur contenu ne changent** : mêmes textes, mêmes numéros « thème.n », mêmes questions, même code
   (`console.py`), joué de la même façon (`console_web/worker.py`). Seule la page change. La console texte (SSH,
   terminal, écran plein Textual) n'est pas touchée.
2. **Bêta sur le MÊME serveur, à l'adresse `/b/`** (`https://<station>:8444/b/`, ou l'adresse locale de
   `trx-console --web`), pas sur un second port : même connexion, même session unique, même règle « un menu à la
   fois », aucun port de plus dans le pare-feu ni le VPN, aucune protection doublée.
3. **Pas de branche d'essai** : la bêta laisse la page actuelle intacte, chaque lot est une étape normale sur `main`
   (numéro, version, `changes.toml`), installable sur minix-bzh comme d'habitude.
4. **Bascule une fois la bêta validée** : la nouvelle page passe à `/`, l'ancienne reste quelque temps à `/a/`
   (§ 8), puis elle est retirée.

## 2. Ce qui gênait dans la page actuelle (relevé du code, station 0.496.0)

- Menu ouvert dans un volet de 720 px par-dessus la page, en fil de conversation : chaque retour au sous-menu
  rajoute la liste « 1) … 6) » sous les précédentes ; le numéro reste le repère principal.
- Un seul menu à la fois : en ouvrir un autre est refusé (« un menu est en cours ») tant que le premier n'est pas
  arrêté à la main.
- Aide en bulle au survol, ou épinglée avec un bouton « Ouvrir » (un clic de plus).
- Accueil en tuiles caché par le volet dès qu'on travaille.

## 3. Disposition

```
┌───────────────────────────────────────────────────────────────┐
│ openRemoteTRX Console · ● En marche · RX · 14.205.00 USB  …   │ bandeau fixe
├──────────────────┬────────────────────────────────────────────┤
│ 🔎 mot ou 4.3    │ Accueil › 🔑 4 Accès et comptes › 4.3      │
│ Récents …        │ 4.3 Comptes opérateurs   [Terminal][Quitter]│
│ 📡 1 Station   ▾ │ ⓘ À quoi sert ce menu (repliable)          │
│   1.1 …          │ Sous-menu : [1 Ajouter] [2 Mot de passe] … │ reste en haut
│ 🔑 4 Accès     ▾ │ ▸ 1 Ajouter un compte · « S25 » ajouté     │ historique replié
│   4.3 … ●        │ ┌ 2 Changer le mot de passe ────────────┐  │
│ …                │ │ ? Quel compte ?  [PC] [S25] [Retour]  │  │ action en cours
├──────────────────┴────────────────────────────────────────────┤
│ ▸ Terminal                                                    │ replié en bas
└───────────────────────────────────────────────────────────────┘
```

### 3.1 Bandeau du haut (fixe)
Nom et version, pastilles d'état (en marche / arrêtée / non configurée, réception / émission / poste muet, mise en
sécurité cliquable = menu 1.4, mise à jour publiée cliquable = menu 7.1), afficheur fréquence · mode · S · tension,
liens (application web, tableau de bord 8450, Dépanneur, Discussions, Discord, console désactivée sur le réseau),
niveau Basic / Normal / Expert, langues (drapeaux), « Se déconnecter » en mode réseau. Mêmes données et mêmes règles
qu'aujourd'hui (`/api/state`) ; le waterfall décoratif du bandeau peut disparaître (place).

### 3.2 Arbre des menus (colonne de gauche, 330 px)
- Thèmes dans l'ordre de `MENU_THEMES` (icône, couleur, numéro, titre, nombre de menus visibles), dépliés à la
  souris ; menus dessous : numéro en petit puis libellé court (texte avant « ( »), libellé complet en infobulle.
- Niveau : seuls les menus du niveau choisi ; une recherche montre aussi les autres, grisés, avec leur niveau
  (comme aujourd'hui).
- Recherche : un mot filtre sur le libellé et le rôle (mot surligné) ; un numéro (`4`, `4.3`) désigne le menu ;
  Entrée ouvre le menu désigné ou le premier trouvé ; la touche `/` place le curseur dans la recherche.
- « Récents » : les 4 derniers menus ouverts, gardés dans le navigateur (`localStorage`, rien côté station).
- Menu ouvert surligné ; point vert quand une commande tourne, point orange clignotant quand une question attend ;
  mise en sécurité : le menu 1.4 et son thème clignotent en rouge (fixe si l'appareil demande moins de mouvement).
- « Guides et références » (`docs`) : en bas de l'arbre, liens externes ↗.

### 3.3 Zone centrale
- **Accueil** (aucun menu ouvert) : une carte par thème (titre, résumé, menus visibles cliquables) ; avis de
  première utilisation (menu 2.1) quand la station n'est pas configurée.
- **Menu ouvert** : fil d'Ariane, numéro et libellé, étiquette « Administrateur », boutons « Ouvrir dans le
  terminal » et « Quitter le menu » ; bloc « À quoi sert ce menu » (rôle, quand, ce que ça modifie : les textes de la
  touche `h`, déjà dans `/api/state`), ouvert à l'ouverture du menu, replié dès la première action.
- **Barre du sous-menu** (§ 4.1) : la liste de choix du menu, en boutons, fixée en haut de la zone pendant qu'on
  défile ; bouton du choix en cours mis en couleur ; boutons grisés pendant qu'une commande tourne.
- **Action en cours** : un cadre par action (choix du sous-menu), avec les messages, les réponses données (bulles à
  droite), la sortie des commandes et la question en attente (formulaire en bas du cadre).
- **Historique** : une action finie passe repliée au-dessus (« 1 Ajouter un compte · fin »), 5 au plus, dépliable.
- **Menu sans sous-menu** (1.1, 3.3…) : un seul cadre ; à la fin, « Menu terminé », « Rouvrir 4.3 », « Accueil ».
- **Tableau de bord 1.3** : dessiné dans la zone centrale (mêmes panneaux et journal que `dash.js`, `/api/dashboard`,
  0,7 s), STOP TX en tête.
- **Éditeur de station.toml 8.1** : grand champ dans la zone centrale (même échange `flow_edit`, 512 ko au plus).

### 3.4 Terminal
Replié en bas (bandeau d'une ligne), déplié à 42 % de la hauteur, agrandissable ; même terminal intégré qu'aujourd'hui
(xterm.js, WebSocket `/ws`, `output` / `input` / `resize`). « Ouvrir dans le terminal » tape le numéro du menu comme
aujourd'hui.

### 3.5 Téléphone (moins de 900 px)
Arbre en tiroir (bouton ☰), zone centrale pleine largeur, bandeau réduit (pastilles et fréquence), terminal replié.

## 4. Comportements

### 4.1 Reconnaître la liste de choix d'un menu (« sous-menu »)
Le menu ne change pas : il redemande sa liste « 1) … » après chaque action. Le WORKER (un seul endroit, pas la page)
marque `home: true` une question `choice` dont les choix (valeurs ET libellés) sont ceux de la PREMIÈRE question
`choice` posée par ce menu ; il garde cette liste pour toute la durée du menu. La page :
- dessine la liste marquée dans la barre du sous-menu au lieu de l'ajouter au fil ;
- range dans l'action en cours tout ce qui arrive entre deux questions `home` ; à la question `home` suivante,
  l'action est finie et passe dans l'historique ;
- « Retour » ou « Entrée = retour » de l'invite : bouton « Quitter le menu » (répond la valeur de retour quand le
  menu attend à sa liste, sinon arrêt du menu, § 4.2).
Un menu dont la liste change (choix ajoutés selon l'état) : la liste la plus récente marquée `home` remplace la barre
si au moins la moitié des valeurs sont communes (sinon question ordinaire dans le cadre). Une question mal reconnue
ne bloque jamais : réponse libre toujours offerte (comme aujourd'hui).

### 4.2 Changer de menu sans rien fermer
Clic sur un autre menu de l'arbre (ou des récents, de l'accueil, d'une pastille) :
- **menu terminé, ou en attente à sa liste de choix (`home`)** : fermé sans question, nouveau menu ouvert, avis
  discret « Menu 4.3 quitté : il attendait à sa liste de choix » ;
- **question en attente (autre que `home`)** : fenêtre de la page « Quitter le menu 4.3 ? Une question attend sa
  réponse. Rien n'a encore été enregistré : quitter abandonne seulement l'action en cours. » [Rester dans 4.3]
  [Quitter et ouvrir 3.3] ;
- **commande en cours** : « Une commande du menu 1.1 est en cours » [Laisser finir] [Arrêter et ouvrir 6.1] ;
  pour les menus dont la commande NE S'INTERROMPT PAS (Q1 : 7.1, 7.2, 7.3, parties d'installation de 2.1), seul
  [Laisser finir] est proposé, avec la raison.
Côté serveur, une commande `flow_switch {key}` fait le changement d'un bloc : le serveur ferme le menu en cours
SEULEMENT s'il est fini ou attend à une question `home` (état relu au moment même : jamais de course avec une réponse
en route), puis ouvre le nouveau ; sinon il refuse (`409`, état `asking` / `running`) et la page pose la question
ci-dessus ; la confirmation = `flow_stop` (arrêt existant : worker et commandes tués) puis ouverture. Toujours UN
SEUL menu à la fois (deux menus pourraient écrire station.toml ou passer par sudo en parallèle).

### 4.3 Formulaires
Toutes les natures de question d'aujourd'hui, dessinées dans le cadre de l'action : choix (boutons), oui / non,
nombre avec bornes et « Garder N », texte avec valeur actuelle, mot de passe (« Générer », « Abandonner »), mot de
confirmation (bouton rouge), pause « Continuer », compte à rebours avec « Annuler », questions des outils (W3b :
trx-setup, Cluster DX) et ligne d'entrée d'une commande, mot de passe sudo (une fois par session, jamais gardé dans
la page), téléchargements (rapport, copie de station.toml, export du squelch), QR codes, liens https, couleurs des
lignes ([OK], [ATTENTION], [ERREUR], titres, conseils). Réponse libre toujours offerte sous les boutons.

### 4.4 Plusieurs onglets, ancienne et nouvelle page ensemble
Pendant la bêta, les deux pages peuvent être ouvertes en même temps (même session) : le serveur envoie déjà tout à
toutes les pages ouvertes ; un menu ouvert dans l'une apparaît dans l'autre. Aucune règle nouvelle.

## 5. Sécurité (bloquant)

- Rien de nouveau à protéger : `/b/` et ses fichiers passent par la même garde (`guard` : en-tête Host, session,
  liste fermée des fichiers statiques), mêmes API, même WebSocket, même CSP. Aucun script en ligne ni attribut
  `onclick` (la maquette en a : la vraie page n'en aura pas).
- `flow_switch` : session + même origine (comme `/api/open`), clé vérifiée dans la liste des menus, aucun arrêt
  d'un menu qui n'est pas à sa liste de choix sans confirmation explicite de la page.
- La page ne fait que ce que fait openRemoteTRX Console, qui ne peut jamais déclencher d'émission ; STOP TX
  inchangé (« T 0 » direct, ne peut que couper).
- Le mot de passe sudo ne passe que par le formulaire du cadre (même chemin qu'aujourd'hui), jamais dans le
  `localStorage` ni l'historique replié (une réponse de mot de passe y est masquée).

## 6. Fichiers

- `trxstation/console_web/static/b/` : `index.html`, `app.js` (bandeau, arbre, recherche, récents, accueil, aide,
  changement de menu), `menu.js` (rendu des messages du worker : barre du sous-menu, cadres, historique,
  formulaires), `app.css` ; `dash.js` et `vendor/` réutilisés tels quels. Pendant la bêta, l'ancienne page
  (`static/*.js`) n'est PAS touchée : le rendu des messages est recopié de `flow.js` puis réorganisé (la double copie
  disparaît au retrait du modèle A, § 8).
- `server.py` : route `/b/`, fichiers `b/*` dans `STATIC_FILES`, `flow_switch`, état du menu (`home` / `asking` /
  `running` / `done`) dans `Flow.summary()` ; lien « Essayer la nouvelle page (bêta) » dans l'ancienne page et
  « Revenir à l'ancienne page » dans la nouvelle.
- `worker.py` : marque `home` (§ 4.1).
- Textes nouveaux de la page : clés `web.b.*` dans `trxstation/i18n/console.<langue>.json`, CINQ langues
  (fr, en, de vouvoyé, es, pt), `UI_KEYS` complété ; aucun texte en dur dans les scripts.

## 7. Lots

| Lot | Contenu | Essai |
|-----|---------|-------|
| B0 | Ce cahier et la maquette (étape 640) | — |
| B1 | Serveur : `/b/`, `home`, `flow_switch`, état du menu ; page : bandeau, arbre, recherche, récents, niveau, langues, accueil, aide, menu au centre, barre du sous-menu, cadres et historique, toutes les natures de question, changement de menu (§ 4.2), lien bêta dans l'ancienne page | 4.3, 4.2, 3.3, 1.1 sur minix-bzh, Chromium (Playwright) |
| B2 | Parité : tableau de bord 1.3, éditeur 8.1, sudo, questions des outils (2.1, 5.1), téléchargements, QR, compte à rebours, terminal en bas, téléphone | 2.1 en entier, 6.3, 8.1, 7.1, depuis le S25 |
| B3 | Retours de la bêta (corrections) | essais réels de l'utilisateur |
| B4 | Bascule : nouvelle page à `/`, ancienne à `/a/`, liens inversés, guide (5 langues) et mode d'emploi mis à jour | — |
| B5 | Retrait du modèle A (`/a/`, `static/flow.js`, `app.js` et `app.css` d'origine) | — |

Chaque lot : tests Python (`tests/test_console_web*.py` : route, garde, `home`, `flow_switch` et ses refus), tests
Node de la page (`tests/js/`), vérification dans un vrai Chromium, entrée de `changes.toml`, suite complète sur la
tour radio.

## 8. Questions (répondues le 2026-12-30)

- **Q1** : menus dont une commande en cours ne doit pas être interrompue par un changement de menu (§ 4.2).
  Proposé : 7.1, 7.2, 7.3 et les parties d'installation de 2.1 (une mise à jour coupée laisse la station dans un état
  incertain). Le bouton « Arrêter » de l'ancienne page le permet aujourd'hui : le garder dans la nouvelle pour ces
  menus ?
- **Q2** : combien de temps l'ancienne page reste à `/a/` après la bascule (proposé : jusqu'à la release publique
  suivante).
- **Q3** : le waterfall décoratif du bandeau : le garder (réduit) ou le retirer.

Réponses de l'utilisateur (« Oui pour tes propositions ») : **Q1** oui : 2.1, 7.1, 7.2 et 7.3 ne sont jamais arrêtés pendant une commande depuis la page B (`NO_STOP_METHODS`, refus 409 `nostop` même confirmé ; la page n'offre que « Laisser finir ») ; le bouton « Arrêter le menu » de l'ancienne page reste tel quel. **Q2** : l'ancienne page reste à `/a/` jusqu'à la release publique qui suit la bascule. **Q3** : waterfall retiré, comme dans la maquette.

## 9. Lot B1 fait (étape 651, station 0.507.0)

- Worker : `mark_home(form, memo)` : la première question à choix (hors outil) qui offre une sortie (`Entrée = …`, ou un choix `q` / `r`) devient la liste de référence ; une suivante qui partage au moins la moitié de ses valeurs est marquée aussi.
- `Flow.state` (`done`, `home` = question `home` sans commande en cours, `asking`, `running`) et `Flow.cmd` (entre `run` et `end`), dans `summary()`.
- `/api/switch {key, force}` (session + même origine) : ouvre si aucun menu ; même menu = `same` ; menu à `home` ou fini = arrêté puis nouveau menu (`left`) ; sinon 409 `{busy: "flow", key, state, nostop}` ; `force` arrête, sauf `nostop` ; 1.3 et 6.5 = `mode` seulement (renvoi à l'ancienne page en B1) ; console du terminal occupée = 409 comme `/api/open`.
- Les messages d'un menu fermé pour un autre ne vont plus aux pages (rappel lié au menu dans `start_flow`).
- Page : la réponse à la liste du menu ouvre un nouveau cadre (l'ancien passe à l'historique) ; les boutons du sous-menu sont grisés tant qu'une autre question ou une commande est en cours (pas d'abandon depuis la barre : répondre ou « Quitter le menu ») ; « Quitter le menu » à la liste = réponse de sortie du menu (il se termine normalement).
- Restent pour B2 : 1.3 et 6.5 dans la page B, terminal en bas et « Ouvrir dans le terminal », téléphone (niveau et langues cachés sous 900 px), essai dans un vrai Chromium du parcours complet.

## 10. Lot B2 fait (étape 654, station 0.510.0)

- 1.3 et 6.5 : sections de `dash.js` / `mon.js` (inchangés) placées dans la zone centrale, rangées dans `#parking` (et leur relecture arrêtée) dès que la zone change ; aide repliée d'office ; titre et « Fermer » propres aux sections cachés (en-tête du menu à la place) ; « Ouvrir le menu » et « Rouvrir 6.5 » = `/api/switch {direct: true}`.
- Terminal : bandeau d'une ligne en bas (`--term-h`), déplié à 42 % (55 % sur téléphone), « Plein écran » ; mêmes messages `output` / `input` / `resize` que la page actuelle.
- « Ouvrir dans le terminal » : `/api/switch {terminal: true}` (mêmes refus et même fenêtre que le changement de menu, libellés « … dans le terminal ») ; numéro tapé seulement quand la console texte attend à son menu, sinon terminal ouvert et avis « occupé » ; 1.3 = plein écran.
- Téléphone : niveau, langues, liens et déconnexion déplacés dans le tiroir (`#sideprefs`) sous 900 px ; tiroir au-dessus du bandeau du terminal.
- Windows : réponses automatiques de xterm.js aux questions de ConPTY (`TERMINAL_REPORTS`) transmises sans marquer la console occupée ; première invite retenue par ConPTY tant qu'aucune touche n'est tapée (constat, non corrigé : `docs/pieges.md`).
