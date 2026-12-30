# Modes numériques : étalonnage de la modulation et réglages du poste

Cahier des charges v1.1 (étape 593, 2026-12-27 ; décisions QN1 à QN8 de l'utilisateur, étape 594, 2026-12-28 : § 12 ;
conversation FT8). Aucun code. Préalable COMMUN à l'émission FT8 (lot
W2 de `docs/ft8-cahier-des-charges.md`), à l'émission SSTV (lot SS2 de `docs/sstv-cahier-des-charges.md`) et aux modes
numériques à venir (FreeDV en émission, modem de données). Les lots s'appellent « N… ».

## 1. Demande de l'utilisateur (2026-12-18, conversation SSTV)

« Il faut prévoir une phase OBLIGATOIRE d'étalonnage de la modulation pour éviter la distorsion, surtout en FT8, et un
contrôle à l'émission que les réglages n'ont pas été changés par l'opérateur (gain micro, gain audio USB, égaliseur du
poste, DNR, NR…). On peut proposer à l'opérateur de faire ces changements pour lui quand il passe en mode numérique et
de remettre les anciens quand il en sort. »

Trois sujets :

1. **Étalonnage** : trouver, sur le vrai poste, le niveau du son envoyé par la station qui donne la puissance voulue
   SANS action de l'ALC (signal propre). Obligatoire avant la première émission numérique.
2. **Contrôle avant chaque émission** : vérifier, relu sur le poste, que rien de ce qui fixe la qualité du signal n'a
   changé depuis l'étalonnage ; sinon refuser l'émission, avec la raison.
3. **Réglages du poste en numérique** : à l'entrée dans un mode numérique, mettre le poste dans l'état qui convient
   (réception : NR, NB, filtre ; émission : compresseur, égaliseur…), et remettre l'état d'origine à la sortie.

## 2. Ce qui existe déjà et sert

