# SDR multicanal et bus de canaux : cahier des charges (lot MC0)

Version 1.0 (étape 583, 2026-12-17). Aucun code.
v1.1 (étape 584, 2026-12-17) : MQ1 et MQ2 répondues OUI (décisions 10 et 11) ; lot MC1 FAIT (§ 16) ; précision du
§ 4.4 : la cadence et le format de sortie appartiennent à l'ABONNEMENT, pas au canal. Contrat commun à TOUS les usages qui écoutent quelque chose : écoute
d'un QSO, FT8 (`docs/ft8-cahier-des-charges.md` § 5.1), SSTV (cahier SS0 à écrire), enregistrement, diffusion,
analyse, et les modes numériques à venir. Il complète le cahier du SDR (`docs/sdr-cahier-des-charges.md` § 2.4.3,
§ 5, § 7, § 16.1), qui reste valable pour tout ce que ce cahier ne change pas.

Origine : conversation SSTV du 2026-12-17. En cherchant d'où la SSTV recevrait ses images (poste ou SDR), l'utilisateur
a demandé que le SDR puisse démoduler PLUSIEURS fréquences de sa bande, dans des modes différents, chacune
alimentant un USAGE. FT8 et SSTV sont EN PAUSE côté code jusqu'à ce que ce contrat soit figé (décision du
2026-12-17) ; ils reprennent ensuite sur le canal du poste (`rig`) pendant que le moteur SDR se refait.

## 1. Décisions de l'utilisateur (2026-12-17)

1. **Plusieurs démodulateurs dans la bande du SDR**, de modes différents, chacun fournissant un flux à un usage :
   écouter un QSO, décoder FT8, décoder SSTV, d'autres modes numériques plus tard.
2. **La seule limite est la puissance de calcul de l'ordinateur de la station.** Aucun plafond arbitraire : un refus
   seulement quand la machine sature, annoncé clairement.
3. **Pendant une émission du poste, tous les canaux SDR sont brouillés** ; l'opérateur le sait. Rien n'est interdit
   pour cette raison ; les trames sont marquées (§ 7).
4. **On ne se limite pas aux SDRplay.** D'autres SDR arrivent (exemple : RX-888, qui numérise tout le décamétrique
   d'un bloc). Aucun appareil précis n'est exigé maintenant ; le contrat décrit des TYPES de sources.
5. **Aucun choix « par simplicité » qui bloquerait plus tard.** Le contrat ne dépend d'aucun moteur.
6. **Une source qui ne fonctionne simplement que sous Linux ne sera prise en charge que sous Linux.**
7. **Toutes les bandes à la fois** (par exemple 80 m à 17 m) doivent rester possibles, sur une machine puissante et
   avec le matériel qui le permet (§ 3.2).
8. **SSTV : source de réception `rig` (défaut), `sdr` ou `both`** (`[sstv] rx_source`, cahier SS0).
9. **FT8 et SSTV en pause côté code jusqu'au contrat MC0 figé** (ce cahier), pas jusqu'au nouveau sdr-core.
10. **MQ1 (= Q10 du cahier FT8), oui** : pendant une analyse du signal qui reconfigure un SDR, la veille FT8 / SSTV de
    CE SDR est suspendue (`source_reservee`) puis reprend ; le canal du poste continue (§ 9).
11. **MQ2, oui** : quand plus aucun opérateur n'utilise une source `tuned`, un usage de veille peut la recaler sur sa
    fréquence si son réglage le demande (§ 8.1).

Décisions du cahier FT8 reprises ici (décisions 17 à 20, § 5.1 de ce cahier-là) : émission décidée sur la source du
poste seule ; créneaux du SDR ignorés pendant une émission du poste et 1 s après ; canal à retirer ou déplacer pour
décaler la bande du SDR ; priorité du processeur au poste.

## 2. Vocabulaire

| Mot | Sens |
|---|---|
| **Source** | ce qui fournit des échantillons : le poste (sa carte son), un SDR, plus tard une autre station |
| **Moteur** | le programme qui tire des canaux d'une source : la passerelle pour le poste, `sdr-core` pour un SDR, peut-être un moteur tiers (§ 11) |
| **Vue** | la fenêtre d'une source montrée à l'opérateur (centre, largeur, zoom du waterfall) ; elle ne démodule rien |
| **Canal** | une fréquence absolue, un mode, une largeur, une cadence de sortie ; produit un flux de trames horodatées |
| **Usage** | un consommateur branché sur un canal : écouter, FT8, SSTV, enregistrer, diffuser, analyser… |
| **Bus de canaux** | le service de la station qui ouvre les canaux à la demande des usages et leur distribue les trames |

Un canal existe tant qu'au moins un usage y est branché ; plusieurs usages peuvent partager un canal identique (même
source, fréquence, mode, largeur, cadence). Le poste est une source comme une autre, avec UN canal : `rig`.

## 3. Sources

### 3.1 Types de sources

| Type | Exemples | Accord | Échantillons | Plage |
|---|---|---|---|---|
| `rig` | carte son du poste | celui du poste (la station le LIT, ne le change jamais pour un usage) | son démodulé par le poste, 48 kHz | un canal, à la fréquence du poste |
| `tuned` | SDRplay, RTL-SDR, Airspy | centre réglable | IQ complexes | quelques MHz autour du centre |
| `direct` | RX-888 et successeurs, SDR à échantillonnage direct | aucun : tout est numérisé | réels (souvent 16 bits, plusieurs dizaines de Méch/s) | fixe, par exemple 0 à 30 MHz |
| `remote` (plus tard) | canal d'une autre station (monitoring) | celui de l'autre station | son ou IQ | un ou plusieurs canaux |

