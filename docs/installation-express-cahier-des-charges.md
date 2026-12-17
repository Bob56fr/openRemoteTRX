# Installation express : cahier des charges

Version 1.3 (étape 512, 2026-12-16). Aucun code. Demande et décisions de l'utilisateur des 2026-12-15 et 16.
v1.1 : liste des postes qualifiés publiée à part, signée par l'utilisateur (décisions 8 et 9, § 4.1).
v1.2 : réponses aux questions Q1 à Q9 (décisions 10 à 18) : postes potentiellement compatibles admis avec rappel
hebdomadaire, installateur EXE non signé pour Windows (Hamlib inclus), limites de bandes les plus larges, CB de 26 à
27,999 MHz, page d'installation sans limite de durée.
v1.3 : Q10 et Q11 répondues (décisions 19 et 20) : MSIX du Store en pause, rappel limité à 3 mois.
v1.4 (étape 558, 2026-12-17) : lot E1 découpé en E1a (fait) et E1b (§ 12) ; aucune décision changée.
v1.5 (étape 560, 2026-12-17) : E1b fait ; § 4.2 précisé (case « rapport envoyé » = question du menu 6.3).
v1.6 (étape 561, 2026-12-17) : E2 fait ; § 6.2 et § 6.3 précisés (ordre détection puis preuve, conflit de deux pages,
nom annoncé en mDNS repoussé au lot E5).
v1.7 (étape 562, 2026-12-17) : E3 fait ; § 6.4 et § 6.5 précisés (défis notés par la station seulement, pas de case
à cocher ; fréquence proposée et fréquence du défi « hors bande » choisies d'après la liste des bandes).
v1.8 (étape 563, 2026-12-17) : E4 découpé en E4a (fait : fabrication de l'EXE, garde de l'installateur) et E4b (§ 12).

## 1. But

Des opérateurs peu à l'aise avec l'informatique décrochent pendant l'installation : terminal, `sudo`, `scp`, Hamlib à
installer à part, zip à « débloquer », ports série, cartes son, méthode PTT, adresse IP, avertissement du certificat.

Quand le poste de l'opérateur fait partie des **postes qualifiés**, la station connaît déjà presque toutes les
réponses. L'installation express les applique toute seule et amène l'opérateur à **sa première émission, à la
souris, sur le réseau de la maison**, le plus vite possible. Le reste (licence, accès distant, finitions) vient
après, quand il a vu que ça marche.

Objectif chiffré : **15 minutes au plus** entre la fin du téléchargement (ou de l'écriture de la carte SD) et la
première émission, sans ligne de commande.

## 2. Décisions de l'utilisateur (2026-12-15)

1. **Deux étapes séparées** : (a) utilisation sur le réseau local de la maison (LAN, Wi-Fi) ; (b) utilisation à
   distance. L'installation express s'arrête à la fin de (a).
2. **Responsabilité de l'opérateur** : c'est à lui de faire attention à ce qu'il fait. L'installation ne pose
   AUCUNE question personnelle avant la première émission (indicatif, pays, classe de licence) : ces questions
   viennent à la fin, facultatives.
3. **Première émission rapide** : l'opérateur doit pouvoir passer lui-même en émission depuis une interface web, à
   la souris, sur son réseau local, avant les étapes restantes, pour se rendre compte que ça fonctionne.
4. **Bandes par défaut** : TOUTES les bandes radioamateur de la Région 1 de l'IARU, plus la bande CB des 11 m.
   Le message de fin dit que l'opérateur peut changer cette liste dans TRX Console, **menu 3.2** (« Bandes
   autorisées en émission »).
5. **Aucun avertissement particulier pour le 11 m** : un poste radioamateur qui émet sur 27 MHz a été débridé
   volontairement par son propriétaire, qui sait ce qu'il fait ; le verrou du poste reste la vraie barrière.
6. **45 m et 85 m** : PAS dans la liste par défaut ; ajout manuel par l'opérateur, menu 3.2.
7. **Pas de certificat de signature de code** pour Windows (particulier : certificats EV réservés aux entreprises).
8. **Liste des postes qualifiés dans un fichier du dépôt**, publié à part : un nouveau poste qualifié ne demande PAS
   de refabriquer les paquets d'installation, ni surtout l'image du Raspberry Pi (§ 4.1).
9. **L'utilisateur signe lui-même** chaque nouvelle liste, comme une release.

Réponses aux questions (2026-12-16) :

10. **Q1, postes potentiellement compatibles admis** (`docs/postes/usb-integre.toml`) : installation express aussi,
    avec une note qui invite à faire les essais pour en faire profiter la communauté, et un **rappel chaque semaine**
    tant qu'aucun rapport n'a été envoyé ET que le poste n'est pas dans la liste des postes qualifiés (§ 4.2).
11. **Q2, Windows : installateur EXE (ou MSI) non signé**, pas le Microsoft Store (jugé trop lourd) : les opérateurs
    ont l'habitude d'installer des programmes non signés (§ 7.1).
12. **Q3, c'est le poste qui impose les limites, pas la station** : chaque bande prend ses limites LES PLUS LARGES,
    pour que ça fonctionne partout (§ 5.4).
13. **Q4, CB 11 m : de 26,000 à 27,999 MHz.**
14. **Q5, accès distant : simple rappel** des bandes (menu 3.2), pas de confirmation exigée.
15. **Q6, image Raspberry Pi fabriquée sur minix-bzh**, puis plus tard sur une autre machine Linux : machine de
    fabrication paramétrable.
16. **Q7, paquet `.deb` : phase 2.**
17. **Q8, pas de limite de durée** pour la page d'installation : une installation à la maison derrière une box n'a
    pas à être bousculée (§ 6.2).
18. **Q9, noms affichés acceptés** : « Installation express », « Express setup », « Schnellinstallation »,
    « Instalación exprés ».
19. **Q10, MSIX du Microsoft Store : en PAUSE** (lots S1a, S2, S3 faits, S4 préparé ; rien n'est retiré), seconde
    voie possible plus tard ; la voie express de Windows est l'installateur EXE (§ 7.1).
20. **Q11, rappel des postes potentiellement compatibles limité à 3 mois** après la date d'installation, sans bouton
    « Ne plus me rappeler » (§ 4.2).

## 3. Points à signaler (avis de Claude)

- **Aucune règle de sécurité d'émission n'est assouplie.** PTT en bascule, état tenu par la station, TOT de la
  station (90 s), battements 500 ms / 2 s, retour en réception à la déconnexion, verrou mono-client, superviseur,
  opérateur sur place : tout reste actif dès la première émission. L'express ne change que la façon de remplir
  `station.toml`.
- **La règle « liste de bandes vide = réception seule » ne change pas** : l'express REMPLIT la liste (décision 4).
  Changement réel : la liste n'est plus choisie bande par bande par l'opérateur, c'est une valeur par défaut qu'il
  ajuste ensuite (décision 2). À écrire dans CLAUDE.md (« Règles de sécurité d'émission ») à la livraison du premier
  lot de code.
- **L'assistant du premier démarrage est une porte ouverte** tant que le compte n'existe pas : le premier qui crée
  le compte possède la station et peut émettre. Une box ne protège pas de ce qui est DÉJÀ sur le réseau de la maison
  (objet connecté piraté, PC infecté qui balaie le réseau, voisin qui connaît le mot de passe Wi-Fi). Sans limite de
  durée (décision 17), c'est la **preuve de présence devant le poste** qui ferme cette porte (§ 6.2) : elle ne coûte
  que quelques secondes à l'opérateur.
- **Ouvrir un port série peut faire émettre** : sur certains postes, un réglage du menu met le PTT sur une ligne
  RTS ou DTR de l'USB (IC-7300 : « USB SEND »). La détection ouvre TOUS les ports avec RTS et DTR maintenus bas,
  avant l'ouverture quand le système le permet, et relit le PTT du poste juste après (§ 5.2). Le code actuel de
  l'assistant (menu 2.1) est à relire sur ce point au lot E1. Relu à l'étape 558 : la détection express ouvre les
  ports par `spectrum.probe.open_serial` (RTS et DTR posés à zéro avant l'ouverture) et donne `rts_state=OFF`,
  `dtr_state=OFF` à son rigctld et à la configuration écrite ; l'ESSAI DE LIAISON de l'assistant guidé lance encore
  rigctld sans ces options (lignes laissées à l'état par défaut du système) : à reprendre dans une étape à part,
  en tenant compte des postes dont le PTT est justement sur RTS ou DTR.
- **Limites de bandes larges, contrôle gardé** (décision 12) : la station garde `enforce_bands = true` avec des
  limites larges. Le contrôle sert encore contre une fréquence hors de toute bande (erreur de saisie, clic dans le
  waterfall) et c'est lui que vérifie le défi « hors bande refusé » (§ 6.4).
- **Le TOT du poste** (dernière barrière quand le PC ou le câble tombe) n'empêche pas la première émission sur le
  réseau local : l'opérateur est dans la maison, à quelques mètres du poste. Il devient obligatoire avant l'accès
  distant (§ 9).
- **Le « mode déploiement » ne couvrira jamais tous les cas.** Il s'agit d'un catalogue de causes de panne connues,
  chacune avec son code ORT et son nœud du dépanneur, qui grandit avec les rapports (§ 8).

## 4. Qui a droit à l'express

- **Poste** : poste présent dans la **liste publiée** (§ 4.1), et seulement elle : le module d'installation ne lit
  ni la page publique ni le verdict calculé. Deux catégories :
  - **qualifié** : données express relevées sur le vrai poste. Aujourd'hui **IC-7300MK2** ; **IC-705** et
    **FTDX10** dès que leurs données sont relevées ;
  - **potentiellement compatible** (décision 10) : poste de `docs/postes/usb-integre.toml` (USB intégré d'après la
    documentation du fabricant, jamais essayé) ; détection générique (§ 5.2), note et rappel (§ 4.2). Un poste
    marqué `express = false` dans `usb-integre.toml` reste hors de l'express (IC-7100, étape 556 : accord du coupleur
    sans PTT vu par l'Autotest).
- **Système** : Windows 10 / 11 64 bits (installateur EXE, § 7.1), Raspberry Pi 4 ou 5 (image prête), Debian 12
  ou 13 (paquet actuel, `.deb` en phase 2, § 7.3).
- **Liaison** : un seul câble USB (CAT et son intégrés au poste). Interfaces externes (Digirig, SignaLink) : hors
  express.
- **Sinon** (poste absent de la liste, interface externe, poste muet malgré les essais) : l'express s'arrête
  PROPREMENT et passe à l'assistant actuel (menu 2.1), avec une phrase qui dit pourquoi (« Ton poste n'est pas encore
  dans la liste : configuration guidée »). Rien n'est perdu : ce qui a été détecté est proposé par défaut.

### 4.1 Liste des postes qualifiés (décisions 8 et 9)

- **Sources dans le dépôt** : la section `[express]` des fiches techniques
  `trxstation/rigspec/models/<numéro Hamlib>.toml` (§ 5.1), avec `qualified = true`, pour les postes qualifiés ;
  `docs/postes/usb-integre.toml` pour les postes potentiellement compatibles (numéro Hamlib, nom, `a_confirmer`,
  plus les réponses d'identification par marque du § 5.2, à ajouter à ce fichier).
- **Fichier fabriqué, jamais écrit à la main** : `python scripts/build_express_list.py` produit
  `docs/site/express/postes.json` (GitHub Pages) à partir de ces sections. Le script refuse `qualified = true` si la
  fiche publique du même poste (`docs/postes/donnees/`) n'a pas le verdict ★ GO ou GO avec réserve, ou si un champ
  `[express]` n'est pas relevé sur le vrai poste. Un test refuse un fichier publié périmé ou incohérent ; une fiche
  publique retombée en NO-GO fait échouer le test tant que le poste reste dans la liste.
- **Format** : JSON (lu par la bibliothèque standard). Champs de tête : `type = "openremotetrx-express-rigs"` (la
  signature ne vaut que pour ce type de fichier, jamais pour un paquet), `seq` (numéro croissant), `date`, `rigs`.
  Par poste : numéro Hamlib, nom, catégorie (`qualifie` / `compatible`), données `[express]` (postes qualifiés),
  **`station_min`** (version de station qui sait le faire marcher).
- **Signé par l'utilisateur** (décision 9) : signature Ed25519 `postes.json.sig`, avec la clé et la phrase secrète
  des mises à jour (`trxstation/update/`, clés publiques de `pubkey.py`), au moment de la publication, comme une
  release. Pas de clé dédiée.
- **Contenu limité par un schéma strict**, pour qu'un mauvais fichier ne puisse rien faire de dangereux : PTT
  `cat` seulement ; port choisi parmi ceux que la station a détectés, jamais un chemin imposé ; commande
  d'identification en lecture seule, dans une liste fermée par marque ; réglages du poste à LIRE seulement (une
  écriture passe toujours par `rigsettings` et un clic de l'opérateur) ; **aucune bande** (les bandes par défaut
  sont dans le code de la station, § 5.4). Fichier hors schéma = refusé en entier.
- **Lecture par la station** : au premier démarrage, elle télécharge `postes.json` et sa signature (HTTPS), vérifie
  la signature, le type et le schéma, et garde la plus récente des listes valides (`seq` le plus grand ; une liste
  de `seq` inférieur à celle déjà gardée est refusée : pas de rejeu d'une ancienne liste).
- **Copie de secours dans le paquet** : chaque paquet et chaque image livrent la liste signée du moment ; sans
  Internet (box pas réglée, réseau filtré), la station s'en sert.
- **`station_min`** : poste dans la liste mais station installée trop ancienne = message « Mets d'abord la station à
  jour » (avec le chemin de mise à jour du système), jamais une configuration tentée. Cas courant : une
  qualification qui a demandé une correction de code (FTDX10 et `ascii_ex`).
- Ce qui ne change pas : les fiches techniques du paquet restent celles que la station utilise en service ; la liste
  publiée ne sert QU'À l'installation express et au rappel du § 4.2.

### 4.2 Poste potentiellement compatible : note et rappel (décision 10)

- **À l'installation**, sur l'écran de fin et en tête de la page de pilotage : « Ton poste n'a pas encore été essayé
  avec openRemoteTRX. Il devrait marcher (USB intégré), mais fais les essais du guide, sur charge fictive, puis
  envoie ton rapport : ton poste entrera dans la liste des postes qualifiés pour toute la communauté. » Lien vers la
  marche à suivre (valise de qualification ou Autotest, rapport, ticket GitHub).
- Prudence en plus pour ces postes : réglages de menu non connus (ex. modulation par l'USB) ; la page de la première
  émission le dit (« si le poste émet sans modulation, cherche le réglage de la source de modulation USB dans son
  menu »).
- **Rappel chaque semaine**, tant que les DEUX conditions tiennent :
  1. aucun rapport envoyé depuis cette station (rapport de qualification ou de l'Autotest envoyé par les outils de la
     station, ou case « J'ai envoyé mon rapport » cochée par l'opérateur quand il l'a envoyé autrement) ;
  2. le poste n'est toujours pas qualifié dans la dernière liste publiée (relue à chaque rappel).
- Où : bandeau à la connexion dans la page et l'application, en tête de TRX Console ; alerte sur le téléphone
  seulement si les alertes sont réglées (menu 3.5), par un code ORT d'information nouveau (une fois par semaine au
  plus). Jamais pendant une émission.
- Le rappel s'arrête tout seul dès qu'une des conditions tombe (rapport envoyé, ou poste qualifié par le rapport
  d'un autre opérateur), et dans tous les cas **3 mois après la date d'installation** (décision 20), gardée par la
  station (date de l'installation express, pas de la dernière mise à jour). Pas de bouton « Ne plus me rappeler ».
  Dernier rappel : « C'est le dernier rappel : tu peux toujours envoyer ton rapport depuis … ».
- **Fait à l'étape 560 (E1b)** : `trxstation/express/reminder.py`, fichier `express-installation.json` du dossier
  d'état (date d'installation, poste, catégorie, rapport déclaré, date du dernier rappel par destinataire), écrit par
  `trx-setup --express` (rendu au compte de la station si l'installation tourne en root). Une semaine = 7 jours par
  destinataire : chaque compte opérateur à sa connexion (`rig_notice` « express_reminder », bandeau de la page et de
  l'application sans changement de leur code), l'alerte du téléphone (vérification quotidienne `trx-update-check`,
  qui garde aussi la liste publiée à jour), la console (préférences de la console). Codes ORT-9024 (rappel) et
  ORT-9025 (dernier rappel, moins d'une semaine avant la fin des 3 mois). Aucun outil de la station n'envoie
  lui-même un rapport : la « case » est la question du menu 6.3 (« As-tu DÉJÀ envoyé ton rapport ? »), posée après
  la fabrication du rapport pendant le rappel, écrite avec les droits d'administration. Un rappel dont la date ne
  peut pas être notée n'est pas montré (jamais un rappel à chaque connexion).

## 5. Détection et configuration automatiques

### 5.1 Données par poste (fiche technique, section `[express]`)

DONNÉES seulement, comme le reste de `rigspec` (aucun `if model ==`). Source de la liste publiée (§ 4.1). Champs
proposés :

- `qualified` (vrai seulement si les conditions du § 4.1 sont remplies) et `station_min`.

- `usb_match` : motifs du nom USB du port de commande (ex. produit « IC-7300MK2 » dans `/dev/serial/by-id`, nom du
  port COM sous Windows), et quel port prendre quand le poste en présente deux (FTDX10 : port « Enhanced »).
- `ident` : commande d'identification en lecture seule et réponse attendue (Icom : CI-V « 19 00 » ; Yaesu et
  Kenwood : « ID; ») ; débit à essayer en premier.
- `ptt = "cat"`, débit, options de rigctld connues (celles du profil qualifié).
- `audio_match` : comment reconnaître la carte son du poste (même branche de l'arbre USB que le port de commande).
- `checks` : réglages de menu du poste à LIRE et à signaler (IC-7300MK2 : DATA MOD = USB, débit CI-V, CI-V USB
  Echo Back, TOT du poste), par les clés existantes de `rigsettings`.

Fait au lot E0 (étape 555) autrement que prévu : la section `[express]` est lue et validée par `trxstation/express`
(comme `[remote_settings]` par `rigsettings`) et IGNORÉE par `rigspec.parse` : elle ne sert qu'à l'installation et
n'est jamais envoyée aux clients, donc ni `RigSpec`, ni `hello.rig_spec`, ni `RigSpecInfo` ne changent.

### 5.2 Ordre de détection

0. **Tout port série est ouvert avec RTS et DTR maintenus bas** (réglés avant l'ouverture quand le système le
   permet), jamais remontés pendant la détection ; juste après l'identification, le PTT du poste est relu (« t »).
   Un poste trouvé en émission = détection arrêtée, ordre de retour en réception (T 0), message à l'opérateur et
   passage à l'assistant guidé (§ 3).
1. Ports USB présents, comparés aux `usb_match` des postes qualifiés de la liste retenue (§ 4.1).
2. Pour le candidat : rigctld temporaire sur 127.0.0.1 (comme l'assistant actuel), lecture de la fréquence, du mode
   et de l'identification. Lecture seule, aucune émission.
2b. **Aucun poste qualifié reconnu : détection générique** (postes potentiellement compatibles, décision 10). Sur
   chaque port USB série inconnu, aux débits courants (115200, 38400, 19200, 9600, 4800), une seule commande
   d'identification en lecture seule par famille : CI-V « 19 00 » vers l'adresse de diffusion (Icom : l'adresse
   rendue donne le modèle), « ID; » (Yaesu, Kenwood, Elecraft : le numéro rendu donne le modèle). Réponses
   attendues dans `usb-integre.toml` (§ 4.1). Un port qui ne répond pas est laissé tel quel ; un port reconnu comme
   autre chose (GPS, onduleur) n'est plus jamais sondé. Puis rigctld temporaire avec le numéro Hamlib trouvé,
   comme en 2.
3. Carte son : celle qui partage la branche USB du port de commande ; contrôle de la réception (niveau de bruit non
   nul).
4. Réglages de menu du poste (`checks`) : lus. Un réglage qui empêche la modulation par l'USB (DATA MOD) est
   affiché avec un bouton « Corriger » (écriture par `rigsettings`, IC-7300MK2 qualifié en écriture) : écriture
   seulement sur ce clic, jamais toute seule.
5. Deux postes qualifiés branchés, ou un poste reconnu par l'USB mais muet (éteint, débit du menu CAT changé) :
   message clair (« Allume le poste », « Débit CAT du poste : remets 115200 ») puis nouvel essai ; au troisième échec,
   assistant guidé.

### 5.3 Ce qui est écrit dans station.toml

- `[rig]` : modèle, port (nom stable : by-id sous Linux), débit, PTT CAT, options du profil qualifié.
- `[audio]` : cartes son trouvées en 5.2.
- `[[bands]]` : liste par défaut (§ 5.4).
- `[safety]` : valeurs par défaut actuelles (TOT 90 s, etc.).
- Réseau : « réseau local en HTTPS » (choix proposé aujourd'hui par l'assistant), certificat fait par la station.
- Compte : un opérateur, identifiant `operateur` (modifiable plus tard), mot de passe généré (§ 6.3).
- Marque `express = true` dans l'état de la station (pas dans station.toml) : sert à afficher les rappels de fin
  (§ 6.5) et à la sonde de statistiques si elle existe un jour.

### 5.4 Bandes par défaut (décisions 4 à 6)

Fichier de données (`trxstation/express/bands.toml`, proposé). Bandes radioamateur de la Région 1 de l'IARU
(décision 4) ; pour chacune, les limites LES PLUS LARGES qu'on trouve dans le monde (décision 12 : c'est le poste
qui impose les limites, pas la station), ramenées à ce que le poste couvre en émission (`dump_caps`). Les limites
sont des données de la station, pas de la liste publiée (§ 4.1) : une correction passe par une version de la
station.

| Bande | Limites (MHz) |
|---|---|
| 2200 m | 0,1357 – 0,1378 |
| 630 m | 0,472 – 0,479 |
| 160 m | 1,800 – 2,000 |
| 80 m | 3,500 – 4,000 |
| 60 m | 5,250 – 5,450 |
| 40 m | 7,000 – 7,300 |
| 30 m | 10,100 – 10,150 |
| 20 m | 14,000 – 14,350 |
| 17 m | 18,068 – 18,168 |
| 15 m | 21,000 – 21,450 |
| 12 m | 24,890 – 24,990 |
| CB 11 m | 26,000 – 27,999 (décision 13) |
| 10 m | 28,000 – 29,700 |
| 6 m | 50,000 – 54,000 |
| 4 m | 70,000 – 70,500 |
| 2 m | 144,000 – 148,000 |
| 70 cm | 420,000 – 450,000 |
| 23 cm | 1240 – 1300 |
| 13 cm | 2300 – 2450 |
| 6 cm | 5650 – 5925 |
| 3 cm | 10 000 – 10 500 |

Les bandes au-dessus de 1 GHz ne servent qu'aux postes qui les couvrent (IC-905, par exemple). Bandes d'un seul
pays (8 m, 5 MHz hors canaux…) : ajout manuel, menu 3.2.

45 m et 85 m : absents (décision 6). `enforce_bands` garde sa valeur par défaut (`true`) : contrôle gardé avec des
limites larges (§ 3).

## 6. Parcours de l'opérateur (étape a, réseau local)

### 6.1 Vue d'ensemble

1. Installer (une action par système, § 7).
2. Brancher et allumer le poste.
3. Ouvrir la page d'installation (ouverte toute seule sous Windows et Debian avec bureau ; `https://openremotetrx.local`
   ou QR code pour le Pi).
4. Preuve de présence (§ 6.2), détection (§ 5), mot de passe montré (§ 6.3).
5. **Première émission** (§ 6.4).
6. Écran de fin : ce qui reste à faire, à son rythme (§ 6.5).

Aucune question à l'opérateur entre 1 et 5, sauf les boutons « Corriger » d'un réglage du poste et « Continuer ».

### 6.2 Page d'installation du premier démarrage

- Servie par la station tant qu'aucun compte n'existe, sur le réseau local seulement (adresses privées, refus de
  toute autre), SANS limite de durée (décision 17).
- **Preuve de présence par le poste** : la page demande « tourne le bouton de fréquence du poste » ; la station lit
  le changement de fréquence par la CAT (lecture seule) et ouvre la suite. Sans clavier ni écran (Pi), l'opérateur
  n'a aucun code à recopier, et quelqu'un du réseau qui n'est pas devant le poste ne peut rien faire.
- Sous Windows et Debian avec bureau, la page s'ouvre sur `localhost` : même preuve, pour rester simple et
  identique partout.
- Une fois le compte créé, la page d'installation n'existe plus (redirection vers la page de connexion).
- Une seule installation à la fois : la première page qui a passé la preuve de présence garde la main ; une autre
  page voit « Installation en cours sur un autre appareil ».

- **Fait à l'étape 561 (E2)** : `trxstation/express/web.py` et `trxstation/express/page/`, lancé par
  `trx-setup --express --page [--ensuite COMMANDE]`. Ordre retenu : détection D'ABORD (lecture seule, il faut
  connaître le poste pour lire sa fréquence), puis preuve de présence. Le serveur occupe le port de la station (8443)
  avec le certificat qu'elle gardera : l'avertissement du navigateur n'est accepté qu'une fois. La preuve passe quand
  la fréquence change d'au moins 10 Hz pendant qu'UNE SEULE page attend depuis la lecture de départ ; deux pages en
  attente = « Une autre page attend aussi », personne ne passe (une page du réseau peut gêner, jamais prendre la
  main) ; une page qui ne demande plus l'état depuis 4 s n'attend plus. PTT relu à chaque lecture : émission = T 0 et
  arrêt. La page qui a passé la preuve reçoit le mot de passe (jusqu'à « J'ai noté mon mot de passe »), les autres
  voient « Installation en cours sur un autre appareil ». Ensuite le serveur rend le port, lance `--ensuite`
  (démarrage du service, fourni par les installateurs des lots E4 / E5) et la page s'ouvre toute seule sur la page
  de la station dès qu'elle répond. Codes ORT-9026 (échec d'une étape) et ORT-9027 (station configurée).

### 6.3 Mot de passe et accès

- Mot de passe fort généré par la station, montré UNE fois en gros caractères, avec un bouton « Copier » et un QR
  code pour l'application Android (même QR que le menu 4.1).
- La page dit d'ajouter la page aux favoris et, pour le téléphone, de scanner le QR.
- Avertissement du certificat : expliqué par une image (« Avancé » puis « Continuer ») avant d'ouvrir la page de
  pilotage depuis le téléphone ; le vrai certificat vient avec l'étape (b) (§ 9.2).
- Nom `openremotetrx.local` annoncé en mDNS (Avahi sous Linux, natif sous Windows 10 / 11) ; l'adresse IP reste
  affichée en secours (certaines box filtrent le mDNS). Étape 561 : le certificat couvre déjà `<nom de la
  machine>.local` (publié par Avahi et par Windows pour le nom de la machine) ; un nom fixe `openremotetrx.local`
  demande de nommer la machine ainsi, ce que fera l'image Raspberry Pi (lot E5) ; un annonceur mDNS à part n'est
  pas ajouté (dépendance de plus pour un seul nom).

### 6.4 Première émission

Écran « Ta première émission » dans la page de pilotage, après la connexion :

- Rappel en tête : charge fictive, ou antenne à puissance réduite, sur une bande de ta licence ; puissance actuelle
  lue sur le poste et affichée.
- Fréquence proposée dans une bande de la liste, mode de la fiche (USB-D sur l'IC-7300MK2).
- Bouton PTT habituel (bascule) ; la page montre l'état renvoyé par la station, le compte à rebours du TOT, le
  niveau de puissance et l'ALC lus sur le poste, et une phrase : « Regarde l'écran de ton poste : TX doit être
  allumé ».
- Ensuite, trois petits défis facultatifs, présentés comme un jeu (« Vérifie que la sécurité marche ») : STOP pendant
  une émission ; fermer l'onglet pendant une émission (retour en réception en 2 s) ; PTT sur une fréquence hors de
  la liste (refus). Ils sont OBLIGATOIRES avant l'étape (b) (§ 9.1), pas avant la première émission.
- RÉALISATION (lot E3, étape 562) : panneau de la page `express.js`, ouvert tant que la première émission n'est pas
  faite. Fréquence proposée : 28,5, 14,25, 7,15, 3,7 MHz ou 145,5 MHz, la première permise par la liste ; mode =
  premier de `[rig] tx_modes` (mode données d'un Icom), sinon USB. Les défis sont NOTÉS PAR LA STATION quand ils
  arrivent vraiment, jamais cochés par la page : STOP pendant SA propre émission ; connexion fermée pendant SA propre
  émission ; `toggle` refusé `out_of_band` (fréquence proposée : 10, 5, 15 ou 20 MHz, la première hors de la liste).
  La puissance réglée est affichée (niveau RFPOWER) ; l'ALC et le TOT restent sur les instruments habituels.

### 6.5 Écran de fin

Liste à cocher, gardée par la station et montrée à chaque connexion tant qu'elle n'est pas finie (bandeau discret) :

- « Les bandes radioamateur et le 11 m (26 à 27,999 MHz) sont autorisées, avec des limites larges : c'est ton poste
  qui décide. Tu peux changer cette liste dans TRX Console, menu 3.2 » (décisions 4, 12, 13) ; 45 m et 85 m, même
  menu (décision 6).
- Poste potentiellement compatible : la note du § 4.2.
- Indicatif et locator (facultatif, menu 5.5).
- TOT du poste (relu sur l'IC-7300MK2 ; lien vers la partie du guide).
- Les trois défis de sécurité (§ 6.4).
- Alertes sur le téléphone (menu 3.5).
- Application Android (QR).
- « Utiliser ta station hors de la maison » = étape (b).
- RÉALISATION (lot E3, étape 562) : gardée dans `express-installation.json` (`first_tx`, `challenges`, `acks`,
  `finished`) ; bandeau discret dès la première émission faite, ouvert d'un toucher ; « C'est noté » pour chaque point
  sauf les défis ; indicatif et alertes comptent aussi s'ils sont déjà réglés ; liste finie = plus rien.

## 7. Par système

### 7.1 Windows : installateur EXE non signé (décisions 7 et 11)

- **Un seul fichier** `openRemoteTRX-Setup-X.Y.Z.exe` (Inno Setup, gratuit ; MSI possible plus tard), non signé.
  Il contient tout : Python embarqué avec ses modules figés par `requirements.lock` (comme le MSIX préparé), code de
  la station, **Hamlib 64 bits** (zip officiel, version et SHA-256 figés à la fabrication, comme
  `compiler-hamlib.sh` ; licence de Hamlib et lien vers ses sources livrés avec), décodeurs FreeDV.
- **Une seule autorisation** (fenêtre de contrôle de compte de Windows, éditeur « inconnu ») ; l'installateur fait
  alors tout seul ce que l'opérateur fait aujourd'hui à la main : règles du pare-feu (profil Privé), réseau de la
  maison en profil Privé (si l'opérateur accepte), veille désactivée sur secteur (si l'opérateur accepte),
  démarrage de la station à l'ouverture de session, raccourcis du menu Démarrer, ouverture de la page d'installation
  (§ 6.2) à la fin.
- **Pilote USB** : vérifié (Icom 1.80 et plus, CP210x pour Yaesu) ; absent ou trop ancien = lien vers la page du
  fabricant et mode d'emploi en images (pilotes du fabricant non redistribués).
- **Avertissements de Windows à expliquer AVANT le téléchargement**, en images, sur la page de téléchargement et
  dans le guide :
  - SmartScreen « Windows a protégé votre ordinateur » : « Informations complémentaires » puis « Exécuter quand
    même » ;
  - **Smart App Control** (Windows 11 installé à neuf) : BLOQUE tout programme non signé, sans bouton pour passer
    outre ; seule issue, le couper dans Sécurité Windows (et Windows ne le rallume pas). À dire franchement, avec le
    zip actuel en solution de repli. [À vérifier au lot E4 sur un PC où il est en marche.]
  - antivirus qui se méfie d'un installateur inconnu : empreinte SHA-256 publiée à côté du fichier.
- **Mise à jour** : par le mécanisme signé actuel (`update/`, la signature Ed25519 de la station vaut pour le
  contenu, même sans signature Windows) ou en relançant un installateur plus récent.
- **Désinstallation** propre (« Applications installées »), configuration gardée dans `C:\ProgramData\trx-remote`.
- **Garde de fin, obligatoire** (leçon de l'essai S0 du Store, § 4.1 de son cahier : une station tuée par une
  désinstallation ou un remplacement de fichiers a laissé rigctld orphelin, poste EN ÉMISSION) : avant de remplacer
  ou de retirer un fichier, l'installateur arrête la station proprement, attend la réception relue (T 0, relu sans
  cache) et refuse de continuer pendant une émission ; tests de panne au lot E4.
- Le zip actuel reste. Le MSIX du Store (`docs/store-microsoft-cahier-des-charges.md`) : en pause (décision 19).

### 7.2 Raspberry Pi : image prête

- Image Raspberry Pi OS 64 bits (Lite) avec la station déjà installée : Hamlib compilé, environnement Python figé
  par `requirements.lock`, services systemd, Avahi.
- Écrite avec **Raspberry Pi Imager** (dépôt personnalisé qui liste l'image) : Wi-Fi, compte et SSH réglés dans
  Imager, rien d'autre. [À vérifier : personnalisation d'Imager sur une image dérivée (pi-gen).]
- Premier démarrage : la station cherche d'abord une mise à jour signée d'elle-même et l'installe (poste pas encore
  configuré, donc aucune émission possible), puis lit la liste des postes qualifiés (§ 4.1). Une image ancienne
  reste ainsi utilisable longtemps sans être refabriquée. Ensuite, la station attend le poste, la page
  d'installation est à `openremotetrx.local` (§ 6.2).
- Mises à jour : le système de mise à jour signé actuel (`update/`).
- Fabrication par `pi-gen` à chaque release, sur **minix-bzh** d'abord, plus tard sur une autre machine Linux
  (décision 15) : machine de fabrication PARAMÉTRABLE (adresse, compte, dossier de travail dans un fichier de
  réglages local hors dépôt), jamais écrite en dur dans les scripts. Sur minix-bzh : dans le compte de bob, sans
  sudo si pi-gen le permet (Docker : bob est dans le groupe `docker`), et jamais pendant une émission ni un essai.
  Hébergement dans la Release GitHub (2 Gio au plus par fichier, image compressée).

### 7.3 Debian

- Priorité basse (peu de débutants). Dans un premier temps : le paquet actuel, avec la page d'installation (§ 6.2)
  ouverte à la fin de `install.sh` à la place du menu 2.1.
- **Phase 2** (décision 16) : paquet `.deb` ouvert d'un double-clic dans le gestionnaire de logiciels.

## 8. Série d'essais de déploiement

Lancée automatiquement pendant la détection (sans émission) et proposée après la première émission (avec
émission). Chaque essai : un code ORT existant ou nouveau, un nœud du dépanneur, une correction proposée quand c'est
possible. Verdict final : **« Prête pour le réseau local »** ou la liste de ce qui bloque.

Sans émission :

- port de commande déjà pris par un autre programme (WSJT-X, Log4OM, JTDX, pilote d'un autre logiciel) ;
- droits sur le port (groupe `dialout`), service Linux qui gêne le port (ORT-2019) ;
- économie d'énergie USB (suspension sélective de Windows, autosuspend de Linux), hub non alimenté, contrôleur USB
  partagé ;
- carte son : mauvaise association, fréquence d'échantillonnage, niveau de réception nul ou saturé ;
- version de Hamlib, pilote Windows, réglages du poste (`checks`), TOT du poste ;
- veille, pare-feu, profil réseau, horloge, disque, mémoire ; alimentation du Pi (sous-tension relevée par
  `vcgencmd`).

Avec émission (charge fictive, à la demande de l'opérateur) :

- les trois défis de sécurité (§ 6.4) ;
- **retour de HF dans l'USB** : émissions courtes à puissance croissante (paliers choisis par l'opérateur sur le
  poste), en comptant erreurs CAT, décrochages USB et coupures du son ; un décrochage = verdict « filtrage à
  revoir » (perles de ferrite, masse) avec le lien du guide ;
- relecture du PTT et du temps de retour en réception.

Rapport : le rapport de dépannage actuel (menu 6.3), avec une section « déploiement ». Envoi facultatif, sur
action de l'opérateur, pour enrichir la liste des configurations connues.

## 9. Étape b : utilisation à distance

Assistant séparé, lancé depuis l'écran de fin quand l'opérateur le décide. Il est guidé, pas « express » : c'est là
qu'est le risque. Il fera l'objet de son propre cahier ; ici, le cadre.

### 9.1 Conditions avant d'ouvrir l'accès distant

- les trois défis de sécurité réussis sur ce matériel ;
- TOT du poste réglé (lu quand le poste le permet, sinon confirmé par l'opérateur) ;
- mot de passe fort (déjà le cas avec le mot de passe généré) ;
- alertes sur le téléphone réglées, alerte d'essai reçue ;
- bandes : simple rappel du menu 3.2 (décision 14), pas de confirmation exigée.

### 9.2 Nom et certificat sans faire passer le flux par le VPS

- Chaque station reçoit un nom aléatoire sous un domaine du projet (ex. `k7f3q2.st.rf-diy.com`, jamais l'indicatif :
  les noms des certificats sont publics dans les journaux de transparence).
- La station obtient elle-même un certificat Let's Encrypt par le défi DNS (DNS-01) : le VPS ne fait que poser
  l'enregistrement TXT, sur demande signée par la clé de la station. La clé privée du certificat ne quitte jamais la
  station.
- Le nom pointe vers l'adresse LOCALE de la station : plus d'avertissement du navigateur dès l'étape (a)
  (amélioration possible de l'étape a), et le flux reste direct dans la maison. Réserve : certaines box bloquent un
  nom public qui pointe vers une adresse privée (protection « DNS rebinding ») : adresse IP gardée en secours.
- Limites de Let's Encrypt par domaine enregistré [à vérifier au moment du lot, choix d'un domaine dédié].

### 9.3 Liaison à distance

Ordre de préférence pour un débutant :

1. **Liaison sortante sans réglage de la box** : le VPS sert seulement à la mise en relation (signalisation WebRTC,
   STUN) ; le son passe en direct entre le téléphone et la station. Le VPS ne relaie le flux (TURN) que si la liaison
   directe échoue (certains opérateurs 4G, double box) : environ 50 à 100 kbit/s par client en audio, plus le
   waterfall s'il est affiché ; limite de débit et de durée par station. La page de pilotage elle-même (HTTPS) doit
   aussi passer : relais HTTPS ou tunnel par le VPS à étudier dans le cahier de l'étape (b).
2. VPN de l'opérateur (WireGuard de sa box, par exemple) : mode d'emploi par box courante.
3. Port ouvert sur la box : en dernier recours, avec les mises en garde de `docs/acces-distant.md`.

Rappel : le relais actuel (`relay.rf-diy.com`) sert à la présence et au monitoring, pas au son ; la mise en relation
serait un service nouveau sur le VPS.

## 10. Langues et textes

- Nom affiché : FR « Installation express », EN « Express setup », DE « Schnellinstallation », ES « Instalación
  exprés » (décision 18).
- Tous les textes de la page d'installation et de la première émission en 4 langues (`page.*.json`), allemand
  vouvoyé, comme le reste de la page. Langue choisie d'après le navigateur, modifiable en haut de la page.
- Guide de l'opérateur : nouvelle partie « Installation express » en tête, dans les 4 langues ; le « Démarrage
  rapide » actuel devient la voie des postes non qualifiés.

## 11. Sécurité (récapitulatif)

- Toutes les règles de sécurité d'émission restent actives dès la première émission (§ 3).
- Page d'installation : réseau local, sans limite de durée, preuve de présence par le poste, une seule installation
  à la fois, disparue après la création du compte.
- Détection : ports ouverts RTS et DTR bas, PTT relu après l'identification, une commande d'identification en lecture
  seule par famille (§ 5.2).
- Aucune écriture dans le poste sans un clic de l'opérateur ; détection en lecture seule.
- Liste des postes qualifiés : signée par l'utilisateur, type vérifié, schéma strict, rejeu refusé, copie de
  secours (§ 4.1).
- Bandes : liste par défaut décidée par l'utilisateur, jamais vide en express ; `enforce_bands` inchangé.
- Accès distant fermé tant que les conditions du § 9.1 ne sont pas remplies.
- Tests de panne à écrire pour tout ce qui touche à l'émission : première émission (bascule, TOT, onglet fermé),
  page d'installation (accès refusé hors réseau local, sans preuve de présence, seconde page pendant une
  installation), détection (port qui met le poste en émission à l'ouverture : arrêt, T 0, assistant guidé).

## 12. Lots

- **E0** (FAIT, étape 555, station 0.418.0 ; liste à signer par l'utilisateur) : données. Réponses d'identification par marque dans `usb-integre.toml` (§ 5.2). Section `[express]` des fiches (IC-7300MK2 d'abord, relevée sur le vrai poste), table des bandes
  (§ 5.4), mises à jour de `rigspec` et du protocole ; `scripts/build_express_list.py`, schéma, test de cohérence
  avec les fiches publiques, publication et signature de `postes.json` (§ 4.1), procédure de signature dans
  `docs/en-attente.md` § « Mises à jour ».
- **E1a** (FAIT, étape 558, station 0.421.0) : liste téléchargée et vérifiée (`express/fetch.py` : copie livrée,
  liste gardée revérifiée à chaque lecture, liste publiée retenue seulement si signée et plus récente ; jamais
  d'erreur sans Internet) ; boîtier USB commun (`express/topology.py` : Linux par /sys, concentrateur non racine qui
  ne porte que des parties de poste ; Windows par le conteneur PnP, celui du PC exclu) ; détection
  (`express/detect.py` : postes qualifiés par l'identité USB puis la réponse d'identification attendue, sinon
  détection générique « ID; » / CI-V « 19 00 » à 115200, 38400, 19200, 9600, 4800 bauds ; confirmation par un
  rigctld temporaire qui lit le PTT EN PREMIER, poste trouvé en émission = T 0 et arrêt) ; configuration
  (`express/configure.py` : poste, son, toutes les bandes par défaut à leurs limites larges, sans rognage par les
  plages de Hamlib, décision 12) ; commande `trx-setup --express` (`express/cli.py` : station arrêtée, fichier
  absent, un résumé, UNE confirmation, réseau local en HTTPS, compte `operateur` au mot de passe généré, fin qui
  cite les menus 1.1 et 3.2). Tout doute = assistant guidé (raisons `no_port`, `not_found`, `several`, `too_old`,
  `silent`, `keyed`, `no_audio`).
- **E1b** (FAIT, étape 560, station 0.423.0) : rappel hebdomadaire des postes potentiellement compatibles (§ 4.2 :
  page, application, console, alerte du téléphone, 3 mois au plus).
- **E2** (FAIT, étape 561, station 0.424.0) : page d'installation du premier démarrage (§ 6.2, 6.3), preuve de
  présence, mot de passe, QR code ; nom mDNS fixe avec le lot E5.
- **E3** (FAIT, étape 562, station 0.425.0) : écran « Première émission » et écran de fin (§ 6.4, 6.5), menu 3.2
  cité ; message et commande `express` (docs/protocole.md § 29), panneau `express.js` de la page ; écran de
  l'application à faire.
- **E4a** (FAIT, étape 563, station 0.426.0) : installateur EXE (§ 7.1), `scripts/build_windows_exe.py` (sur le PC
  « tour radio », Inno Setup 6) et `windows/exe/` : Python embarqué et modules figés comme le MSIX, Hamlib 64 bits
  officiel (dernière Release, empreinte de son SHA256SUM-w64 ; version figée sans réseau) trouvé par la station
  (`hamlib.bundled_dir`), FreeDV facultatif ; une seule autorisation UAC ; cases « réseau en profil Privé », « pas de
  veille sur secteur », « indicateur près de l'horloge » ; pare-feu (réseaux privés), tâches planifiées et raccourci
  comme le zip ; page d'installation ouverte dans le navigateur à la fin (`--navigateur`) si la station n'est pas
  configurée, sinon « Démarrer la station ». GARDE DE L'INSTALLATEUR `trxstation/express/installguard.py`
  (bibliothèque standard seule, Python embarqué nu extrait AVANT toute copie) : émission en cours = refus, sans rien
  arrêter ; sinon arrêt propre demandé au superviseur, puis tout rigctld qui répond encore : cache coupé, « T 0 »,
  PTT relu à 0 ; station qui ne s'arrête pas ou poste qui reste en émission = refus ; même garde avant la
  désinstallation. Installation par le zip présente = refus (la désinstaller d'abord, configuration gardée).
- **E4b** : essai réel de l'EXE (PC de l'utilisateur ; jamais sur le PC « tour radio », station d'essai du FTDX10),
  SmartScreen et Smart App Control vérifiés, pilote USB vérifié (Icom 1.80+, CP210x), commandes dans le PATH, page de
  téléchargement avec les avertissements en images et l'empreinte SHA-256, guide de l'opérateur.
  FAIT (étapes 564-567, 2026-12-17) : installateur validé sur un PC (installation, mise à jour, garde, désinstallation) ;
  deux défauts corrigés (droits du dossier de données ; lecture de l'état de la passerelle réessayée sous Windows) ;
  pilote USB vérifié quand aucun poste n'est trouvé (`express/drivers.py`) ; commandes dans le PATH du système ; page
  `docs/site/telecharger/` (`scripts/build_download_page.py`) ; guide. Reportés : essais avec un poste, Smart App
  Control sur un PC neuf.
- **E5** : images Raspberry Pi (§ 7.2), machine de fabrication paramétrable (Debian dans WSL sur le PC des calculs
  lourds, ou PC Linux avec Docker).
  - **E5a** (FAIT, étape 568, station 0.431.0) : étape pi-gen `pi/stage-openremotetrx/`, `install.sh --image`,
    `trx-firstboot.service` (groupes du compte d'Imager, mise à jour signée `--premier-demarrage`), `trx-express.service`
    (page sous le compte trx, configuration installée à sa sortie, station démarrée), `scripts/build_pi_image.py`
    (`.pi-image.toml` hors dépôt, refus pendant une émission, processeurs limités).
  - **E5b** (demande de l'utilisateur du 2026-12-17 : prévoir AUSSI la version avec écran ; fabrication dans une
    Debian 13 sous WSL sur le PC des calculs lourds plutôt que sur minix-bzh) : étape 569, station 0.432.0 FAITE :
    une fabrication = deux images, `…-openremotetrx-lite.img.xz` (sans bureau) et `…-openremotetrx-bureau.img.xz`
    (stage3 et stage4 posés sur la station, puis `pi/stage-openremotetrx-bureau/` : tant que
    `/etc/trx-remote/station.toml` n'existe pas, la session graphique ouvre https://localhost:8443/ dans Chromium) ;
    `build_pi_image.py` : mode WSL (`wsl`, `windows_dir` dans `.pi-image.toml`, pi-gen natif `build.sh`, attaché
    jusqu'à la fin, refus si la station Windows ou Linux de la machine émet), `--variante lite|toutes`. SUIVANT :
    première fabrication, essai sur un vrai Raspberry Pi 4 / 5 (Imager : compte, Wi-Fi, SSH ; nom
    `openremotetrx` gardé), dépôt personnalisé d'Imager (`os_list` ; [à vérifier : réglages d'Imager appliqués à
    une image dérivée de pi-gen]), images jointes à la Release (2 Gio au plus chacune ; [à vérifier : taille de
    l'image avec bureau compressée]).
- **E6** : série d'essais de déploiement (§ 8), codes ORT, nœuds du dépanneur, section du rapport.
  - **E6a** (sans émission) FAIT, étapes 570-571, stations 0.433.0-0.434.0 : `trxstation/express/deploy.py` (programme de radio
    ouvert, services qui gênent le port, droits du port, veille USB, Hamlib, disque, mémoire, sous-tension du Pi,
    pare-feu, pilotes Windows, constats de l'ordinateur de `hostcheck`), verdict, page, `trx-setup --express`,
    rapport `deploiement.txt`, ORT-9028 ; dépanneur : question `ex-quoi` et dix conclusions `c-ex-*`, ouvertes
    depuis chaque constat de la page (étape 571).
  - **E6b** (poste branché) : niveau du son de réception (nul ou saturé, fréquence d'échantillonnage ; reporté d'E6a,
    il faut un poste pour l'essayer), puis avec émission sur charge fictive : défis de sécurité, retour de HF dans
    l'USB, relecture du PTT.
- **E7** : Debian, phase 2 (§ 7.3).
- **E8** : étape (b), cahier à part (§ 9).

Chaque lot : guide de l'opérateur (4 langues), changements par poste (`changes.toml`), essais réels sur
l'IC-7300MK2 (Windows, minix-bzh, Pi s'il y en a un).

## 13. Questions ouvertes

Aucune : Q1 à Q9 répondues le 2026-12-16 (décisions 10 à 18), Q10 et Q11 le même jour (décisions 19 et 20).
