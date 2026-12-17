# Boîte à idées

Projets annexes envisagés, **hors de la liste des tâches du projet principal** (ni « En attente » de CLAUDE.md, ni plan des étapes). Une idée n'en sort que sur décision explicite de l'utilisateur.

---

## Allumer le poste à distance (2026-11-14)

**SORTIE de la boîte à idées le 2026-11-19** (demande de l'utilisateur, étape 286) : cahier `docs/alimentation-poste-cahier-des-charges.md` ; FTDX10 éteint et rallumé par la CAT avec succès le même jour.

**Idée** : après une coupure de courant, une station distante reste muette tant que personne n'appuie sur ON/OFF. Le FTDX10 s'allume par CAT **par l'USB seulement** (`PS1;` envoyé deux fois à 1-2 s d'écart, manuel CAT 2308-F ; impossible par la prise RS-232C) ; Hamlib expose `set_powerstat`. À étudier : commande « allumer le poste » réservée à l'opérateur, jamais automatique, aucune émission (le poste démarre en réception), refus si le modèle ne le déclare pas ; vérifier qu'un poste éteint garde l'USB alimenté.

## Transcription et traduction de l'écoute (2026-10-28)

**Idée** : se caler sur une fréquence où l'on parle anglais, allemand ou autre, et obtenir une transcription écrite à l'écran, voire une traduction (texte ou audio).

**Faisabilité étudiée (rien de codé)** : faisable en local, sans service en ligne. Limite principale : la qualité du son BLU HF, pas le logiciel.

- **Transcription** : Whisper (`faster-whisper` ou `whisper.cpp`, MIT), détection automatique de la langue. Sur la **station** (son de réception avant Opus), sous forme de **module** (`modules/`), facultatif, désactivé par défaut, annoncé dans `hello.features`. Texte par segments, 2 à 5 s après chaque passage.
  - PC récent : modèles `small`/`medium` en temps réel ; mini-PC (minix-bzh) : `small` au mieux, à mesurer ; Raspberry Pi : `tiny`/`base`, médiocre en HF.
- **Limites** : bande étroite, bruit, QSB, décalage d'accord ; hallucinations de Whisper sur le bruit (détecteur de voix obligatoire, rien quand le squelch est fermé) ; indicatifs, alphabet phonétique et codes Q mal reconnus (amorce de vocabulaire). À présenter comme une aide, avec un indice de confiance.
- **Traduction écrite** : `translate` de Whisper ne va que vers l'anglais. Il faut une seconde étape : Argos Translate (local, MIT) recommandé ; Opus-MT possible ; NLLB : licence des poids non commerciale, à vérifier. Un service en ligne (DeepL…) ne serait qu'une option.
- **Traduction audio** : synthèse locale (Piper, MIT), 4 à 10 s de retard, réception baissée pendant la voix. Seule façon d'en profiter sous Android Auto (pas de texte en voiture) : plutôt pour l'application, en dernier.
- **Sécurité d'émission** : réception seule. Jamais de contact avec le PTT ni la porte audio d'émission ; jamais de voix synthétique émise vers l'autre station. Exige les plafonds CPU/mémoire des modules (Whisper peut saturer un petit PC).
- **Coûts annexes** : modèles de 150 Mo à 1,5 Go, téléchargés à part (pas dans les zip) ; nouveau message de protocole (`docs/protocole.md`, `tests/protocol/`, `hello.features`, parité web/Android).

**Démarche si l'idée est retenue** :
1. Mesurer d'abord : enregistrer des passages réels sur l'IC-7300 (anglais, allemand, signaux forts et faibles) et les passer hors ligne dans `faster-whisper` `small`/`medium` sur minix-bzh et le PC Windows. Arrêter là si c'est inexploitable.
2. Module de transcription et texte défilant dans la page.
3. Traduction écrite (Argos).
4. Traduction audio, avec l'application Android et Android Auto.

## Vrai binaural par la FI 12 kHz (2026-11-03)

**Branche d'essai `exp/st-fi` ABANDONNÉE le 2026-11-20** (décision de l'utilisateur) : aucune mesure faite, aucun code ; journal de la branche repris ci-dessous tel quel. La ST livrée (étapes 116-117, `spatial.js`, `Spatial.kt`) n'en dépend pas.