| Brique | Où | Ce qu'elle apporte |
|---|---|---|
| Réglages de menu du poste pour le distant | `docs/bascule-distant-cahier-des-charges.md`, `trxstation/rigsettings/` | lecture « à coup sûr », écriture en LISTE FERMÉE, relecture, fichier d'origine sur disque, remise en état (fin de session, démarrage après plantage), dialectes `civ_menu` / `ascii_ex`, aucune marque hors des fiches ; IC-7300MK2 qualifié en écriture (DATA MOD, coupleur, TOT) |
| Fiches techniques des postes | `trxstation/rigspec/models/<n° Hamlib>.toml` | `[digital] mode` (étape 591), `[remote_settings]` ; DONNÉES seulement |
| Rampe de la tonalité | Autotest, essai E4 (`docs/prequalif-web-cahier-des-charges.md` § 5.1, tableau des essais) | tonalité 1 kHz montée par paliers de -30 à -1 dBFS, Po et ALC lues par palier, « coude » = premier palier à 90 % de la Po maximale, conseil sur USB MOD ; à 50 % de la puissance (à 10 %, un Icom tient la puissance par l'ALC et masque la mesure) |
| Mesures pendant l'émission | Hamlib `l RFPOWER_METER`, `l ALC`, `l SWR` (`trxstation/autotest/rig.py` READ_LEVELS) | lecture de la puissance et de l'ALC |
| Analyseur du signal, mode A | `docs/analyseur-signal-cahier-des-charges.md` § 34 à 40 | le SDR de la station écoute l'émission : écrêtage, IMD deux tons, bruit de la porteuse ; facultatif (station avec SDR) |
| Niveau du son émis | `[audio] tx_gain_db` | gain numérique de la station sur le son envoyé au poste |
| Refus `rig_mod_mic` | bascule-distant § 7 | DATA MOD sur le micro du poste = émission refusée (déjà en place) |

## 3. Principes (décidés : § 12)

- **La station n'écrit pas d'elle-même le niveau qui fixe la puissance réelle** (USB MOD Level, MIC GAIN, puissance) :
  règle du cahier de la bascule (§ 3.2, « réglage de qualification, pas de bascule »). USB MOD Level est censé être
  déjà bien réglé pour la phonie (BLU) ; ensuite on n'y touche plus. L'étalonnage règle le niveau NUMÉRIQUE de la
  station (son propre gain sur le son fabriqué) et RELÈVE les réglages du poste dont il dépend. Seule exception
  (QN1, § 12) : USB MOD Level mis à 50 % sur demande EXPRESSE de l'opérateur, en réception.
- **L'étalonnage est une émission** : prise NORMALE de l'opérateur (mêmes refus que toggle, verrou mono-client,
  battements 500 ms / 2 s, TOT, opérateur sur place, bandes vérifiées, porte audio limitée à la tonalité fabriquée,
  micro du client FERMÉ, STOP, retour en réception sur toute coupure). Jamais lancé par la station d'elle-même.
- **Fail-safe** : un réglage illisible, une mesure absente ou incohérente = pas d'étalonnage valable = pas d'émission
  numérique ; jamais un étalonnage supposé.
- **Aucune marque hors des fiches** : rôles et classes comme la bascule (§ 4.2 de son cahier), un nouveau rôle
  s'ajoute à la liste fermée.
- Le TOS reste une ALERTE seule (décision du 2026-11-19, étape 272) ; l'ALC pendant le trafic : alerte, puis la
  station baisse son PROPRE niveau (§ 6.3, QN6), jamais de coupure.

## 4. Profil « numérique » du poste (fiche technique)

Nouvelle section `[digital_profile]` de chaque fiche `rigspec`, sur le modèle de `[remote_settings]` : des RÔLES, le
moyen de les lire (dialecte ou Hamlib, Hamlib préféré quand il expose le réglage), la valeur voulue en numérique et
ce que la station a le droit d'en faire.

| Rôle | Exemple IC-7300MK2 (à relever) | Côté | Traitement proposé |
|---|---|---|---|
| `mod_level` | USB MOD Level (menu) ; Hamlib `USB_AF_INPUT` s'il existe | émission | RELEVÉ à l'étalonnage, CONTRÔLÉ avant chaque émission ; écrit seulement à 50 % sur demande expresse de l'opérateur (§ 5.3, QN1) |
| `data_mod_source` | DATA MOD (déjà rôle `modulation_source`) | émission | déjà contrôlé (`rig_mod_mic`) |
| `speech_comp` | COMP (Hamlib `U COMP`, niveau `COMP`) | émission | mis à OFF à l'entrée, contrôlé, remis à la sortie (sans effet en mode données sur certains postes : à relever) |
| `tx_eq` | TBW, graves / aigus d'émission (menu) | émission | RELEVÉ et CONTRÔLÉ ; bascule seulement si qualifié en écriture |
| `vox` | VOX | émission | déjà coupé à la connexion |
| `power` | Hamlib `RFPOWER` | émission | RELEVÉ à l'étalonnage ; une puissance différente ne refuse pas (§ 6.2) |
| `rx_nr` | NR (Hamlib `U NR`) | réception | OFF à l'entrée, remis à la sortie (le NR déforme les signaux faibles) |
| `rx_nb` | NB (Hamlib `U NB`) | réception | OFF à l'entrée, remis à la sortie, SAUF si la station le garde (`keep_nb`, parasite local proche : QN7) |
| `rx_anf` | ANF / notch automatique | réception | OFF à l'entrée (il efface les porteuses FT8), remis à la sortie |
| `rx_filter` | largeur du filtre du mode données | réception | 3 kHz au moins si le poste le permet (Icom : jamais de largeur explicite avec `set_mode`, piège connu) |
| `agc` | AGC | réception | lu et montré ; pas de bascule (pratique variable ; QN7 : pas ajouté) |

- Les rôles RÉCEPTION n'ont aucun effet sur la sécurité d'émission ; ils servent le décodage (FT8, SSTV) et passent
  par le mécanisme de la bascule (fichier d'origine, remise en état).
- Les rôles ÉMISSION « contrôlés » forment la **signature** de l'étalonnage (§ 5.4).
- Un poste sans rôle connu (fiche générique) : étalonnage possible (Po et ALC par Hamlib), signature réduite à ce que
  Hamlib lit ; l'opérateur est prévenu que le contrôle est partiel.

## 5. Étalonnage (lot N2)

### 5.1 Quand

- **Obligatoire** avant la première émission numérique de la station (FT8, SSTV…) : sans étalonnage valable, refus
  `digital_uncalibrated` (texte : « Étalonnez d'abord le niveau d'émission numérique »).
- **À refaire** quand la signature change (§ 5.4) : poste, carte son, mode numérique, `mod_level`, égaliseur, source
  de modulation… (refus `digital_recalibrate`, avec le réglage qui a changé et ses deux valeurs).
- UNE fois pour le poste et le mode numérique, pas par bande (QN3) ; l'ALC surveillée à chaque émission (§ 6.3) ;
  étalonnage par bande seulement si l'essai réel montre des écarts. Pas de date de péremption (QN8).

### 5.2 Où et par qui

- Depuis l'application (onglet du mode numérique, écran d'autorisation) et depuis la page (W5) ; aussi depuis TRX
  Console (menu 5.8, opérateur devant son poste).
- OPÉRATEUR seulement, jamais un visiteur, jamais en mode conduite ni depuis Android Auto.
- Écran d'autorisation : fréquence, mode, puissance pendant l'essai (watts), durée, « sur charge fictive ou antenne
  accordée », bouton STOP visible pendant tout l'essai.

### 5.3 Déroulé (reprise de l'essai E4 de l'Autotest)

1. Refus d'abord : tous les refus d'une prise normale, plus `ft8_mode` (poste pas dans le mode numérique),
   `rig_mod_mic`.
2. Réglages relevés (lecture « à coup sûr ») : signature et puissance d'origine.
3. Puissance mise à 50 % de la puissance maximale du poste (QN2, décidé), relue ; illisible = l'opérateur la règle à la main
   et confirme.
4. Émission : tonalité 1 500 Hz (milieu de la bande FT8) fabriquée par la station, montée par paliers de 1 dB de
   -30 dBFS jusqu'au coude ou à -1 dBFS, 0,5 s par palier ; Po et ALC lues à chaque palier. Durée : 15 s au plus.
5. Arrêt : relâchement du PTT, « T 0 » relu, puissance d'origine remise et relue (aussi après STOP ou une erreur).
6. Calcul : coude = premier palier où la Po cesse de croître linéairement OU où l'ALC quitte son zéro ; niveau retenu
   = coude - 3 dB (marge pour les créneaux suivants ; QN4) ; jamais au-dessus de -1 dBFS.
7. Coude hors de -24 … -6 dBFS (ou absent) : la station PRÉVIENT l'opérateur que le niveau du poste (`mod_level`,
   USB MOD Level) doit être réglé correctement (trop fort ou trop faible, valeur conseillée comme E4, menu du poste
   tiré de la fiche). Si l'opérateur ne sait pas le faire, la station PROPOSE de le mettre à 50 % (QN1) :
   - seulement sur un bouton exprès de l'opérateur (« Mettre USB MOD Level à 50 % »), jamais d'elle-même ;
   - en RÉCEPTION seulement (PTT relu à 0 avant), écriture annoncée à « opérateur sur place », relue ; poste non
     qualifié en écriture pour ce rôle = la marche à suivre au poste seulement ;
   - valeur d'origine notée au journal (pas de remise automatique : c'est un réglage de l'opérateur) ;
   - puis l'étalonnage est à REFAIRE (la signature a changé).
   Coude existant mais hors plage : l'étalonnage est quand même enregistré, avec l'avis.
