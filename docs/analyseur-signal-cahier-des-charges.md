# Diffusion avec analyse du signal (« SpectrumAnalyser ») : cahier des charges (v1)

- v1 : 2026-12-13 (étape 500), demande et décisions de l'utilisateur du même jour, après deux tours d'avis. Aucun code.
- v2 : 2026-12-13 (étape 501), réponses de l'utilisateur aux questions 1 à 3 du § 20 : nom affiché retenu, EXCLUSIVITÉ
  du SDR par un arbitre qui sait qui l'utilise (§ 6), sauvegarde avec durée et export / rechargement des captures
  (§ 13.5).
- Lot AN1 découpé en AN1a (station : arbitre du SDR, diffusion depuis le SDR, commandes, protocole) FAIT à l'étape
  506 (station 0.371.0, `gateway/sdr_owner.py`, `docs/protocole.md` § 20.1) et AN1b (page et application) FAIT à l'étape 507 (station 0.372.0, application 0.117.0).
  Vérification que le SDR n'est pas pris par un autre programme : FAITE à l'étape 508 (station 0.373.0 : en veille,
  toutes les 5 min, sans ouvrir le SDR ; alerte téléphone ORT-6009 par la passerelle, une par épisode).
- Lot AN2 découpé en AN2a (sdr-core 1.1 : `ant`, `meas`, repères ; moteur `trxstation/sdr/calib.py` et action
  `calibrate` du module) FAIT à l'étape 509 (station 0.374.0, essayé sur le vrai RSP2pro de minix-bzh) et AN2b
  (assistant, prise « étalonnage » de l'arbitre, guide, essai avec émission) FAIT à l'étape 510 (station 0.375.0) :
  l'assistant est dans la PAGE (rubrique SDR), pas dans TRX Console (décision de l'utilisateur du 2026-12-14 : la
  console n'a aucun lien avec la passerelle ; la page est là où l'opérateur émet). Premier essai du 2026-12-15 (27,430 MHz,
  25 W) : ppm -0,168, délais 5,9 / 56,1 ms, mais porteuse lancée APRÈS le début de l'épreuve « niveaux » (3 crans sans
  elle) et « plancher » faux (bruit de l'émetteur à 5 kHz, pas la limite du SDR). Corrigé au lot AN2c (étape 511,
  0.376.0) : épreuve « noise » sans émission (plancher), épreuves refusées sans émission (`sdr_calib_no_tx`, lu sur le
  PTT), `carrier_ok` par cran, `tx_dropped`, isolement extrapolé par le gain réel (sdr-core 1.2), bruit de l'émetteur
  donné à part ; reste un essai propre. Second essai réel (2026-12-15, 0.376.0) VALIDÉ sauf le délai de gain (crans fixes
  saturés tous les deux à 25 W) : crans choisis d'après les niveaux mesurés à l'étape 513.
- Lot AN3 découpé en AN3a (étape 513, station 0.377.0 : sdr-core 1.3 avec l'IQ du canal, moteur d'analyse X
  `trxstation/sdr/analyse.py`, gabarits relevés dans les textes `trxstation/sdr/gabarits/`, contrôle de validité ;
  essayé sur le vrai RSP2pro, § 22), AN3b (commandes `analyse_*`, `[analyse]`, processus d'analyse branché au module,
  flux de données vers le VPS, § 15) et AN3c (page dédiée `/analyse/<station>`, dépôt du VPS).
- Essai AN0 FAIT sur minix-bzh le 2026-12-13 (étape 504) : résultats et conséquences au § 21.
- v2.2 : 2026-12-13 (étape 503), demande de l'utilisateur sur les maquettes : analyse spectrale AUDIO obligatoire en
  sous-mode Y et comparaison aux gabarits de référence (IARU et autres), RF ET audio (§ 10.4, § 13.3) ; maquettes
  sur claude.ai (privées).
- v2.1 : 2026-12-13 (étape 502), réponses aux questions 4 à 7 du § 20 : adresse `/analyse/<station>`, Pi en
  mémoire seulement, gabarits IARU / ITU-R SM.1541, pas de lien pour les visiteurs. TOUTES les questions sont tranchées.
- Nom de code : **SpectrumAnalyser**. Texte montré (décidé le 2026-12-13) : FR « Diffusion avec analyse du signal » ;
  proposés : EN « Live signal analysis », DE « Signalanalyse mit Live-Übertragung », ES « Difusión con análisis de
  señal ».
  Identifiant technique proposé : `analyse` (commandes `analyse_*`, `[analyse]`, `hello.features`).

## 1. Objet

Un NOUVEAU mode de diffusion en direct, À CÔTÉ de la diffusion actuelle (`docs/diffusion-cahier-des-charges.md`), qu'il
ne remplace pas :

- la source de réception est le **SDR** de la station, pas le TRX ;
- le PC de la station **démodule** le signal pour la diffusion (même chaîne Icecast / VPS que la diffusion actuelle) ET
  fait **plusieurs analyses du signal HF** pour détecter les défauts de modulation (surmodulation, splatter…) ;
- les auditeurs, et l'opérateur lui-même, voient le résultat sur une **page dédiée**, construite pour cette fonction,
  qui joue le son démodulé ET affiche les analyses ; elle se partage comme la diffusion (privée avec mot de passe, ou
  publique).

Deux modes d'analyse, **choisis par l'opérateur, jamais les deux à la fois** :

| Mode | Ce qui est analysé | Usage |
| --- | --- | --- |
| **A « Mon émission »** | l'émission du TRX de la station, captée par le SDR | régler son micro, sa compression, son ALC ; vérifier qu'on ne déborde pas |
| **B « Station reçue »** | le signal d'une autre station reçu par le SDR | rendre compte à un correspondant de la qualité de sa modulation |

Deux sous-modes de traitement, au choix de l'opérateur :

| Sous-mode | Principe |
| --- | --- |
| **X « Au fil de l'eau »** | analyse pseudo-directe, à la cadence que permet le processeur ; limites affichées |
| **Y « Capture »** | enregistrement de 60 s au plus, puis traitement complet (barre de progression), puis navigation : réécoute, zoom, marqueurs, boucle |

## 2. Décisions de l'utilisateur (2026-12-13)

1. **Modes A et B tous les deux**, l'opérateur choisit l'un OU l'autre. Les limites de chaque mode sont affichées ; une
   mesure est marquée ou interrompue dès qu'une aberration est détectée dans le signal reçu par le SDR (§ 11).
2. **Exception assumée** : ce mode diffuse le son du SDR (contraire au § 1.4 de la diffusion) et, en mode A, l'émission
   de l'opérateur (contraire au § 1.2) et une analyse PENDANT l'émission (contraire aux § 13.1 / 13.3 du cahier du SDR,
   qui coupent le SDR pendant toute émission). Ces règles restent vraies pour la diffusion actuelle et pour l'écoute
   du SDR ; elles ne sont levées QUE dans ce mode (§ 3).
3. **Protection de l'entrée du SDR : responsabilité de l'opérateur** (déjà le principe du cahier du SDR, § 1). Montages
   préconisés :
   - SDR à DEUX entrées (SDRplay RSP2pro, Antenna A / Antenna B) : réception sur A ; **charge 50 Ω sur B** ; pendant
     l'émission, bascule sur B : l'isolement entre les entrées (plus de 40 dB relevés par l'utilisateur) atténue
     l'émission de la station ; en plus, changement du gain RF pendant l'émission ;
   - réception par la **dérivation d'antenne de réception** du poste (fonctionne aujourd'hui avec les 100 W de
     l'IC-7300) ;
   - SDR à UNE entrée : **coupleur RF** (prélèvement) d'atténuation connue.
   Un **étalonnage** est fait à l'installation du SDR sur la station, pour chaque montage (§ 17).
4. **Temporisations TX / RX plutôt que protection logicielle** : le début de l'analyse est DÉCALÉ après la bascule
   d'antenne, puis une PAUSE laisse la chaîne de réception appliquer le changement de gain ; même chose au retour en
   réception. L'opérateur sait qu'il doit patienter à chaque passage TX / RX. Les délais sont mesurés par l'étalonnage
   (§ 8.2, § 17).
5. **Rien n'est bloqué** : ni l'usage du mode, ni les fréquences choisies. L'opérateur est responsable de ce qu'il
   diffuse (même esprit que la diffusion, § 1.1 et § 12.1 de son cahier). Avertissement à confirmer au premier
   lancement, journalisé.
6. **Accès** : comme la diffusion actuelle, **privé** (identifiant + mot de passe) ou **public** (sans mot de passe).
7. **Lancement** depuis l'**application Android** et la **page web** de la station, seulement s'il n'y a pas déjà une
   diffusion en cours et si le SDR est libre (§ 6).
8. **Affichage** : PAS dans la page de pilotage ni dans l'application ; une **page dédiée**, construite pour cette
   fonction, partageable (§ 14).
9. **Sous-modes X et Y** (§ 12, § 13) ; en Y, 60 s au plus, traitement « puissant » avec barre de progression, puis
   réécoute, zoom à plusieurs niveaux, marqueurs, écoute en boucle, forme des signaux de distorsion.
10. **Où se font les calculs** : les calculs lourds sur le **PC de la station** ; l'affichage, le zoom, les marqueurs
    et la réécoute dans le **navigateur de l'auditeur**. Aucun calculateur déporté.

## 3. Révisions des autres cahiers (à reporter dans chacun au lot concerné)

| Cahier | Règle actuelle | Dans ce mode seulement |
| --- | --- | --- |
| Diffusion § 1.4 | source = son du TRX seulement | source = son démodulé du SDR |
| Diffusion § 1.2 | voix émise diffusée seulement sur option, désactivée par défaut | en mode A, l'émission captée par le SDR EST le sujet : elle est diffusée et analysée ; l'avertissement du premier lancement le dit |
| Diffusion § 12.1 | `outside_bands` : silence hors des bandes autorisées si non coché | ne s'applique pas (décision 5) |
| SDR § 1 | jamais d'IQ brut vers les clients | en Y, un IQ ÉTROIT et DÉCIMÉ (≈ 48 kHz) de la capture part vers le VPS pour la navigation (§ 13.4) ; jamais l'IQ large bande |
| SDR § 13.1 / 13.3 | son du SDR coupé pendant toute émission | en mode A : analyse ET diffusion pendant l'émission, après les temporisations (§ 8.2) ; en mode B : la règle reste (une émission de la station pendant une analyse B est une transition, § 11) |

Inchangé : le principe « le traitement lourd reste sur la station » (SDR § 1) ; le module SDR n'écrit jamais au poste
(SDR § 2.2) ; la diffusion n'a aucun droit sur le poste (diffusion § 3).

## 4. Sécurité (bloquant)

- **Ce mode n'émet jamais.** En mode A, il OBSERVE une émission faite par le chemin normal (toggle, CW, SELCALL,
  émission locale). Aucune commande d'analyse ne prend le PTT, ne l'allonge ni ne le relance.
- **La passerelle ne retarde jamais « T 1 » ni « T 0 » pour le SDR** : la séquence de bascule (§ 8.2) est déclenchée
  par l'état PTT PUBLIÉ par la passerelle (bus d'état), le module réagit de son côté. Une panne, un gel ou une lenteur
  du module SDR ou de l'analyse n'a aucun effet sur l'émission, le TOT, les battements ni les coupures.
- Le module SDR n'écrit jamais au poste ; « suivre le TRX » LIT fréquence et mode sur le bus d'état publié par la
  passerelle, jamais par une seconde connexion à rigctld.
- La protection matérielle de l'entrée est celle de l'opérateur (décision 3). La documentation dit franchement ce que
  la station NE garantit PAS : une émission locale n'est connue qu'après coup ; pendant les premières centaines de
  millisecondes, l'entrée du SDR reçoit l'émission avec le réglage de réception. Le changement de gain règle la PLAGE
  DE MESURE, il ne protège pas.
- L'étalonnage (§ 17) a besoin d'émissions : elles sont faites PAR L'OPÉRATEUR, par une prise d'émission normale
  (mêmes refus, battements, TOT), sur charge fictive, à la puissance qu'il choisit ; l'assistant mesure et guide, il
  ne déclenche rien.