Branche ABANDONNABLE (règles : CLAUDE.md, « Branches d'essai »). Ni numéro d'étape ni version : journal ici seulement.
Point de départ : `main` à l'étape 116 (station 0.96.0, ST V1 de la page).

### But

Donner au module ST de vraies voies I/Q (les deux bandes latérales autour du battement nul, à la manière des
récepteurs binauraux de KK7B) au lieu d'un mono transformé : une station au-dessus et une au-dessous du battement nul
se placent de part et d'autre de la tête ; c'est là qu'un gain réel en CW et en pile-up est possible.

### Mesures à faire AVANT tout code de production (dans cet ordre)

1. IC-7300MK2, menu « USB AF/IF Output » sur IF : largeur de la FI 12 kHz relevée par la carte son ; les filtres
   (FIL, largeur, PBT), NR, NB, notch du poste agissent-ils sur la FI ? (si non : la moitié des commandes de
   l'interface n'agit plus sur l'écoute => à refaire en logiciel ou abandon). AF et FI ensemble : impossible ?
2. Charge d'un démodulateur Python + numpy (BLU, CW, AM, FM, AGC, squelch) sur minix-bzh et sur un Pi 4.
3. Opus stéréo (aiortc -> Chrome, -> stream-webrtc) : le déphasage I/Q tient-il, à quel débit minimal ?
4. Android : sortie stéréo réelle (même question que la V1 de l'application).

### Conception provisoire

- Station : démodulation OBLIGATOIRE (l'audio mono sert à tout le reste : enregistrement, SELCALL, waterfall audio,
  visiteurs, Android Auto) + I/Q en bande de base, calculés une fois pour tous les clients.
- Bascule AF / FI : capacité facultative du descripteur (modèle par modèle, Hamlib ne sait pas la faire) ; CI-V par le
  port B ou réglage manuel ; retour en AF garanti à l'arrêt.
- Flux : mono par défaut ; stéréo I/Q seulement pour un client qui active ST et que la station l'annonce
  (`hello.features`). Visiteurs et Android Auto en mono.
- Client : le module ST de la V1 accepte M/S ; l'I/Q y entre comme un moteur de plus.

### Journal

- 2026-11-03 : branche créée depuis `main` (étape 116).
- 2026-11-20 : branche abandonnée et supprimée, journal gardé ici.

## Relais de réveil Wake-on-LAN (2026-11-30)

Idée de l'utilisateur à l'étape 428 : un petit appareil toujours allumé sur le réseau local de la station (ESP32 ou
autre carte, ou un Pi déjà présent) reçoit un message direct de l'application et diffuse le paquet magique. Seul moyen
de rallumer la station éteinte depuis la 4G quand la box ne sait pas réveiller un appareil (un message vers un appareil
allumé traverse le VPN, une diffusion non).

- **Sécurité** : message signé (clé partagée, HMAC, anti-rejeu par horodatage et numéro), comme Breizh Audio Box ;
  le relais ne réveille que les MAC de la liste de la station ; aucun droit sur le poste.
- **Coûts** : micrologiciel et appairage (QR code du menu 8.6 ?), projet et dépôt à part ; dans l'application, un
  troisième chemin à côté de « par la station » et « par le téléphone ».
- **Alternative chez l'utilisateur** : la Freebox réveille déjà un périphérique (Freebox Connect, Freebox OS ; API
  `lan/wol` avec une autorisation donnée à la box, droits à vérifier).

## Rapport de dépannage depuis l'application Android (2026-12-02, mis de côté)

Idée de l'utilisateur : un menu de l'application qui lance le menu 6.3, ramène le rapport dans Téléchargements du
téléphone et ouvre l'analyseur dans le navigateur. Décision : **mis de côté**, on passe par la console web (son menu 6.3
a déjà « Télécharger le rapport » et le lien de l'analyseur).

- **Piste la plus simple si l'on y revient** : la console web s'ouvre directement sur un menu
  (`https://<station>:8444/#menu=6.3`, après la connexion), et l'application ou le widget ouvre ce lien. Aucune
  fabrication du rapport par l'application.
- **Écarté** : rapport fabriqué par la passerelle à la demande de l'application. Le rapport (station.toml, journaux,
  matériel) est réservé aux administrateurs avec sudo ; la passerelle (compte `trx`) relit moins le journal système ;
  un zip de plusieurs Mo ne passe pas par la liaison de l'application (messages de 64 ko), il faudrait un téléchargement
  authentifié de plus.

## Scope (waterfall) des Yaesu par le câble USB (2026-12-17)

Idée de l'utilisateur : afficher le vrai scope HF des Yaesu récents, comme celui des Icom (aujourd'hui, `spectrum/` ne
lit que le second port CI-V). Rien de codé ; la ligne « source du spectre indépendante du second port (Yaesu) » de
« En attente » est le sujet voisin.