### 3.2 Descripteur d'une source

Chaque moteur publie, pour chaque source, un descripteur (lu par le bus, la page et l'application) :

- `id` : nom court et stable (`rig`, `sdr` pour le SDR actuel ; le nom de l'élément `[[sdr]]` quand il y en aura
  plusieurs, § 12) ;
- `type` : `rig`, `tuned`, `direct`, `remote` (liste ouverte : un type inconnu est montré mais pas utilisé) ;
- `ranges` : plages couvertes en ce moment, en Hz absolus (une `tuned` : centre ± demi-bande utile ; une `direct` :
  sa plage fixe) ;
- `sample_rate`, `sample_kind` (`real` ou `complex`), `bits` ;
- `modes` : modes de canal que le moteur sait produire (§ 4.2) ;
- `platforms` : systèmes où ce type de source est pris en charge (décision 6) ;
- `clock` : qualité de l'heure de ses échantillons (§ 6.2) ;
- `state` : `ok`, `absente`, `reservee` (§ 9), `saturee`, `panne`.

Toutes les bandes à la fois (décision 7) : soit une source `direct` qui couvre la plage, soit plusieurs sources
`tuned` (une par bande). Le bus rattache chaque canal à une source qui couvre sa fréquence ; le choix est
automatique quand une seule convient, demandé quand plusieurs conviennent (§ 4.3).

## 4. Canaux

### 4.1 Demande d'un canal

Un usage demande un canal par :

| Champ | Contenu | Règle |
|---|---|---|
| `source` | `id` d'une source, ou `auto` | `auto` = la source qui couvre la fréquence (§ 4.3) |
| `freq_hz` | fréquence ABSOLUE, entier (64 bits) | jamais relative au centre d'une source |
| `mode` | § 4.2 | doit être dans `modes` de la source |
| `bw_hz` | largeur du filtre | bornée par le moteur ; refus motivé au-delà |
| `out_rate` | 8 000, 12 000, 16 000, 24 000 ou 48 000 Hz | FT8 : 12 000 ; SSTV : 12 000 ; écoute : 48 000 |
| `out_format` | `pcm16` (son mono int16), `f32` (son mono float32) ou `iq32` (IQ complexe float32) | `iq32` pour un décodeur ou l'analyse qui démodule lui-même |
| `usage` | catégorie (§ 8) et nom de l'usage (`ft8`, `sstv`, `listen:<opérateur>`…) | sert aux priorités et à l'affichage |
| `agc` | `on` / `off` / `slow` | décodeurs : `slow` ou `off` conseillé (un AGC rapide abîme le SNR mesuré) |

Pour la source `rig`, seuls `out_rate` et `out_format` (`pcm16` / `f32`) comptent : fréquence, mode et largeur sont
ceux du poste, recopiés dans l'état du canal.

### 4.2 Modes de canal

Liste ouverte : `usb`, `lsb`, `cw`, `am`, `sam`, `nfm`, `wfm`, `iq`. Un mode inconnu d'un moteur est refusé
(`mode`). Un nouveau mode s'ajoute sans changer le contrat.

### 4.3 Choix de la source

- `source` explicite : refus (`hors_plage`) si sa plage ne contient pas la fréquence.
- `auto` : la source dont la plage contient la fréquence ; plusieurs : `rig` d'abord si le poste y est, puis la
  source qui en a le moins sur les bras ; aucune : refus `aucune_source`.
- Un usage en veille (FT8, SSTV) garde sa demande : si la source devient disponible plus tard, le canal s'ouvre
  de lui-même (état `en_attente` jusque-là).

### 4.4 Identité d'un canal

`id` = `<source>:<n>` (`sdr:2`, `hf:5`) ; le canal du poste s'appelle `rig`. Un canal = source + fréquence + mode +
largeur ; la cadence et le format de sortie sont ceux de chaque ABONNEMENT (deux usages du même canal à 12 et 48 kHz
partagent le canal, chacun sa conversion ; `sample_index` compte depuis l'ouverture du canal, à la cadence de la
trame : l'index à 48 kHz vaut 4 fois celui à 12 kHz). Un numéro n'est pas réutilisé tant que la
passerelle tourne. C'est le nom que le cahier FT8 appelle `source` dans `ft8_decodes`.

### 4.5 États d'un canal

| État | Sens |
|---|---|
| `actif` | trames produites |
| `en_attente` | demande gardée, aucune source ne convient encore |
| `suspendu` | trames arrêtées, motif dans `reason` : `hors_plage` (la vue d'une source `tuned` a bougé), `source_absente`, `source_reservee` (§ 9), `charge` (§ 10) |
| `refuse` | motif dans `reason` : `mode`, `largeur`, `hors_plage`, `aucune_source`, `charge`, `droits` |

Chaque passage en `suspendu` ou `refuse` est dit par un code ORT (attribué au lot qui l'émet, § 14 ; un code n'est
jamais réutilisé). Un passage de `suspendu` à `actif` aussi (code de reprise), pour que l'usage sache qu'il y a un
trou.

## 5. Trames

### 5.1 Contenu (figé)

Chaque trame porte :

| Champ | Type | Sens |
|---|---|---|
| `channel` | texte | `id` du canal |
| `seq` | entier 32 bits | numéro de trame du canal ; un saut = trame perdue |
| `sample_index` | entier 64 bits | index, à la cadence de SORTIE du canal, du premier échantillon de la trame, compté depuis l'ouverture du canal ; continu sauf trou marqué |
| `utc_ns` | entier 64 bits | heure UTC (ns depuis 1970) à laquelle le premier échantillon est arrivé À L'ANTENNE : retard de capture et de filtrage du moteur déjà retranchés |
| `rate` | entier | cadence de sortie (Hz) |
| `format` | `pcm16`, `f32`, `iq32` | |
| `freq_hz`, `mode`, `bw_hz` | | valeurs EN VIGUEUR pour cette trame (le canal `rig` suit le poste : un changement de fréquence apparaît à la trame près) |
| `flags` | bits | `tx` (émission du poste en cours ou dans la seconde qui suit, § 7), `gap` (échantillons manquants juste avant), `overload` (saturation de la source), `clip` (écrêtage dans le moteur), `resumed` (première trame après une suspension) |
| `samples` | | 20 ms par défaut (240 échantillons à 12 kHz, 960 à 48 kHz) |

Le cahier FT8 (§ 5.1) demandait : son à 12 kHz, heure des échantillons, fréquence affichée, nom de la source, retard de
capture propre. Tout y est : `rate`, `utc_ns` (retard déjà retranché, l'usage n'a plus de `rx_latency_ms` à gérer),
`freq_hz`, `channel`.

### 5.2 Deux formes d'un même contrat

- **Dans la passerelle** (usages écrits en Python, comme le moteur FT8 et la SSTV) : un abonnement au bus
  (`subscribe(demande) -> abonnement`) qui rend des objets `Frame` portant les champs du § 5.1, dans une file bornée
  qui jette la plus ancienne (un usage lent ne ralentit jamais la capture ; la perte est vue par `seq`).
- **Entre processus** (moteurs SDR vers la passerelle, usages externes plus tard) : trames `ORS2` (§ 5.3).

Le bus convertit l'une en l'autre ; un usage ne sait pas si son canal vient de la carte son, de `sdr-core` ou d'un
autre moteur.

### 5.3 Trames `ORS2` entre processus

- Successeur de `ORS1` (sortie de `sdr-core`) et de `ORSA` (son du SDR vers la passerelle) : en-tête versionné
  avec sa longueur, donc un type inconnu est sauté sans casser le flux ; jeton du module comme `ORSA`.
- Transport LOCAL seulement : tube ou socket de la machine, ou UDP sur 127.0.0.1 authentifié par le jeton comme
  aujourd'hui. Jamais d'adresse réseau, jamais de multicast sur une interface réseau.
- Octets exacts, petit-boutiste, et vecteurs d'essai (`tests/protocol/`) : figés au lot MC1 qui les livre ; ils
  portent EXACTEMENT les champs du § 5.1.
- `ORS1` et `ORSA` restent compris tant que l'ancien `sdr-core` peut tourner (installation pas encore recompilée).

## 6. Horodatage

### 6.1 Exigences

- FT8 : heure juste à mieux qu'1 s au total ; le DT mesuré des messages en dépend (cahier FT8 § 8). Le bus garantit
  que `utc_ns` ne s'écarte pas de plus de 50 ms de la vérité AU-DELÀ de l'erreur de l'horloge du système (retards
  de capture mesurés et retranchés par chaque moteur).
- SSTV, écoute : continuité seulement (`sample_index`, `gap`).

### 6.2 Qualité de l'heure

Champ `clock` du descripteur de source : `system` (horloge du système, synchronisée ou non : état lu comme au § 8 du
cahier FT8), plus tard `gps` / `pps` (un SDR qui date ses échantillons lui-même). Un usage qui a besoin de l'heure
lit cette qualité ; le bus ne refuse rien pour une horloge douteuse (le FT8 décide de son côté, `ft8_clock`).

### 6.3 Retards

Chaque moteur mesure ses retards (capture de la carte son, tampons, filtres) et les retranche dans `utc_ns`. Le
retard de la carte son du poste (`rx_latency_ms`, mesuré au lot W1a du FT8) passe donc du moteur FT8 au bus.

## 7. Émission du poste

- L'état du PTT est celui de la passerelle (source de vérité). Toute trame produite pendant une émission du poste,
  et pendant 1 s après le retour en réception (décision 18 du cahier FT8), porte `tx`.
- **Le bus ne coupe aucun canal pour une émission** (décision 3). Chaque usage décide :
  - écoute d'un canal SDR par un opérateur : fondu vers le silence pendant l'émission, reprise 0,5 s après, comme
    aujourd'hui (`sdr_audio.py`) ;
  - FT8 : créneau ignoré s'il contient une trame `tx` (décision 18) ; la source `rig` ne décode pas sa propre
    émission ;
  - SSTV : question ouverte du cahier SS0 (image reçue pendant sa propre émission : gardée avec la mention, ou
    jetée).
- Le canal `rig` pendant une émission : le poste ne rend pas de son reçu ; trames `tx` (silence ou ce que rend la
  carte), jamais le son émis.
- La protection matérielle de l'entrée d'un SDR reste à la charge de l'opérateur (cahier du SDR § 13.2). Pour une
  source `direct` (large bande, sans présélection), le guide la présente comme un PRÉREQUIS : limiteur ou
  commutateur émission / réception sur l'entrée.
- Rien dans le bus ne peut déclencher une émission ni toucher au PTT : réception seule. Les règles de sécurité
  d'émission ne changent pas.

## 8. Usages et priorités

| Catégorie | Exemples | Priorité | Peut déplacer la vue d'une source `tuned` |
|---|---|---|---|
| `operateur` | écouter un QSO, waterfall | 1 | oui (§ 8.1) |
| `poste` | FT8 / SSTV sur le canal `rig` | 1 (décision 20 du cahier FT8 : le poste passe d'abord) | non concerné |
| `veille` | FT8, SSTV, autres décodeurs sur un canal SDR | 2 | jamais |
| `enregistrement`, `diffusion` | | 2 | jamais |
| `exclusif` | analyse du signal qui reconfigure la source, étalonnage | § 9 | par la prise exclusive seulement |

### 8.1 Déplacer la vue d'une source `tuned`

- Seul un opérateur déplace le centre d'une source `tuned` ; un usage de fond ne le fait jamais.
- Un déplacement qui ferait sortir de la plage des canaux ACTIFS d'autres usages est REFUSÉ avec la liste de ces
  canaux (décision 19 du cahier FT8) ; la page et l'application proposent « retirer ou déplacer ces canaux, puis
  déplacer ». Un canal de l'opérateur lui-même suit son geste.
- Quand plus aucun opérateur n'utilise la source, un usage de veille peut la recaler sur sa fréquence si ce réglage
  le demande (par exemple `[sstv] sdr_freq`) ; plusieurs veilles qui ne tiennent pas dans une même plage : la plus
  ancienne garde la source, les autres `en_attente`.
- Une source `direct` n'a pas de centre : la question ne se pose pas, la vue ne bouge que l'affichage.

## 9. Exclusivités

Aujourd'hui l'arbitre (`gateway/sdr_owner.py`) donne le SDR ENTIER à une diffusion avec analyse ou à l'étalonnage.
Désormais :

- Une prise exclusive ne vaut que pour un usage qui doit RECONFIGURER la source (décimation dans le RSP, filtre FI
  étroit, entrée d'antenne) : les canaux des autres usages sur CETTE source passent `suspendu` (`source_reservee`)
  et reprennent à la fin, avec `resumed`.
- Un usage qui n'a besoin que d'un canal `iq32` n'est pas exclusif : il prend un canal comme les autres.
- Proposition pour la question Q10 du cahier FT8 (canaux du SDR pendant une analyse du signal) : l'analyse
  ACTUELLE reconfigure le RSP (décimation, `--bw 300`), elle reste donc exclusive et suspend la veille FT8 / SSTV
  du SDR pendant sa durée ; le canal `rig` n'est jamais touché. Sur une source `direct`, l'analyse deviendra un
  simple canal `iq32` et ne suspendra plus rien. À confirmer par l'utilisateur (§ 15).

## 10. Charge du processeur

- Admission : avant d'ouvrir un canal, le moteur estime son coût (mesuré, pas supposé) ; au-delà du plafond de
  charge, refus `charge` avec ce qui occupe la machine. Pas de plafond de NOMBRE de canaux (décision 2).
- Bridage (cahier du SDR § 2.3, `sdr/load.py`) : le cran « canaux parallèles » prévu s'insère avant le waterfall,
  dans cet ordre : canaux `veille` les plus récents suspendus d'abord (`charge`), puis les seconds passages des
  décodeurs (jt9 du FT8), puis `enregistrement` ; jamais les canaux `operateur` ni `poste` avant les autres
  (décision 20 du cahier FT8). Hystérésis comme aujourd'hui.
- Les décodeurs tournent en sous-processus à priorité basse (cahier du SDR § 5) ; un décodeur qui plante ne fait
  jamais tomber le bus.

## 11. Moteurs

### 11.1 `sdr-core` aujourd'hui (version 1.6, `trxstation/sdr/core/sdr_core.c`)

Ce qui l'empêche aujourd'hui d'être le moteur de ce contrat :

1. UN démodulateur, en variables globales (`g_mode`, structure `D`) ; zoom (`Z`) et mesures aussi.
2. Centre du SDR, waterfall et fréquence écoutée liés (`freq` accorde le tuner) : il faut séparer source, vue et
   canaux (§ 2).
3. Entrée IQ complexe int16 seulement ; anneau de 2 M échantillons (1 s à 2 MHz, 32 ms pour une source `direct`).
4. Trames `ORS1` sans numéro de canal ni heure UTC.
5. Un seul fil de calcul. Mesures du § 16.1 du cahier du SDR (i3-N300) : canaliseur par FFT, 16 canaux à 2 MHz =
   41 % d'un cœur ; à 8 MHz, limite atteinte. Une source `direct` (≈ 65 Méch/s réels) demande un canaliseur
   multifil optimisé et une machine bien plus puissante.

### 11.2 Évolution : moteur libre, contrat fixe

- `sdr-core` 2 (lots MC2, MC4) : N canaux, séparation source / vue / canaux, canaliseur par FFT (overlap-save)
  partagé, plusieurs fils, entrée réelle ou complexe, trames `ORS2`. Il garde tout ce qu'il fait déjà (waterfall,
  vrai zoom, NB, IQ de l'analyse, étalonnage, mesures).
- Un moteur tiers reste possible pour un type de source, à condition de produire le contrat : candidat connu pour
  les sources `direct`, ka9q-radio (Phil Karn, KA9Q, GPL-3, Linux seulement, éprouvé avec le RX-888 et des centaines
  de canaux). Il parle par multicast IP : utilisable SEULEMENT s'il peut être confiné à la machine (à vérifier ;
  sinon écarté). Programme séparé, compatible AGPL.
- Le choix du moteur d'un type de source se fait SUR MESURE, par un essai hors dépôt comme S0 (novembre 2026),
  quand le matériel existera (§ 14, MC4). Décision 6 : une source simple seulement sous Linux ne sera prise en
  charge que sous Linux (pilotes Windows d'un RX-888 : ExtIO_sddc / libsddc existent, licence et qualité à
  vérifier à ce moment).

## 12. Configuration

- Aucun nouveau réglage dans ce lot. Les usages de veille portent leurs propres réglages dans leurs sections
  (`[ft8]`, `[sstv] rx_source`, `[sstv] sdr_freq`…), écrits par leur lot.
- Plusieurs SDR : `[sdr]` deviendra la liste `[[sdr]]` (cahier du SDR § 2.4.3 : nom court par SDR, migration
  automatique, un processus moteur par SDR) au lot MC3. Rien « à moitié » avant.
- Plafond de charge : `[sdr] max_cpu_pct` existant, puis par source.

## 13. Clients (page, application)

- État publié (noms provisoires, figés au lot qui les livre, `docs/protocole.md`) : sources (descripteurs), canaux
  (id, usage, fréquence, mode, état, motif, charge estimée).
- Page et application : canaux actifs marqués sur le waterfall (couleur par usage), liste des canaux avec qui les
  utilise ; refus et suspensions dits dans la langue de l'opérateur (textes des clients, 5 langues).
- Un client ancien ne voit que ce qu'il voit aujourd'hui : écoute du SDR et waterfall inchangés.

## 14. Découpage en lots

| Lot | Contenu | Débloque |
|---|---|---|
| MC0 | ce cahier | reprise du FT8 (W1b) et de la SSTV (SS0, SS1a) sur le canal `rig` |
| MC1 | bus de canaux dans la passerelle : source `rig`, `subscribe`, `Frame` (§ 5.1), horodatage avec retard retranché, `tx` / `gap` / `resumed`, état des canaux ; octets d'`ORS2` et vecteurs d'essai ; tests (source factice, trous, émission, horloge) | FT8 W1b, SSTV SS1a |
| MC2 | `sdr-core` 2 sur UNE source `tuned` (le SDRplay ou le RTL-SDR actuel) : N canaux, source / vue / canaux séparés, canaliseur par FFT multifil, `ORS2`, admission et bridage, refus de déplacement (§ 8.1), exclusivité restreinte (§ 9) ; page et application. Découpé en MC2a à MC2d (§ 17) | FT8 W4, SSTV par le SDR |
| MC3 | plusieurs sources : `[[sdr]]`, un moteur par SDR, choix `auto` (§ 4.3) | toutes les bandes par plusieurs SDR |
| MC4 | sources `direct` (large bande) : essai hors dépôt avec le matériel (moteur `sdr-core` ou tiers, Linux / Windows), puis intégration | toutes les bandes par un seul SDR |
| MC5 | usages en processus séparés par `ORS2` (décodeurs tiers), si un usage le demande | |

MC1 est court et passe en premier ; MC2 à MC4 se font à côté, sans bloquer les usages, qui n'ont rien à changer quand
leurs canaux passent du poste au SDR.

Tests exigés dès MC1 : source factice à heure connue (horodatage à la tolérance du § 6.1), trous et `seq`, trame `tx`
pendant et 1 s après une émission simulée, usage lent qui ne ralentit pas la capture du poste, file bornée, état et
motifs des canaux, vecteurs `ORS2`.

## 15. Questions à l'utilisateur (MQ1 et MQ2 répondues le 2026-12-17 : décisions 10 et 11)

- **MQ1 (= Q10 du cahier FT8)** : pendant une analyse du signal qui reconfigure le SDR, la veille FT8 / SSTV de CE SDR
  est suspendue puis reprend (§ 9) ; le canal du poste continue. D'accord ?
- **MQ2** : un usage de veille peut-il recaler une source `tuned` quand plus aucun opérateur ne l'utilise (§ 8.1) ?
  Proposé : oui, si le réglage de l'usage le demande.

## 16. Lot MC1 FAIT (étape 584, station 0.445.0)

- `trxstation/channels/` : `frames.py` (trame `Frame` du § 5.1, format `ORS2` du § 5.3, octets décrits en tête du
  fichier ; vecteurs `tests/protocol/channels_vectors.json`), `bus.py` (`ChannelBus`, `ChannelRequest`,
  `Subscription` : file bornée qui jette la plus ancienne, états et motifs du § 4.5, demandes en attente de leur
  source, drapeau `tx` pendant l'émission et `TX_HOLD_S` = 1 s après, une erreur d'usage ou de conversion n'arrête
  jamais la source), `resample.py` (48 kHz vers 8 / 12 / 16 / 24 / 48 kHz, filtre à phase linéaire continu d'une
  trame à l'autre, retard du filtre retranché de l'heure), `rig.py` (source `rig`).
- Source `rig` : copie de `RxHub` (après gain et limiteur, avant FreeDV et SELCALL) ; heure à l'antenne = minimum
  glissant sur 10 s de `arrivée - retard de capture - position`, la carte livrant en retard et jamais en avance (suit
  aussi la dérive entre les horloges) ; retard de capture lu sur PortAudio (`SoundDeviceSource.latency`) ; trames
  jetées par la file de la carte = trou et saut d'index ; décrochage PortAudio = drapeau `gap` ; carte absente =
  canal `suspendu` (`source_absente`), puis `resumed` + `gap`.
- Passerelle : `gateway/main.py` `_start_channels` ; bus dans `pipeline.channels` et `manager.channels` ; `tx` lu
  dans l'état du PTT (émission de la station ou au micro du poste ; état illisible = marqué). Aucun réglage, aucune
  commande client, aucun code ORT nouveau (une erreur interne réutilise ORT-3007).
- Tests `tests/test_channels_mc1.py` : vecteurs, conversion sans repliement (> 60 dB), heure d'un clic retrouvée à
  moins de 2 ms avec et sans retard de capture (contrat : 50 ms), indexes cohérents entre deux cadences, émission
  marquée pendant et 1 s après, état du PTT illisible, trous, carte absente puis revenue, usage lent, erreurs, attente
  d'une trame, branchement dans la passerelle.
- Pour les usages (FT8 W1b, SSTV) : `bus = manager.channels` ; `sub = bus.subscribe(ChannelRequest("ft8",
  category="poste", out_rate=12000))` ; `frame = await sub.get()` ; `sub.close()` à la fin. Le retard de capture
  (`rx_latency_ms` du cahier FT8) est déjà retranché dans `utc_ns`.
- Reste à mesurer sur le vrai matériel : l'écart réel entre `utc_ns` et l'heure UTC (DT médian des messages FT8 au lot
  W1b, qui dira si le retard annoncé par PortAudio suffit ou s'il faut une correction réglable).

## 17. Découpage de MC2 (étape 621, 2026-12-29 : « MC2 puis SS6 », utilisateur)

| Sous-lot | Contenu | Débloque |
|---|---|---|
| MC2a | FAIT (étape 621, § 17.1) : canaux de fond dans `sdr-core` 1.7 (un démodulateur par canal, à côté de l'écoute), heure à l'antenne, trames de type 5, action `channel` du module, trames `ORS2` vers la passerelle, source `sdr` du bus | SSTV SS6 (réception par le SDR), FT8 par le SDR |
| MC2b | FAIT en partie (étape 623, § 18) : canaliseur par FFT (overlap-save) partagé, ADMISSION (refus `charge` d'après la charge mesurée) ; MC2b-2a (plusieurs fils) FAIT à l'étape 646 (§ 21), arrêté par défaut faute de gain ; reste la sortie `iq32` (MC2b-2b, quand un usage la demandera) | beaucoup de canaux à 8 MHz |
| MC2c | FAIT (étape 624, § 19) : refus de déplacer la vue d'une source `tuned` qui porte des canaux (§ 8.1), exclusivité restreinte de l'analyse (§ 9), recalage par une veille quand plus personne n'utilise le SDR (décision 11) | veille sûre en l'absence d'opérateur |
| MC2d | FAIT pour la page (étape 627, § 20) : canaux marqués sur le waterfall, liste des canaux et de leurs usages, refus et suspensions dits (5 langues) ; application : avec le waterfall du SDR (lot S1c du cahier du SDR) | |

### 17.1 Lot MC2a FAIT (étape 621, station 0.478.0)

- `sdr-core` 1.7 (`trxstation/sdr/core/sdr_core.c`) : commandes `chan open ID HZ MODE BW AGC` (mode USB / LSB / CW /
  AM / NFM, largeur en Hz, AGC 0 hors service, 1 lente, 2 normale) et `chan close ID` ; 32 canaux au plus (borne de
  mémoire, l'admission vient en MC2b) ; chaque canal = mélange, décimation (`msresamp`), filtre et démodulation à
  48 kHz, gain fixe, sans rien changer à l'écoute ni au waterfall. Canal hors de la bande utile (centre ± fs/2 ×
  0,95) : `suspendu` / `hors_plage`, repris (`actif`, drapeau `resumed`) quand le centre revient ; un `freq` réaccorde
  tous les canaux. Événements `{"t":"event","name":"chan","id","state":ouvert|suspendu|actif|ferme|refuse,"reason",
  "freq"}` ; champ `chans` de `status`.
- Heure à l'antenne (§ 6) : origine de l'horloge des échantillons = minimum sur deux fenêtres de 10 s de
  `heure du système - position / fs` au moment où chaque bloc arrive dans l'anneau (le SDR livre en retard, jamais
  en avance) ; échantillons perdus (anneau plein, trous `firstSampleNum` du SDRplay) ajoutés à la position ; retard
  du filtre et de la décimation retranché. Essai sur minix-bzh avec un fichier IQ : arrivée - heure à l'antenne de
  25 à 115 ms, jamais négative ; `sample_index` continu après une reprise.
- Trame de type 5 : en-tête `<IIQqd` (id, drapeaux gap 2 / overload 4 / clip 8 / resumed 16, index du premier
  échantillon depuis l'ouverture, heure à l'antenne en ns, fréquence) puis 960 int16 à 48 kHz (`sdr/frames.py`,
  `Chan`).
- Module (`sdr/service.py`) : action `channel` (op `open` / `close` / `list`, de la PASSERELLE seulement : absente de
  `SDR_ACTIONS` des clients) ; canaux redemandés à chaque relance de `sdr-core` ; fermés dans `sdr-core` dès le
  bridage 1 (comme la démodulation : état `suspendu` / `charge`) ; un canal ouvert empêche la veille ; `channels`
  dans l'état publié. Chaque trame de type 5 repart en trame `ORS2` (§ 5.3) en UDP vers 127.0.0.1:`[sdr]
  audio_port` : « ORSC », jeton du son du SDR (16 octets), trame ; jeton faux = trame ignorée.
- Passerelle : `SdrAudio` reçoit « ORSC » (`on_channel`) ; source `sdr` (`trxstation/channels/sdr.py`, type `tuned`,
  bande lue dans l'état du module toutes les secondes avec des canaux, 5 s sans) : refus `mode` (dont `iq32`, MC2b)
  et `largeur` (100 à 15 000 Hz) ; canal hors de la bande = `suspendu` / `hors_plage` ; module muet ou `sdr-core`
  arrêté = `suspendu` / `source_absente` ; canal oublié par le module = redemandé ; saut de `sample_index` = trou.
  Aucun usage ne la prend d'office (`source = "rig"` par défaut) : SS6 sera le premier.
- Réception seule : rien ne touche au PTT ni ne règle le centre du SDR.
- Tests : `tests/test_channels_mc2.py` (faux `sdr-core` avec canaux de fond : son de 1 kHz jusqu'au bus, heure,
  suspension et reprise, refus, veille, bridage, jeton) ; `sdr-core` réel vérifié sur minix-bzh (fichier IQ).
- Essai réel VALIDÉ le 2026-12-29 sur minix-bzh (RSP2pro E910, copie du module avec le vrai sdr-core 1.7, centre
  6,1 MHz) : 4 canaux AM de 8 kHz (trois stations de radiodiffusion et une fréquence calme), 600 trames de 20 ms
  chacun en 12 s, aucun trou, index continu ; arrivée - heure à l'antenne : 54 ms au moins, 82 ms en médiane, 431 ms
  au plus (démarrage) ; suspension `hors_plage` puis reprise ; sdr-core à 52 % d'un cœur avec 4 canaux (une
  chaîne `msresamp` par canal : c'est ce que le canaliseur par FFT de MC2b doit réduire).
- SUIVANT : SSTV SS6 (`[sstv] rx_source`, `sdr_freq`), puis MC2b.

## 18. Lot MC2b FAIT en partie (étape 623, station 0.480.0) : canaliseur partagé, admission

- `sdr-core` 1.8 : CANALISEUR PARTAGÉ par FFT, en overlap-save. UNE FFT de N points pour tous les canaux, avec un
  recouvrement d'un quart (S = 3 N / 4).
  - Tailles : D = plus grande puissance de 2 avec fs / D >= 48 kHz ; N = puissance de 2 avec une case <= 500 Hz et
    M = N / D >= 128. À 2 MHz : D = 32, N = 4096, M = 128, canal à 62,5 kHz.
  - Chaque canal prend les M cases autour de sa fréquence. Il les pondère par un filtre plat jusqu'à 0,34 fois la
    cadence du canal, en cosinus surélevé jusqu'à 0,48, avec une phase linéaire de d = (N - S) / 2 échantillons. Il
    fait ensuite une FFT inverse de M points.
  - Le reste de la fréquence (moins d'une demi-case) est corrigé par un NCO à fs / D. La suite ne change pas :
    rééchantillonnage vers 48 kHz, filtre de canal, AGC, démodulation, trames de type 5.
  - La phase de chaque bloc est calculée sur des entiers (k0 × position mod N) : aucune dérive.
  - Le retard d est compté dans l'heure à l'antenne. Le canaliseur est libéré quand il n'y a plus aucun canal.
- Mesures sur minix-bzh (i3-N300, fichier IQ à 2 MHz, 16 tons connus, en % d'un cœur) :

  | Canaux | 1.7 | 1.8 |
  |---|---|---|
  | aucun | 11 % | 11 % |
  | 1 | 27 % | 25 % |
  | 4 | 53 % | 35 % |
  | 16 | 101 % | 60 % |

  - La partie partagée coûte environ 15 %, puis environ 2,3 % par canal. Le filtre de canal à 48 kHz pèse le plus :
    il ne peut pas passer dans les cases sans un N bien plus grand.
  - Ton de chaque canal juste à moins de 10 Hz. Rapport signal / bruit de 124 dB sur le fichier, index continu.
  - Arrivée moins heure à l'antenne : 27 ms en médiane (0,9 s au plus, au démarrage seulement). Suspension
    `hors_plage` puis reprise avec `resumed`.
  - Un essai à recouvrement de moitié (N = 8192) coûtait 68 % à 16 canaux.
- ADMISSION (module, `sdr/service.py`) :
  - Un canal NOUVEAU est refusé (`sdr_load`) si la charge mesurée du module (`cpu_total`), plus 3 % par canal
    ouvert depuis la dernière mesure et pour celui-ci, dépasse 80 % de `[sdr] max_cpu_pct`. Ce seuil reste sous
    celui où le module se bride lui-même.
  - Un canal déjà ouvert n'est jamais refusé.
  - La source `sdr` applique la même règle avant de demander : refus `charge` au `subscribe`.
  - Un refus du module (mesure plus récente) met le canal en `suspendu` / `charge`. Il est redemandé à chaque état
    lu, puis repris quand la charge baisse.
- Restent pour MC2b-2, quand un usage les demandera : plusieurs fils de calcul et la sortie `iq32`.
- Tests : `tests/test_channels_mc2.py` (admission du module et de la source). Le cœur est vérifié sur minix-bzh par
  un script hors dépôt (tons, heure, suspension, charge comparée à 1.7).
- SUIVANT : MC2c (fait, § 19), puis MC2d.

## 19. Lot MC2c FAIT (étape 624, station 0.481.0) : vue gardée, exclusivité, recalage par une veille

- VUE GARDÉE (§ 8.1) : un `set` d'un client qui déplacerait le centre ou la largeur du SDR au point qu'un canal de
  fond EN SERVICE (`actif`) sorte de la bande (95 % de fs / 2 de part et d'autre du centre) est refusé
  `sdr_channels`, avec la liste des canaux (« sstv 3.735 MHz »). Le réglage qui ne déplace rien passe. Un canal déjà
  suspendu ne retient pas la vue. Texte du refus dans les 5 langues (`refus.sdr_channels`).
- EXCLUSIVITÉ (§ 9) : le SDR « réservé » = analyse du signal en cours, étalonnage, ou prise du SDR par l'arbitre
  (diffusion depuis le SDR : `use` avec `reserved`, envoyé par `gateway/sdr_use.py`). Pendant la réservation, les
  canaux de fond sont fermés dans sdr-core et montrés `suspendu` / `source_reservee` (bus : `R_RESERVED`) ; la vue
  n'est plus gardée ; ils reprennent à la fin, sans action.
- RECALAGE PAR UNE VEILLE (décision 11) : une demande peut porter `retune = true` (SSTV : `[sstv] sdr_retune`,
  faux par défaut). Quand PERSONNE n'utilise le SDR (aucun son du SDR écouté, aucun client qui l'affiche depuis la
  durée du bail `use`, pas de réservation, charge sous le seuil d'admission), le module recale le centre sur la plus
  ancienne demande `retune` hors bande : centre = fréquence - 100 kHz (loin du pic du zéro), au plus toutes les 10 s.
  Un opérateur présent n'est jamais déplacé.
- Le module reçoit aussi un `usage` (texte court [a-z0-9_:-], 32 au plus) pour dire QUI tient un canal (refus,
  liste). Un suiveur de la vue (`gateway/sdr_owner.py`) refusé note le refus une seule fois.
- Tests : `tests/test_channels_mc2.py` (refus, réservation, recalage, source), `tests/test_sdr_owner.py`.
- SUIVANT : MC2d (fait pour la page, § 20) ; MC2b-2 quand un usage le demandera.

## 20. Lot MC2d FAIT pour la page (étapes 625-627, station 0.484.0, application 0.144.0)

- Rubrique SDR de la page : ligne « Canaux de fond : SSTV 14.230 MHz USB en service · … » (`sdr.js channelsText`),
  d'après le champ `channels` de l'état du module (usage, fréquence, mode, état, motif) ; rien de plus pour une
  station sans canal.
- Waterfall : chaque canal dans la fenêtre MONTRÉE (zoom compris) est une bande à sa largeur (USB au-dessus de la
  fréquence, LSB en dessous, le reste centré), avec le nom de l'usage ; pleine en service, en tirets en attente ;
  couleur par usage (SSTV vert, FT8 couleur d'accent) (`sdr.js channelMarks`, calque `#sdr-chan-layer`).
- Motifs d'attente dits : hors de la bande du SDR, station trop chargée, SDR réservé (analyse, diffusion,
  étalonnage), pas encore disponible ; refus d'un réglage dit dans la rubrique (étapes 625-626 : encadré avec une
  croix, touche Entrée).
- Application : elle n'a pas encore de waterfall du SDR (lot S1c du cahier du SDR) ; l'onglet SSTV dit maintenant
  aussi « SDR réservé » (0.144.0, `sstv.wait_source_reservee`, commun avec la page). Les canaux sur le waterfall
  de l'application viendront avec S1c.
- Tests : `tests/js/sdr_test.js` (repères, ligne, nom de l'usage), `SstvTest`.
- SUIVANT : MC2b-2 (plusieurs fils fait à l'étape 646, § 21 ; `iq32` quand un usage la demandera) ; MC3 (`[[sdr]]`).

## 21. Lot MC2b-2a FAIT (étape 646, station 0.502.0, 2026-12-30) : plusieurs fils de calcul, arrêtés par défaut

Choix de l'utilisateur (2026-12-30) : MC2b-2. Partie « plusieurs fils » faite ; la sortie `iq32` attend un usage.

- `sdr-core` 1.9 : la partie propre à chaque canal (cases du canaliseur, FFT inverse, rééchantillonnage, filtre,
  démodulation) peut être répartie entre le fil principal et 1 à 4 fils de calcul. Les spectres d'environ 12 ms de
  signal sont gardés pour un seul « tour » (à 2 MHz : 7 blocs) ; chaque canal traite ses blocs dans l'ordre, par un
  seul fil à la fois ; le fil principal attend la fin du tour. Sans répartition, rien ne change (un bloc à la fois,
  comme 1.8). Champ `chan_threads` de l'état (fils qui travaillent).
- MESURES sur minix-bzh (i3-N300, 8 cœurs, fichier IQ à 2 MHz, 32 tons, % d'un cœur pour sdr-core) :

  | Canaux | fil principal seul | réparti sur 5 fils |
  |---|---|---|
  | 4 | 38 % | 41 % |
  | 16 | 53 % | 94 % |
  | 32 | 90 % | 168 % |

  - Même travail, environ 75 % de temps processeur en plus une fois réparti, que les blocs soient regroupés ou non
    (essai d'un tour par bloc : 96 % et 161 %) : ce n'est pas l'attente entre fils, mais le coût de plusieurs cœurs
    actifs (fréquence plus basse, caches partagés). Ton juste, aucun trou, retard médian 26 à 33 ms dans tous les cas.
  - Un seul cœur tient déjà les 32 canaux (CHAN_MAX) à 90 %. Réparti, sdr-core passerait le plafond du module
    (`[sdr] max_cpu_pct`, 150 %) : le module se briderait et fermerait les canaux.
- DÉCISION : répartition ARRÊTÉE par défaut (`--chan-threads 1`, comportement de 1.8) ; le module ne passe aucun
  réglage. Restent deux options de MESURE : `--chan-threads 0` (répartition seulement quand le fil principal dépasse
  85 % de son cœur, arrêt quand tout sdr-core redescend sous 60 %) et `--chan-threads N` (toujours, N - 1 fils).
  À mesurer sur un Raspberry Pi avant toute mise en service (et alors revoir le plafond et l'admission du module).
- Tests : `tests/test_sdr.py` (vrai sdr-core : quatre canaux, fil seul et trois fils, ton de 1 kHz, index continu,
  `chan_threads`), passés sur minix-bzh (sautés sans liquid-dsp, comme les autres essais du vrai sdr-core) ; banc de
  mesure hors dépôt.
- Reste MC2b-2b : sortie `iq32` (IQ complexe float32 d'un canal), quand un usage la demandera.