- Lancement et réglages : **opérateurs** seulement (jamais les visiteurs : commandes hors de leur liste blanche), page
  et application sur téléphone / tablette ; pas Android Auto ni le mode conduite.
- La page dédiée (VPS) n'a **aucun canal de retour** vers la station : on n'y commande rien (même règle que la
  diffusion, § 3 de son cahier). Tout ce que renvoie le VPS est une donnée non fiable.

## 5. Architecture

```
SDR ──USB── sdr-core (C, liquid-dsp) ── IQ décimé ──┬── démodulation ── PCM 48 kHz ── module « diffusion » ── Icecast (VPS)
                                                    │
                                                    └── sdr-analyse (processus, priorité basse) ── résultats ── module « diffusion »
                                                                                                                 └── flux de données (VPS)
passerelle ── état PTT, fréquence / mode (bus d'état) ──► module « sdr »            page dédiée (VPS) ◄── son + données
passerelle ── voix du micro du client (mode A, référence) ──► sdr-analyse
```

- **Module `sdr`** (existant) : acquisition, réglages du SDR, démodulation (`sdr-core` en C, § 16.1 du cahier du SDR).
- **`sdr-analyse`** : NOUVEAU processus enfant du module `sdr`, Python + numpy (déjà dépendance de la station), priorité
  la plus basse ; reçoit un IQ déjà décimé par `sdr-core` autour du signal (§ 10.1), jamais l'IQ large bande. Un
  passage en C ne se fera que si les mesures du lot AN0 l'exigent.
- **Module `diffusion`** (existant) : gagne une SOURCE « SDR » pour le son, et un **flux de données** vers le VPS (§ 15).
  Une seule diffusion à la fois (montage Icecast unique : « Mountpoint in use » de toute façon).
- **VPS** (dépôt privé `openRemoteTRX-vps`) : page dédiée et réception du flux de données ; le contrat est PUBLIC, dans
  ce dépôt (`docs/protocole-diffusion.md`, § 15), pour qu'un autre utilisateur monte son propre serveur.

## 6. Prise du SDR et conditions de lancement

- **Arbitre du SDR** (nouveau, dans le module `sdr`) [D 2026-12-13] : il SAIT À TOUT INSTANT QUI UTILISE LE SDR et
  pourquoi : clients qui l'écoutent ou le règlent (pseudo, page ou application), scan, plus tard SQLvox, et l'analyse.
  L'état (libre / utilisé, par qui, pour quoi, depuis quand) est publié aux opérateurs (page, application,
  trx-monitor, TRX Console).
- **Le SDR est libre** quand personne ne l'utilise. Le lancement est refusé sinon, avec QUI l'utilise
  (`analyse_sdr_busy`, « SDR utilisé par <pseudo> : écoute »), ou s'il est absent, mis hors service, suspendu par la
  passerelle (charge), ou si une diffusion est déjà en cours.
- **L'analyse prend l'EXCLUSIVITÉ du SDR** [D 2026-12-13] : pendant toute sa durée, aucun autre usage n'est accepté
  (écoute, waterfall, réglage, scan), refus `sdr_busy` avec la cause « SDR utilisé par l'analyse du signal (<pseudo>) »
  (4 langues). La prise est rendue à l'arrêt de l'analyse, quelle qu'en soit la cause (arrêt, fin de durée, panne,
  surcharge, redémarrage) ; un module relancé repart SANS prise (rien ne reprend seul).
- Refus proposés (4 langues, `refus.<code>`) : `analyse_off` (fonction hors service), `analyse_diffusion` (diffusion
  déjà en cours), `analyse_sdr_busy`, `analyse_sdr_absent`, `analyse_overload`, `analyse_not_calibrated` (mode A sans
  étalonnage du montage choisi), `analyse_visitor`.
- Fonction **hors service par défaut** (interrupteur de la console, comme la diffusion) ; elle exige les modules `sdr`
  et `diffusion` en service et un serveur de diffusion réglé.

## 7. Réglages de réception

Deux façons, au choix de l'opérateur au lancement :

- **Suivre le TRX** : fréquence et mode du poste lus sur le bus d'état ; le SDR suit chaque changement (avec la
  correction de fréquence de l'étalonnage, § 17).
- **Libre** : fréquence, mode de démodulation (USB, LSB, AM, FM, CW…), entrée d'antenne, atténuation / état du LNA,
  filtres de bande ou de rejet disponibles (RSP2pro : réjection AM / FM, Hi-Z), largeur d'analyse.