- **Ce que disent les manuels Yaesu** (FT-710 CAT 2306-C, FTDX10 CAT 2308-F, dans `C:\dev\postes-docs`) : aucune
  donnée du scope par le CAT ; `SS` ne fait que RÉGLER l'affichage (vitesse, span 1 kHz à 1 MHz, mode 3DSS / W/F,
  niveau, couleur). Le FT-710 a un réglage `OPERATION SETTING > GENERAL > SCU-LAN10` (n° 26, OFF / ON) ; le manuel du
  FTDX10 n'en a pas.
- **Piste découverte** (article Passion Radio sur « 710 Console », logiciel Windows GRATUIT mais PROPRIÉTAIRE de
  M7XTD, https://710console.co.uk/) : le FT-710 contient, à côté du CP210x (CAT) et du codec audio, un **pont
  USB-SPI FTDI FT4222** par lequel sortent les données du scope interne (pilote FTDI D2XX), réglage SCU-LAN10 sur ON.
  C'est sans doute le chemin du boîtier SCU-LAN10, qui marche aussi avec le FTDX10 et les FTDX101 (micrologiciel
  minimal requis). Protocole NON documenté : il faudrait le relever nous-mêmes (capture USB sur notre propre poste),
  jamais décompiler ni reprendre 710 Console ; libft4222 existe pour Linux et ARM (à vérifier sur Debian et le Pi).
  Pas de Hamlib : source « scope Yaesu » à côté de `spectrum/`, déclarée par la fiche du poste (jamais de
  `if model ==`).
- **Repli** : sortie vidéo EXT-DISPLAY (DVI-D, 800×480) + carte de capture UVC = une image, pas des dB (décodage des
  couleurs possible en imposant palette et mode par `SS`) ; ou le module SDR, mais le FT-710 n'a qu'une prise
  d'antenne (séparateur avec protection du SDR en émission).
- **Enquête en cours** : programme en lecture seule pour le propriétaire du FTDX10 (Windows 10), hors du dépôt dans
  `C:\dev\ftdx10-scope-enquete` (zip, LISEZMOI, mail au tutoiement) : versions du micrologiciel, réglage SCU-LAN10,
  appareils USB apparus en rebranchant le câble (FTDI `VID_0403`, `PID_601C` = FT4222H), menu `EX0301nn` lu par le
  CAT, rapport zip. Jamais essayé face à un vrai FTDX10.
- **RÉSULTAT DE L'ENQUÊTE FTDX10 (2026-12-17) : NÉGATIF.** Micrologiciel MAIN V01-15, DISPLAY V01-06, puis V01-20,
  V01-01, V01-00 ; pas de réglage SCU-LAN10 dans OPERATION SETTING > GENERAL. Derrière le câble USB : un concentrateur
  interne Microchip USB2512 (`VID_0424&PID_2512`, DEUX ports descendants) qui porte le CP2105 (`VID_10C4&PID_EA70`,
  Enhanced + Standard) et le codec audio TI (`VID_08BB&PID_29C3`, son + HID). Les deux ports du concentrateur sont
  pris : **aucun FTDI, et pas de place pour un troisième appareil**. Le FTDX10 ne sort donc pas son scope par l'USB
  comme le FT-710. Reste à savoir par où le SCU-LAN10 lit le scope du FTDX10 (s'il le lit : manuel du SCU-LAN10 à
  vérifier ; seule autre voie, une commande CAT non documentée sur le port Enhanced, débit limité à 38400 bauds).
  La lecture CAT du programme a échoué (aucune réponse à `ID;`) par sa faute : RTS gardé bas, alors que le FTDX10
  attend le contrôle de flux RTS/CTS (`CAT RTS = ENABLE`, déjà noté dans `docs/postes/yaesu-ftdx10-ftdx101.md`).
- **Manuel du SCU-LAN10, lu par l'utilisateur (2026-12-17)** : pour le FTDX10, le boîtier exige le câble de la prise
  ACC, qui fournit un SIGNAL ANALOGIQUE du scope. Confirmé : le waterfall du FTDX10 ne passe PAS par l'USB. Piste à
  creuser : ce signal de la prise ACC (nature, largeur de bande, niveau, brochage, d'après le manuel du FTDX10) pourrait
  être numérisé par la station (carte son ou SDR) pour recalculer un vrai spectre, sans dépendre d'un protocole fermé.
- **DÉCISION DE L'UTILISATEUR (2026-12-17)** : FTDX10 MIS DE CÔTÉ (pas d'étude de la prise ACC) ; le sujet se
  concentre sur le **FT-710**, dont le waterfall sort par le câble USB.
