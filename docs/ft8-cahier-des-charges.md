# FT8 : cahier des charges (lot W0)

Version 1.0 (étape 577, 2026-12-17). Aucun code. Lot W0 de l'intégration du FT8 ; les lots s'appellent « W… » pour ne pas
confondre avec le mode FT4.
Décisions de l'utilisateur du 2026-12-17 : décodage et émission par la STATION (approche « module de la station,
décodeur externe ») ; enchaînement automatique limité à UN QSO ; l'onglet FT8 s'affiche quand l'opérateur choisit le
mode « FT8 ».
v1.1 (2026-12-17) : réponses Q1 à Q6 (décisions 6 à 11) ; page web codée APRÈS la version Android (lots réordonnés,
§ 14).
v1.2 (2026-12-17) : le mode du poste en numérique dépend du modèle (PKTUSB sur les Icom, USB possible sur les Yaesu) ;
réglage commun `[digital] mode` tiré par défaut de la fiche technique du poste, menu « Modes numériques » de la
console (FT8 d'abord, SSTV et autres plus tard) : décisions 12 et 13, § 10 ; questions Q7 et Q8 (§ 15).
v1.3 (2026-12-17) : Q7 et Q8 répondues (décisions 14 et 15) : pas de PTT de phonie en mode FT8, la CW suit
`[digital] mode`.
v1.4 (étape 582, 2026-12-17) : lot W1a fait ; résultats des mesures et question Q9 sur le choix du décodeur (§ 16).
v1.5 (étape 582, 2026-12-17) : Q9 répondue (décision 16) : décodage en deux temps, ft8_lib puis jt9 s'il est installé
(§ 5, § 10.3, § 11).
v1.6 (étape 582, 2026-12-17) : canaux de réception du SDR (proposition d'une autre conversation, SSTV) : le moteur
FT8 décode des SOURCES de son (TRX d'abord, canaux du SDR ensuite), émission décidée sur la source du TRX seule,
créneaux du SDR aveuglés pendant une émission, canal à retirer ou déplacer pour décaler la bande du SDR, priorité
du processeur au TRX : décisions 17 à 20, § 5.1 ; question Q10 (canaux du SDR pendant une analyse du signal).
v1.7 (étape 590, 2026-12-18) : Q10 répondue par le cahier des canaux (décision 10 de ce cahier-là) ; barre d'onglets
de l'application (décision 21 : boutons FT8 et SSTV dans la rangée des modes, onglet du mode numérique à la place
d'« Audio ») ; Q11 répondue (étape 595 : pas de PTT de phonie en SSTV), Q12 répondue ; lot W1b coupé en W1b-1 (FAIT, § 17) et W1b-2.
v1.9 (étape 592, 2026-12-27) : lot W1c fait (application 0.126.0 : boutons FT8 et SSTV, onglet FT8, § 19).
v2.0 (étape 604, 2026-12-28) : lot W2a fait (station 0.461.0 : encodeur, émission manuelle, tests de panne, § 20) ;
W2b = onglet de l'application.
v1.8 (étape 591, 2026-12-27) : essai réel du W1b-1 validé sur minix-bzh (DT médian 0,0 à 0,1 s, horloge +0,04 s :
aucune correction de calage en réception) ; lot W1b-2 fait (§ 18).
Maquette des écrans du smartphone : https://claude.ai/artifact/LdRkCppnSLQqpFdfncFzrm (privée ; écran 3 à corriger
d'après le § 4.3).

## 1. But

Faire du FT8 à distance depuis la page et l'application, sans WSJT-X ni bureau à distance. Le téléphone n'échange que
du TEXTE (messages décodés, ordres de l'opérateur) : le FT8 marche en 4G faible, même sans le son.

Hors du périmètre de la V1 : FT4 (lot W4), modes de concours (Field Day, RTTY Roundup, EU VHF), mode DXpédition
(Fox / Hound), indicatifs non standards en émission (préfixe ou suffixe : `F/EA3ABC`, `F4XXX/P`), envoi à PSK
Reporter (W4), décodage sur plusieurs bandes par le SDR (W4, cahier à part), Android Auto, openRemoteTRX Lite.

## 2. Décisions

1. **Tout se fait sur la station** (comme FreeDV, cahier du modèle B § 12) : le décodage lit le son du poste tel que
   la passerelle le capture, jamais le son reçu par le client (Opus et gigue du réseau font perdre plusieurs dB et le
   calage des créneaux) ; le signal émis est fabriqué par la station.
2. **Le PTT reste à la passerelle** : aucun programme extérieur (WSJT-X, JTDX) ne pilote le poste ni le PTT. Une
   émission FT8 est une prise d'émission NORMALE du client (§ 6).
3. **Enchaînement automatique limité à UN QSO** (§ 7) : jamais de QSO suivant enchaîné tout seul, jamais d'appel CQ
   sans limite.
4. **Mode « FT8 »** : l'opérateur le choisit dans la liste des modes ; la station met alors le poste dans son mode
   de données et lance le décodage ; l'onglet FT8 n'existe que dans ce mode (§ 4).
5. **Décodeur interchangeable** (§ 5) : `ft8_lib` (licence MIT) livré avec la station ; `jt9` de WSJT-X utilisé s'il
   est installé et choisi.

Réponses du 2026-12-17 (§ 15) :

6. **Q1** : en choisissant FT8, la station règle la fréquence FT8 de la bande en cours, si le poste est dans une bande
   RADIOAMATEUR qui a une fréquence FT8 dans `[ft8] frequencies`. En dehors des bandes amateurs (CB comprise), la
   fréquence ne change pas : c'est à l'opérateur de se mettre sur la bonne fréquence.
7. **Q2** (sur conseil de Claude, l'utilisateur ne connaissant pas la pratique) : alerte orange au-delà de 0,5 s
   d'écart MESURÉ, émission refusée au-delà de 1 s ; un système « non synchronisé » sans écart mesuré = alerte
   seule (§ 8).
8. **Q3** : 4 appels CQ sans réponse, puis arrêt.
9. **Q4** (sur conseil de Claude) : `ft8_lib` par défaut ; `jt9` en option (« utiliser WSJT-X s'il est
   installé ») ; défaut revu si W1a mesure plus de 2 dB d'écart. Remplacée par la décision 16 après les mesures.
10. **Q5** : les visiteurs voient les messages décodés.
11. **Q6** : la page web offrira aussi le mode FT8, émission comprise, mais elle sera codée APRÈS la version Android.

Remarques de l'utilisateur du 2026-12-17 (v1.2) :

12. **Le mode du poste en numérique dépend du modèle** : sur un Icom il faut PKTUSB (le son de l'USB n'entre en
    modulation qu'en mode données : réglage « DATA MOD » de la fiche de l'IC-7300MK2) ; sur un Yaesu on peut garder
    USB (le son de l'USB entre aussi en BLU : réglage « SSB MOD SOURCE » de la fiche du FTDX10). Un réglage COMMUN à
    tous les modes numériques, `[digital] mode` ; vide = valeur de la fiche technique du poste (`rigspec`, nouveau
    champ `[digital] mode`), sinon PKTUSB (fiche générique). DONNÉE seulement : jamais de `if model ==`.
13. **Menu « Modes numériques » dans TRX Console** (thème des fonctions) : réglages communs (mode du poste, niveau
    du signal envoyé) et un sous-choix par mode : FT8 d'abord, puis SSTV, FT4, RTTY… quand ils existeront ; UN menu
    pour tous les modes numériques, pas un menu par mode (§ 10.2).
14. **Q7 : pas de PTT de phonie en mode FT8** : en FT8, on trafique par l'onglet FT8 seulement. Le bouton PTT de
    phonie de l'application et de la page est désactivé (« Mode FT8 : trafic par l'onglet FT8 ») ; la station refuse
    elle-même tout toggle de phonie (`ft8_on`), quelle que soit sa source (écran, bouton Bluetooth, touches du volant,
    commande vocale, Android Auto), sur tous les postes. Quitter le mode FT8 (§ 4.2) rend le PTT de phonie.
15. **Q8 : la CW suit `[digital] mode`** : `[cw] data_mode` vide (nouveau défaut) = même mode du poste que les modes
    numériques ; une valeur déjà écrite dans `station.toml` est gardée.

Réponse de l'utilisateur du 2026-12-17 après les mesures du lot W1a (v1.5) :

16. **Q9 : décodage en deux temps** (conseil de Claude, § 16.4) : ft8_lib à chaque créneau (toujours livré),
    puis jt9 de WSJT-X s'il est installé, en complément, à la profondeur que l'ordinateur tient dans le délai ;
    sans WSJT-X, ft8_lib seul (§ 5).

Canaux de réception du SDR (proposition de la conversation SSTV, réponses de l'utilisateur du 2026-12-17, v1.6) :
le SDR pourra porter plusieurs canaux de réception à la fois (écoute d'un QSO, FT8, SSTV, d'autres modes plus
tard) selon la puissance de l'ordinateur ; l'ÉMISSION FT8 se fait toujours sur le TRX.

17. **Émission décidée sur la source du TRX seule** : seuls les messages entendus par le poste qui émet servent à
    l'enchaînement d'un QSO et aux réponses ; les canaux du SDR ne font que de la VEILLE (liste, « Nouveaux »,
    carte). Toucher un message vu sur le SDR propose d'y envoyer le TRX (commande ordinaire de l'opérateur).
18. **Créneaux du SDR aveuglés pendant une émission** du TRX (même antenne ou antenne voisine : saturation,
    perte de sensibilité) : marqués « émission en cours », leurs messages ne comptent pas.
19. **Bande du SDR limitée** (8 à 10 MHz autour de sa fréquence centrale) : pour décaler la bande de réception,
    l'opérateur doit RETIRER ou DÉPLACER le canal qui en sortirait ; jamais un canal arrêté sans qu'il le sache.
20. **Processeur partagé, priorité au TRX** : première passe et seconde passe (jt9) du TRX d'abord ; les canaux du
    SDR prennent le reste (ft8_lib seul sur une petite machine), dans le délestage du SDR.

Barre d'onglets de l'application (décision de l'utilisateur du 2026-12-18, v1.7 ; la barre du téléphone a déjà
jusqu'à 8 onglets) :

21. **Boutons des modes numériques dans la rangée des modes** : « FT8 » et « SSTV » s'ajoutent aux boutons des modes
    du poste (fonction annoncée, opérateurs seulement). C'est SEULEMENT l'appui sur l'un d'eux qui fait entrer dans
    ce mode (réglages du poste par la station, interface de l'application) et affiche son onglet ; l'onglet FT8 ou
    SSTV prend la PLACE de l'onglet « Audio », masqué pendant le mode numérique (cet onglet ne règle que la voix
    émise : en numérique, effets sur la voix et roger bip sont sans objet). Un appui sur un mode de phonie quitte le
    mode numérique, remet ce mode au poste et rend l'onglet « Audio ». Le bouton s'allume d'après l'état renvoyé par
    la station (`state.ft8.on`), jamais d'après une supposition. Même échange dans les sections de la tablette ; même
    principe dans la page au lot W5. Le réglage « masquer l'onglet SSTV » de l'application devient inutile (onglet
    affiché par le mode seulement). Côté application : lot W1c, SSTV compris (une seule reprise de la barre).
    **Q12** (réponse de l'utilisateur) : le bouton SSTV lance les changements dans les réglages du poste ET dans
    l'interface de l'application (comme FT8 : mode numérique du poste) ; le détail des réglages de la SSTV suit son
    cahier (`docs/sstv-cahier-des-charges.md`). **Q11** (réponse de l'utilisateur, 2026-12-28, après l'essai
    sur le S25) : « je préfère ne pas mélanger les usages ; la phonie reste utilisable uniquement en mode phonie et pas
    en mode numérique » : pendant le mode SSTV d'un opérateur, PTT de phonie refusé par la station (`sstv_on`, la veille
    seule ne bloque rien) et désactivé dans l'application (étape 595, station 0.452.0, application 0.127.0).

## 3. Ce qui existe déjà et sert

| Existant | Usage pour le FT8 |
|---|---|
| Capture du son du poste par la passerelle | source du décodage (rééchantillonnée à 12 kHz) |
| Porte audio d'émission, tonalité recréée de la CW (`cw/`) | même chemin : seule la forme d'onde FT8 passe, jamais le micro |
| `safety/ptt.py` : refus, verrou mono-client, battements, TOT, opérateur sur place, bandes | chaque émission FT8 passe par là |
| `[cw] data_mode` et le refus `cw_mode` | modèle du mode du poste exigé ; vide = `[digital] mode` (décision 15) |
| Fiche technique `rigspec`, `[remote_settings]` (DATA MOD de l'IC-7300MK2, SSB / DATA MOD SOURCE du FTDX10) | mode numérique par défaut du poste ; contrôle du réglage d'entrée du son (§ 10.2) |
| FreeDV (`freedv/`) : décodeurs externes, relances, `state.freedv` | modèle du moteur de décodage et de ses pannes |
| `[journal] callsign`, `[journal] locator` (menu 5.5) | indicatif et locator émis ; « pour moi » |
| Module « journal », origine `decoded`, modes `FT8` / `FT4` (`docs/protocole-journal.md`) | QSO enregistré tout seul (W3) |
| `cluster/cty.py` (cty.dat) | pays du correspondant, filtre « Nouveaux » (W3) |
| `hostcheck` (`clock_unsynced`) | état de la synchronisation de l'heure |
| Analyseur de signal (mode A) | contrôle de la pureté du signal FT8 émis (essais) |

## 4. Le mode « FT8 »

### 4.1 Choisir le mode

- Quand la station offre FT8 (`hello.features` contient `ft8`), la liste des modes de la page et de l'application
  gagne un bouton **FT8**, à côté des modes du poste. Ce n'est PAS un mode Hamlib : c'est un mode de la station.
- Appui sur FT8 (OPÉRATEUR seulement) = commande `ft8_set {on: true}` :
  1. la station met le poste dans le MODE NUMÉRIQUE (`[digital] mode`, sinon celui de la fiche du poste, sinon
     PKTUSB : décision 12 ; un mode de `tx_modes`) par la commande de mode ORDINAIRE, comme si l'opérateur l'avait
     choisi ; largeur de filtre : celle de `rig_spec.filters.mode_width`
     (jamais de largeur explicite sur un Icom) ;
  2. décision 6 : poste dans une bande RADIOAMATEUR ayant une fréquence FT8 dans la liste (§ 9) et pas déjà dessus =
     la station règle cette fréquence (commande ordinaire) ; hors des bandes amateurs (CB comprise), fréquence
     inchangée : l'opérateur se met lui-même sur la bonne fréquence ;
  3. le décodage démarre ; `state.ft8.on = true` ; l'onglet FT8 s'affiche et s'ouvre.
- Refusé pendant toute émission (de la station ou au micro du poste) : `ft8_tx` ; refusé si CW armée ou FreeDV en
  service (modes de la station exclusifs : quitter l'autre d'abord) : `ft8_busy`.

### 4.2 Quitter le mode

- L'opérateur choisit un autre mode (USB, LSB, CW…) dans la page ou l'application : FT8 quitté, décodage arrêté,
  onglet retiré ; si une émission FT8 était armée, elle est coupée (`ft8_off`) AVANT le changement de mode.
- Le mode du poste change sans commande de la station (face avant, autre logiciel) et n'est plus le mode numérique :
  FT8 quitté de la même façon (coupure `ft8_mode_left` si une émission était armée ; « T 0 » d'abord).
- Un changement de FRÉQUENCE ne quitte pas FT8 (QSY entre bandes FT8) ; il coupe une émission armée (`ft8_qsy`).
- Arrêt de la station, reconnexion : FT8 n'est jamais rétabli tout seul en émission ; le mode FT8 (réception) est
  gardé tant que le poste reste dans le mode numérique.
- Pendant le mode FT8, PAS de PTT de phonie (décision 14) : bouton désactivé dans les clients, toggle refusé par la
  station (`ft8_on`), quel que soit le poste (avec un Yaesu en USB, le mode du poste ne distingue plus le FT8 de la
  phonie).

### 4.3 Conséquence sur la maquette

L'écran 3 de la maquette (« Le poste est en USB », bouton « Passer en PKTUSB ») disparaît : le poste est mis en
mode numérique au choix du mode. Il devient : « Le poste a quitté le mode PKTUSB (ou USB) : FT8 arrêté » (bandeau d'une ligne sur
l'écran Radio) ; le refus d'horloge (§ 8) reste dans l'onglet.

### 4.4 Qui voit quoi

| Client | Onglet FT8 | Émission |
|---|---|---|
| Opérateur, application | oui, en mode FT8 | oui (W2) |
| Opérateur, page (modèle ordinaire et modèle B : F6) | oui, après la version Android (lot W5) ; avant : bouton FT8 absent, le poste s'affiche en PKTUSB, un autre mode choisi quitte FT8 (§ 4.2) | oui (W5) |
| Opérateur en mode conduite | lecture seule | non |
| Visiteur (`listener`) | lecture seule, si la station est en mode FT8 (Q5) | non |
| Android Auto | rien (pas de liste, pas de texte) | non |

Contrairement à la CW, l'émission FT8 sera permise depuis la PAGE : aucun geste n'y est minuté au doigt (décision 11).

## 5. Décodage

- Son du poste capturé par la passerelle, rééchantillonné à 12 kHz, découpé sur les créneaux UTC de 15 s (corrigé
  de la latence de capture `rx_latency_ms`, mesurée au lot W1a).
- À la fin de chaque créneau (vers 13,5 s), le décodeur reçoit les 15 s de son et rend la liste : dB, DT, Hz,
  message. Un décodage plus long qu'un créneau est abandonné (jamais de retard qui s'accumule) et compté.
- Décodage en DEUX TEMPS (décision 16 ; mesures du § 16) :
  1. **Première passe, `ft8_lib`** (C, licence MIT, compatible AGPL ; trx-ft8-decode, livré avec la station :
     Debian / Pi par `compiler-ft8lib.sh`, Windows dans le zip et l'EXE) : à CHAQUE créneau, ~0,03 s ; la liste part
     aussitôt aux clients (`pass: 1`) ; SNR estimé par la station.
  2. **Seconde passe, `jt9`** (WSJT-X, GPL-3), seulement s'il est installé sur l'ordinateur de la station
     (`[ft8] jt9_path` ; jamais livré par openRemoteTRX ; programme séparé) et si `[ft8] second_pass` n'est pas
     `off` : lancé juste après la première passe sur le MÊME son ; ses messages nouveaux S'AJOUTENT à la liste dès
     qu'ils arrivent (`pass: 2`) ; un message déjà listé n'est pas répété, il prend le SNR de jt9.
  - Profondeur de jt9 (`[ft8] jt9_depth`, 0 = automatique) : la station garde la plus grande profondeur (1 à 3) dont
    la durée mesurée (90e percentile des 8 derniers créneaux) tient dans `[ft8] second_pass_budget_s` (2 s) ; elle
    redescend d'un cran dès qu'un créneau dépasse, remonte au plus d'un cran toutes les 5 minutes.
  - Jamais plus d'un jt9 à la fois : une seconde passe pas finie quand le créneau suivant doit être décodé est
    abandonnée (comptée) ; la première passe n'attend JAMAIS la seconde.
  - Enchaînement d'un QSO (§ 7) : la station décide du message suivant avec TOUS les messages connus à ce moment ;
    une réponse trouvée par la seule seconde passe, arrivée trop tard pour le créneau suivant, sert au créneau
    d'après (comme un QSO manuel dans WSJT-X).
  - jt9 absent, en panne ou trop lent même en profondeur 1 : seconde passe arrêtée (`state.ft8.second_pass`),
    première passe inchangée ; aucune alerte au-delà d'une ligne d'état.
  - Le guide explique comment ajouter WSJT-X (Windows : son installateur ; Debian / Pi : `sudo apt install wsjtx`,
    dont la station n'utilise que jt9) et ce que l'on y gagne (presque deux fois plus de messages sur une bande
    chargée).
- Panne du décodeur (absent, plante, trop lent 4 créneaux de suite) : relances comme FreeDV, puis `state.ft8.engine =
  "panne"` et code ORT ; une panne du décodeur n'empêche jamais une COUPURE d'émission et bloque toute nouvelle
  émission (on n'émet pas sans entendre).
- Chaque message décodé est enrichi par la station : indicatifs, locator, distance et azimut (d'après
  `[journal] locator`), pays (cty.dat), `cq` (appel général, avec son modificateur `CQ DX`, `CQ POTA`…), `to_me`
  (contient `[journal] callsign`), `new` (W3 : pays ou indicatif jamais contacté d'après le journal).
- Conseils montrés (alerte seule, jamais de réglage changé) : filtre du poste plus étroit que 2,5 kHz, squelch du
  poste fermé (`state.rig.dcd`), réducteur de bruit ou NB en service si lisibles.

### 5.1 Sources de son (décisions 17 à 20)

- Le moteur FT8 ne lit pas la carte son lui-même : il décode des SOURCES. Une source fournit le son à 12 kHz,
  l'heure de ses échantillons, la fréquence affichée, son nom (`trx`, `sdr:2`…) et son propre retard de capture.
  Un moteur (deux passes, § 5) par source, messages marqués de leur source (`source` dans `ft8_decodes`).
- W1b livre la source `trx` (son du poste capturé par la passerelle). Les canaux du SDR (lot W4) viendront du
  module SDR (`sdr-core` : canaliseur, cahier `docs/sdr-cahier-des-charges.md` § 5) ; la conversation FT8 ne
  modifie pas `trxstation/sdr/` : contrat d'une source à écrire avec la conversation qui fera les canaux.
  Contrat ÉCRIT (étape 583) : `docs/canaux-cahier-des-charges.md` (MC0) ; une source FT8 = un canal du bus
  (`rig`, `sdr:2`…), trames du § 5.1 de ce cahier-là (12 kHz, `utc_ns` avec le retard de capture déjà retranché,
  `freq_hz`, drapeau `tx`) ; W1b se branche sur le lot MC1 ; Q10 proposée en MQ1 (§ 9 de ce cahier-là).
  MC1 FAIT (étape 584, station 0.445.0 ; mode d'emploi au § 16 du cahier des canaux) ; Q10 répondue OUI (décision 10
  du cahier des canaux : l'analyse du signal suspend la veille du SDR qu'elle reconfigure, le canal du poste
  continue).
- Émission, enchaînement d'un QSO, `to_me` qui déclenche une réponse : source `trx` SEULE (décision 17).
- Pendant une émission du TRX (et 1 s après), les créneaux des sources du SDR sont marqués « émission en cours »
  et ignorés (décision 18) ; la source `trx` ne décode pas pendant sa propre émission.
- Points relevant du cahier des canaux du SDR, signalés ici : canal à retirer ou déplacer pour décaler la bande du
  SDR (décision 19) ; partage du processeur avec priorité au TRX (décision 20) ; canaux du SDR pendant une analyse
  du signal (Q10).

## 6. Émission (lot W2)

Préalable : étalonnage et contrôle avant chaque émission, `docs/numerique-etalonnage-cahier-des-charges.md` (lot N3).

### 6.1 Armer FT8

- « Armer FT8 » (`ft8_arm`) = prise d'émission NORMALE du client : mêmes refus que toggle (verrou mono-client,
  opérateur sur place, bandes, TOT, mise en sécurité…), battements 500 ms / 2 s pendant TOUT l'armement, retour RX et
  désarmement si la connexion tombe.
- Refus propres au FT8 : `ft8_mode` (poste pas dans le mode numérique), `ft8_clock` (§ 8), `ft8_engine` (décodeur en panne),
  `ft8_callsign` (`[journal] callsign` vide ou non standard), `ft8_offset` (fréquence audio hors 200-2900 Hz).
- Bandes vérifiées sur la fréquence PORTEUSE réelle : fréquence affichée + décalage audio d'émission (et décalage
  relais éventuel), comme la CW.

### 6.2 Un créneau = une prise

- Chaque émission dure 12,64 s, commence 0,5 s après le début du créneau (corrigé de la latence de sortie
  `tx_latency_ms`) et se termine par le relâchement du PTT ; entre deux émissions le PTT est TOUJOURS relâché.
- Chaque émission suivante reprend par le chemin NORMAL de la prise (tous les refus revérifiés) ; un refus = séquence
  arrêtée et FT8 désarmé (`ft8_retake_refused`). TOT compté par reprise, comme la V2 de la CW.
- Signal pas prêt à +1 s du début du créneau (machine chargée) : créneau SAUTÉ, jamais d'émission en retard ni à
  cheval sur deux créneaux.
- Porte audio : seule la forme d'onde FT8 fabriquée par la station passe ; le micro du client reste FERMÉ du début à
  la fin de l'armement. Niveau réglé par `[ft8] tx_level_db` ; ALC lue si le poste la donne : ALC au-dessus de zéro
  = ALERTE seule (comme le TOS : jamais de coupure pour ce motif).
- Fabrication du signal : code Python (numpy), portage de l'encodeur de `ft8_lib` (MIT), choisi au lot W2 (§ 20) ;
  test sur des vecteurs de référence de gen_ft8 (messages connus, octets et 79 symboles) et aller-retour dans le
  décodeur.

### 6.3 Arrêter

- **STOP** (toujours visible pendant l'armement) : tonalité coupée net, « T 0 », désarmement.
- **« Arrêter après ce créneau »** : l'émission en cours va à son terme, puis désarmement.
- Toute coupure existante (battements perdus, connexion fermée, TOT, opérateur sur place, superviseur, mise en
  sécurité, changement de mode ou de fréquence, panne du décodeur) arrête la séquence pour de bon.
- Sans activité de l'opérateur ni de la séquence pendant `[ft8] idle_disarm_s` (60 s), désarmement seul.

## 7. Enchaînement d'UN QSO (lot W3 ; manuel au lot W2)

- **W2, manuel** : l'opérateur choisit chaque message (réponse proposée par la station, ou texte libre de 13
  caractères au plus) ; un appui = UNE émission au prochain créneau de la bonne parité.
- **W3, un QSO** : l'opérateur lance un QSO ; la station enchaîne les messages standards jusqu'à sa fin, puis
  désarme. Deux départs :
  - **Répondre** (toucher un message décodé) : émission sur la parité opposée à celle du correspondant ;
    `Grid` → `report` → `R-report` → `RR73` / `73` selon le cas.
  - **Appeler CQ** : CQ répété au plus `[ft8] cq_max` fois (4 par défaut, Q3) sans réponse, puis désarmement ; la
    PREMIÈRE station qui répond devient le correspondant ; les autres appels sont montrés, jamais pris.
- Fin du QSO : `RR73` ou `73` envoyé ou reçu (selon le sens), puis désarmement ; JAMAIS de CQ relancé ni de QSO
  suivant enchaîné.
- Même message répété au plus `[ft8] retries` fois (4) sans réponse attendue : arrêt (`ft8_no_answer`).
- Plafond absolu d'une séquence : `[ft8] max_tx` émissions (12 ; plafond de la station 20).
- Le correspondant envoie autre chose (message à un autre, texte libre) : la séquence attend, puis s'arrête par
  `retries`.
- Fin de QSO (W3) : fiche envoyée au module « journal » (origine `decoded`, mode `FT8`, heures de début et de fin,
  fréquence porteuse, reports envoyé et reçu, locator) ; envoi vers Log4OM / Wavelog / Cloudlog selon les réglages du
  journal.

## 8. Horloge de la station

- Le FT8 exige une heure juste à mieux qu'1 s. La station suit deux indices :
  - la synchronisation du système (`timedatectl` / `chronyc tracking` sous Linux, `w32tm /query /status` sous
    Windows) : synchronisée ou non, écart annoncé ;
  - la médiane du DT des messages décodés (au moins 5 messages sur les 4 derniers créneaux).
- Affichage permanent dans l'onglet : « Horloge +0,1 s » (vert), orange au-delà de 0,5 s, rouge au-delà de 1 s.
- Pratique courante (pour mémoire) : WSJT-X ne bloque jamais l'émission ; les opérateurs gardent |DT| sous 0,5 s par
  NTP ; au-delà d'environ 1 s les correspondants perdent des décodages, vers 2 s plus personne ne décode.
- Émission REFUSÉE (`ft8_clock`) si l'écart MESURÉ dépasse `[ft8] clock_max_s` (1 s, décision 7) ; un système
  « non synchronisé » sans écart mesuré au-delà du seuil = alerte orange seule (beaucoup de PC Windows se disent
  synchronisés à peu près) ; le décodage continue toujours ; lien « Que faire ? » du dépanneur (nœud à écrire).
- Le service d'heure de Windows est souvent trop lâche : le guide explique comment le resserrer (W1b).

## 9. Fréquences FT8

- `[ft8] frequencies` : fréquences affichées des bandes FT8 (par défaut 1,840 ; 3,573 ; 5,357 ; 7,074 ; 10,136 ;
  14,074 ; 18,100 ; 21,074 ; 24,915 ; 28,074 ; 50,313 ; 144,174 MHz), modifiables sur la station. Aucun contrôle par
  pays ou classe de licence : seule la liste des bandes de la station compte.
- L'onglet propose des boutons de bande (fréquence FT8 de chaque bande de la liste) ; un appui = changement de
  fréquence ordinaire de l'opérateur.
- Décalages audio : réception (`rx_hz`) et émission (`tx_hz`) choisis au toucher sur le waterfall ; par défaut
  l'émission reste là où l'opérateur l'a posée (pas de « suivre le correspondant »).

## 10. Configuration (`station.toml`)

### 10.1 Section `[digital]` (commune aux modes numériques)

| Clé | Défaut | Rôle |
|---|---|---|
| `mode` | `""` | mode du poste en numérique ; vide = fiche technique du poste, sinon PKTUSB ; un mode de `tx_modes` et des modes du poste (erreur bloquante sinon) |

Fiche technique (`trxstation/rigspec/models/<numéro Hamlib>.toml`) : nouveau champ `[digital] mode` (PKTUSB dans
`generic.toml` et les Icom ; USB à RELEVER sur le FTDX10 et les FTDX101 avant `verified = true`). Le lot qui l'ajoute
suit la convention des fiches : `RigSpec` / `check`, `generic.toml`, chaque fichier, exemple `hello.rig_spec` de
`tests/protocol/messages.json`, `docs/protocole.md`, `RigSpecInfo` (android/protocol).

### 10.2 Menu « Modes numériques » de TRX Console

- Thème des fonctions, à côté de FreeDV ; cinq langues (`menu.<méthode>`, `[menus.<méthode>]` des cinq
  `contenu*.toml`, aide `h`, mode d'emploi publié) ; administrateur.
- **Réglages communs** : mode du poste en numérique (choix parmi les modes du poste en bande latérale supérieure, la
  valeur de la fiche marquée « conseillé pour ce poste ») ; rappel du réglage d'entrée du son qui va avec, lu sur le
  poste quand la fiche le permet (`[remote_settings]` : DATA MOD de l'IC-7300MK2, SSB MOD SOURCE ou DATA MOD SOURCE
  du FTDX10), avec un avertissement s'il ne correspond pas (affichage seul : l'écriture reste celle des réglages du
  poste pour le distant).
- **Un sous-choix par mode** : FT8 (marche / arrêt, émission permise, décodeur, limites du § 7, niveau, fréquences) ;
  SSTV, FT4, RTTY… s'y ajouteront, chacun avec sa section (`[sstv]`…) et son cahier.
- Notice de `station.toml` (cinq langues) pour `[digital]` et `[ft8]`.

### 10.3 Section `[ft8]`

| Clé | Défaut | Rôle |
|---|---|---|
| `enabled` | `false` | offre le mode FT8 (`hello.features`) |
| `tx_enabled` | `false` | permet l'émission (W2) ; sans lui, réception seule |
| `second_pass` | `"auto"` | `auto` (jt9 s'il est trouvé), `off` (ft8_lib seul) |
| `ft8lib_path` | `"trx-ft8-decode"` | première passe (ft8_lib) ; nom seul = PATH puis à côté de la station (ajouté au lot W1b) |
| `jt9_path` | `"jt9"` | nom seul = cherché dans le PATH, puis sous Windows dans les dossiers habituels de WSJT-X (`C:\WSJT\wsjtx\bin`, Program Files ; lot W1b-2) |
| `jt9_depth` | `0` | 0 = profondeur choisie par la station ; 1 à 3 = imposée |
| `second_pass_budget_s` | `2.0` | durée visée de la seconde passe (1 à 10 s) |
| `frequencies` | liste du § 9 | fréquences affichées des bandes FT8 (Hz) |
| `clock_max_s` | `1.0` | écart d'horloge au-delà duquel l'émission est refusée (0,2 à 1,0) |
| `tx_level_db` | `-12` | niveau du signal envoyé au poste |
| `cq_max`, `retries`, `max_tx` | `4`, `4`, `12` | limites du § 7 (plafond de `max_tx` : 20) |
| `idle_disarm_s` | `60` | désarmement sans activité |
| `rx_latency_ms`, `tx_latency_ms` | mesurés | corrections de calage (W1a, W2) |

Réglages faits dans le menu « Modes numériques » (§ 10.2).

## 11. Protocole (noms provisoires, figés au lot qui les livre)

FIGÉS au lot W1b (`docs/protocole.md` § 31) : `hello.ft8`, `state.ft8`, `ft8_decodes`, `ft8_set` ; refus
`ft8_unavailable`, `ft8_tx`, `ft8_busy`, `ft8_on`, `ft8_engine`. Les autres restent provisoires (W2, W3).

| Message | Sens | Contenu |
|---|---|---|
| `hello.ft8` | station → client | `{tx, mode (mode numérique résolu du poste), frequencies, callsign_ok}` ou `null` |
| `state.ft8` | station → tous | `on`, `engine`, `second_pass` (`{state: off / on / absent / panne, depth}`), `cycle` (début, parité, secondes restantes), `clock` (`offset_s`, `synced`, `level`), `rx_hz`, `tx_hz`, `tx` (`armed`, `next`, `sequence` : étapes et état), `count` (messages du dernier créneau) |
| `ft8_decodes` | station → tous (en mode FT8) | `source` (`trx`, `sdr:n`), `cycle`, `pass` (1 : liste du créneau ; 2 : ajouts de la seconde passe), `items` : `{db, dt, hz, msg, calls, grid, cq, to_me, country, km, az, new, pass}` |
| `ft8_set` | opérateur | `{on}` (§ 4) |
| `ft8_offsets` | opérateur | `{rx_hz, tx_hz}` |
| `ft8_arm`, `ft8_stop`, `ft8_stop_after` | opérateur | § 6 |
| `ft8_send` | opérateur (W2) | `{message}` ou `{reply_to: n° du message décodé}` |
| `ft8_qso` | opérateur (W3) | `{reply_to}` ou `{cq: "", "DX", "POTA"…}` |

Refus (`refus.<code>`, cinq langues) : `ft8_unavailable`, `ft8_tx`, `ft8_busy`, `ft8_on` (PTT de phonie en mode FT8), `ft8_mode`, `ft8_clock`, `ft8_engine`,
`ft8_callsign`, `ft8_offset`, `ft8_retake_refused`. Coupures (`coupure.<code>`) : `ft8_off`, `ft8_mode_left`,
`ft8_qsy`, `ft8_no_answer`, `ft8_idle`. Chaque livraison met à jour `docs/protocole.md`, `tests/protocol/`,
`docs/parite-web-android.md`, `Command` / `NAMES` d'`android/protocol`.

## 12. Écrans

- Smartphone (maquette, écrans 1 et 2) : en-tête (fréquence, mode, horloge, UTC), barre du créneau, waterfall audio
  0-3000 Hz avec repères RX / TX, filtres Tous / CQ / Pour moi / Nouveaux, liste des messages, boutons « Appeler CQ »
  et « Armer FT8 » ; en émission : bandeau « ÉMISSION EN COURS », puissance / ALC / TOS, étapes du QSO, fiche du
  journal, « Arrêter après ce créneau » et STOP.
- Page (lot W5, après la version Android) : onglet FT8 du modèle B (F6, nombre de messages dans l'onglet) et de la
  page ordinaire ; mêmes éléments.
- Tablette : liste et QSO côte à côte (après le smartphone).
- Tous les textes dans les cinq langues (fr, en, de, es, pt ; `I18N.t`, `Tr.t`), aucun texte en dur.

## 13. Sécurité : tests de panne exigés (W2, W3)

Battements perdus pendant une émission et entre deux émissions ; connexion fermée entre deux créneaux (aucune
émission suivante) ; gel de la passerelle (superviseur : « T 0 ») ; TOT ; opérateur sur place (émission locale, action
sur la face avant) ; mode ou fréquence changés au poste pendant l'armement ; STOP au milieu d'une émission ; bande
quittée par le décalage audio (porteuse hors bande) ; horloge qui saute pendant une séquence ; décodeur planté ou trop
lent ; signal en retard (créneau sauté) ; toggle de phonie en mode FT8 (refusé, toutes sources) ; `max_tx`, `retries`, `cq_max` atteints ; deux opérateurs (verrou). Tous avec
le modèle factice Hamlib (numéro 1).

## 14. Découpage en lots

| Lot | Contenu |
|---|---|
| W0 | ce cahier |
| W1a | FAIT (étape 582, résultats § 16) : moteur de décodage seul : programme `ft8_lib` fabriqué (Debian, Pi, Windows), `jt9` facultatif, banc d'essai sur des enregistrements faits sur minix-bzh, mesures de sensibilité et de charge (Pi), `rx_latency_ms` |
| W1b-1 | FAIT (étape 590, § 17) : moteur, `ft8_set`, `state.ft8`, `ft8_decodes`, `[digital] mode`, `[ft8]`, PTT de phonie refusé, protocole, notice |
| W1b-2 | FAIT (étape 591, § 18) : fiche technique (`[digital] mode` des fiches `rigspec`), `[cw] data_mode` vide = mode numérique, menu 5.8 « Modes numériques », synchronisation de l'heure du système (§ 8), jt9 sous Windows, guide ; essai réel du W1b-1 sur minix-bzh VALIDÉ (2026-12-27) |
| W1b (contenu d'origine) | mode FT8 en réception côté station : sources de son (§ 5.1, source `trx`), décodage en deux temps (§ 5), `[digital]` et champ `[digital] mode` des fiches, `[cw] data_mode` vide par défaut = `[digital] mode` (décision 15, notice, tests de la CW), PTT de phonie refusé en mode FT8 (`ft8_on`, test de panne), `ft8_set`, poste mis dans le mode numérique et fréquence FT8 (décision 6), décodage en direct, horloge, `state.ft8`, `ft8_decodes`, menu « Modes numériques », notice ; essayé avec `tools/fake_client.py` |
| W1c | FAIT (étape 592) : onglet FT8 de l'application (réception), boutons FT8 et SSTV de la rangée des modes et onglet à la place d'« Audio » (décision 21), guide |
| W2 | émission manuelle, un message par créneau : armement, refus, porte audio, tests de panne ; application. W2a FAIT (étape 604, § 20 : station) ; W2b FAIT (étape 605, § 21 : onglet de l'application) ; reste l'essai réel sur charge fictive |
| W3 | enchaînement d'un QSO, journal automatique, filtre « Nouveaux » ; application. W3a FAIT (étape 611, § 22 : séquenceur de la station) ; W3b FAIT (étape 612, § 23 : application) ; W3c FAIT (étape 614, § 24 : « Nouveaux ») ; SUIVANT essai sur antenne |
| W4 | FT4, PSK Reporter (au choix de l'opérateur), sources FT8 sur les canaux du SDR (veille, § 5.1 ; quand le module SDR aura ses canaux) |
| W5 | page web : onglet FT8 des deux modèles (F6 du modèle B), réception et émission (décision 11) ; peut passer avant W4 ; découpé (§ 25) : W5a réception FAIT (étape 634), W5b émission et QSO auto FAIT (étape 635, § 26) |

Essais réels : W1b sur minix-bzh (IC-7300MK2, 20 m), W2 et W3 sur charge fictive PUIS sur antenne avec un
correspondant connu, signal contrôlé par l'analyseur (mode A).

## 15. Questions à l'utilisateur (Q1 à Q9 répondues le 2026-12-17 : décisions 6 à 11 et 14 à 16 du § 2)

- **Q1** fréquence FT8 réglée au choix du mode : OUI dans les bandes radioamateur ; ailleurs, l'opérateur.
- **Q2** horloge : orange à 0,5 s, refus à 1 s d'écart mesuré (conseil de Claude d'après la pratique courante).
- **Q3** appels CQ sans réponse : 4.
- **Q4** décodeur : `ft8_lib` par défaut, `jt9` en option (conseil de Claude), revu après W1a.
- **Q5** visiteurs : voient les messages décodés.
- **Q6** page web : oui, émission comprise, codée après la version Android (W5).
- **Q7** PTT de phonie en mode FT8 : impossible ; on trafique par l'onglet FT8 (décision 14).
- **Q8** CW : suit `[digital] mode` quand `[cw] data_mode` est vide ; valeur écrite gardée (décision 15).
- **Q9** décodeur : en deux temps, ft8_lib puis jt9 s'il est installé (décision 16, § 5).
- **Q10** (RÉPONDUE OUI par le cahier des canaux, décision 10 de ce cahier-là) : pendant une analyse du signal (qui prend le SDR pour elle seule, décision du 2026-12-13 du
  cahier de l'analyseur), les canaux du SDR s'arrêtent, l'écran affiche « SDR pris par l'analyse » et ils
  reprennent seuls après ; le FT8 du TRX n'est pas touché. Conseil de Claude : oui.

## 16. Résultats du lot W1a (étape 582, 2026-12-17)

Livré : `debian/compiler-ft8lib.sh` (ft8_lib épinglé au commit `9fec6ca`, MIT ; Debian / Pi, `--prefix`, `--windows`
en compilation croisée MinGW, exécutables liés en statique), `trxstation/ft8/` (`decoders` : lancement et lecture de
trx-ft8-decode et de jt9 ; `signal` : créneaux UTC, son à 12 kHz, SNR estimé ; `bench` : banc de mesure
`python -m trxstation.ft8.bench synth | run | record`), tests `tests/test_ft8_w1a.py`. Aucun lien avec la passerelle.

### 16.1 Ce que fait ft8_lib (et ce qu'il ne fait pas)

- `decode_ft8` ne calcule PAS de SNR (il affiche une note de détection divisée par deux) : la station l'estime
  (`signal.estimate_snr`, puissance dans les 8 tonalités contre un bas percentile du bruit de 200 à 2 900 Hz). Écart
  avec le SNR réel des fichiers d'essai : +0,1 dB en moyenne (écart type 0,2 dB) sur des signaux séparés, +0,9 dB
  (écart type 1,1 dB) sur une bande chargée (voisins dans les mêmes cases). Même mesure faite sur les décodés de jt9.
- Son temps est le début absolu du signal plus 0,18 s : ramené au DT de WSJT-X par 0,68 s (écart mesuré -0,02 s).
- Pas de soustraction des signaux décodés ni de décodage « a priori » : un réglage poussé (seuil de détection 5,
  300 candidats, 50 itérations du LDPC) ne gagne que 0,1 dB.

### 16.2 Sensibilité sur des fichiers d'essai (tour radio, Windows ; mêmes résultats sur minix-bzh)

Signaux de gen_ft8 dans un bruit blanc, SNR de WSJT-X (dans 2 500 Hz), 40 signaux par palier de 1 dB.

| | ft8_lib | jt9 (WSJT-X 2.6.1 / 2.7.0, profondeur 3) |
|---|---|---|
| Seuil à 50 %, signaux séparés | -18,7 dB | -20,8 dB |
| Bande chargée (30 signaux qui se chevauchent), à -8 dB | 74 % | 99 % |
| Faux décodages | 0 sur 931 | 4 sur 1 200 |

### 16.3 Bandes réelles (minix-bzh, IC-7300MK2 en PKTUSB, 2026-12-17 vers 21 h UTC, 15 créneaux par bande)

Messages décodés en 15 créneaux, temps de calcul moyen (maximum) par créneau sur l'Intel N300 (un cœur) :

| Bande | ft8_lib | jt9 profondeur 1 | jt9 profondeur 2 | jt9 profondeur 3 |
|---|---|---|---|---|
| 40 m (7,074) | 292 ; 0,03 s | 448 ; 0,9 s (1,7) | 557 ; 3,1 s (4,4) | 591 ; 6,0 s (7,3) |
| 80 m (3,573) | 272 ; 0,03 s | | | 534 ; 4,8 s (5,9) |
| 20 m (14,074) | 101 ; 0,02 s | | | 149 ; 2,9 s (4,3) |

- Sur une bande chargée, jt9 décode presque DEUX FOIS plus de messages ; ceux qu'il est seul à trouver ne sont pas
  faibles (SNR estimé médian vers -2 dB) : ce sont des signaux qui se chevauchent, séparés par soustraction.
- ft8_lib ne trouve presque rien que jt9 n'ait pas (1 à 8 messages par bande).
- DT médian des messages réels : +0,10 à +0,12 s (carte son lue directement, horloge synchronisée) : retard de
  capture négligeable par ce chemin ; celui de la passerelle (`rx_latency_ms`) se mesure au lot W1b.
- Délai : pour répondre au créneau suivant (enchaînement du § 7), les messages doivent être connus vers 15,5 s, soit
  environ 2 s après la fin du signal. Sur le N300, seul jt9 en profondeur 1 tient ce délai ; un Raspberry Pi 4 est
  plus lent (non mesuré, pas de Pi disponible).
- Mesures brutes (JSON) gardées hors du dépôt : `~/ft8-w1a/` sur minix-bzh (enregistrements des trois bandes) et
  `C:\dev\ft8-w1a\` sur la tour radio (fichiers d'essai).

### 16.4 Question Q9 : choix du décodeur (répondue : décision 16)

L'écart dépasse les 2 dB de la décision 9 et, surtout, ft8_lib perd la moitié des messages d'une bande chargée.
Conseil de Claude : **décodage en deux temps** quand jt9 est installé, comme les deux passes de WSJT-X :
1. ft8_lib à la fin de chaque créneau (0,03 s, toujours livré) : liste immédiate, base de l'enchaînement ;
2. jt9 (s'il est installé) juste après, en profondeur choisie d'après la machine (mesurée par la station sur les
   premiers créneaux : la plus profonde qui finit dans le délai) ; ses messages s'AJOUTENT à la liste dès qu'ils
   arrivent, et servent à l'enchaînement s'ils arrivent à temps.
Sans jt9 : ft8_lib seul (rien à installer). Le guide explique comment ajouter WSJT-X (Windows : installateur de
WSJT-X ; Debian / Pi : `sudo apt install wsjtx`, dont la station n'utilise que jt9).

## 17. Lot W1b-1 (étape 590, station 0.449.0, 2026-12-18)

- `trxstation/ft8/engine.py` : `SlotAssembler` (trames du canal `rig` à 12 kHz -> créneaux UTC de 15 s, rendus à 14 s ;
  créneau JETÉ s'il contient une trame `tx` ou s'il lui manque plus de 10 % de son ; heure revenue en arrière
  ignorée), `DepthControl` (profondeur de jt9 : un cran de moins dès qu'un créneau dépasse le budget, un de plus au
  plus toutes les 5 min quand le 90e percentile des 8 derniers tient dans la moitié du budget ; départ à 1),
  `first_pass` (ft8_lib, SNR estimé par la station), `second_pass` (jt9, 12,5 s au plus).
- `trxstation/ft8/messages.py` : lecture des messages standards (CQ et son modificateur, destinataire, émetteur,
  locator, report, RR73 / 73, indicatif haché `<...>`, texte libre), `to_me` d'après `[journal] callsign` (indicatif
  de base : `F/EA3ABC/P` -> `EA3ABC`), distance et azimut d'après `[journal] locator`, pays par cty.dat.
- `trxstation/ft8/service.py` : mode FT8 de la STATION (un seul pour tous les clients ; il reste quand les clients
  partent, le décodage continue tant que le poste est dans le mode numérique) ; `set_on` (mode numérique puis
  fréquence FT8 de la bande radioamateur, par `PttController.set_mode` / `set_frequency` : mêmes refus que l'opérateur
  ; bandes radioamateur toutes régions réunies, CB exclue) ; sortie `mode_left` quand le poste n'est plus dans le mode
  numérique (5 s de grâce tant qu'il n'a jamais été lu dans ce mode) ; décodages dans un fil à part ; seconde passe
  sautée si la précédente n'a pas fini ; panne après 4 créneaux ratés (ORT-6501, une fois) ; horloge = médiane du
  DT des 4 derniers créneaux (5 messages au moins).
- Passerelle : `_start_ft8` (`gateway/main.py`), `PttController.voice_block` (refus `ft8_on` de `toggle` et de
  `selcall_send`, jamais d'une coupure ; erreur de lecture = refus), `cw_arm` et `freedv_set` refusés en mode FT8
  (`ft8_busy`) et réciproquement ; `hello.ft8`, `state.ft8` (visiteurs compris), `ft8_decodes` (tous, derniers
  créneaux renvoyés à un client qui arrive), commande `ft8_set` (opérateurs), `docs/protocole.md` § 31.
- Réglages : `[digital] mode` (vide = PKTUSB ; confronté à `[rig] tx_modes` seulement si FT8 est en service), `[ft8]`
  (`enabled`, `ft8lib_path`, `second_pass`, `jt9_path`, `jt9_depth`, `second_pass_budget_s`, `frequencies`,
  `clock_max_s`) ; notice en cinq langues. Les clés d'émission (`tx_enabled`, `tx_level_db`, limites du QSO…)
  viendront avec W2 et W3.
- Pas encore : valeur de `[digital] mode` tirée de la fiche du poste, `[cw] data_mode` sur `[digital] mode`, menu
  de la console, état de synchronisation du système, guide (W1b-2) ; écrans (W1c).
- Tests `tests/test_ft8_w1b.py` (créneaux, profondeur, messages, bandes, mode, sortie du mode, deux passes, émission
  pendant un créneau, pannes des deux passes, horloge, PTT de phonie refusé avec le faux rigctld, mode FT8 de bout en
  bout avec le modèle factice, session, protocole, textes en cinq langues, réglages, exemples du contrat).

## 18. Lot W1b-2 (étape 591, station 0.450.0, 2026-12-27)

- Essai réel du W1b-1 (minix-bzh, IC-7300MK2, 2026-12-27 vers 20 h 22 UTC, 20 m un soir de décembre) : 16 créneaux
  sur 16 décodés, 122 messages de 39 indicatifs (5 à 10 par créneau), DT médian 0,0 à 0,1 s, horloge +0,04 s : le
  retard annoncé par PortAudio suffit, aucune correction de calage en réception ; sortie `mode_left` en moins de 2 s ;
  27,430 MHz : fréquence inchangée et PTT de phonie refusé (`ft8_on`), rien n'a émis.
- Fiche technique : section `[digital]` (`mode`, `verified`) de chaque fiche `trxstation/rigspec/models/*.toml` et de
  `generic.toml` : PKTUSB sur les Icom (IC-7300MK2 `verified = true`), USB sur les Yaesu FTDX10, FTDX101D, FTDX101MP
  (SSB MOD SOURCE sur REAR, comme la phonie à distance ; À RELEVER en FT8 sur un vrai poste) ; envoyée dans
  `hello.rig_spec.digital`. Conséquence sur un Yaesu en USB : le mode FT8 ne se quitte pas tout seul quand
  l'opérateur repasse en phonie USB (même mode) ; il se quitte par l'onglet.
- `config.digital_mode` : `[digital] mode`, sinon la fiche ; `config.cw_data_mode` : `[cw] data_mode` (défaut
  désormais vide), sinon le mode numérique (décision 15) ; la CW refuse toujours un poste dans un autre mode
  (`cw_mode`, test de panne avec le modèle factice) et ne change jamais le mode.
- Horloge (§ 8) : `trxstation/timesync.py` lit la synchronisation du système (chronyc, sinon timedatectl ; w32tm
  sous Windows : source « Local CMOS Clock » ou service arrêté = non synchronisé, sans écart), toutes les minutes,
  dans un fil à part ; `state.ft8.clock.system` ; niveau orange au mieux quand le système se dit non synchronisé
  (alerte seule ; le refus de l'émission, au W2, ne viendra que de l'écart MESURÉ).
- SNR de la première passe : bruit estimé sur 300 Hz de part et d'autre du signal (et non plus sur toute la bande) ;
  à l'essai réel, les messages au-dessus de 2,6 kHz (bord du filtre du poste) étaient notés -40 dB (butée) ; une
  valeur non mesurable n'est plus envoyée (`db` null).
- Menu 5.8 « Modes numériques » de la console (thème des fonctions, cinq langues, mode d'emploi) : mode du poste
  (choix parmi PKTUSB / USB permis par `[rig] tx_modes`, « - » = fiche), entrée de modulation lue par la passerelle
  (DATA MOD, SSB MOD SOURCE, DATA MOD SOURCE) avec un avertissement si elle n'est pas sur la valeur du distant,
  FT8 en service, seconde passe, profondeur de jt9, écart maximal, fréquences ; heure du système.
- CORRECTIF trouvé en route : `config.render_toml` n'écrivait ni [cw], ni [sqlvox], ni [sstv], ni [digital], ni
  [ft8] : tout enregistrement par la console (comptes, réglages) effaçait ces sections (minix-bzh : `[ft8] enabled`
  effacé par la création d'un compte au menu 4.3) ; rendu `_render_flat`, test de l'aller-retour de toute la
  configuration.
- Tests `tests/test_ft8_w1b2.py`.

## 19. Lot W1c (étape 592, station 0.451.0, application 0.126.0, 2026-12-27)

- Rangée des modes de l'onglet Station (et menu des modes du téléphone en paysage) : boutons « FT8 » (fonction
  `ft8` et `hello.ft8`) et « SSTV » (fonction `sstv`), OPÉRATEURS seulement (`DigitalModes.chips`). Bouton allumé
  d'après la station seule : `state.ft8.on`, et pour SSTV le mode confirmé par la réponse à `sstv set`. Pendant un
  mode numérique, le bouton du mode du poste n'est plus allumé.
- FT8 : appui = `ft8_set {on: true}` (la station met le poste dans le mode numérique et sur la fréquence FT8) ;
  l'onglet FT8 s'ouvre tout de suite (« Mode FT8 demandé… ») et disparaît sur un refus, montré sous les modes.
- SSTV (Q12) : appui = commande de mode ORDINAIRE vers le mode numérique (`hello.digital.mode`, nouveau champ de
  la station 0.451.0 : `[digital] mode`, sinon la fiche du poste), puis `sstv set {on: true}` ; le mode SSTV n'est
  plus lié à l'onglet affiché (un autre onglet ne l'arrête plus) ; il se quitte par un mode du poste choisi, ou
  quand le poste quitte le mode numérique après y être entré (face avant), comme FT8.
- Un mode du poste choisi pendant un mode numérique (`setMode`) envoie d'abord `ft8_set {on: false}` ou `sstv set
  {on: false}`, puis le mode : sur un Yaesu en USB, repasser en USB quitte donc FT8 (limite du § 18 levée côté
  application). FT8 puis SSTV, ou l'inverse : l'autre mode est quitté d'abord.
- Onglets : « FT8 » et « SSTV » affichés par leur mode seulement, à la place d'« Audio » (masqué pendant un mode
  numérique) ; même échange dans le rail de la tablette ; un onglet retiré renvoie à l'onglet du mode numérique
  (depuis « Audio ») ou à « Station ». Le réglage « masquer l'onglet SSTV » (Fonctionnalités mobiles) est retiré.
- Onglet FT8 (`app/Ft8Tab.kt`, `logic/Ft8.kt`) : fréquence, mode, heure UTC, voyant de l'horloge de la station
  (écart, heure de l'ordinateur synchronisée ou non), barre du créneau de 15 s, moteur absent ou en panne, sortie
  `mode_left`, seconde passe ; filtres Tous / CQ / Pour moi ; waterfall audio à la demande ; messages des derniers
  créneaux (400 au plus, 120 dessinés), passe 2 fusionnée (ajouts, SNR de jt9), créneau renvoyé à la reconnexion
  remplacé ; CQ en vert, messages pour moi en rouge ; pays et distance. Visiteur : onglet en lecture seule quand la
  station est en mode FT8, sans bouton.
- PTT de phonie désactivé dans l'application pendant `state.ft8.on` (décision 14 ; couper une émission reste
  possible) ; la station le refuse de toute façon (`ft8_on`).
- Pas encore : filtre « Nouveaux » et repères RX / TX sur le waterfall (W3, W2), page web (W5).
- Tests : `logic/Ft8Test.kt` (exemples du contrat, fusion des passes, filtres, boutons, ordre des commandes, refus
  pendant une émission, sortie de SSTV), `ContractTest` (hello.ft8, hello.digital, state.ft8, ft8_decodes).

## 20. Lot W2a (étape 604, station 0.461.0, 2026-12-28) : émission manuelle, côté station

Fait sans aucune émission réelle (poste simulé seulement), pendant que l'utilisateur attendait l'essai de l'étape 603.

- **Encodeur** (`trxstation/ft8/encode.py`) : portage en Python (numpy) de l'encodeur de ft8_lib (MIT, mention de la
  licence en tête du fichier) : message -> 77 bits (messages standards i3 = 1 / 2 : indicatifs standards, CQ, CQ nnn /
  CQ abcd, QRZ, DE, locator, report -30 à +49, RRR, RR73, 73 ; texte libre de 13 caractères) -> CRC-14 -> LDPC
  (174, 91) -> 79 tons (Costas, Gray) -> forme d'onde GFSK (BT 2, rampes de 1/8 de symbole, crête 1,0). Pas
  d'indicatif non standard (hachage `<...>`) ni de message de concours : refus. Choix : Python plutôt que le programme
  `gen_ft8` (pas de programme de plus à livrer sous Windows, son fabriqué en mémoire, rien d'écrit sur le disque).
- **Vérifié** : 17 messages comparés à gen_ft8 sur minix-bzh (octets ET 79 tons identiques, vecteurs dans
  `tests/test_ft8_encode.py`) ; 4 signaux fabriqués par la station relus par trx-ft8-decode (CQ, report, texte libre,
  CQ DX : tous décodés, DT +0,64 s comme gen_ft8 avec le même calage) ; test d'aller-retour sauté là où le décodeur
  n'est pas installé.
- **Émission** (`trxstation/gateway/ft8_tx.py`, `PttController.send_ft8_slot`) : `ft8_arm` n'émet rien (vérifications
  et réservation) ; `ft8_send` = UNE émission au prochain créneau de la parité choisie ; chaque émission est une prise
  NORMALE précédée des mêmes vérifications (mode FT8, poste dans son mode numérique, décodeur, horloge, indicatif,
  fréquence audio, porteuse et haut du signal dans les bandes, TOT, `digital_check` de l'étalonnage) ; son au niveau
  de l'étalonnage (`level_dbfs` + `trim_db`), 0,5 s après le début du créneau moins `tx_latency_ms` ; ALC suivie
  (alerte puis -1 dB, jamais de coupure) ; micro du client fermé. Message standard toujours sous `[journal] callsign`
  (l'émetteur d'un message standard doit être l'indicatif de la station : jamais un autre indicatif).
- **Coupures** : battements suivis aussi entre les émissions, STOP, toute coupure du PTT (jamais de reprise), sortie du
  mode FT8 ou du mode numérique (aussi PENDANT l'émission), QSY au poste, décodeur en panne, inactivité, vérification
  refusée avant un créneau, trois créneaux sautés de suite (signal en retard), erreur.
- **Réglages** : `[ft8] tx_enabled` (false), `idle_disarm_s` (60 s, 10 à 600), `tx_latency_ms` (0, 0 à 1 000) ; `[ft8]
  tx_level_db` du § 10.3 n'existe pas : le niveau est celui de l'étalonnage (N3). `max_tx`, `retries`, `cq_max` :
  lot W3. `reply_to` de `ft8_send` : lot W3 (l'application propose le texte de la réponse).
- **Protocole** : `docs/protocole.md` § 33 ; ORT-5055 (émission FT8 arrêtée) ; textes des refus et coupures dans les
  cinq langues.
- **Tests de panne** (`tests/test_ft8_tx.py`, faux rigctld) : refus de l'armement sans aucun PTT (dont étalonnage
  absent, horloge, indicatif, fréquence audio, mode, porteuse hors bande, TOT trop court, verrou), un appui = une
  émission à la bonne parité et au bon moment, micro jamais ouvert, STOP au milieu d'une émission, battements perdus
  entre deux émissions et pendant une émission, connexion fermée, mode quitté et QSY (aussi pendant l'émission),
  horloge qui saute, signal en retard (créneaux sautés puis désarmé), inactivité, « Arrêter après ce créneau », PTT de
  phonie toujours refusé.
- **SUIVANT** : W2b (onglet FT8 de l'application : Armer, message ou réponse proposée, parité, STOP, « Arrêter après
  ce créneau », alertes), puis essai sur charge fictive avec l'accord de l'utilisateur (signal contrôlé par
  l'analyseur, mode A) ; `tx_latency_ms` à mesurer à cet essai (DT relevé par un autre décodeur).

## 21. Lot W2b (étape 605, station 0.462.0, application 0.131.0, 2026-12-29) : onglet d'émission de l'application

- `hello.ft8` gagne `callsign` (indicatif normalisé de `[journal] callsign`) et `locator` (4 caractères de
  `[journal] locator`), vides sans `[ft8] tx_enabled` ou sans indicatif standard : l'application PROPOSE les messages,
  la station revérifie tout message reçu (`ft8_send`).
- Panneau « Émission FT8 » de l'onglet FT8 (opérateurs, `hello.ft8.tx` et fonction `ft8_tx`) :
  - désarmé : fréquence audio d'émission (pas de 50 Hz, 200 à 2 900 Hz, gardée sur le téléphone) et « Armer FT8 »,
    seulement avec « Émission autorisée » (même double sécurité que le PTT et la CW) et le poste en réception ;
  - armé : bandeau « ÉMISSION EN COURS » pendant un créneau émis, message en attente et sa parité, choix de la parité
    (:00 / :30, :15 / :45), « Appeler CQ » (`CQ <indicatif> <locator>`), « Répondre » au message touché dans la liste
    (enchaînement habituel : CQ → locator → report → R-report → RR73 → 73, parité opposée à celle du message),
    message saisi (standard contenant l'indicatif de la station, ou texte libre de 13 caractères), « Arrêter après ce
    créneau », STOP (`ft8_stop`) ; compteurs, niveau, refus, alertes ALC et derniers événements (émis, sauté).
  - Un message saisi ou proposé = UNE commande `ft8_send` (aucun enchaînement automatique avant W3).
- Désarmement côté application : quitter l'onglet (autre onglet, mode conduite, sortie du mode FT8) et retirer
  « Émission autorisée » envoient `ft8_stop` ; battements envoyés tant que `state.ft8.tx.owner` est ce téléphone, aussi
  entre deux émissions ; armé par un autre opérateur : montré, aucune commande ni battement.
- Tests : Kotlin (`Ft8Test`, contrat), station (`identity`).
- IC-7300MK2 : écriture de USB MOD Level (`1A 05 00 81`, deux octets BCD) qualifiée le 2026-12-29 (45 % puis 50 % vus
  à l'afficheur, acquittés FB et relus) : `verified_write` du niveau dans la fiche ; la station ne l'écrit toujours que
  sur un bouton exprès (cahier numérique § 6.7, à faire).

## 22. Lot W3a (étape 611, station 0.468.0, 2026-12-29) : un QSO mené par la station

Découpage du lot W3 (accord de l'utilisateur du 2026-12-29) : W3a = séquenceur côté station ; W3b = lancer un QSO,
voir ses étapes et sa fiche dans l'application ; W3c = filtre « Nouveaux ». AUCUNE émission réelle à ce lot.

- Logique pure : `trxstation/ft8/qso.py` (`Qso`), sans horloge ni réseau, testée seule (`tests/test_ft8_qso.py`).
  - Départ CQ : `CQ [DX|POTA…] MOI LOCATOR`, répété au plus `cq_max` fois ; la PREMIÈRE station qui répond (message
    à mon indicatif avec locator ou report) devient le correspondant, les autres sont gardées dans `others` (5
    montrées), jamais prises.
  - Départ réponse : message décodé de la source `trx` (décision 17 : jamais un décodage du SDR), retrouvé par son
    créneau (`start_ms`) et son texte ; émission sur la parité opposée ; `LUI MOI LOCATOR`, ou directement la
    suite si le message m'était adressé.
  - Suite : locator reçu → report ; report reçu → `R-report` ; `R-report` reçu → `RR73` (dernier message) ;
    `RRR` / `RR73` reçu → `73` (dernier) ; `73` reçu après l'échange des reports → fin. Report envoyé = SNR du
    dernier décodage du correspondant, borné de -30 à +49, « -10 » s'il manque.
  - Limites (`[ft8]` de station.toml, réglages experts) : `cq_max` (4, 1-10) CQ sans réponse, `retries` (4, 1-10)
    fois le même message sans la réponse attendue, `max_tx` (12, 1-20, plafond `MAX_TX_CEILING`) émissions en tout ;
    dépassement = fin (`ft8_no_answer`, `ft8_max_tx`) et désarmement.
- Émetteur (`gateway/ft8_tx.py`) : commande `ft8_qso` (`{cq, parity?}` ou `{reply_to: {start_ms, msg}}`, protocole
  § 33.1), seulement FT8 armé par CE client (refus `ft8_not_armed`, `ft8_qso_busy`, `ft8_callsign`,
  `ft8_qso_unknown`, `ft8_qso_call`, `ft8_message`). Chaque créneau reste une prise d'émission NORMALE
  (`send_ft8_slot` : tous les refus revérifiés, TOT, battements, opérateur sur place, contrôle de l'étalonnage).
  - Calendrier : le décodage du créneau du correspondant arrive vers 14,0 s ; la vérification de la prise se fait
    `PREPARE_S` avant notre créneau (gardée dans `_prepared`), le message est choisi une fois le créneau du
    correspondant décodé, au plus tard à `START_S − latence − KEY_LEAD_S − DECIDE_MARGIN_S` (0,15 s) ; trop tard =
    créneau sauté, jamais une émission décalée.
  - Fin : `ft8_qso_done` (QSO complet), `ft8_no_answer`, `ft8_max_tx`, `ft8_qso_manual` (message manuel envoyé
    pendant un QSO), STOP ou toute coupure (QSO arrêté net, `_prepared` effacé). Désarmé après chaque fin. Message
    `ft8_qso` (`state` = `done` / `stopped`, `reason`, `qso`, `record`) au client ; ORT-4019 au journal de la
    station au début et à la fin.
- Journal : événement de bus `ft8_qso` (`active` true au début, false à la fin avec `reason` et `record`) ; le
  module « journal » suspend son suivi des « QSO probables » pendant un QSO FT8 (pas de doublon) et enregistre la
  fiche (origine `decoded`, mode `FT8`, fréquence porteuse = fréquence du poste + décalage audio, reports, locator,
  heures de début et de fin), validée puis envoyée aux destinations réglées (Log4OM / Wavelog / Cloudlog).
  Un QSO incomplet n'écrit rien.
- Tests de panne (`tests/test_ft8_qso.py`) : correspondant simulé ; QSO complet en CQ et en réponse avec fiche ;
  CQ sans réponse (`cq_max`) ; correspondant muet (`retries`) ; plafond `max_tx` ; STOP au milieu ; décodage du SDR
  ignoré ; refus sans armement ou avec un autre QSO en cours.
- Application (étape 611) : commande `Command.Ft8Qso` (contrat), boutons au lot W3b.

## 23. Lot W3b (étape 612, station 0.469.0, application 0.135.0, 2026-12-29) : QSO automatique dans l'application

- Onglet FT8, FT8 armé par ce téléphone, station avec la fonction `ft8_qso` : bouton « QSO auto : appeler CQ »
  (parité choisie) à côté d'« Appeler CQ » ; message de la liste touché : « QSO auto avec <indicatif> » au-dessus
  de la réponse manuelle (seulement s'il y a une réponse à faire : pas après un 73, pas notre propre message).
  Commande `ft8_qso` (`{cq: "", parity}` ou `{reply_to: {start_ms, msg}}`) : la station retrouve le message dans
  SES décodages, l'application ne fournit jamais le texte émis.
- Pendant le QSO (`state.ft8.tx.qso`, `done` = false) : cadre avec l'appel CQ (« n sur cq_max ») ou le
  correspondant (locator), reports envoyé / reçu, prochain message, émissions faites et limites, autres stations
  qui ont répondu (non prises). Les commandes manuelles (CQ, réponse, texte libre) sont CACHÉES (un message manuel
  arrêterait le QSO) ; restent « Arrêter après ce créneau » et STOP. Un second QSO n'est jamais envoyé tant que le
  premier n'est pas fini (garde dans `RigSession`).
- Fin (message `ft8_qso`) : « QSO terminé avec … : fiche envoyée au journal » (vert) et la fiche (indicatif,
  fréquence porteuse, reports, heures UTC), ou « QSO arrêté : <motif> » (alerte sauf STOP / arrêt demandé / message
  manuel) ; aussi dans le journal de l'application ; effacé au QSO suivant.
- Station plus ancienne (sans `ft8_qso`) : aucun bouton, aucune commande.
- Tests : `Ft8Test` (CQ, étapes, un seul QSO à la fois, fin et fiche ; réponse au message touché, arrêt sans
  réponse, station sans la fonction), `ContractTest` (`state.ft8.tx.qso`, `ft8_qso_result`, `ft8_qso_done`).
- Guide de l'opérateur, partie 9 (5 langues) : ligne « FT8 (QSO automatique) ».
- Étape 613 (essai du 2026-12-29) : fin dite UNE fois : « QSO arrêté par STOP », motif FT8 montré tel quel
  (« pas de réponse : QSO FT8 arrêté, FT8 désarmé »), désarmement qui suit la fin du QSO non répété ; plus de
  « FT8 désarmé : FT8 désarmé » (motifs `ft8_*` sans préfixe).

## 24. Lot W3c (étape 614, station 0.471.0, application 0.137.0, 2026-12-29) : filtre « Nouveaux »

- Station (`trxstation/ft8/worked.py`, `Worked`) : lecture SEULE (`mode=ro`) de la base du journal de l'activité de la
  fréquence du créneau (`journal-ra.sqlite`, `journal-cb.sqlite` ; `journal.model.activity_of`), le module « journal »
  restant le seul à écrire. Relue seulement quand le fichier (ou son `-wal`) a changé, dans un fil, APRÈS l'envoi
  du créneau (hors du chemin du décodage et du choix du message d'un QSO) : la valeur sert dès le créneau suivant.
  Comptés : les QSO VALIDÉS seulement (un brouillon « probable » n'est pas un contact confirmé), indicatif de base
  (`journal.model.base_call` : F/EA8XYZ/P = EA8XYZ), pays par cty.dat sur l'indicatif entier.
- Champ `new` de chaque message décodé (`ft8_decodes`) : `"country"` (pays jamais contacté), `"call"` (indicatif
  jamais contacté), `false` (déjà contacté), null (inconnu : journal absent, base illisible = dernier relevé gardé,
  message sans émetteur, notre indicatif, premier créneau après l'entrée en FT8). CB : indicatifs seulement.
  Toute erreur de cette partie laisse `new` à null, jamais un décodage perdu.
- « Nouveaux » sur toutes les bandes et tous les modes (pas « nouveau sur cette bande » : à décider plus tard s'il
  le faut).
- Application : filtre « Nouveaux » (montré seulement si un message porte l'information), « Nouveau pays » /
  « Nouvel indicatif » en tête de la seconde ligne du message, en couleur.
- Tests : `tests/test_ft8_new.py` (pays, indicatif, brouillons, journal absent puis créé puis changé, CB, base
  illisible, enrichissement sans casse), `Ft8Test` (filtre, textes, station sans journal).

## 25. Lot W5a (étape 634, station 0.491.0, 2026-12-30) : FT8 dans la page, réception

« On fera ce test plus tard, on avance » (utilisateur, 2026-12-30). W5 découpé : W5a = réception (ce lot), W5b =
émission manuelle et QSO automatique dans la page (mêmes commandes que l'application, tests de panne de la page).

- `ft8.js` (nouveau, servi par la station) : même logique que `logic/Ft8.kt` (créneaux : passe 1 remplace, passe 2
  ajoute et met à jour les SNR ; 400 messages gardés, 150 montrés ; filtres Tous / CQ / Pour moi / Nouveaux, ce
  dernier seulement si la station sait le dire ; ligne « 142315  -10   0,1  1200  CQ K1ABC FN42 » ; nouveau, pays,
  distance) ; tests `tests/js/ft8_test.js` et lecture de l'exemple `ft8_decodes` du contrat.
- Bouton « FT8 » sous la rangée des modes (`#digital-buttons`, décision 21) : opérateurs seulement (fonction `ft8`,
  `hello.ft8`) ; un appui = `ft8_set` {on} (la station met le poste dans le mode numérique et sur la fréquence FT8
  de la bande) ; allumé d'après `state.ft8.on`, jamais d'après une supposition ; refus dit sous les modes. Un mode
  de phonie choisi pendant le mode FT8 : `ft8_set` {off} PUIS le mode (pas de faux « le poste a quitté le mode »).
- Rubrique « FT8 » (`#sec-ft8`), ouverte d'elle-même à l'entrée en FT8 ; onglet F6 « FT8 » de l'écran
  multifonction du modèle B. En-tête : fréquence, mode, heure UTC ; voyant de l'horloge (`state.ft8.clock`), heure
  de l'ordinateur de la station, barre du créneau de 15 s (heure du navigateur), moteur absent ou en panne,
  seconde passe, « Réception seule dans la page pour l'instant ». Visiteurs : liste et état seulement (la station
  envoie `state.ft8` et `ft8_decodes` à tous).
- Textes de la réception FT8 passés du catalogue de l'application au tronc commun (`shared.*.json`, mêmes clés :
  rien de recopié) ; textes propres à la page dans `page.*.json`.
- Pas encore (W5b) : émission, QSO auto, étalonnage (N4), waterfall audio de la page.

## 26. Lot W5b (étape 635, station 0.492.0, 2026-12-30) : FT8 dans la page, émission et QSO automatique

« Oui, lance le lot W5b » (utilisateur, 2026-12-30). AUCUNE émission réelle à ce lot ; rien ne change côté station :
la page envoie les MÊMES commandes que l'application (protocole § 33, § 33.1) et la station garde toutes ses
vérifications (prise normale par créneau, TOT, battements, opérateur sur place, étalonnage, bandes sur la porteuse).

- Panneau « Émission FT8 » de la rubrique FT8 (`#ft8-tx`, construit par `ft8.js`) : opérateurs, fonction `ft8_tx`
  et `hello.ft8.tx` ; sinon « Réception seule : émission FT8 non permise par la station » (texte de l'application).
  - Désarmé : fréquence audio d'émission (pas de 50 Hz, 200 à 2 900 Hz, gardée dans le navigateur) et « Armer FT8 »,
    seulement avec « Émission autorisée » cochée et le poste en réception (`ft8_arm`, `origin` = `web`) ; armé par un
    autre opérateur : montré, bouton inactif.
  - Armé par cette page : bandeau « ÉMISSION EN COURS » pendant un créneau émis, message en attente et sa parité,
    choix de la parité, « Appeler CQ », « QSO auto : appeler CQ », message de la liste CLIQUÉ (« Répondre : … » et
    « QSO auto avec … », mêmes règles que l'application), message saisi (Entrée ou « Envoyer » ; refusé à la saisie
    s'il n'est pas transmissible), « Arrêter après ce créneau », STOP ; pendant un QSO automatique, cadre des étapes
    et commandes manuelles cachées ; fin du QSO et fiche, refus, alertes ALC, derniers événements, aussi au journal
    de la page.
- Logique pure (`ft8.js`, testée sous Node) : `normalize`, `report`, `cq`, `reply`, `qsoWith`, `replyParity`,
  `nextParity`, `freeOk`, `sendable` (copie de `Ft8Msgs`), `TxLog` (copie de `Ft8TxClient` : fin de QSO dite une
  fois), `txView`.
- Liaison (`client.js`) : `ft8Arm`, `ft8Send`, `ft8QsoCq`, `ft8QsoReply` (la station retrouve le message dans SES
  décodages), `ft8StopAfter`, `ft8Stop` ; un seul QSO à la fois ; battements pendant TOUT l'armement (aussi entre deux
  émissions) et dès la demande ; micro de la page jamais ouvert pendant une émission FT8 (la porte de la station
  est fermée de toute façon) ; pas de « Retour en réception » au journal à chaque créneau.
- Désarmement côté page (`ft8_stop`) : « Émission autorisée » décochée, page masquée (minuteries ralenties par le
  navigateur), rubrique fermée ou autre onglet choisi dans le modèle B (STOP ne serait plus visible), « Armer FT8 »
  resté sans réponse (dans le doute) ; connexion perdue : désarmé par la station. Onglet FT8 du modèle B marqué
  « émet » (pastille rouge) et donc jamais détachable dans une autre fenêtre.
- Textes : ceux de l'émission FT8 de l'application passés au tronc commun (`shared.*.json`, mêmes clés) ; trois
  textes propres à la page (`ft8.page_tx_hint`, `ft8.page_arm_first`, `ft8.page_hidden`, 5 langues) ;
  `ft8.page_rx_only` retiré.
- Tests : `tests/js/ft8_test.js` (messages proposés, journal de l'émission, panneau monté sur un faux document :
  armer, refus, réponse au message cliqué, saisie, QSO auto, STOP, rubrique fermée, autre opérateur, station sans
  émission), `tests/js/client_test.js` (tests de panne : « Émission autorisée » exigée, PTT occupé, battements dès la
  demande puis plus rien après un refus, battements tout du long et micro fermé, case décochée, page masquée, armement
  sans réponse, commandes refusées sans armement, un QSO à la fois, station sans `ft8_qso`, visiteur).
- Pas encore : étalonnage (N4) et waterfall audio dans la page ; essai réel sur charge fictive (avec l'accord de
  l'utilisateur), puis sur antenne.