Les réglages proposés viennent de la **fiche du SDR** (cahier du SDR § 3), jamais d'un `if modèle` : un SDR sans
deuxième entrée n'affiche pas la bascule, un SDR sans filtre n'affiche pas de filtre. CAG du SDR **coupée** pendant
une analyse (une CAG fausse l'enveloppe) : gain fixe, choisi par l'opérateur ou par l'étalonnage.

## 8. Mode A « Mon émission »

### 8.1 Réception

Montage déclaré au lancement parmi ceux étalonnés (§ 17) : « bascule sur l'entrée B chargée », « dérivation de
réception du poste », « coupleur ». Le niveau de l'émission captée est rapporté à la crête (dBc) : aucune mesure
absolue de puissance n'est nécessaire.

### 8.2 Séquence TX / RX (décision 4)

| Événement (état PTT publié) | Action du module | Analyse |
| --- | --- | --- |
| Passage en émission | bascule d'entrée (si montage « bascule ») puis gain d'émission | SUSPENDUE pendant `délai_bascule + délai_gain` (étalonnage) |
| Délais écoulés, saturation absente | — | analyse et diffusion de l'émission |
| Retour en réception | gain de réception puis entrée A | SUSPENDUE pendant les délais de retour |
| Délais écoulés | — | analyse en attente de la prochaine émission ; le son de réception reprend |

- Émission locale (micro du poste) : même séquence, depuis le moment où la passerelle la PUBLIE (retard de relevé
  compris) ; l'opérateur le sait.
- La zone de transition est marquée dans les résultats (grisée) et n'entre dans aucune mesure.
- Une émission plus courte que les délais n'est pas analysée (« trop courte », affiché).

### 8.3 Référence : la voix envoyée au poste

- La passerelle fournit à `sdr-analyse` le son RÉELLEMENT envoyé au poste (après la porte audio et les traitements de
  la station), par une liaison locale authentifiée comme celle du son du SDR. Seulement en mode A, seulement pendant
  l'analyse.
- Alignement référence / RF démodulée par **corrélation croisée** (retard de la chaîne mesuré, typiquement quelques
  dizaines de ms ; recherche bornée, confiance affichée).
- Émission au micro du poste, CW, ou SELCALL : pas de référence ; le transfert XY et la comparaison des spectres audio
  sont « indisponibles », le reste est fait.

## 9. Mode B « Station reçue »

Limites affichées en permanence sur la page :

- **Pas de transfert XY** (le son d'origine n'existe pas à la station) ; la comparaison audio se limite au son démodulé.
- **QSB, bruit, QRM** faussent gabarit et enveloppe : rapport signal / bruit mesuré, sous un seuil la mesure est
  « non significative » ; le gabarit est donné au-dessus du bruit seulement (plancher affiché).
- Ce qui est mesuré est le signal **à la réception**, propagation comprise : la page le dit (« mesure à la réception,
  pas à l'antenne de la station émettrice »).
- Si la station émet pendant une analyse B : transition (§ 11), analyse suspendue, règle habituelle du SDR (son coupé).

## 10. Analyses

### 10.1 Chaîne commune

`sdr-core` décime autour du signal : **largeur d'analyse** par défaut ±12 kHz autour de la fréquence porteuse (le
canal + deux canaux adjacents de chaque côté en BLU), IQ ≈ 48 kHz complexe ; plus large si l'opérateur le demande
(le coût suit). Correction de fréquence de l'étalonnage. Le son diffusé est démodulé du MÊME flux.

### 10.2 Liste

| Analyse | Mode | X | Y | Ce qui est montré |
| --- | --- | --- | --- | --- |
| **Spectre RF** | A, B | oui | oui | spectre instantané, moyen et crête maintenue, en dBc, gabarit superposé |
| **Waterfall** | A, B | oui | oui | waterfall de la largeur d'analyse ; en Y, sur toute la capture, axe de temps commun |
| **Enveloppe RF** | A, B | oui (réduite) | oui | amplitude de l'enveloppe dans le temps, PEP, moyenne, écrêtage (plateaux), surmodulation AM (passage à zéro) |
| **Transfert XY** | A seulement | oui (réduit) | oui | trapèze / nuage enveloppe RF en fonction de l'enveloppe de la référence : linéarité, compression, écrêtage, ALC |
| **Gabarit et splatter** | A, B | oui | oui | puissance dans les canaux adjacents (ACPR, dBc), largeur occupée à 99 %, dépassements du gabarit choisi, horodatés |
| **Indicateurs de modulation** | A, B | oui | oui | facteur de crête, rapport PEP / moyenne, taux de compression estimé, porteuse résiduelle, bande latérale opposée (BLU), profondeur de modulation (AM), excursion (FM), dérive de fréquence |
| **Spectre audio de la voix** | A, B | oui | oui (OBLIGATOIRE, capture entière ET passage A–B) | spectre du son démodulé (et de la référence en A, superposé) ; coupures basse et haute, largeur audio, pré-accentuation ; comparaison au gabarit AUDIO choisi (§ 10.4), zones hors gabarit surlignées |
| **Anomalies de la chaîne audio** | A, B | partiel | oui | ronflette 50 / 100 Hz et harmoniques, composante continue, écrêtage audio, sur-compression (pompage), bruit de fond entre les mots, larsen ou retour HF, hachage (porte de bruit, VOX), distorsion harmonique ; en A, comparaison référence / démodulé : ce qui est ajouté par la chaîne d'émission |

### 10.3 Essai deux tons (mode A, facultatif)

La voix ne donne qu'une mesure STATISTIQUE du splatter. Pour une mesure propre de l'intermodulation (IMD3, IMD5),
l'opérateur peut émettre deux tons (son généré par le CLIENT et envoyé par le chemin normal du micro, prise
d'émission normale, sur charge fictive) ; l'analyse reconnaît les deux tons et donne IMD3 / IMD5 en dBc. Lot à part
(AN5).

### 10.4 Gabarits

Gabarits configurables (relatifs à la PEP, en dBc en fonction de l'écart en kHz), fichiers de DONNÉES dans le dépôt
(fournis par défaut [D 2026-12-13] : IARU et ITU-R SM.1541 pour la BLU, l'AM et la FM ; sources exactes citées dans
chaque fichier) ; l'opérateur en choisit un. La page dit « dans le gabarit
choisi » ou « hors gabarit », JAMAIS « conforme à la réglementation ».

[D 2026-12-13, étape 503] **Comparaison aux gabarits de référence**, RF ET audio :

- **Gabarits RF** (spectre de la crête maintenue, dBc / kHz) : IARU (plan de bandes de la Région 1, BLU 2,7 kHz), UIT-R
  SM.1541 (domaine hors bande), et un gabarit **personnalisé** de l'opérateur (fichier de la station) ; d'autres
  s'ajoutent comme fichiers de données.
- **Gabarits audio** (spectre de la voix démodulée, dB / Hz) : bande audio BLU de référence (300 à 2 700 Hz par
  défaut, d'après la largeur de 2,7 kHz du plan IARU), AM et FM ; mêmes règles (données, sources citées, personnalisé
  possible).
- En sous-mode Y, sur la capture entière OU sur le passage A–B choisi : un gabarit affiché sur le graphique, et un
  TABLEAU qui compare le signal à TOUS les gabarits disponibles à la fois (marge minimale en dB, plages de dépassement,
  « dans le gabarit » / « hors gabarit »).
- Sous le plancher de mesure (étalonnage, § 17) ou du bruit (mode B), la comparaison n'est pas faite : « non
  mesurable ».
- Les valeurs exactes de chaque gabarit sont relevées dans les textes de référence au lot AN3, avec la source dans
  chaque fichier ; aucune valeur inventée. FAIT à l'étape 513 : § 22.

## 11. Contrôle de validité : aberrations

Chaque cas donne un code ORT (catalogue, 4 langues) et un état visible sur la page. « Marqué » = la mesure continue,
la période est signalée et exclue des chiffres ; « interrompu » = l'analyse s'arrête avec sa cause (la diffusion du
son continue).

| Cas | Détection | Effet |
| --- | --- | --- |
| Saturation de l'entrée du SDR | signal de saturation de l'API du fabricant (SDRplay : changement d'état « overload ») ; échantillons au plafond du convertisseur | marqué ; interrompu si elle dure plus de N s (proposé 3 s) : « réduire le gain ou revoir le montage » |
| Produits créés par le SDR lui-même | contrôle par cran d'atténuation : au début de chaque capture Y, et toutes les N s en X, +6 dB d'atténuation pendant un court instant ; si les produits hors bande baissent de plus que l'atténuation ajoutée, ils viennent du SDR | mesures de splatter marquées « non fiables » |
| Signal trop faible | rapport signal / bruit sous le seuil | « non significatif » |
| Pas de signal | rien au-dessus du bruit dans le canal | attente, rien n'est calculé |
| Transition TX / RX | état PTT publié, délais de l'étalonnage | période grisée |
| Échantillons perdus | compteur de trous de `sdr-core` | période marquée ; interrompu si répété |
| Référence absente ou désalignée (A) | corrélation croisée sous un seuil de confiance | XY et comparaison audio « indisponibles » |
| Fréquence changée pendant une capture | état du TRX (suivre) ou réglage (libre) | capture Y coupée à cet instant |
| Charge trop forte | consignes de la passerelle (§ 16) | X ralenti puis analyse suspendue ; le son passe d'abord |
| Montage non étalonné / étalonnage périmé (SDR changé) | numéro de série et montage | mode A refusé |

## 12. Sous-mode X « Au fil de l'eau »

- Calcul en continu sur des blocs courts ; envoi au VPS à cadence réduite (proposé : spectre et indicateurs 4 fois par
  seconde, une ligne de waterfall 8 fois par seconde, enveloppe et XY en aperçu une fois par seconde).
- Les cadences baissent seules quand la station se bride (§ 16) ; la page affiche « analyse ralentie » ou « analyse
  suspendue », avec la cause.
- Les événements détectés (dépassement de gabarit, écrêtage, saturation…) s'affichent dans un fil horodaté.

## 13. Sous-mode Y « Capture »

### 13.1 Déclenchement

- Bouton « Capturer » (page / application de la station) ; en mode A, option « au début de la prochaine émission »
  (déclenchée par l'état PTT publié, après les délais) ; fin à 60 s, au bouton « Arrêter », ou en mode A au retour en
  réception (option).
- 60 s au PLUS (décision 9) ; l'IQ décimé est gardé en mémoire (≈ 11,5 Mo pour 60 s à 48 kHz en entiers 16 bits) et
  sur disque dans `state_dir`. **Raspberry Pi** [D 2026-12-13] : capture en MÉMOIRE SEULEMENT, jamais écrite sur la
  carte SD ; les sous-modes X et Y restent permis (la passerelle bride selon la charge) ; « Sauvegarder » garde la
  capture en mémoire jusqu'au redémarrage du Pi (dit à l'opérateur), l'export `.orxa` est le moyen de la conserver.

### 13.2 Traitement

- Tous les calculs du § 10.2 sur la capture entière, à pleine résolution, en plusieurs passes ; contrôle de validité
  (§ 11) ; liste d'événements horodatés avec gravité.
- **Barre de progression** (pourcentage, étape en cours) sur la page de la station ET la page dédiée.
- Un seul traitement à la fois ; une nouvelle capture attend la fin du traitement (ou l'annule, sur demande).

### 13.3 Navigation (dans le navigateur)

- **Vue d'ensemble** de la capture : enveloppe, waterfall, bande des événements (couleur par gravité) sur un axe de
  temps commun.
- **Zoom à plusieurs niveaux** (de la capture entière à quelques millisecondes) : aperçus pré-calculés par la station
  (pyramide min / max de l'enveloppe, tuiles de spectrogramme), puis, au zoom fin, recalcul local depuis l'IQ.
- **Marqueurs** posés par l'auditeur, **écoute en boucle** entre deux marqueurs, lecture à partir d'un point, lecture
  ralentie.
- **Analyse spectrale audio** de la capture entière ou du passage A–B, avec gabarit audio, et **comparaison aux
  gabarits de référence** RF et audio (§ 10.4), recalculées quand on change de passage.
- **Forme des signaux de distorsion** : enveloppe et forme d'onde au zoom fin, XY du passage choisi (A), spectre du
  passage, différence référence / démodulé (A).
- Clic sur un événement = saut et zoom sur le passage.
- Marqueurs et zooms sont LOCAUX à chaque auditeur (aucun retour vers la station ni le VPS) ; « copier un lien vers ce
  passage » (position dans l'adresse) proposé.

### 13.4 Données envoyées au VPS

Le paquet d'une capture : IQ décimé (int16), son de référence (mode A), aperçus (pyramide, tuiles), résultats et
événements (JSON), paramètres (fréquence, mode, montage, étalonnage, version). Taille visée : 15 à 25 Mo pour 60 s.
Envoyé par morceaux avec progression ; la page propose la capture dès qu'elle est complète.

### 13.5 Sauvegarde, export et rechargement [D 2026-12-13]

- **Sans sauvegarde**, seule la DERNIÈRE capture est gardée (sur la station et sur le VPS) ; la suivante la remplace.
- **Bouton « Sauvegarder »** (page et application de la station) après une capture, avec une **durée** au choix :
  1 jour, 7 jours, 30 jours ou « sans limite ». Liste des captures sauvegardées (date, fréquence, mode A / B, durée,
  taille, échéance) : rouvrir, changer la durée, effacer. Plafond d'espace disque réglable (`[analyse]`) : au-delà, la
  sauvegarde est refusée avec la cause, rien n'est effacé d'office.
- **Sur le VPS** : les captures partagées sont effacées à la fin de la diffusion, SAUF les captures sauvegardées, qui
  y restent jusqu'à leur échéance (proposées sur la page dédiée tant qu'elles existent).
- **Export « tout en un »** : un fichier unique (zip, extension proposée `.orxa`) avec IQ décimé, référence micro
  (mode A), aperçus, résultats, événements, réglages, étalonnage utilisé, version de la station et un manifeste
  (format FIGÉ et documenté, versionné : un ajout s'y écrit, rien ne se renomme). Téléchargé depuis la page de la
  station ET la page dédiée.
- **Rechargement** :
  - dans la **page dédiée**, par glisser-déposer ou « Ouvrir un fichier » : tout se rejoue DANS LE NAVIGATEUR, sans
    station, sans VPS, sans connexion (navigation complète du § 13.3) ; on peut l'envoyer à un correspondant ou le
    joindre à un ticket ;
  - dans la **station**, pour REFAIRE le traitement (nouvelle version des analyses, autre gabarit) : le résultat est
    une nouvelle capture, l'original n'est pas modifié.
- Contenu : ni adresse IP, ni nom de machine, ni numéro de série (même masquage que le rapport de dépannage) ; le
  pseudo et l'indicatif seulement si l'opérateur les diffuse (métadonnées de la diffusion).
- Un fichier rechargé est une DONNÉE NON FIABLE : manifeste et tailles vérifiés, refus clair si le format est inconnu
  ou trop récent.

## 14. Page dédiée

- Sur le VPS, à côté de la page des auditeurs de la diffusion (`/ecoute/<station>`) : adresse `/analyse/<station>`
  [D 2026-12-13] ; même accès que la diffusion (privé / public, décision 6), même identifiant d'auditeur.
- Contenu : lecteur du son démodulé, en-tête (mode A / B, sous-mode X / Y, fréquence, mode, état « réception » /
  « émission » / « transition », limites du mode), panneaux d'analyse (§ 10.2) repliables, fil d'événements, en Y la
  navigation (§ 13.3) et la liste des captures disponibles.
- Bureau ET téléphone (panneaux empilés) ; thème clair et sombre ; 4 langues (comme la page des auditeurs).
- L'opérateur ouvre la même page (lien depuis la page de la station et l'application) ; les VISITEURS de la station
  ne voient PAS ce lien, même quand l'accès est public [D 2026-12-13] ; les COMMANDES (lancer,
  arrêter, capturer, mode, réglages) restent dans la page et l'application de la station.
- Rendu par canvas / WebGL ; démodulation locale de l'IQ pour la réécoute en Y (Web Audio). Aucune bibliothèque
  externe chargée depuis un autre site.

## 15. Protocole station → VPS

- Extension de `docs/protocole-diffusion.md` : connexion SORTANTE seulement, corps signés HMAC-SHA256 par la clé de la
  station (comme les métadonnées), anti-rejeu par `ts_ms` croissant.
- Proposé : `POST /analyse/<montage>/live` (trames X, JSON + binaire compact, cadence du § 12) ; `PUT
  /analyse/<montage>/capture/<id>/<morceau>` puis `POST …/capture/<id>/fin` (paquet Y, § 13.4) ; tailles plafonnées
  par le serveur ; vecteurs de test `tests/protocol/` comme pour la diffusion.
- Un serveur Icecast seul suffit pour le son ; le service d'analyse (réception, stockage court, page) est à écrire
  par celui qui monte son propre VPS : le contrat doit suffire.

## 16. Charge

- Tout le calcul lourd est sur le PC de la station (décision 10). Ordre de grandeur sur minix-bzh (i3-N300, mesures du
  cahier du SDR § 16) : acquisition à 2 MHz + un canal ≈ 0,3 cœur ; l'analyse porte sur ≈ 48 kHz, donc légère en X ;
  le traitement Y de 60 s est un travail de quelques secondes à quelques dizaines de secondes (à mesurer au lot AN0).
- La passerelle juge comme d'habitude (`gateway/api/overload.py`, consignes `brider` / `suspendre` au module) ; ORDRE
  proposé : cadences X, puis traitement Y mis en pause, puis analyse suspendue, puis (dernier) son de la diffusion.
  Le TRX, son audio et le PTT ne sont jamais dégradés.
- Cadence d'acquisition réduite pendant ce mode (la largeur d'analyse suffit ; waterfall large inutile) : décimation
  dans le RSP quand c'est possible (cahier du SDR § 16.1, « fréquence unique »).

## 17. Étalonnage du SDR (à l'installation, par montage)

Assistant guidé (TRX Console, 4 langues ; nouveau menu dans le thème du SDR), opérateur devant son poste, charge
fictive, émissions faites PAR L'OPÉRATEUR (§ 4). Pour chaque montage déclaré :

1. **Correction de fréquence** du SDR (ppm) : porteuse du TRX ou station de référence connue.
2. **Isolement / atténuation** : bascule A → B (montage à deux entrées) ou atténuation du coupleur, mesurée sur une
   porteuse de puissance connue.
3. **Délais** : temps de bascule d'entrée et temps de stabilisation après un changement de gain, mesurés par le SDR
   lui-même (temps jusqu'à un niveau stable et sans saturation) ; une marge est ajoutée.
4. **Linéarité par cran de gain** : à quel niveau d'entrée le SDR sort de sa zone linéaire ; choix du gain
   d'émission conseillé.
5. **Plancher de mesure** : dynamique réellement disponible (le splatter ne se mesure pas sous ce plancher ; la page
   l'affiche).

Résultats gardés par **numéro de série du SDR** et par montage (fichier dans `state_dir`, lisible par le rapport de
dépannage) ; un changement de SDR ou de montage les rend périmés (mode A refusé tant qu'ils ne sont pas refaits).
Chapitre du guide de l'opérateur : montages préconisés (décision 3), ce que la station ne garantit pas (§ 4).

## 18. Commandes et réglages (proposition)

- Commandes client (opérateurs) : `analyse_start` {mode A / B, sous-mode X / Y, source suivre / libre, réglages,
  montage, accès privé / public, durée}, `analyse_stop`, `analyse_capture` {start / stop / cancel}, `analyse_set`
  (réglages en cours) ; état `state.analyse` ; `hello.features` « analyse » ; protocole client et
  `docs/parite-web-android.md`.
- `[analyse]` de station.toml : `enabled` (false), cadences X, durée de capture maximale (60 s), largeur d'analyse,
  seuils de validité, gabarit par défaut. Notice de station.toml en 4 langues.
- Durée de la diffusion : comme la diffusion actuelle (1 h par défaut).
- Indicateur toujours visible pendant le mode (voyant de la diffusion, avec la mention « analyse »).

## 19. Lots

| Lot | Contenu | Validation |
| --- | --- | --- |
| **AN0** | Essai HORS DÉPÔT sur minix-bzh : isolement A / B du RSP2pro avec 50 Ω sur B (IC-7300 sur charge fictive, puissance réduite), délais réels de bascule et de gain par l'API, signal de saturation, charge de l'analyse X et du traitement Y en numpy | chiffres relevés ; décision numpy / C ; AIS RSSI intact |
| **AN1** | Arbitre du SDR ; diffusion depuis le SDR (suivre le TRX / libre), sans analyse ; commandes, page de la station, application (lancement) ; refus | son du SDR sur la page des auditeurs ; refus si diffusion en cours ou SDR pris |
| **AN2** | Étalonnage (assistant, fichiers, guide) | valeurs stables d'un essai à l'autre sur minix-bzh |
| **AN3** | `sdr-analyse` en X (§ 10.2 sauf XY), contrôle de validité, flux de données, page dédiée (VPS) | page dédiée en mode B sur un vrai QSO, aberrations provoquées (gain trop fort) détectées |
| **AN4** | Sous-mode Y : capture, traitement, progression, paquet, navigation (zoom, marqueurs, boucle) ; sauvegarde avec durée, export `.orxa`, rechargement dans la page et dans la station (§ 13.5) | capture de 60 s naviguée sur PC et téléphone ; fichier exporté rouvert hors ligne |
| **AN5** | Mode A : séquence TX / RX, référence micro, XY, comparaison audio ; essai deux tons | émission sur charge fictive analysée ; surmodulation volontaire détectée |
| **AN6** | TRX Console (interrupteur, réglages), guide, notice, essais Windows | — |

## 20. Questions ouvertes

1. TRANCHÉE (2026-12-13) : nom affiché « Diffusion avec analyse du signal » ; adresse `/analyse/<station>` (§ 14).
2. TRANCHÉE (2026-12-13) : l'analyse prend l'exclusivité du SDR, arbitre qui sait qui l'utilise (§ 6).
3. TRANCHÉE (2026-12-13) : sauvegarde avec durée, export et rechargement (§ 13.5).
4. TRANCHÉE (2026-12-13) : Pi en mémoire seulement, X et Y permis (§ 13.1).
5. TRANCHÉE (2026-12-13) : IARU et ITU-R SM.1541 pour BLU, AM, FM (§ 10.4).
6. TRANCHÉE (2026-12-13) : pas de lien pour les visiteurs (§ 14).
7. TRANCHÉE par le § 13.5 : la dernière capture et les captures sauvegardées sont listées sur la page.

Aucune question ouverte : le lot AN0 peut commencer.

## 21. Résultats de l'essai AN0 (minix-bzh, 2026-12-13, étape 504)

Matériel : RSP2pro 170502E910 (API SDRplay 3.15), entrée A sur l'antenne par le port de dérivation de l'IC-7300MK2,
entrée B OUVERTE (pas encore de charge de 50 Ω) ; i3-N300. Outils hors dépôt dans `~/sdr-an0/` de minix-bzh :
`an0_rsp` (C, lié à l'API : ouvre UN numéro de série, IQ int16 dans un fichier, scénario daté de bascules d'entrée /
réduction de gain / état du LNA, journal JSON des commandes, gains appliqués, surcharges et trous avec l'indice
d'échantillon), `an0_analyse.py`, `an0_tx.py`, `an0_fen.py`, `an0_ligne.py`, `an0_raie.py`, `an0_charge.py`
(numpy du venv de la station). Décimation 32 dans l'API : 62 500 éch/s complexes, ±31 kHz.

| Mesure | Résultat |
| --- | --- |
| Délai commande → effet, entrée A ↔ B (24 bascules) | 18 à 60 ms (médian ≈ 40 ms) ; changement net, en moins de 10 ms |
| Délai commande → effet, réduction de gain (16) | 16 à 61 ms (médian 39 ms) |
| Délai commande → effet, état du LNA (12) | 20 à 61 ms (médian 40 ms) |
| Saturation | signal « overload detected » de l'API en quelques ms, « corrected » au retour ; coïncide avec la crête ADC à 0 dBFS |
| Émission 5 W FM sur charge fictive, entrée A, LNA 8 / gR 59 (gain minimal) | porteuse −42,8 dBFS, crête −42 dBFS, AUCUNE saturation |
| Même émission, entrée A, LNA 4 / gR 40 ou LNA 2 / gR 30 | ADC saturé (0 dBFS), surcharge signalée en continu |
| Même émission, entrée B (ouverte), LNA 4 / gR 40 | porteuse −34,4 dBFS, sans écrêtage ; LNA 2 / gR 30 : −15,3 dBFS (+19 dB, linéaire) |
| Isolement A → B | ≈ 50 dB (A extrapolé par les écarts de gain ; mesure directe au même gain : ≥ 46 dB, limitée par le bruit) |
| Écart A → B en réception (émetteur AM, 7,415 MHz) | 32 à 38 dB (entrée B ouverte) |
| Charge, sous-mode X (spectre, crête, gabarit, enveloppe, démodulation, spectre audio, blocs de 250 ms) | ≈ 1 % d'un cœur |
| Charge, sous-mode Y (capture de 60 s : spectrogramme, pyramide, démodulation, spectre audio, intercorrélation) | ≈ 1,1 s |

Conséquences :

- **Temporisations** : 61 ms au plus entre la commande et l'effet, changement franc. Garde proposée après la DERNIÈRE
  commande de la séquence : **150 ms** (marge × 2), à laquelle s'ajoute le retard de publication de l'état PTT par
  la passerelle (à mesurer au lot AN5). Les délais restent mesurés par l'étalonnage de chaque station (§ 17).
- **Montage de minix-bzh** : la bascule d'entrée n'est PAS indispensable : sur l'entrée A, le gain minimal (LNA 8,
  gR 59) reçoit l'émission de 5 W à −43 dBFS sans saturation (≈ −30 dBFS attendus à 100 W, à vérifier). Le
  plancher par case de FFT (4096 points, 15 Hz) est alors ≈ 70 dB sous la porteuse : assez pour les gabarits.
  L'étalonnage CHOISIT donc, pour chaque montage, le cran de gain qui place la porteuse entre −30 et −15 dBFS à la
  puissance de l'opérateur, avec ou sans bascule d'entrée.
- **Pendant la garde**, le SDR reçoit l'émission avec le réglage de réception : ADC saturé (sans dommage à 5 W sur ce
  montage). Confirme le § 4 : le gain règle la mesure, la protection reste matérielle.
- **Saturation** : le signal de l'API suffit au contrôle de validité (§ 11) ; la crête du convertisseur le confirme.
- **Composante continue** : une porteuse tombée AU CENTRE du SDR (essai à −15 Hz du centre) est déformée par la
  correction de continue du RSP. « Suivre le TRX » DÉCALE toujours le SDR (porteuse à ±10 kHz du centre au moins).
- **Calcul** : numpy suffit largement (aucun passage en C) ; `sdr-analyse` en Python comme prévu au § 5.
- **Débit non entier par milliseconde** (62,5 échantillons) : tout découpage en tranches de temps utilise des bornes
  ARRONDIES sur le temps (jamais une taille de bloc tronquée : 0,8 % de dérive, un réglage entier de décalage au bout
  de 100 s, erreur faite puis corrigée pendant l'essai).
- **Conflit avec AIS RSSI** : le 10/12 à 08:49, le service `ais-rssi` a redémarré et pris le 170502E910 (celui
  d'openRemoteTRX), gardé jusqu'au 13/12 ; il prend le premier SDRplay LIBRE à son démarrage, et le module SDR
  n'ouvre le sien qu'à la demande : personne ne l'a vu pendant trois jours. À corriger côté AIS RSSI (numéro
  170502EC10 fixé) ; côté station, l'ARBITRE (§ 6) vérifie aussi, à intervalle régulier, que le SDR de la station
  reste joignable et alerte (code ORT, ntfy) s'il est pris par un autre programme.
- **Écart de fréquence** : poste sur 29,540 000 MHz (affichage confirmé par l'utilisateur), porteuse vue à −15 Hz
  du centre du SDR réglé sur la même fréquence : écart cumulé SDR + poste ≈ −0,5 ppm (dans la tolérance des deux
  oscillateurs ; à répartir par l'étape « correction de fréquence » de l'étalonnage, § 17, sur une référence connue).
- **À refaire** : isolement avec la charge de 50 Ω sur l'entrée B ; émission à 100 W.

## 22. Lot AN3a (étape 513, station 0.377.0)

### 22.1 Gabarits relevés (`trxstation/sdr/gabarits/`, sources dans chaque fichier)

| Gabarit | Source | Contenu |
| --- | --- | --- |
| `uit_sm1541_amateur` | UIT-R SM.1541-7 (09/2024), annexe 9, figures 41 et 43 ; UIT-R SM.1539-2, tableau 2 | sous 30 MHz, rapporté à la PEP, écart au CENTRE de l'émission en % de B = max(B_N, B_L), B_L = 4 kHz : 50-120 % : 10 dB (RBW 100 Hz) ; 120-225 % : 31 dB (100 Hz) ; 225-250 % : 38 dB (1 kHz) ; au-dessus de 30 MHz, rapporté à la puissance moyenne, B_L = 25 kHz : 10 dB (1 kHz), 31 + 10 log P dB au plus 58 (1 kHz), 38 + 10 log P dB au plus 65 (10 kHz) ; au-delà de 250 % : domaine des rayonnements non essentiels, hors gabarit |
| `iaru_r1_largeur` | IARU Region 1 HF Band Plan (16/10/2020), colonne « MAX. BANDWIDTH » | largeur occupée à 99 % au plus : BLU 2 700 Hz, FM 6 000 Hz (29,52-29,70 MHz) ; rien pour l'AM (admise sans largeur propre) |
| `audio_blu_station` | CONVENTION DE LA STATION (dite sur la page) | voix BLU 300-2 700 Hz, coupures à -20 dB du maximum lissé |

- Figure 41 : le palier de 10 dB porte l'étiquette « 120% B_N » mais le trait est dessiné vers 111 % ; la valeur écrite
  est retenue (comme pour 225 %, où trait et étiquette coïncident).
- B_N par mode (Règlement des radiocommunications, appendice 1) : J3E = M, A3E = 2M, F3E = 2M + 2D, avec M = 3 000 Hz,
  D = 2 500 Hz ; CW 100 Hz. En BLU et en CW, B_N < 4 kHz : B = B_L = 4 kHz (note de la figure 41).
- Note 1 de l'annexe 9 : essai BLU par deux tons de 1 100 et 1 700 Hz (repris par le faux sdr-core des essais).

### 22.2 Moteur (sous-mode X, `trxstation/sdr/analyse.py`)

- Entrée : IQ du canal à 48 kHz (sdr-core 1.3, `iq 1`, trames de type 4, avant le filtre de canal : ±21,6 kHz
  exploités). FFT de 4 096 points (11,7 Hz), fenêtre de Hann, un résultat toutes les 250 ms : spectre moyen, crête de
  la période et crête maintenue en dBc (512 points), deux lignes de waterfall (256 cases), enveloppe (25 points), PEP,
  puissance moyenne, facteur de crête, écrêtage (part du temps à plus de 98 % du maximum), porteuse résiduelle et bande
  opposée (BLU), profondeur et passage à zéro (AM), excursion (FM), fréquence et dérive de la porteuse (AM, FM, CW),
  largeur occupée à 99 % (dans ±250 % de B), canaux adjacents, gabarits RF (RBW du palier, « non mesurable » à moins de
  3 dB du bruit ou hors de la largeur d'analyse), spectre audio du son démodulé DEPUIS L'IQ (0 à 5 kHz, sans le
  passe-bande de l'écoute), coupures, ronflette 50 / 100 / 150 Hz, gabarit audio, événements horodatés (un par passage
  hors gabarit, changements d'état).
- Validité (§ 11) : « pas de signal » sous 6 dB de rapport signal / bruit (rien n'est calculé), « non significatif »
  sous 20 dB (gabarits « non mesurables »), hystérésis de 3 dB ; saturation marquée, analyse interrompue après 3 s
  continues ; trous marqués, interrompue à 5 périodes avec trous en 10 s. Seuils « station », pas des textes.
- Charge mesurée sur minix-bzh (i3-N300) : environ 5 ms par période de 250 ms (2 % d'un cœur) après vectorisation (la
  première version, avec un regroupement case par case en Python, prenait 44 ms).

### 22.3 Essai sur le vrai RSP2pro (minix-bzh, 2026-12-15, réception seule)

- sdr-core 1.3 compilé sans avertissement (`-Wall`), 377 trames IQ sur 400 attendues en 8 s (démarrage compris), aucun
  trou.
- 7,415 MHz AM : plus d'émetteur à cette heure, « pas de signal » (bon comportement).
- 6,070 MHz AM (radiodiffusion) : rapport signal / bruit 24 à 29 dB, porteuse à +2,4 Hz, dérive -0,2 Hz, facteur de
  crête 4,5 à 11 dB. Leçons : (1) la largeur occupée comptait les stations voisines (39 kHz) : limitée à ±250 % de B ;
  (2) l'état battait toutes les secondes avec le fading : hystérésis ; (3) le gabarit UIT est « hors » à cause de la
  station voisine à 15 kHz (DANS le domaine hors bande de l'AM, B = 6 kHz) : en mode B, un brouilleur ne se distingue
  pas d'un splatter ; la page le dira avec les limites du mode B (§ 9), le mode A (sur charge fictive) n'a pas ce
  défaut ; (4) profondeur AM > 100 % en fading sélectif : centiles 0,1 / 99,9 au lieu des extrêmes.
- Délai de gain de l'étalonnage : crans choisis par la page d'après les derniers niveaux (même entrée, porteuse
  présente, sans saturation, écart d'au moins 10 dB, de préférence avec le même cran propre sur l'autre entrée) ; avec
  les niveaux du 2026-12-15 : B LNA 8 / gR 59 puis B LNA 4 / gR 40 (60 dB), bascule d'entrée depuis A LNA 8.
  Essai réel (0.377.0, même jour) : délai de gain 64,3 ms, d'entrée 54,8 ms, garde 130 ms ; ppm -0,436, isolement
  50,2 dB, plancher 68,8 dB, stables par rapport à l'essai précédent (-0,415, 48,9, 69,1) : lot AN2 VALIDÉ.

## 23. Lot AN3b (étape 514, station 0.378.0)

- Réglages : `[diffusion] analysis` (false par défaut), `analysis_snr_min_db` (20 dB, 10 à 40), `analysis_masks`
  (les trois gabarits du § 22.1). Rangés dans `[diffusion]` plutôt qu'une section `[analyse]` (§ 18, proposition) :
  l'analyse n'existe que pendant une diffusion, et le mode A (AN5) gardera la même section.
- Chaîne (mode B, sous-mode X) : passerelle → module SDR, action `analyse` (passerelle seulement) ; sdr-core `iq 1` ;
  moteur du § 22.2 dans le module SDR ; résultats en UDP local « ORSX » vers la passerelle, relayés tels quels au module
  « diffusion » (« ORDX ») ; envoi au VPS toutes les 0,5 s (`docs/protocole-diffusion.md` § 3.3, corps de 32 Ko au
  plus, vérifié par un test sur un résultat du moteur). La passerelle décide seule de la PAUSE pendant toute
  émission (reprise 0,5 s après le retour en réception) : jamais d'attente d'un module pour « T 1 » ni « T 0 ».
- Lancement : option `analysis: true` de `start`, seulement depuis le SDR ; refus `diffusion_analysis_off`,
  `diffusion_analysis_mode` (mode A : AN5), `diffusion_analysis_source`.
- Le serveur n'a pas encore la page ni la route `/analyse` (AN3c) : jusque-là il répond 404, la station le signale une
  fois par diffusion (ORT-6111) et le son des auditeurs continue.
- Reste : AN3c (route et page `/analyse/<station>` du VPS, dépôt privé), essai réel de bout en bout, application.

## 24. Lot AN3c (étape 515, VPS)

- Serveur (dépôt privé du VPS) : `POST /api/v1/<station>/analyse` signé (§ 3.3 du protocole), `GET …/analyse?depuis=N`
  pour la page (même accès que l'écoute), résultats en mémoire seulement (40, soit 10 s) ; aucune sauvegarde (le
  sous-mode Y et l'export `.orxa` viendront avec AN4).
- Page `/analyse/<station>` : en-tête (EN DIRECT, station, fréquence et mode, état de l'analyse, lien « Écouter le
  son » vers `/ecoute/<station>` : le lecteur à faible latence n'est pas recopié), limites du mode B (§ 9) toujours
  affichées, panneaux repliables : spectre RF (moyenne, crête de la période, crête maintenue, paliers des gabarits RF
  de part et d'autre du centre de l'émission, pire mesure de chaque palier), waterfall, gabarits (verdict, marge ou
  largeur, source citée), indicateurs, spectre audio (bande du gabarit audio), enveloppe, événements. 4 langues, clair
  et sombre, téléphone. Lecture seule, aucune bibliothèque extérieure, CSP stricte.
- Essai local dans Chromium avec des résultats réels du moteur (deux tons BLU du faux sdr-core) : 4 langues sans
  erreur JavaScript.
- Reste : lien vers la page depuis la page de la station (opérateurs seulement, § 14) et l'application ; essai de
  bout en bout sur minix-bzh.

## 25. Lot AN3d (étape 516, station 0.379.0, page du VPS)

Retours de l'utilisateur sur l'essai réel du 2026-12-15 (7 095 kHz LSB, 40 m) : gabarit UIT « hors » et largeur
occupée de 12 à 19 kHz à cause des STATIONS VOISINES (+7,5, +12,9, −11,5, −20 kHz) ; crête maintenue collée en haut du
spectre ; zoom demandé (« ±20 kHz est intéressant pour de gros splatters, trop large pour l'étude fine d'un signal BLU
de 5 à 10 kHz »). Décision de l'utilisateur : corrections jointes à ce lot.

- Zone de l'émission (`analyse._zone`) : moyenne lissée (~105 Hz) à plus de 6 dB au-dessus du bruit, de part et
  d'autre du canal, jusqu'au premier creux de bruit de 300 Hz. La largeur occupée ne compte que cette zone.
- Gabarits RF : une case hors zone dont la largeur de résolution touche une énergie séparée n'entre plus dans le
  verdict « hors » ; si elle dépasse la limite, verdict `voisin` (« voisin probable », orange). Le bruit hors zone reste
  mesuré (marge calculée). Exception : une énergie séparée dont la puissance SUIT le niveau du canal (corrélation ≥ 0,8
  sur 20 périodes, canal variant d'au moins 2 dB) est une raie de l'émetteur : comptée comme l'émission, donc « hors ».
  Limite connue : un voisin collé au signal (sans creux de bruit) reste compté comme un débordement ; un signal
  constant (porteuse, essai deux tons) ne permet pas la corrélation : une raie séparée y est dite `voisin`.
- Crête maintenue : 10 s glissantes, rapportée à la plus forte PEP de ces 10 s (défaut corrigé : rapportée à la PEP de
  la période, elle montait vers 0 dBc à chaque baisse de la voix ; jamais oubliée, un craquement restait affiché).
- Spectre fin (centre ± 5 kHz, 23,4 Hz) et waterfall fin (46,9 Hz) envoyés en plus (environ 1,7 Ko par résultat) ;
  la page s'en sert pour un zoom de ±5 kHz ou moins (choix ±20 / ±10 / ±5 / ±3 kHz centré sur le canal, gardé dans
  le navigateur ; à ±10 kHz, spectre de 84 Hz agrandi).
- Page de la station : lien « Page de l'analyse du signal » (`state.diffusion.analysis.page`) pendant la diffusion ;
  gabarits « voisin » comptés à part dans la ligne d'état. Application : à venir.
- Page du VPS : zone de l'émission grisée, verdict et cercle orange du voisin (du seul côté où il est), bandeau des
  limites corrigé (4 langues).
- Essais : `tests/test_sdr_an3d.py` (voisin fixe, voisin avec son propre fading, raie qui suit la voix, débordement
  continu, spectre fin, taille du corps avec 4 résultats, crête maintenue) ; page dans Chromium (4 langues, zoom).

## 26. Fenêtre resserrée du SDR et spectre fin (étape 519, station 0.382.0)

Question de l'utilisateur (2026-12-15) : réduire les 2 MHz du SDR pendant l'analyse. Réponse donnée : la finesse du
spectre d'analyse ne dépend pas de cette largeur (canal de 48 kHz, FFT de 4096 points, 11,7 Hz) ; l'intérêt est la
DYNAMIQUE (filtre FI avant le convertisseur), la charge (USB 2 partagé avec le poste et le SDR de l'AIS, processeur) et
un waterfall de rubrique plus fin. Décision : « oui, lance ce lot ».

- sdr-core 1.4 : `--decim D` (2 à 32, SDRplay seulement) ; flux à `--fs`, convertisseur à `fs × D`, décimation du RSP
  (`ctrlParams.decimation`) ; trame `started` avec `decim` et `bw`. Compilé et contrôlé sur minix-bzh (refus de
  `--decim` avec une clé RTL-SDR ou une valeur hors liste) ; pas encore lancé sur le vrai RSP2pro.
- Pendant une analyse, si `[diffusion] analysis_narrow = true` (par défaut) : filtre FI de 300 kHz, décimation par 8,
  flux de 250 kHz (`NARROW_*` de `sdr/service.py`) ; sdr-core relancé à l'entrée et à la sortie de l'analyse (trou
  court, marqué par l'analyse) ; la fréquence écoutée reste à 25 kHz du centre (« suivre » et « réglage libre »), donc
  dans la fenêtre et loin de la raie du continu. Un sdr-core plus ancien refuse `--decim` (code 2) : repli en pleine
  largeur, plus redemandé jusqu'au redémarrage du module.
- À MESURER (essai réel) : plancher, saturations (`overloads`), paliers des gabarits mesurables, avec et sans la
  fenêtre, sur 40 m le soir. Le bénéfice reste une hypothèse tant que cette mesure n'est pas faite.
- Spectre fin à pleine résolution : 11,7 Hz (`FINE_POOL = 1`), waterfall fin à 23,4 Hz.
- Page de la station : en grand écran paysage, la rubrique « Accord » disparaît (la saisie se fait en touchant la
  fréquence ; bandes, modes et accord fin sont déjà à gauche).

## 27. Lot AN4a : capture et fichier .orxa (étape 520, station 0.383.0)

Décision de l'utilisateur (2026-12-15) : grouper le lot AN suivant ; découpage annoncé : AN4a (capture sur la
station, traitement, export `.orxa` téléchargé depuis la page de la station), AN4b (envoi au VPS, navigation et
rechargement dans la page d'analyse).

- Enregistrement (`sdr/capture.py`) : IQ du canal (48 kHz, celui du moteur X), 60 s au plus, en entiers 16 bits avec
  un facteur d'échelle float32 par bloc de 20 ms (dynamique d'un bloc faible gardée) ; environ 11,5 Mo pour 60 s.
- Fin : 60 s, « Arrêter la capture », toute émission de la station (pause de l'analyse, mode B), fréquence ou mode du
  SDR changés (§ 11), fin de l'analyse, relance de sdr-core (trou dans l'IQ). Moins de 1 s : abandonnée, dit à
  l'opérateur. Un seul traitement à la fois (nouvelle capture refusée pendant le traitement : `sdr_capture_busy`).
- Traitement : moteur NEUF rejoué sur l'IQ ENREGISTRÉ (ce que contient le fichier est exactement ce qui a été
  calculé), états du SDR (saturation, trous) rejoués aux mêmes échantillons ; progression publiée chaque seconde.
  Pas encore de calcul « à pleine résolution en plusieurs passes » ni d'aperçus pré-calculés (pyramide, tuiles) :
  avec AN4b, quand la page d'analyse saura naviguer.
- Fichier `.orxa` : format figé `docs/protocole-diffusion.md` § 5 ; ni IP, ni nom de machine, ni numéro de série.
  Seule la DERNIÈRE capture est gardée (§ 13.5) : `state_dir/sdr/captures/last.orxa`, relue au démarrage du module ;
  Raspberry Pi : mémoire seulement (perdue au redémarrage, la page le dit). « Sauvegarder » avec durée : plus tard.
- Page de la station : rubrique « Diffusion en direct », boutons Capturer / Arrêter / Télécharger, état ; le dernier
  fichier reste téléchargeable après la diffusion. Tout opérateur (pas les visiteurs) ; l'arbitre du SDR ne
  s'applique pas (la capture ne change aucun réglage).
- Application : à venir (avec le lien vers la page d'analyse).


## 28. Lot AN4b : capture partagée et page d'analyse (étape 521, station 0.384.0, page du VPS)

- Station : le module SDR écrit TOUJOURS le dernier fichier (`last.orxa`, `last.json`) dans son dossier des captures
  (`sdr/capstore.py` ; Raspberry Pi : `/dev/shm`, mémoire, jamais la carte SD) ; le module « diffusion » le relit
  toutes les 2 s pendant une diffusion avec l'analyse et l'envoie UNE fois au serveur, en morceaux signés
  (`docs/protocole-diffusion.md` § 3.4) ; un fichier d'avant la diffusion n'est jamais envoyé. État montré dans
  « Diffusion en direct » : « Capture en cours d'envoi à la page d'analyse : n % », « Capture disponible sur la page d'analyse », « Capture refusée par le serveur de diffusion »
  (ORT-6111). Manifeste : `masks_info` ajouté (noms des gabarits par langue).
- Serveur : assemble et vérifie (SHA-256, manifeste, tailles), garde la DERNIÈRE capture de la station en mémoire,
  effacée à la fin de la diffusion ou si l'accès change ; même accès que l'écoute (`GET …/capture`).
- Page d'analyse : rubrique « Capture » (« Ouvrir la capture », « Télécharger (.orxa) », « Ouvrir un fichier .orxa »,
  glisser-déposer, « Retour au direct ») ; tout est relu dans le navigateur, fichier vérifié comme une donnée non
  fiable. Vue d'ensemble : bande d'état, événements, crête (dBFS) et waterfall dans le temps ; un PASSAGE choisi en
  glissant (ou en cliquant un événement) recalcule les panneaux existants (spectre, gabarits, indicateurs, audio) sur
  ce passage ; « Tout montrer », « Zoomer sur le passage » ; écoute du passage dans le navigateur (canal filtré,
  boucle, vitesse 1 / 0,5 / 0,25) ; lien `#t=début-fin` qui ouvre la capture sur ce passage. Un fichier ouvert depuis
  l'ordinateur n'est envoyé nulle part.
- Pas fait (plus tard, si l'usage le demande) : calcul à pleine résolution en plusieurs passes, aperçus pré-calculés,
  plusieurs captures gardées, lien dans l'application.

## 29. Waterfall plus fin, palettes et lissage (étape 522, station 0.385.0, page du VPS)

Demande de l'utilisateur (2026-12-15) : waterfall « grossier » et palette « pauvre » (essai réel sur 40 m, vue ±10 kHz).
- Station : ligne de waterfall en 512 cases (84 Hz, 256 avant) ; waterfall fin (23,4 Hz) sur le centre de
  l'émission ± 10 kHz (± 5 kHz avant ; le spectre fin reste à ± 5 kHz). Deux résultats compactés : environ 19 Ko
  (plafond 32 Ko) ; serveur lent : les plus anciens résultats restent en route avant de renoncer au waterfall.
- Page : waterfall dessiné aux pixels de l'écran, fin dès qu'il couvre la vue ; palettes « Feu » (noir → jaune,
  défaut), « Classique » (bleu → rouge), « Gris » ; case « Lissage » (niveaux interpolés entre deux cases voisines,
  aucun détail ajouté), choix gardés dans le navigateur ; échelle automatique : bruit de fond vers 12 % de la palette
  (sombre mais visible), plus forts points en haut, 20 à 70 dB, lissée dans le temps.

## 30. Lot AN4c : captures sauvegardées sur la station (étape 523, station 0.386.0)

Demande de l'utilisateur (2026-12-15) : « continuer à avancer dans les lots », avec le correctif du téléchargement.
- Sauvegarde (§ 13.5) : « Sauvegarder la dernière capture » avec une durée (1 jour, 7 jours par défaut, 30 jours,
  sans limite) ; liste des captures sauvegardées (date, fréquence, mode, durée, taille, échéance) avec Télécharger,
  Changer la durée, Effacer ; plafond `[sdr] capture_keep_mb` (500 Mo ; Raspberry Pi : 100 Mo au plus, en mémoire)
  et 100 captures au plus : au-delà, refus `sdr_capture_space` avec la cause, rien n'est effacé d'office ; échéances
  vérifiées toutes les heures (`state_dir/sdr/captures/saved/`, fiche JSON à côté de chaque fichier).
- Téléchargement (essai réel du 2026-12-15 : rien enregistré par Chrome alors que le pourcentage avançait) : le
  fichier rapatrié est proposé par un lien « Enregistrer <nom> » que l'opérateur clique lui-même ; un téléchargement
  lancé par le script plusieurs secondes après le clic peut être bloqué sans un mot par le navigateur.
- Reste AN4d : captures sauvegardées gardées sur le VPS jusqu'à leur échéance et proposées sur la page d'analyse,
  rechargement d'un `.orxa` dans la station (nouveau traitement), lien dans l'application.

## 31. Lot AN4d : captures sauvegardées gardées par le serveur de diffusion (étape 524, station 0.387.0)

Demande de l'utilisateur (2026-12-15) : « Passe au lot suivant, on ne peut pas faire deux lots à la fois » : AN4d
SEUL ; le rechargement d'un `.orxa` dans la station devient un lot à part (AN4e).
- Station (module « diffusion ») : pendant une diffusion avec analyse, toutes les 10 s, les captures sauvegardées
  (§ 30) sont comparées à celles que garde le serveur (`POST …/garde`, protocole § 3.5) : manquante ou échéance changée
  = « garder » (inconnue : fichier envoyé par `/capture` avec `garde`, par morceaux de 192 Kio) ; en trop sur le
  serveur = « oublier ». Même accès que la diffusion. SHA-256 de chaque fichier gardé en mémoire. État dans la
  rubrique : « Captures sauvegardées sur la page d'analyse : n / total », envoi n %, place pleine, serveur ancien.
- Serveur de référence : fichiers sur le disque (`etat/captures/<station>/`), 30 captures et 300 Mio par station,
  échéance de 400 jours au plus, purge toutes les 10 min ; `analyse` porte `gardees` et `gardees_cachees` même hors
  antenne ; `GET …/capture?id=`.
- Page d'analyse : liste « Captures gardées » (fréquence, mode, date, durée, échéance, « privée ») avec Ouvrir et
  Télécharger, visible hors antenne ; privées comptées avec le formulaire de connexion ; lien de passage
  `#g=<id>&t=…` qui rouvre la capture.
- Limite voulue : rien n'est envoyé hors diffusion (la station n'a pas d'autre lien signé avec le serveur) ; une
  capture effacée sur la station disparaît du serveur à la diffusion avec analyse suivante, ou à son échéance.
- Reste : AN4e (rechargement d'un `.orxa` dans la station), lien dans l'application.

## 32. Lot AN4e : analyse refaite dans la station (étape 525, station 0.388.0)

Demande de l'utilisateur (2026-12-16) : « passe au lot suivant ». Rechargement dans la station du § 13.5 : REFAIRE le
traitement (nouvelle version des analyses, autre gabarit) ; le résultat est une nouvelle capture, l'original n'est pas
modifié.
- Sources : la dernière capture, une capture sauvegardée, ou un fichier `.orxa` de l'appareil de l'opérateur (envoyé
  par morceaux de 30 Kio, un à la fois, 16 Mo au plus ; seul message de la page qui dépasse 2 Ko).
- Gabarits : ceux du fichier (défaut) ou ceux réglés sur la station (`[diffusion] analysis_masks` et
  `analysis_snr_min_db`) ; le moteur est toujours celui de la version installée.
- Fichier relu vérifié (manifeste, tailles, fréquence, mode, début, gabarits, `status.json` en ordre) : refus
  `sdr_capture_bad` sinon. IQ, facteurs et états du SDR repris tels quels ; manifeste `reprocessed` ; nom suivi de
  `-rHHMMSS` (la capture sauvegardée d'origine n'est jamais remplacée).
- Pas besoin d'une diffusion ni du SDR libre (calcul seul) ; un traitement à la fois (`sdr_capture_busy`). Faite
  pendant une diffusion avec analyse, la nouvelle capture part au serveur comme une capture neuve.
- Page : ligne « Refaire l'analyse » (source, gabarits, Refaire) sous les captures sauvegardées.
- Reste : lien vers la page d'analyse dans l'application, puis AN5 (mode A, émission).

## 33. Application Android : analyse du signal et lien vers la page d'analyse (étape 526, application 0.118.0)

Demande de l'utilisateur (2026-12-16) : « passe au lot suivant ». Fenêtre « Diffusion en direct » de l'application,
comme la rubrique de la page :
- case « Analyse du signal reçu (mode B) » sous la source SDR, si la station annonce `analysis` (et `diffusion_sdr`) ;
- ligne d'état complétée comme la page : état du moteur, gabarits dépassés ou voisins, refus du serveur, envoi de la
  capture, captures gardées (`state.diffusion.analysis`) ;
- « Page de l'analyse du signal » pendant la diffusion : Ouvrir (navigateur du téléphone), Copier ; jamais pour un
  visiteur (l'état de la diffusion n'est envoyé qu'aux opérateurs) ; adresse https ou http seulement.
- Textes communs : clés `diffusion.analysis_*`, `diffusion.capture_send*`, `diffusion.kept_*`,
  `diffusiondialog.analysis` déplacées du catalogue de la page vers le catalogue commun (`shared.*.json`), test qui
  compare avec `diffusion.js`.
- Non repris dans l'application (restent sur la page de la station) : Capturer, téléchargement, captures
  sauvegardées, analyse refaite. Reste : AN5 (mode A, émission).

## 34. Lot AN5a : mode A « Mon émission », séquence d'émission (étape 527, station 0.390.0, page du VPS)

Demande de l'utilisateur (2026-12-16) : « passe au lot suivant ». AN5 est découpé en trois lots (un lot à la fois) :
**AN5a** séquence TX / RX du mode A et analyse de l'émission sans référence ; **AN5b** référence du son envoyé au
poste (§ 8.3), transfert XY et comparaison audio ; **AN5c** essai deux tons (§ 10.3).

- **Sécurité (§ 4)** : rien n'émet pour l'analyse. La passerelle (`gateway/audio/diffusion_out.py`) lit SON état PTT
  à chaque trame de 20 ms et dit au module SDR chaque front (`{tx: true|false}`, action `analyse`), sans attendre de
  réponse (tâche détachée, erreur ignorée) ; « T 1 » et « T 0 » ne dépendent de rien ici. Tests de panne : module gelé
  (ne répond jamais), en erreur, ou qui lève tout de suite : le son de la diffusion part à chaque trame, l'état PTT
  reste celui de la passerelle (`tests/test_sdr_an5a.py`).
- **Module SDR** (`sdr/service.py`) : `{on, …, mode: "A", montage}` refusé sans fiche d'étalonnage de CE SDR donnant
  un cran d'émission utilisable (`calib.tx_sheet` : entrée, LNA 0 à 8, gR 20 à 59, entrée B seulement si le SDR en a
  une) : `analyse_not_calibrated`. Front d'émission : `agc 0`, entrée et gain du cran d'émission, garde = `guard_ms`
  de la fiche (bornée 50 à 2 000 ms) : rien n'est mesuré, état `transition` (« réglage du SDR pour l'émission ») ;
  garde passée : nouvel analyseur, mesure. Front de réception : gain, entrée et AGC de réception rendus, état
  `attente_tx`, ou `trop_courte` si l'émission a fini pendant la garde ; rien n'est mesuré en réception. sdr-core
  relancé pendant une émission : cran d'émission réécrit et garde recommencée. Fin de l'analyse ou changement de
  mode pendant une émission : réglages de réception rendus. Le module n'écrit qu'à SON récepteur.
- **Capture (sous-mode Y)** en mode A : permise en réception (elle attend l'émission), ne reçoit que l'IQ mesuré
  (garde exclue), finit avec l'émission (`end` = `fin_emission`) ; une émission trop courte ne la finit pas.
  Manifeste : `analysis_mode` `A` et `montage`.
- **Module « diffusion »** : `analysis` = `{mode: "A", montage}` vérifié sur la fiche (`state_dir/sdr/etalonnage`,
  même règle que le module SDR) : refus `diffusion_analysis_not_calibrated` (ORT-6109, 4 langues) ; `montage` et
  `guard_ms` dans `state.diffusion.analysis` ; `voice` permis en mode A : l'émission démodulée par le SDR part dans
  la diffusion seulement si l'opérateur l'a demandé, garde passée (`SdrAudio.next_block(…, through_tx)`), jamais vers
  les opérateurs (larsen).
- **Défaut corrigé** : la passerelle ne relayait pas `narrow` (étape 519) : la fenêtre resserrée ne s'appliquait pas
  pendant une vraie diffusion. Relayée désormais (`analysis_args`). Les mesures « avant / après » de l'étape 519 sont
  donc à faire avec la 0.390.0.
- **Page de la station** : à côté de la case de l'analyse, choix « Station reçue (mode B) » ou « Mon émission (mode
  A) : <montage> » (un par montage de `sdr_state.calibrated`), note s'il n'y a aucun montage étalonné ; case de la
  voix en mode A (« Diffuser aussi mon émission telle que le SDR la reçoit ») ; états `attente_tx`, `trop_courte`,
  garde. Application : mode B seulement (mode A à venir, `docs/parite-web-android.md`).
- **Page d'analyse (VPS)** : mode A accepté (`MODES_ANALYSE`), texte des limites du mode A (« mesure par le SDR de la
  station, sur le montage étalonné ; premiers instants de chaque émission non mesurés »), états `attente_tx`,
  `trop_courte`, `transition` en mode A, fin de capture `fin_emission`.
- **Reste à mesurer (essai réel)** : retard entre « T 1 » et la publication de l'état PTT par la passerelle (§ 21) ;
  l'émission locale (micro du poste) n'est vue qu'à sa publication : ses premières centaines de millisecondes passent
  au gain de réception (la page le dit : premiers instants non mesurés) ; niveau du son de l'émission démodulée dans
  la diffusion.

## 35. Oscilloscope de l'enveloppe et détection de l'écrêtage (étape 528, station 0.391.0, page du VPS)

Question de l'utilisateur (2026-12-16) : « en mode B je n'arrive pas à savoir comment détecter les moments de
surmodulation, est-ce vraiment possible ? […] une représentation de type oscilloscope du signal FI » ; puis « fais le
lot oscilloscope d'abord » (avant AN5b).

- **Ce qui existait** : `am_zero` (AM, passage à zéro), `flat_top_pct`, facteur de crête, gabarits HORS ; le panneau
  « Enveloppe » est en dB par tranches : il écrase les plateaux et ne montre pas un écrêtage.
- **Moteur** (`sdr/analyse.py`) : à chaque période, trace `scope` de 50 ms (400 points, max et min par point)
  d'enveloppe LINÉAIRE rapportée à la crête, centrée sur la crête de la période ; `envelope.plateau_ms` (enveloppe
  lissée sur 1 ms, plus long passage au-dessus de 95 % du maximum) ; événements horodatés au début de chaque
  épisode : `ecretage` (BLU, plateau ≥ 3 ms ET facteur de crête ≥ 2 dB : une porteuse ou un ton seul ne compte pas)
  et `surmodulation` (AM, `am_zero`). Seuils « station » (`PLATEAU_*`) : choisis pour ne pas alarmer sur deux tons
  lents ni sur la voix ; À RÉGLER sur l'essai réel de surmodulation volontaire (AN5a). Protocole :
  `docs/protocole-diffusion.md` § 3.3.
- **Page d'analyse (VPS)** : panneau « Oscilloscope (enveloppe RF) » : zone min–max, trait du maximum, plateaux de
  3 ms et plus en rouge, graduations en ms ; en direct, la trace de la dernière période ; sur une capture, calculée
  dans le navigateur depuis l'IQ (canal filtré comme l'écoute, continu gardé en AM / NFM) sur la période la plus forte
  du passage choisi, durée 20, 50, 200 ms ou 1 s ; événements « Écrêtage probable (plateau de n ms) » et
  « Surmodulation (enveloppe à zéro) » dans la liste.
- **Limites** : en mode B (station reçue), l'AGC et les filtres du récepteur peuvent créer ou masquer un plateau :
  indication seulement, jamais un verdict ; en mode A (montage étalonné, AGC coupé), l'oscilloscope voit l'émission
  telle qu'elle sort de l'émetteur.
- Essais : `tests/test_sdr_oscillo.py` ; page essayée dans Chromium (`tools/essai_page_analyse.py`,
  `tools/essai_capture_page.py` du dépôt du VPS).

## 36. Limitation et saturation en BLU, échelle de l'oscilloscope, vue d'ensemble fine (étape 529, station 0.392.0)

Essai réel de l'utilisateur (2026-12-16, capture LSB de 22 s, signal fort) : « Pas un seul instant de surmodulation.
Statistiquement c'est surprenant. Est-ce que l'oscillo affiche bien les bonnes données ? » ; puis « oui, fais les trois
corrections » et : « La vue du spectre n'est pas exploitable […] il ne faut pas confondre un OM qui module correctement
avec un signal audio large (100-3500 Hz) et un ampli qui sature à cause d'un dépassement d'ALC ».

- **Diagnostic (capture réelle)** : la trace était juste (enveloppe du canal filtré), mais rapportée à la crête de
  CHAQUE période (toutes les traces touchent 100 %). Plus long plateau à 95 % : 0,7 ms en médiane, 1,7 ms au plus :
  le seuil de 3 ms ne pouvait jamais se déclencher. En BLU, les filtres de l'émetteur et du récepteur arrondissent les
  plateaux : ce n'est pas un détecteur. Les 10 plus hautes crêtes de chaque seconde étaient au même niveau à 0,15 à
  0,5 dB près (limiteur qui travaille), facteur de crête 7,6 dB.
- **Banc (voix simulée, à confirmer sur de vrais signaux)** : écart des 10 plus hautes crêtes : voix nette 0,85 dB,
  ALC 0,24, processeur 0,22, audio large 0,81 ; remontée hors canal aux crêtes : voix nette −6,4 dB, audio large
  −0,6, ALC −2,1, processeur −6,3, ampli saturé léger +18, fort +23 ; capture réelle 0,32 dB et −0,6 dB (−2,5 en
  médiane dans le moteur, +1,0 au plus) : limitation, pas de saturation. Un limiteur TRÈS rapide (attaque 2 ms, 8 dB
  de réduction) module lui-même le signal et crée une vraie remontée : signalée à juste titre.
- **Moteur** (`sdr/analyse.py`) : `ind.peak_sd_db` (plafond des crêtes, dernière seconde) et événement `limitation`
  (information, signal modulé seulement : facteur de crête ≥ 5 dB, car un ton, deux tons ou une porteuse ont un
  plafond naturel) ; `ind.sat_excess_db` / `sat_measurable` (remontée hors canal des deux côtés, trames de 10 ms sur
  3 s, comparée entre trames fortes et moyennes : un audio large, une fuite de porteuse ou de bande opposée restent
  proportionnels, une station voisine n'est pas corrélée au niveau) et événement `saturation` (alerte, 6 dB, fin sous
  3 dB) ; plus d'événement `ecretage`. Seuils « station », à régler sur l'essai réel de saturation volontaire.
  Coût : 3 ms par période de 250 ms (capture réelle, tour radio).
- **Page d'analyse (VPS)** : choix « Échelle » de l'oscilloscope (100 % = crête de la période, ou crête des 10
  dernières secondes, en direct et sur une capture) ; indicateurs « Plafond des crêtes » (« limiteur actif » sous
  0,5 dB) et « Saturation » (« saturation probable » à partir de 6 dB, « rien au-dessus du bruit » si non
  mesurable) ; événements « Limitation » et « Saturation probable de l'amplificateur » ; légende réécrite (BLU : la
  saturation se juge sur l'indicateur et les épaules des deux côtés du canal, pas sur la largeur). Vue d'ensemble d'une
  capture : waterfall recalculé depuis l'IQ (une colonne par pixel, canal et une largeur de canal de chaque côté,
  limites du canal en pointillés, repères en kHz) au lieu des lignes de la station (8 par seconde sur ±21,6 kHz,
  illisibles sur un passage d'une seconde).
- **Observation sur la capture réelle** : de l'énergie suit la voix du côté OPPOSÉ (au-dessus de la porteuse en LSB,
  bande opposée −33 dB) ; proportionnelle au niveau, donc linéaire : réjection de bande opposée faible de l'émetteur
  ou artefact de réception, pas une saturation. À vérifier en mode A (§ 34).
- Essais : `tests/test_sdr_oscillo.py` (voix nette, processeur, audio large, ampli saturé, LSB) ; page dans Chromium
  avec une voix saturée simulée et la capture réelle (`tools/essai_page_analyse.py`, `tools/essai_capture_page.py`).

## 37. Lot AN5b : référence du son envoyé au poste, transfert XY (étape 530, station 0.393.0, page du VPS)

En mode A, la station connaît le son qu'ELLE envoie au poste : comparé à l'émission reçue par le SDR, il dit ce que la
chaîne d'émission AJOUTE (§ 8.3), là où le mode B ne peut que deviner.

- **Liaison** : la passerelle copie chaque trame de 20 ms écrite vers le poste (après la porte d'émission, `TxTap` :
  le micro du client, une rediffusion, la Breizh Audio Box ; rien quand la porte est fermée) au module SDR, en UDP
  local (« ORSR », jeton, numéro, instant d'écriture, 960 échantillons), seulement en mode A et pendant l'émission.
  Envoi sans attente et sans effet sur l'émission (test de panne : une erreur d'envoi n'arrête pas la diffusion).
  Le module horodate l'IQ avec la même horloge monotone.
- **Alignement** : origine de chaque flux = plus petit (arrivée − rang / 48 000) ; corrélation normalisée des
  enveloppes au pas de 1 ms sur 0 à 1 s, puis à l'échantillon près sur ±2 ms ; accroché à 0,7, suivi sur ±20 ms,
  décroché après 4 périodes sous 0,5. Un numéro sauté ou un trou de plus de 0,3 s = nouvelle émission (nouveau
  segment).
- **Mesures par période** : écart de fréquence et phase retirés (ajustement pondéré de la phase de reçu × conj(réf)
  par blocs de 10 ms) ; réponse de la chaîne H(f) = interspectre moyenné (α = 0,3, lissage ±8 cases, 16 384 points) ;
  émission prédite = H appliquée au signal analytique du son envoyé ; résidu → SINAD ; transfert XY (40 × 40,
  enveloppe prédite / reçue rapportées à la crête prédite, 0 à 125 %) ; compression à la crête = rapport médian
  reçu / prédit entre niveaux moyens (30 à 60 %) et crêtes (85 à 100 %) ; réponse par bande du spectre audio (0 dB =
  maximum de 300 à 2 700 Hz).
- **Banc** (`tests/test_sdr_an5b.py`, chaîne simulée : carte son en avance de 100 ms, poste, SDR, gigue, écart de
  6 Hz) : retard retrouvé à 1 ms près ; chaîne linéaire : SINAD 40 dB, compression 0, XY sur la diagonale ; ampli
  qui comprime (Rapp p = 2, commande 3) : SINAD 18 dB, compression 1,1 dB ; commande 6 : SINAD 10 dB, compression
  4 dB, le XY plie ; BLI ; sans référence : `absente` ; mode B : pas de port.
- **Page d'analyse (VPS)** : panneau « Transfert XY » (densité, diagonale en pointillés ; en mode B ou sur une capture,
  une phrase dit pourquoi il est vide), chiffres de la référence (retard, confiance, écart, SINAD, compression), réponse
  de la chaîne en pointillés sur le spectre audio ; 4 langues. Le serveur accepte des textes de 4 096 caractères.
- **Pas encore** : la référence n'est pas enregistrée dans les captures `.orxa` (lot suivant), ni rejouée par l'analyse
  refaite dans la station ; seuils de lecture (SINAD, compression) à fixer sur l'essai réel.

## 38. Charge du processeur en mode A (étape 531, station 0.394.0)

Essai réel de l'utilisateur (2026-12-16, station 0.393.0, mode A) : « Test mode A, saturation CPU » ; la page dit
« Station surchargée (processeur occupé à 95 %) » ; la passerelle a bridé le module SDR (ORT-6006, son du SDR coupé)
et la diffusion s'est arrêtée (ORT-6102).

- **Cause** (relevé sur minix-bzh, i3-N300, 8 cœurs) : dans le module SDR, le fil principal avait 6 s de processeur,
  les 7 fils d'OpenBLAS (bibliothèque de calcul de numpy, un fil par cœur) 20 s CHACUN. L'alignement de la référence
  (§ 37) faisait un produit matrice-vecteur (1 250 × 250) et des produits scalaires de 12 000 points à chaque période :
  OpenBLAS les répartit sur tous les cœurs, et ses fils attendent en TOURNANT À VIDE entre deux calculs. La mesure de
  la station porte sur tous les cœurs : 95 %.
- **Correction** : `trxstation/__init__.py` fixe `OPENBLAS_NUM_THREADS`, `OMP_NUM_THREADS`, `MKL_NUM_THREADS`,
  `BLIS_NUM_THREADS` à 1 avant tout import de numpy, pour TOUS les programmes de la station (une valeur donnée par
  l'environnement est gardée) ; l'alignement n'utilise plus de produit de matrices (`reference._ncc` : np.correlate et
  sommes cumulées, même résultat).
- **Mesure sur minix-bzh** (banc de `tests/test_sdr_an5b.py`, 6 s, programme lancé comme le module SDR) : avant,
  300 ms de processeur par période de 250 ms (8 fils) ; après, 21 ms (1 fil), soit 8 % d'un cœur. Sur la tour radio,
  la référence coûte 11 ms par période (21 avant).
- Essais : `test_numeric_code_runs_on_one_thread_per_program` (programme neuf, environnement sans réglage),
  `test_the_alignment_correlation_matches_the_direct_computation_without_matrix_products`.

## 39. Référence du mode A dans les captures (étape 532, station 0.395.0, page du VPS)

Suite du lot AN5b (§ 37) : une capture du mode A garde le son envoyé au poste, pour revoir le transfert XY et les
chiffres de la référence après coup, et pour qu'une analyse refaite (§ 32) les retrouve.

- **Enregistrement** (`sdr/capture.py`, `Recorder.note_ref`, `feed(…, at)`) : pendant la capture, chaque trame reçue
  de la passerelle (numéro, instant) et l'instant d'arrivée de chaque bloc d'IQ (horloge monotone, en secondes depuis
  le début de la capture). À la fin, le son est ramené à 16 kHz par FFT, chaque émission (numéros consécutifs) d'un
  seul tenant, sans retard ajouté : la BLU ne passe rien au-delà de 3 kHz, et 60 s restent sous 16 Mo (mesuré :
  14,8 Mo pour 58 s, dont 1,6 Mo de référence et 2,1 Mo de résultats ; 70 s de trames au plus).
- **Rejeu** (`capture.process`) : le traitement donne au moteur l'IQ par les mêmes blocs qu'en direct, chacun avec son
  instant, et les trames remontées à 48 kHz au rythme de leur arrivée : l'alignement se refait comme en direct. C'est
  le son à 16 kHz du fichier qui sert, au traitement comme à une analyse refaite : mêmes résultats (test).
- **Fichier** : `ref.bin`, `ref.json`, `manifest.ref`, `summary.ref` (`docs/protocole-diffusion.md` § 5) ; mode B,
  émission au micro du poste ou ancienne capture : rien de tout cela, et le fichier reste lisible.
- **Page d'analyse (VPS)** : sur une capture, le panneau « Transfert XY » montre le passage choisi (médianes du
  retard, de la confiance, de l'écart, du SINAD et de la compression ; réponse moyenne de la chaîne en pointillés sur
  le spectre audio ; XY = moyenne des périodes) ; sans référence dans le fichier, une phrase dit pourquoi.
- **Page, corrections relevées par l'utilisateur (2026-12-16)** : une capture du mode A affichait le bandeau du mode B (celui de l'analyse en direct) : le bandeau suit désormais `analysis_mode` du fichier ; « Tout voir » ne remettait que la vue d'ensemble à toute la durée, sans moyen de remettre le passage à zéro : il choisit désormais AUSSI toute la capture.
- **Lecture de la première capture réelle du mode A** (27 430 kHz USB-D, filtre de 3 kHz, station 0.394.0, sans référence) : pas de saturation (remontée hors canal −4,5 à +2,9 dB), SM.1541 respecté (marge 20 à 27 dB, 6 dB sur un passage), largeur occupée 2,7 à 2,8 kHz (limite IARU 2,7 kHz dépassée par moments : USB-D et son de 59 Hz à 3 kHz) ; son envoyé très chargé en graves (crête vers 300 Hz, ronflette 150 Hz signalée) ; bande opposée −30 à −35 dB et porteuse −42 dBc, collées à la porteuse ; jupes symétriques qui suivent le niveau (−51 dB à 3,2 kHz, −64 dB à 6 kHz, −68 dB à 10 kHz de la crête, fond à −73 dB) : bruit de phase ou bruit large de la chaîne (émetteur ou SDR), pas une saturation ; la porteuse pure (AN5c) dira lequel.
- **Échelle fixe du waterfall en dBc** (demande de l'utilisateur, 2026-12-16, page du VPS seulement) : l'échelle automatique peignait en orange un silence (bruit de micro) faute de signal plus fort, et changeait de couleurs d'un instant à l'autre. Choix « Échelle » : 0 à −60, −80 (par défaut) ou −100 dBc, ou automatique (gardé dans le navigateur) ; niveau de chaque case rapporté à la crête (PEP) la plus forte des 20 dernières secondes (capture : de toute la capture), en direct, sur le passage et sur la vue d'ensemble d'une capture ; sans PEP connue, repli sur l'automatique.
- Essais : `tests/test_sdr_an5b_capture.py` (rejeu, analyse refaite identique, ampli qui comprime, mode B, fichiers
  abîmés refusés, taille de 60 s, trames remises à la capture par le module SDR) ; page dans Chromium (capture du mode
  A simulée, capture réelle du mode B).

## 40. Essai deux tons et porteuse pure (lot AN5c, étape 533, station 0.396.0, page du VPS)

Mesure propre de l'intermodulation (§ 10.3), et réponse à la question laissée au § 39 : les jupes vues sur la voix
viennent-elles de l'émetteur ou du SDR ?

- **Signal d'essai** (page de la station, rubrique « Signal d'essai (deux tons, porteuse) », opérateurs seulement) :
  deux tons de 1 100 et 1 700 Hz (UIT-R SM.1541, annexe 9, note 1), deux tons de 700 et 1 900 Hz (ARRL) ou un ton de
  1 000 Hz (porteuse pure en BLU) ; niveau = crête du signal complet, −6, −10 ou −20 dBFS. Il ne prend JAMAIS
  l'émission : l'opérateur passe en émission comme d'habitude (toggle, mêmes refus, battements, TOT) ; « Envoyer à la
  prochaine émission » (ou « Envoyer maintenant » pendant une émission) ; pendant l'émission CONFIRMÉE, le signal
  remplace le micro ; arrêt net à la fin de l'émission (STOP, TOT, coupure), une émission au plus ; « Arrêter » rend
  le micro sans couper l'émission. Le signal passe APRÈS le limiteur et l'écrêtage doux de la chaîne de voix (la
  tangente hyperbolique fabriquerait à elle seule une IMD3 vers −30 dB) et n'est pas joué sur l'appareil. Limite :
  l'Opus de la liaison et le traitement du poste (compresseur, filtres) sont dans la mesure.
- **Reconnaissance** (`trxstation/sdr/tones.py`, toutes les périodes à l'état « mesure en cours », tous les modes) :
  fenêtre de Blackman-Harris à 4 termes sur la période entière (12 000 échantillons, 4 Hz par case, lobes secondaires
  à −92 dB) ; deux tons (BLU seulement) = deux raies à moins de 3 dB l'une de l'autre, espacées de 100 à 3 000 Hz,
  qui portent ensemble au moins 90 % de la puissance du canal ; porteuse = une raie à 95 % au moins, la suivante à
  plus de 17 dB dessous (seuils « station »). La parole n'est jamais reconnue (essai : cinq raies, bruit coloré).
  Spectre moyenné (poids 0,3 de la nouvelle période) tant que l'essai ne change pas (raies à moins de 20 Hz).
- **Deux tons** : produits d'ordre 3, 5, 7 et 9 de part et d'autre (f1 − k·Δ, f2 + k·Δ), le pire côté, par rapport
  à UN ton et en dBc PEP (un ton − 6,02 dB, comme l'ARRL) ; « sous le bruit » à moins de 3 dB du bruit dans la
  largeur d'une raie. Banc : deux tons propres, produits sous −100 dB ; ampli de Rapp, IMD3 −29,5 dB par ton,
  IMD5 −47 dB, IMD7 −61 dB ; produit connu injecté à −30 / −40 dB retrouvé à 0,3 dB près.
- **Porteuse pure** : bruit de part et d'autre à 1, 2, 5, 10 et 20 kHz en dBc/Hz (moyenne de ±10 % de l'écart,
  50 Hz au moins), plancher de la mesure `floor_dbc_hz` (20e centile du spectre lissé sur 256 Hz) ; une valeur à
  moins de 3 dB du plancher est marquée « plancher » : limite du SDR, pas de l'émetteur. Banc : bruit blanc connu
  retrouvé à 1 dB près ; bruit de phase en 1/f² qui baisse de 19 dB entre 1 et 10 kHz.
- **Protocole** : champ `tones` (`docs/protocole-diffusion.md` § 3.3) ; résumé `summary.tones` des captures.
- **Page d'analyse (VPS)** : panneau « Essai deux tons ou porteuse pure », visible seulement quand un essai est
  reconnu, en direct comme sur le passage choisi d'une capture (médianes), 4 langues.
- **Application Android** : pas de générateur dans ce lot (SUIVANT).
- Essais : `tests/test_sdr_an5c.py`, `tests/js/voice_test.js` (signal d'essai : jamais hors émission, après le
  limiteur, micro fermé, arrêt net à la fin de l'émission), page du VPS dans Chromium (direct et capture, 4 langues).
- **À faire sur le vrai matériel** : deux tons à 80, 25 et 10 W sur charge fictive (IMD3 attendu vers −25 à −35 dBc
  PEP sur un PA de 100 W) ; porteuse pure à 25 W pour dire d'où viennent les jupes de la voix (§ 39).