- **Programme d'enquête FT-710 PRÊT (2026-12-17)**, hors du dépôt dans `C:\dev\ft710-scope-enquete` (zip, LISEZMOI au
  tutoiement) : même principe que celui du FTDX10, ID attendu `ID0800;`, SCU-LAN10 lu par `EX030126;`, appareils FTDI
  DU POSTE comptés avec SCU-LAN10 sur OFF puis sur ON (second débranchement si besoin), RTS bas puis haut sur le seul
  port Enhanced. Essayé à blanc sur la tour radio ; jamais face à un vrai FT-710.
- **ÉTAT DE L'ART SUR GITHUB (relevé du 2026-12-17)** : le flux est DÉJÀ décodé et validé sur de vrais FT-710.
  - `ratmandu/YaesuWFTesting` (MIT, 2024) : premier relevé ; `Reid-n0rc/n1mm-scope-bridge` (GPL-3.0) :
    `docs/protocol-yaesu-ft4222.md`, VALIDÉ sur un FT-710 le 2026-10-02 ; `kd9taw/Nexus` (GPL-3.0,
    `crates/tempo-audio/src/yaesu_wf.rs`, mesures d'ON8ST) ; `mm5agm/Yaesu_Web_Control` (GPL-3.0,
    `docs/design/ft710-native-scope.md`, mesures d'ut9fj) ; wfview (`wf-group/wfview`, GPL-3.0,
    `src/ft4222handler.cpp`, `rigs/FT-710.rig`) et sa variante web `adecarolis/wfweb` ; POTACAT ; Rig-Control-Web.
  - **Faits** : FT4222H `0403:601C`, ouvert en D2XX par la description `"FT4222 A"` ; n'apparaît qu'avec SCU-LAN10
    sur ON (`EX0301261;`) APRÈS extinction du poste ET rebranchement du câble ; même concentrateur interne que le
    CP2105 et le codec ; la PREMIÈRE ouverture peut bloquer plusieurs minutes (délai obligatoire). Le PC est MAÎTRE SPI
    (le FT-710 est esclave, la cadence suit notre horloge : 84 trames/s à 48 MHz / 16, CPOL haut, CPHA arrière ;
    11,2 trames/s à 24 MHz / 64, CPHA avant, réglage de wfview). Trame de 4096 octets terminée par `FF 01 EE 01` x 4 ;
    lecture sans alignement, trame retrouvée par cette fin. Octets 0-849 = ligne du waterfall (850 cases, octet
    INVERSÉ : plus petit = plus fort ; 850-851 toujours nuls, à exclure sinon fausse porteuse) ; 852 = récepteur 2
    (FTDX101) ; 1704 FFT audio (192) ; 1896 oscilloscope audio (400, 128 = zéro) ; bloc d'état vers 2900 (renseigné
    selon n1mm-scope-bridge, nul selon Yaesu_Web_Control : à trancher). Pas de fréquence fiable dans la trame : span par
    `SS05;`, mode par `SS06;`, centre = VFO A en mode CENTER seulement ; ligne 1,0695 fois plus large que le span ;
    SCOPE CTR (`EX040202`) sur FILTER décale le centre (~1,5 kHz en BLU) ; en FIX, la fenêtre part du bord de bande.
  - **Licences** : D2XX et LibFT4222 sont FERMÉS (gratuits) : les projets GPL ne les livrent pas, ils les détectent et
    expliquent le téléchargement ; Nexus vise une version sans bibliothèque FTDI (libusb directement). Même question
    pour nous (AGPL) ; libft4222 existe pour Linux x86-64 et ARM.
  - **FTDX10 / FTDX101** : MÊME format de trame, mais par la prise ACC (le poste est maître SPI à 2 MHz, mode 1,
    broches 4-5-6, poignée de main `alive\0` à 115200 bauds sur les broches 11-12, 13,8 V sur la broche 8 avec fusible
    non réarmable) : `SLTPLAN/FTDX10_WF` (MIT). Le SCU-LAN10 lui-même est décrit dans
    `CarrierWaveApp/sculan10-protocol` (MIT) et `martinbradford/RemoteShareManaged` (MIT).
- **Programme d'enquête FT-710 v2 (2026-12-17)** : en plus de l'identification, lit le flux 10 s (processus à part
  arrêté au bout de 90 s si l'ouverture bloque), essaie les deux réglages SPI publiés, vérifie la fin de trame, la
  cadence, les octets 850-851 et le bloc d'état, fait une image `waterfall.png` et compare la case la plus forte au
  centre (poste accordé sur une porteuse, mode CENTER) ; D2XX et LibFT4222 facultatifs, téléchargés par l'opérateur.
- **Suite** : piste FT4222 à vérifier sur un FT-710 (un tel poste à emprunter) ; pour le FTDX10, ne reste que la
  sortie vidéo DVI ou le SDR.
