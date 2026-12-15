# Installation express : cahier des charges

Version 1.1 (étape 512, 2026-12-15). Aucun code. Demande et décisions de l'utilisateur du 2026-12-15.
v1.1 : liste des postes qualifiés publiée à part, signée par l'utilisateur (décisions 8 et 9, § 4.1).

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

## 3. Points à signaler (avis de Claude)

- **Aucune règle de sécurité d'émission n'est assouplie.** PTT en bascule, état tenu par la station, TOT de la
  station (90 s), battements 500 ms / 2 s, retour en réception à la déconnexion, verrou mono-client, superviseur,
  opérateur sur place : tout reste actif dès la première émission. L'express ne change que la façon de remplir
  `station.toml`.
- **La règle « liste de bandes vide = réception seule » ne change pas** : l'express REMPLIT la liste (décision 4).
  Changement réel : la liste n'est plus choisie bande par bande par l'opérateur, c'est une valeur par défaut qu'il
  ajuste ensuite (décision 2). À écrire dans CLAUDE.md (« Règles de sécurité d'émission ») à la livraison du premier
  lot de code.
- **L'assistant du premier démarrage est une porte ouverte** tant que le compte n'existe pas. Il est réservé au
  réseau local, limité dans le temps et exige une preuve de présence devant le poste (§ 6.2).
- **Le TOT du poste** (dernière barrière quand le PC ou le câble tombe) n'empêche pas la première émission sur le
  réseau local : l'opérateur est dans la maison, à quelques mètres du poste. Il devient obligatoire avant l'accès
  distant (§ 9).
- **Le « mode déploiement » ne couvrira jamais tous les cas.** Il s'agit d'un catalogue de causes de panne connues,
  chacune avec son code ORT et son nœud du dépanneur, qui grandit avec les rapports (§ 8).

## 4. Qui a droit à l'express

- **Poste** : poste présent dans la **liste des postes qualifiés** (§ 4.1), et seulement elle : le module
  d'installation ne lit ni la page publique ni le verdict calculé. Aujourd'hui : **IC-7300MK2** ; **IC-705** et
  **FTDX10** dès que leurs données express sont relevées sur le vrai poste.
- **Système** : Windows 10 / 11 64 bits (paquet du Microsoft Store), Raspberry Pi 4 ou 5 (image prête), Debian 12
  ou 13 (paquet actuel, express en dernier, § 7.3).
- **Liaison** : un seul câble USB (CAT et son intégrés au poste). Interfaces externes (Digirig, SignaLink) : hors
  express.
- **Sinon** : l'express s'arrête PROPREMENT et passe à l'assistant actuel (menu 2.1), avec une phrase qui dit
  pourquoi (« Ton poste n'est pas encore dans la liste des postes qualifiés : configuration guidée »). Rien n'est
  perdu : ce qui a été détecté est proposé par défaut.

### 4.1 Liste des postes qualifiés (décisions 8 et 9)

- **Source unique dans le dépôt** : la section `[express]` des fiches techniques
  `trxstation/rigspec/models/<numéro Hamlib>.toml` (§ 5.1), avec `qualified = true`.
- **Fichier fabriqué, jamais écrit à la main** : `python scripts/build_express_list.py` produit
  `docs/site/express/postes.json` (GitHub Pages) à partir de ces sections. Le script refuse `qualified = true` si la
  fiche publique du même poste (`docs/postes/donnees/`) n'a pas le verdict ★ GO ou GO avec réserve, ou si un champ
  `[express]` n'est pas relevé sur le vrai poste. Un test refuse un fichier publié périmé ou incohérent ; une fiche
  publique retombée en NO-GO fait échouer le test tant que le poste reste dans la liste.
- **Format** : JSON (lu par la bibliothèque standard). Champs de tête : `type = "openremotetrx-express-rigs"` (la
  signature ne vaut que pour ce type de fichier, jamais pour un paquet), `seq` (numéro croissant), `date`, `rigs`.
  Par poste : numéro Hamlib, nom, données `[express]`, **`station_min`** (version de station qui sait le faire
  marcher).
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
  publiée ne sert QU'À l'installation express.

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

Champ ajouté à `rigspec` = mise à jour de `RigSpec` / `check`, `generic.toml`, chaque fiche, l'exemple
`hello.rig_spec`, `docs/protocole.md` et `RigSpecInfo` (convention du projet).

### 5.2 Ordre de détection

1. Ports USB présents, comparés aux `usb_match` des postes de la liste qualifiée retenue (§ 4.1).
2. Pour le candidat : rigctld temporaire sur 127.0.0.1 (comme l'assistant actuel), lecture de la fréquence, du mode
   et de l'identification. Lecture seule, aucune émission.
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

Fichier de données (`trxstation/express/bands_r1.toml`, proposé), limites de la Région 1 de l'IARU, ramenées à ce
que le poste couvre en émission (`dump_caps`) :

| Bande | Limites (MHz) |
|---|---|
| 2200 m | 0,1357 – 0,1378 |
| 630 m | 0,472 – 0,479 |
| 160 m | 1,810 – 2,000 |
| 80 m | 3,500 – 3,800 |
| 60 m | 5,3515 – 5,3665 |
| 40 m | 7,000 – 7,200 |
| 30 m | 10,100 – 10,150 |
| 20 m | 14,000 – 14,350 |
| 17 m | 18,068 – 18,168 |
| 15 m | 21,000 – 21,450 |
| 12 m | 24,890 – 24,990 |
| CB 11 m | 26,965 – 27,405 (Q4) |
| 10 m | 28,000 – 29,700 |
| 6 m | 50,000 – 54,000 (Q3) |
| 4 m | 70,000 – 70,500 (Q3) |
| 2 m | 144,000 – 146,000 |
| 70 cm | 430,000 – 440,000 |
| 23 cm | 1240 – 1300 |

45 m et 85 m : absents (décision 6). `enforce_bands` garde sa valeur par défaut (`true`).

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
  toute autre), pendant **30 minutes** après le démarrage de la station (relancées par un redémarrage).
- **Preuve de présence par le poste** : la page demande « tourne le bouton de fréquence du poste » ; la station lit
  le changement de fréquence par la CAT (lecture seule) et ouvre la suite. Sans clavier ni écran (Pi), l'opérateur
  n'a aucun code à recopier, et quelqu'un du réseau qui n'est pas devant le poste ne peut rien faire.
- Sous Windows et Debian avec bureau, la page s'ouvre sur `localhost` : même preuve, pour rester simple et
  identique partout.
- Une fois le compte créé, la page d'installation n'existe plus (redirection vers la page de connexion).

### 6.3 Mot de passe et accès

- Mot de passe fort généré par la station, montré UNE fois en gros caractères, avec un bouton « Copier » et un QR
  code pour l'application Android (même QR que le menu 4.1).
- La page dit d'ajouter la page aux favoris et, pour le téléphone, de scanner le QR.
- Avertissement du certificat : expliqué par une image (« Avancé » puis « Continuer ») avant d'ouvrir la page de
  pilotage depuis le téléphone ; le vrai certificat vient avec l'étape (b) (§ 9.2).
- Nom `openremotetrx.local` annoncé en mDNS (Avahi sous Linux, natif sous Windows 10 / 11) ; l'adresse IP reste
  affichée en secours (certaines box filtrent le mDNS).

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

### 6.5 Écran de fin

Liste à cocher, gardée par la station et montrée à chaque connexion tant qu'elle n'est pas finie (bandeau discret) :

- « Les bandes radioamateur de la Région 1 et le 11 m sont autorisées. Tu peux changer cette liste dans TRX Console,
  menu 3.2 » (décision 4) ; 45 m et 85 m, même menu (décision 6).
- Indicatif et locator (facultatif, menu 5.5).
- TOT du poste (relu sur l'IC-7300MK2 ; lien vers la partie du guide).
- Les trois défis de sécurité (§ 6.4).
- Alertes sur le téléphone (menu 3.5).
- Application Android (QR).
- « Utiliser ta station hors de la maison » = étape (b).

## 7. Par système

### 7.1 Windows : Microsoft Store

- Voie express = le paquet **MSIX du Store** (`docs/store-microsoft-cahier-des-charges.md`) : signé par Microsoft,
  pas d'avertissement SmartScreen, pare-feu posé sans droits d'administrateur, rien à « débloquer » (décision 7).
- **Hamlib** : la décision 3 du Store (Hamlib installé à part par l'opérateur) est l'obstacle principal. Proposition
  (Q2) : au premier lancement, la station télécharge le zip OFFICIEL de Hamlib 64 bits (version et SHA-256 figés à la
  fabrication, comme `compiler-hamlib.sh`), le décompresse dans `C:\ProgramData\trx-remote\hamlib` et règle
  `[tools] hamlib_dir`, sur un clic « Installer Hamlib ». Il reste HORS du paquet (garde de fin, § 4.1 du cahier du
  Store). [À vérifier : règles du Store sur le téléchargement de programmes par une application.]
- **Pilote USB** : MSIX ne peut pas installer de pilote. La station repère un pilote absent ou trop ancien (Icom
  1.80 et plus, CP210x pour Yaesu) et ouvre la page du fabricant avec un mode d'emploi en images.
- **Veille et profil réseau** : la station les lit et propose « Corriger » (veille désactivée sur secteur ; profil
  Privé), avec la demande d'autorisation de Windows ; sinon un mode d'emploi en images.
- Le zip actuel reste pour les autres cas.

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
- Fabrication par `pi-gen` à chaque release (Q6 : quelle machine), hébergement dans la Release GitHub (2 Gio au plus
  par fichier, image compressée).

### 7.3 Debian

- Priorité basse (peu de débutants). Dans un premier temps : le paquet actuel, avec la page d'installation (§ 6.2)
  ouverte à la fin de `install.sh` à la place du menu 2.1.
- Plus tard (Q7) : paquet `.deb` ouvert d'un double-clic dans le gestionnaire de logiciels.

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
- bandes : rappel du menu 3.2 (Q5 : rappel seul, ou confirmation exigée).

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
  exprés » (Q9).
- Tous les textes de la page d'installation et de la première émission en 4 langues (`page.*.json`), allemand
  vouvoyé, comme le reste de la page. Langue choisie d'après le navigateur, modifiable en haut de la page.
- Guide de l'opérateur : nouvelle partie « Installation express » en tête, dans les 4 langues ; le « Démarrage
  rapide » actuel devient la voie des postes non qualifiés.

## 11. Sécurité (récapitulatif)

- Toutes les règles de sécurité d'émission restent actives dès la première émission (§ 3).
- Page d'installation : réseau local, 30 min, preuve de présence par le poste, disparue après la création du compte.
- Aucune écriture dans le poste sans un clic de l'opérateur ; détection en lecture seule.
- Liste des postes qualifiés : signée par l'utilisateur, type vérifié, schéma strict, rejeu refusé, copie de
  secours (§ 4.1).
- Bandes : liste par défaut décidée par l'utilisateur, jamais vide en express ; `enforce_bands` inchangé.
- Accès distant fermé tant que les conditions du § 9.1 ne sont pas remplies.
- Tests de panne à écrire pour tout ce qui touche à l'émission : première émission (bascule, TOT, onglet fermé),
  page d'installation (accès refusé hors réseau local, après 30 min, sans preuve de présence).

## 12. Lots

- **E0** : données. Section `[express]` des fiches (IC-7300MK2 d'abord, relevée sur le vrai poste), table des bandes
  (§ 5.4), mises à jour de `rigspec` et du protocole ; `scripts/build_express_list.py`, schéma, test de cohérence
  avec les fiches publiques, publication et signature de `postes.json` (§ 4.1), procédure de signature dans
  `docs/en-attente.md` § « Mises à jour ».
- **E1** : moteur de détection et d'écriture de `station.toml` (§ 5), avec repli vers l'assistant ; tests avec le
  modèle factice et de faux ports.
- **E2** : page d'installation du premier démarrage (§ 6.2, 6.3), preuve de présence, mot de passe, mDNS.
- **E3** : écran « Première émission » et écran de fin (§ 6.4, 6.5), menu 3.2 cité.
- **E4** : Windows, voie du Store (§ 7.1) : Hamlib au premier lancement, pilote, veille, profil réseau.
- **E5** : image Raspberry Pi (§ 7.2).
- **E6** : série d'essais de déploiement (§ 8), codes ORT, nœuds du dépanneur, section du rapport.
- **E7** : Debian (§ 7.3).
- **E8** : étape (b), cahier à part (§ 9).

Chaque lot : guide de l'opérateur (4 langues), changements par poste (`changes.toml`), essais réels sur
l'IC-7300MK2 (Windows, minix-bzh, Pi s'il y en a un).

## 13. Questions ouvertes

- **Q1** : express réservé aux postes qualifiés, ou ouvert aussi aux postes « potentiellement compatibles » de
  `docs/postes/usb-integre.toml` avec un avertissement (« poste pas encore qualifié ») ?
- **Q2** : Windows : Hamlib téléchargé par la station au premier lancement (§ 7.1), ou garder l'installation à part
  par l'opérateur (décision 3 du Store) ?
- **Q3** : 6 m de 50 à 54 MHz ou de 50 à 52 MHz ; 4 m (70 MHz, bande attribuée pays par pays, pas par l'UIT) dans la
  liste par défaut ou non ?
- **Q4** : limites du 11 m : 26,965 – 27,405 MHz (40 canaux CEPT) ou 26,565 – 27,405 MHz (80 canaux, comme en
  Allemagne) ?
- **Q5** : avant l'accès distant, simple rappel du menu 3.2 ou confirmation de la liste de bandes exigée ?
- **Q6** : image Raspberry Pi : Pi 4 et Pi 5 ; machine de fabrication (pi-gen demande Linux : minix-bzh ou WSL sur
  le PC « tour radio ») ?
- **Q7** : paquet `.deb` pour Debian : maintenant ou plus tard ?
- **Q8** : durée de la page d'installation (30 min proposées) et preuve de présence (bouton de fréquence) : d'accord ?
- **Q9** : nom affiché « Installation express » et ses traductions : d'accord ?