8. Facultatif (station avec SDR, analyseur mode A) : essai deux tons au niveau retenu, IMD affichée ; pas obligatoire.
9. Résultat montré (courbe Po / ALC par palier, niveau retenu = coude - 3 dB (QN4, décidé), conseil) et enregistré.

### 5.4 Ce qui est enregistré

`<state_dir>/etalonnage-numerique.json` (0644, écriture atomique) : par poste (numéro Hamlib, numéro de série masqué
jamais publié), carte son d'émission, mode numérique (pas de bande : QN3), le niveau retenu (dBFS), le coude, la Po au
coude, la puissance pendant l'essai, la **signature** (valeur de chaque rôle émission contrôlé, telle que lue), la date
et le compte. Lu par la passerelle ; montré par le menu 5.8. Effacé par le menu 5.8 (« Refaire l'étalonnage »).

### 5.5 Tests de panne exigés (code qui active le PTT)

Battements perdus, connexion fermée, STOP, TOT, opérateur sur place, gel de la passerelle (superviseur), mesure
illisible en cours de rampe, Po ou ALC incohérentes, puissance d'origine non relue : retour en réception, aucun
étalonnage enregistré, puissance d'origine remise. Avec le modèle factice de Hamlib et le faux rigctld.

## 6. Contrôle avant CHAQUE émission numérique (lot N3)

### 6.1 Ce qui est vérifié

- À chaque prise numérique (`ft8_arm`, chaque reprise de créneau, `sstv_send`…), AVANT le PTT : lecture SANS CACHE
  des rôles de la signature (`cache_timeout=0`, comme les coupures) et comparaison avec l'étalonnage.
- Différent = refus `digital_settings_changed` (« {reglage} vaut {valeur} au lieu de {attendu} depuis l'étalonnage :
  remettez-le ou refaites l'étalonnage »), libellés de l'afficheur tirés de la fiche, jamais en dur.
- Illisible = refus (`digital_settings_unknown`) : en cas de doute, ne pas émettre (QN5, décidé). Différence avec
  `rig_mod_mic` (illisible = pas de refus) : ici l'émission numérique a un étalonnage à protéger. Le refus PROPOSE de
  prévenir le développeur : bouton « Envoyer un rapport au développeur » qui fabrique le rapport de dépannage
  (`docs/rapport-format.md`, masquage compris) avec le réglage illisible, la réponse brute de rigctld et la fiche du
  poste, et ouvre le ticket GitHub prérempli (même chemin que le menu 7.4) ; rien n'est envoyé sans l'opérateur.
- Charge de la CAT : en FT8, une lecture par reprise de créneau (toutes les 15 s au plus, pendant la pause de moins de
  2 s entre deux émissions), jamais pendant l'émission.

### 6.2 Puissance

Une puissance différente de celle de l'étalonnage ne refuse pas : sur la plupart des postes, l'ALC suit la puissance
réglée et le niveau retenu reste propre en dessous. Au-dessus de la puissance de l'étalonnage, alerte (« puissance plus
forte qu'à l'étalonnage : surveillez l'ALC »).

### 6.3 Pendant l'émission

- ALC et Po lues pendant chaque émission (comme le TOS) ; ALC au-dessus de son zéro = ALERTE à celui qui émet.
- Décidé (QN6) : sur deux créneaux de suite avec ALC, la station BAISSE son propre niveau de 1 dB au créneau suivant
  (jamais de hausse automatique), ligne au journal ; elle ne coupe pas l'émission en cours.

## 7. Réglages du poste à l'entrée et à la sortie du mode numérique (lot N1)

- Entrée (bouton FT8 / SSTV) : après le mode numérique, la station met les rôles RÉCEPTION (`rx_nr`, `rx_nb`,
  `rx_anf`, `rx_filter`) et `speech_comp` sur leur valeur numérique, par le mécanisme de la bascule : origine écrite
  sur disque d'abord, écriture annoncée à « opérateur sur place » (`LocalPresence.expect`), relecture ; échec = avis,
  jamais de refus de l'entrée pour un réglage de réception.
- Sortie (mode de phonie choisi, `mode_left`, dernier opérateur déconnecté, extinction du poste, arrêt du PC,
  redémarrage après plantage) : remise en état comme la bascule (§ 8 de son cahier : valeur changée au poste
  entre-temps = laissée).
- Réglage de la station (comme le menu 2.11) : jamais / demander / automatique ; défaut « automatique » (QN7, décidé).
- NB : la station peut le GARDER tel quel (réglage `keep_nb`, menu 5.8, défaut : coupé à l'entrée) : un parasite
  local proche (alimentation, ligne, voisin) rend le NB utile même en numérique (QN7). Gardé = ni écrit à l'entrée ni
  remis à la sortie.
- AGC : pas ajoutée à la bascule (QN7) ; lue et montrée.
- Seulement les rôles qualifiés en écriture pour ce poste (`verified_write`) ; les autres sont lus et montrés.

## 8. Écrans

- Onglet du mode numérique (application, puis page au W5) : ligne « Émission : étalonnée le … (niveau -12 dBFS) » ou
  « Émission : étalonnage à faire » avec le bouton « Étalonner » ; détail des réglages de la signature.
- Écran d'étalonnage : autorisation (§ 5.2), courbe Po / ALC par palier en direct, STOP, résultat et conseil.
- TRX Console, menu 5.8 : état de l'étalonnage, signature, « Refaire l'étalonnage » (efface), réglage « jamais /
  demander / automatique » du § 7, étalonnage depuis la console (opérateur devant son poste).
- Cinq langues (fr, en, de, es, pt), vocabulaire radio de `docs/i18n/vocabulaire-radio.md`.

## 9. Protocole (noms provisoires, figés au lot qui les livre)

- `hello.digital` (étape 592) gagne `calibration` : `{state: "none" | "ok" | "recalibrate", level_dbfs, date,
  changed: [{role, label, value, expected}]}`.
- Commande `digital_calibrate {}` (prise d'émission) ; messages de progression `digital_calibration` (palier, Po, ALC,
  fin) ; réponse finale avec le résultat.
- Refus nouveaux (tronc commun, cinq langues) : `digital_uncalibrated`, `digital_recalibrate`,
  `digital_settings_changed`, `digital_settings_unknown` ; codes ORT à créer.

## 10. Lots

| Lot | Contenu |
|---|---|
| N0 | ce cahier, réponses aux questions du § 11 (FAIT, étapes 593-594, § 12) |
| N1 | contrôle de la carte son du poste sous Linux (gain d'entrée, AGC de la puce : piège du 2026-12-28, `docs/pieges.md`) ; `[digital_profile]` des fiches (IC-7300MK2 d'abord : relevé des menus, qualification en lecture puis écriture), bascule des rôles réception et `speech_comp` à l'entrée / sortie, `keep_nb`, menu 5.8 ; AUCUNE émission |
| N2 | étalonnage (émission) : commande, rampe, enregistrement, avis USB MOD Level et proposition des 50 %, tests de panne, écrans de l'application, menu 5.8 ; essai réel sur charge fictive |
| N3 | contrôle avant chaque émission (signature relue sans cache), refus et rapport au développeur, alertes ALC et baisse de 1 dB ; branché dans W2 (FT8) et SS2 (SSTV) |
| N4 | page web (avec W5), autres postes (FTDX10 `ascii_ex`, IC-705), analyseur mode A en complément ; découpé (§ 23) : N4a page web FAIT (étape 636), N4b autres postes et analyseur |

W2 (émission FT8) attend N3 ; SS2 attend au moins N3 (cahier SSTV § 12 bis).

## 11. Questions à l'utilisateur (posées à l'étape 593, réponses au § 12)

- **QN1 : niveau réglé par la station.** Proposé : la station règle SON niveau numérique et ne touche jamais au
  niveau du poste (USB MOD Level), qu'elle relève et contrôle (§ 3). D'accord, ou faut-il qu'elle propose aussi
  d'écrire USB MOD Level quand le coude sort de la plage (poste qualifié en écriture) ?
- **QN2 : puissance pendant l'étalonnage.** Proposé : 50 % de la puissance maximale (comme E4 : en dessous, l'ALC des
  Icom masque la mesure), sur charge fictive ou antenne accordée, annoncé dans l'autorisation. D'accord ? Ou la
  puissance d'usage de l'opérateur ?
- **QN3 : par bande ?** Le gain d'un émetteur varie un peu d'une bande à l'autre. Proposé : UN étalonnage pour le poste
  et le mode numérique, contrôle de l'ALC à chaque émission (§ 6.3) ; étalonnage par bande seulement si l'essai réel
  montre des écarts. D'accord ?
- **QN4 : marge sous le coude.** Proposé : 3 dB sous le coude (pratique courante : « ALC à zéro, puissance un peu sous
  le maximum »). D'accord ?
- **QN5 : réglage illisible avant une émission.** Proposé : refus (en cas de doute, ne pas émettre), contrairement à
  l'avis seul de DATA MOD illisible. D'accord, ou avis seul ?
- **QN6 : ALC pendant le trafic.** Proposé : alerte, puis baisse automatique de 1 dB du niveau de la station après deux
  créneaux de suite avec ALC (jamais de hausse, jamais de coupure). D'accord, ou alerte seule ?
- **QN7 : réglages de réception à l'entrée.** Proposé : NR, NB, ANF coupés et COMP coupé à l'entrée, remis à la sortie,
  « automatique » par défaut comme le menu 2.11. D'accord ? Faut-il y ajouter l'AGC (lent ou coupé selon les
  pratiques) ?
- **QN8 : validité dans le temps.** Proposé : pas de date de péremption (la signature suffit). D'accord, ou refaire
  l'étalonnage tous les N mois ?

## 12. Décisions de l'utilisateur (2026-12-28, étape 594)

- **QN1** : USB MOD Level est censé être déjà bien réglé pour la phonie (BLU) ; ensuite on n'y touche plus. Si ce
  niveau gêne l'étalonnage, la station PRÉVIENT l'opérateur qu'il faut le régler correctement ; s'il ne sait pas le
  faire, elle PROPOSE de le mettre à 50 % (§ 5.3, point 7 : bouton exprès, en réception, puis étalonnage à refaire).
- **QN2** : étalonnage à 50 % de la puissance maximale.
- **QN3** : un seul étalonnage par poste et par mode numérique, pas par bande.
- **QN4** : niveau retenu = coude - 3 dB.
- **QN5** : réglage illisible avant une émission = REFUS, avec la proposition de prévenir le développeur par un
  rapport de dépannage (§ 6.1).
- **QN6** : ALC pendant le trafic : alerte, puis baisse de 1 dB du niveau de la station après deux créneaux de suite.
- **QN7** : NR, ANF et COMP coupés à l'entrée, remis à la sortie, « automatique » par défaut ; le NB peut être
  problématique en présence d'un parasite local proche : la station doit pouvoir le LAISSER (`keep_nb`, § 7). AGC non
  ajoutée.
- **QN8** : pas de date de péremption.

## 13. Lot N1, première partie (étape 596, station 0.453.0)

- Fiche : `[digital_profile.<rôle>]` (`func`, `digital`, `verified_read`, `verified_write`, `validated`), rôles
  `rx_nr`, `rx_nb`, `rx_anf`, `speech_comp` sur les fonctions Hamlib NR, NB, ANF, COMP (liste fermée, sous-ensemble des
  écritures de la passerelle) ; lu par `trxstation/rigsettings/digital.py`, hors de la fiche envoyée aux clients.
- IC-7300MK2 qualifié le 2026-12-28 (minix-bzh, PKTUSB, PTT relu à 0) : chaque fonction lue deux fois, écrite, relue,
  remise. COMP était EN SERVICE en PKTUSB : le cas que la bascule corrige.
- `gateway/digital_rx.py` : état voulu = un opérateur connecté ET (FT8 en service OU un opérateur en mode SSTV) ;
  écritures par `PttController.set_function` (verrou de l'émission, RX confirmé ; refus = nouvel essai 10 s plus tard,
  rien d'enregistré) ; remise à la sortie, au départ du dernier opérateur, avant l'extinction du poste, à l'arrêt et au
  démarrage après un plantage (`reglages-numerique.json`) ; journal : ORT-5044 (remis), ORT-5045 (changé au poste,
  laissé), ORT-5047 (écriture en échec).
- `[digital] rx_settings` : `auto` (défaut) ou `never` ; « demander » viendra avec les écrans (N2). `[digital] keep_nb`.
- Rôles RESTANT au N1 : largeur du filtre (`rx_filter`, piège Icom de `set_mode`), AGC (lue et montrée), relevé des
  menus USB MOD Level et égaliseur (rôles émission, pour N2 / N3), contrôle de la carte son du poste sous Linux (gain
  d'entrée, AGC de la puce : `docs/pieges.md`, 2026-12-28).

## 14. Lot N1, seconde partie (étape 597, station 0.454.0)

- `rx_filter` : RELEVÉ seul, jamais écrit. La largeur du filtre est lue à l'instant de l'entrée (`get_mode`, pas l'état
  suivi qui peut dater du mode d'avant) ; plus étroite que 2800 Hz = avis ORT-5048 (journal ; l'opérateur l'élargit au
  poste). Pas d'écriture : sur un Icom, `set_mode` avec une largeur explicite est un piège connu (`docs/pieges.md`), et
  le choix FIL1 / FIL2 / FIL3 appartient à l'opérateur. Une écriture viendra seulement avec un moyen sûr qualifié poste par
  poste.
- `agc` : lue (`l AGC`, noms de l'énumération Hamlib) et montrée ; jamais touchée (QN7).
- Ces deux relevés se font à chaque entrée en numérique, même sans profil dans la fiche et avec `rx_settings = "never"` ;
  publiés dans l'état de la passerelle (`digital_rx.observed`) et montrés au menu 5.8 ; les écrans de l'application
  viendront avec le N2 (§ 8).
- Carte son du poste sous Linux (`trxstation/mixercheck.py`, lecture seule d'`amixer -c N contents`) : AGC de la puce en
  service, gain d'entrée au maximum avec un gain positif = avertissement avec la commande `amixer cset numid=…` (jamais
  `sset`) et `sudo alsactl store` ; dans le diagnostic (menu 6.1, trx-check, `constats.json` du rapport), à la fin du
  choix des cartes dans trx-setup, et en sortie brute dans `materiel.txt` du rapport (`docs/rapport-format.md`).
- Relevé des menus de l'IC-7300MK2 (lecture seule, `1A 05`, 2026-12-28) : `00 82` = 0128 et `00 83` = 0255 (USB MOD
  Level à 50 % et LAN MOD Level à 100 % : CONFIRMÉ sur l'écran du poste le 2026-12-28, 0000-0255 = 0-100 %) ; tonalité
  d'émission (SSB TX Bass / Treble) SANS EFFET en PKTUSB / PKTLSB sur l'IC-7300MK2 (grisée à l'écran) : rôle `tx_eq`
  inutile pour ce poste en numérique ; `00 01` à `00 30` lus (réglages de
  tonalité de réception et d'émission, TBW : correspondance À CONFIRMER sur l'écran). La lecture de `00 31` a bloqué
  rigctld (relancé par le superviseur, ORT-8001, PTT resté à 0) : balayage arrêté, piège noté. Le rôle `mod_level`
  entrera dans la fiche au N2 (lecture seule ; deux octets BCD pour USB MOD
  Level : le dialecte `civ_menu` ne lit qu'un octet aujourd'hui, à étendre au N2).

## 15. Lot N2a : étalonnage côté station (étape 598, station 0.455.0)

Le lot N2 est livré en deux parties : N2a (station, protocole, console, tests de panne) puis N2b (écrans de
l'application, écriture d'USB MOD Level à 50 % après sa qualification, essai réel sur charge fictive).

- Calcul (`trxstation/digitalcal/ramp.py`) : 1 500 Hz, -30 à -1 dBFS par 1 dB, 0,5 s par palier, Po et ALC lues à
  60 % du palier (la tonalité continue pendant la lecture). Coude = premier palier où l'ALC monte de 0,1 au moins
  au-dessus de son départ, ou où la Po croît de moins de × 1,10 par dB (au-dessus de 5 % de la pleine échelle).
  Niveau retenu = coude - 3 dB, jamais au-dessus de -1 dBFS. Pas d'enregistrement : mesure illisible
  (`cal_unreadable`), Po qui retombe sous 70 % (`cal_incoherent`), Po maximale sous 2 % (`cal_no_power`), aucun coude
  jusqu'à -1 dBFS (`cal_no_knee`, avis « trop faible »), ALC déjà active ou Po déjà au plateau au premier palier
  (`cal_too_strong`, avis « trop fort »). Coude avant -24 ou après -6 dBFS : enregistré AVEC l'avis. Seuils à revoir
  après l'essai réel.
- Déroulé (`trxstation/gateway/digital_cal.py`) : refus d'abord (mode du poste, émission en cours, mesure de TOS,
  autre étalonnage, durée bornée sous le TOT) ; réservation de l'émission pour l'opérateur (`ctrl.reserve`, refus
  `digital_cal_busy` pour les autres) ; signature relue (USB MOD Level sur deux octets BCD, DATA MOD dans le mode
  numérique, compresseur, gain et carte son de la station) : un réglage connu de la fiche mais illisible = rien
  (`cal_settings_unknown`) ; puissance d'origine relue, 50 % écrite et relue ; prise d'émission NORMALE par
  `PttController.send_station_tone` (même chemin que l'appel SELCALL manuel, sans le blocage du PTT de phonie) ;
  retour en réception confirmé, puissance d'origine remise et relue (ORT-5051 sinon, rien n'est enregistré).
- Fichier `<state_dir>/etalonnage-numerique.json` (`trxstation/digitalcal/store.py`), clé « modèle|carte|mode » ;
  fichier abîmé = aucun étalonnage.
- Fiche de l'IC-7300MK2 : `[digital_profile.mod_level]` (menu `00 82`, deux octets, 0-255 = 0-100 %, lecture prouvée
  le 2026-12-28) ; la lecture entre dans la liste fermée des commandes brutes SEULEMENT si `verified_read` (un nombre
  d'octets faux bloque rigctld) ; le faux rigctld refuse désormais un nombre d'octets faux.
- Protocole : commande `digital_calibrate`, message `digital_calibration`, `hello.digital.calibration`, fonction
  `digital_calibrate` (docs/protocole.md § 32) ; codes ORT-5049 (enregistré), ORT-5050 (sans résultat), ORT-5051
  (puissance non remise) ; menu 5.8 : état, avis, choix 9 « effacer ».
- Tests de panne (faux rigctld) : STOP, battements perdus, déconnexion, appui d'un autre client, tonalité bloquée,
  Po illisible, puissance non remise, refus à la prise (hors bande), refus avant tout réglage.
- Reste au N2b : bouton « Étalonner » et écran (autorisation, courbe, STOP, résultat) de l'application, écriture
  d'USB MOD Level à 50 % (à qualifier sur le poste : lecture, écriture, relecture, remise), essai réel.

## 16. Lot N2b : écrans de l'application (étape 599, application 0.128.0)

- Panneau en tête des onglets FT8 et SSTV (`android/app/.../DigitalCalPanel.kt`) : ligne d'état lue dans
  `hello.digital.calibration` (« étalonnée le … », « à faire », « en cours par … ») ; bouton « Étalonner » actif
  seulement connecté, opérateur, « Émission autorisée » mise, poste en réception, rien en cours.
- Autorisation demandée à chaque fois : fréquence et mode, puissance pendant l'essai (50 %, en watts si la station
  connaît la puissance maximale), durée (15 s environ, 30 s au plus), avertissement « charge fictive ou antenne
  accordée » en rouge, rôle de STOP ; « Émettre » envoie `digital_calibrate`.
- Pendant l'essai : texte de la phase, courbe des paliers (puissance en barres, ALC en points rouges), STOP rouge
  pleine largeur (commande `stop` ordinaire). Battements envoyés de la demande jusqu'au message final
  (`RigSession.digitalCalibrate`, `DigitalCalTest`), pas seulement pendant le délai de grâce du toggle.
- Fin : niveau retenu et coude, ou raison (textes `digitalcal.reason_*`, sinon le refus de la station par
  `Texts.refusal`), USB MOD Level relevé, avis « trop fort / trop faible » avec le chemin du menu du poste et 50 %
  conseillé ; « Fermer » revient à la ligne d'état.
- Reste : écriture d'USB MOD Level à 50 % (qualification au poste : lecture, écriture, relecture, remise, en
  réception, confirmée à l'écran, avant `verified_write`), essai réel sur charge fictive.

## 17. Lot N3a : contrôle avant chaque émission, côté station (étape 600, station 0.457.0)

Le lot N3 est livré en deux parties : N3a (station, protocole, tests) puis N3b (application : état « à refaire »,
réglages qui diffèrent, refus avec « Envoyer un rapport au développeur »).

- `trxstation/digitalcal/check.py` (calcul pur) : `compare` (signature de l'étalonnage contre signature relue ;
  USB MOD Level comparé sur la valeur brute, DATA MOD sur sa valeur, COMP, gain d'émission de la station à 0,05 dB
  près) ; un réglage du poste différent = `digital_settings_changed` (à remettre au poste) ; un réglage de la station
  différent, ou un réglage apparu ou disparu de la fiche, ou une signature abîmée = `digital_recalibrate` ; libellés
  de l'afficheur tirés de la fiche, valeurs comme l'afficheur les montre.
- `DigitalCalibration.check` : en réception seulement, jamais pendant un étalonnage, lecture seule (aucun PTT) ;
  cache de rigctld actif (`ptt_cache_ok` faux) ou réglage illisible = `digital_settings_unknown` (QN5) ; aucun
  étalonnage = `digital_uncalibrated` ; accepté : niveau en service, puissance relue, alerte si elle dépasse celle de
  l'étalonnage de plus de 3 % (§ 6.2, alerte seule). Le dernier contrôle en écart met `hello.digital.calibration` en
  `recalibrate` (avec `changed`) jusqu'au contrôle suivant ou à un nouvel étalonnage.
- ALC (§ 6.3) : `AlcWatch` (ALC du créneau ≥ 0,1, comme le coude de la rampe) ; `slot_end` : alerte au créneau
  (ORT-5053, texte `station.digital_alc`), baisse de 1 dB après deux créneaux de suite (ORT-5054, `trim_db` enregistré
  avec l'étalonnage, jamais sous -30 dBFS, jamais de hausse ; un nouvel étalonnage repart du niveau mesuré).
- Commande `digital_check` (docs/protocole.md § 32) pour l'application et les essais réels sans émission ; le même
  contrôle sera appelé par la station avant chaque prise FT8 (W2) et SSTV (SS2), à chaque reprise de créneau.

## 18. Lot N3b : contrôle dans l'application (étape 601, application 0.129.0)

- Panneau d'étalonnage des onglets FT8 et SSTV : `digital_check` envoyé à l'affichage, après un étalonnage, à chaque
  changement de mode du poste et sur « Vérifier » (poste en réception, rien en cours) ; lecture seule à la station.
- Résultat : « réglages conformes (niveau … dBFS) », baisse de niveau pour l'ALC, alertes de la station (puissance
  au-dessus de l'étalonnage), réglages qui diffèrent (« USB MOD Level : 60 % au lieu de 50 % ») ; l'état de la
  station passe à « étalonnée le …, mais un réglage a changé ».
- Réglage illisible (`digital_settings_unknown`, QN5) : bouton « Envoyer un rapport au développeur » = « Signaler un
  problème » prérempli avec le réglage ; le texte complet est montré, rien ne part sans « Envoyer » ; la station le
  range et le joint au rapport de dépannage (menu 6.3), le ticket GitHub passe par le menu 7.4.

## 19. Correction du menu USB MOD Level de l'IC-7300MK2 (étape 602, station 0.459.0)

- Essai de l'étape 601 : « conformes » avec USB MOD Level à 83 %. Relevé avec des valeurs distinctes à l'afficheur :
  USB MOD Level = `00 81` (60 % = 0155, 40 % = 0103), ACC MOD Level = `00 82` (30 % = 0077), LAN MOD Level = `00 83`
  (90 % = 0230) ; `00 80` ne répond pas sur deux octets. Les §§ 13 à 15 qui citent `00 82` pour USB MOD Level sont
  FAUX sur ce point ; l'étalonnage du 2026-12-28 avait relevé ACC MOD Level.
- La signature garde le numéro du menu (`mod_level.menu`) ; un niveau lu à un autre menu qu'à l'étalonnage (fiche
  corrigée, ou étalonnage antérieur à 0.459.0) = étalonnage à refaire (`digital_recalibrate`, `hello` en
  `recalibrate` sans lecture du poste, menu 5.8).
- Règle de qualification d'un menu (docs/pieges.md) : valeur distincte des voisins et de la valeur par défaut, puis une
  seconde valeur ; valeurs des voisins notées dans la fiche.

## 20. Premier palier de la rampe (étape 603, station 0.460.0)

- Relevé du 2026-12-28 (IC-7300MK2, premier étalonnage après une installation) : au palier -30 dBFS, 0,3 s après
  « T 1 », Po 0,107 et ALC 0,575 ; dix secondes plus tard, même palier : 0 et 0. Pointe au passage en émission prise
  pour un poste « trop fort » (`cal_too_strong`, rien d'enregistré, retour en réception en 0,5 s).
- Désormais : 0,4 s de stabilisation (`SETTLE_S`) entre la prise du PTT et le premier palier ; premier palier refait
  UNE fois (`FIRST_RETRIES`) s'il mesure une ALC d'au moins 0,1 ou une puissance d'au moins 5 % (`first_suspect`) ;
  un poste vraiment trop fort redonne la même mesure et échoue comme avant. Durée maximale (`bound_s`) ajustée.

## 21. Réglage ignoré par le poste en mode données, attente de la bascule (étape 607, station 0.464.0)

- Essai du 2026-12-29 : à l'entrée en FT8, contrôle refusé « COMP vaut ON au lieu de OFF », lu juste AVANT que la
  bascule d'entrée (§ 7, un tour par seconde) coupe COMP. Le contrôle (`digital_check`, `ft8_arm`, chaque créneau)
  attend désormais que la bascule soit faite (`DigitalRxSettings.settling`, 5 s au plus), puis lit le poste tel quel
  (réglage resté faux = refus).
- Relevé de l'utilisateur : l'IC-7300MK2 ignore lui-même COMP en PKTUSB, PKTLSB, PKTFM (sans doute PKTAM). Champ
  facultatif `data_inactive = true` d'un rôle de `[digital_profile]` : dans un mode PKT…, le réglage n'entre pas dans
  la signature de l'étalonnage et n'est jamais basculé ; un étalonnage enregistré avec lui reste valable. Mis pour
  `speech_comp` de la fiche 3094.
- Étape 608 : la bascule d'entrée décide de `data_inactive` sur le mode numérique CIBLE (`[digital] mode`, sinon la
  fiche), pas sur l'état suivi (encore le mode d'avant au premier tour : « COMP = OFF » écrit le 2026-12-29).

## 22. « Mettre USB MOD Level à 50 % » (étape 609, station 0.466.0, application 0.132.0)

- Commande `digital_mod_level_set` (fonction `digital_mod_level`, opérateurs ; protocole § 32), `hello.digital.mod_level`
  = `{label, path, advised_pct, writable}`.
- Liste fermée : la SEULE écriture permise est la valeur conseillée (`advised_pct`, 50 % = brut 128 sur 255) du niveau
  d'un poste dont l'écriture est prouvée à l'afficheur (`verified_write`, IC-7300MK2 qualifié le 2026-12-29) :
  `digital.level_write_command`, trame `1A 05 <menu> <2 octets BCD>`, réponse attendue = écho + 6 octets (FB / FA).
- Station (`DigitalCalibration.set_mod_level`) : refus `digital_mod_level_manual` (pas qualifié : marche à suivre au
  poste, `detail` = chemin du menu), `digital_cal_busy`, `tx_active` / `rig_off` (verrou de l'émission,
  `PttController.rig_setting`), `cat_error` (niveau illisible), `digital_mod_level_failed` (refusé par le poste ou
  relu faux, ORT-5047) ; valeur d'origine relue DEUX fois et notée au journal (ORT-4019), pas de remise automatique ;
  déjà à 50 % : rien écrit ; un étalonnage enregistré à un autre niveau est EFFACÉ (`state = none` : à refaire).
- Opérateur sur place : ce menu n'est pas suivi par la détection de la présence (fréquence, mode, face avant lue par
  Hamlib) : l'écriture ne peut pas passer pour une action locale.
- Application : bouton « Mettre USB MOD Level à 50 % » dans le panneau d'étalonnage, offert seulement quand le niveau
  est en cause (avis « trop fort / trop faible » de l'étalonnage, ou USB MOD Level différent au contrôle), grisé hors
  réception ; confirmation (« la station écrit…, aucune émission, étalonnage à refaire ») ; résultat (avant / après)
  ou refus. Page web : au lot N4 (avec W5).
- Étape 610 (essai du 2026-12-29) : après une écriture, le dernier contrôle (fait à l'ancien niveau) est oublié par la
  station et l'application refait aussitôt `digital_check` (sinon « un réglage a changé » restait affiché).

## 23. Lot N4a (étape 636, station 0.493.0, 2026-12-30) : étalonnage, contrôle et niveau du poste dans la page

« Oui, lance le lot N4 » (utilisateur, 2026-12-30). N4 découpé : N4a = page web (ce lot) ; N4b = autres postes
(FTDX10 `ascii_ex`, IC-705, qui demandent leurs relevés sur le poste) et analyseur mode A en complément. AUCUNE
émission réelle à ce lot ; rien ne change côté station : la page envoie les MÊMES commandes que l'application
(protocole § 32).

- Panneau « Émission numérique » (`#digitalcal`, construit par `digitalcal.js`) en tête de la rubrique FT8 (et donc
  dans l'onglet FT8 du modèle B ; la page n'émet pas encore en SSTV) : opérateurs, fonction `digital_calibrate`.
  - Ligne d'état (`hello.digital.calibration`, puis `calibration` des messages et des réponses).
  - « Étalonner » : actif seulement avec « Émission autorisée » cochée et le poste en réception ; autorisation
    demandée à chaque fois (fréquence et mode, puissance pendant l'essai en watts si la station connaît la puissance
    maximale, durée, avertissement « charge fictive ou antenne accordée » en rouge, rôle de STOP) ; « Émettre »
    envoie `digital_calibrate`.
  - Pendant l'essai : phase, courbe des paliers (puissance en barres, ALC en points rouges), STOP rouge pleine largeur
    (commande `stop` ordinaire) ; fin : niveau et coude, ou raison ; USB MOD Level relevé, avis « trop fort / trop
    faible » ; « Fermer ».
  - Contrôle `digital_check` (lecture seule) à l'affichage de la rubrique, après un étalonnage et à chaque changement
    de mode du poste, et sur « Vérifier » ; réglages qui diffèrent, alertes, « Vérifié à … » ; réglage illisible :
    « Envoyer un rapport au développeur » remplit « Signaler un problème » de la page (rapport relu, rien ne part
    sans « Envoyer à la station »).
  - « Mettre USB MOD Level à 50 % » : offert seulement quand le niveau est en cause et que l'écriture est prouvée
    (`hello.digital.mod_level.writable`), en réception, après confirmation ; résultat (avant / après), contrôle refait
    aussitôt.
- Logique pure (`digitalcal.js`, testée sous Node avec les exemples du contrat) : copie de `DigitalCals` de
  l'application.
- Liaison (`client.js`) : `digitalCalibrate`, `digitalCheck` (un à la fois), `digitalModLevelSet`,
  `digitalCalDismiss` ; battements de la demande jusqu'au dernier message `digital_calibration` (aussi au-delà du
  délai de grâce) ; STOP quand la case « Émission autorisée » est décochée, quand la page est masquée (aussi avant
  l'émission, pendant la préparation) et quand la demande reste sans réponse (dans le doute).
- Textes : ceux de l'étalonnage de l'application passés au tronc commun (`shared.*.json`, mêmes clés) ;
  `digitalcal.page_arm_first` propre à la page (5 langues).
- Tests : `tests/js/digitalcal_test.js` (exemples du contrat, textes, bouton du niveau, panneau monté sur un faux
  document : contrôle seulement rubrique affichée et une fois, autorisation, Émettre, STOP, résultat, niveau du
  poste, rapport, poste en émission, station sans la fonction), `tests/js/client_test.js` (tests de panne : case et
  poste en réception exigés, battements tout l'essai puis plus rien, un seul étalonnage, page masquée, case décochée,
  sans réponse = STOP, refus, contrôle un à la fois, écriture refusée pendant une émission, visiteur) ;
  `test_script_only_sends_commands_the_server_knows` lit désormais aussi les commandes à chiffre (`ft8_*`).
- Pas encore : panneau dans la rubrique SSTV de la page (avec l'émission SSTV de la page) ; essai réel sur charge
  fictive avec l'accord de l'utilisateur.

