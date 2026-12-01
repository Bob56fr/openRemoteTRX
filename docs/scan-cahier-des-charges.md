# Scan de fréquences : mémoires et plage, squelch vocal

Cahier des charges v2 (étape 444, 2026-12-01, demande et décisions de l'utilisateur du même jour ; v2 : réponses du § 15). Aucun code.

## 1. Objet

En distant, l'opérateur veut TROUVER DES QSO : faire défiler les mémoires d'une bande, ou une plage de fréquences
avec un pas, et s'arrêter quand quelqu'un PARLE. Ce n'est pas un scanner qui s'ouvre sur toute émission fugitive :
s'arrêter sur du QRM, une porteuse, du FT8 ou de la CW énerve vite l'opérateur. La fiabilité de la détection passe
avant la vitesse.

Contrainte matérielle : le poste ne doit pas user ses relais. Chez l'IC-7300MK2 changer de bande commute les relais
des filtres de l'étage de sortie (PA) et le coupleur d'antenne rappelle un accord (relais) à chaque segment. Le scan
reste donc dans UNE plage où rien ne commute, et le coupleur est coupé pendant le scan.

## 2. Décisions de l'utilisateur (2026-12-01)

1. **Piloté par la passerelle**, jamais par le téléphone ni la page (télécommande seulement : lancer, arrêter, voir).
2. **Une seule plage** : celle qui contient la fréquence F du poste au lancement ; un scan lancé sur 40 m ne passe
   jamais sur 80 m ni 20 m (§ 4).
3. **Deux sources** dès le premier lot station : les MÉMOIRES de la plage (favorites ★ seulement ou toutes, réglage)
   et la PLAGE avec un PAS réglable (5 kHz proposé en CB, 1 kHz en bande amateur).
4. **Coupleur coupé pendant le scan**, remis à l'arrêt (§ 6).
5. **Squelch vocal** : détecteur de voix humaine, en plus du squelch du poste ; prendre le temps de le rendre fiable
   (§ 7).
6. **Connexion perdue = scan arrêté.**
7. **PTT pendant le scan = scan arrêté SANS émission** ; un second appui émet (prise d'émission normale).
8. **Réglages du waterfall HF** de l'IC-7300 retouchés pendant le scan pour mieux voir les raies (§ 8).
9. **Largeur de filtre** changeable pendant le scan (§ 9).
10. Scan par le **SDR** (TRX immobile) : bonne idée, surtout avec le squelch vocal (§ 11).
11. 50 et 70 MHz : scan permis, chacun dans sa bande.
12. Plages d'usage par défaut du § 4 VALIDÉES.
13. Reprise après une voix : CHOISIE PAR L'OPÉRATEUR au lancement de chaque scan (reprendre après `hang`, ou rester arrêté).
14. Silence pendant la recherche par défaut, avec un VISUEL toujours présent dans l'application et la page tant qu'un scan est actif (bandeau, § 13).
15. Aucun enregistrement disponible pour le banc : il se construit en marchant (§ 7.5).

## 3. Ce qui existe déjà

- Squelch réel du poste : `state.rig.dcd` (étape 396, `\get_dcd`), étalonnage du squelch (étape 411).
- QSY de la station déclarés à la détection « opérateur sur place » (`LocalPresence.expect`, étape 393).
- Remise en état sur disque avant écriture et au démarrage après un plantage (`gateway/rig_settings.py`, étape 439).
- Mémoires de la station (favorites ★), table des bandes amateur / CB / 45 m (`swr/plan.py`).
- Spectre HF par le second port CI-V (`spectrum/`), préréglages FIL1/2/3, largeurs (étape 395).
- Module SDR et démodulation dans `sdr-core` (étapes 188-192).
- Squelch vocal prévu pour Android Auto (Silero VAD, livraison 3 de `docs/android-auto.md`) : UN seul détecteur
  pour les deux.

## 4. Plage du scan

**Plage = la plus petite PLAGE D'USAGE qui contient F, coupée aux bornes du SEGMENT DE RELAIS qui contient F.**

- **Segments de relais** : propriété du POSTE, dans sa fiche technique (`rigspec/models/<n°>.toml`, nouvelle
  rubrique `[scan] segments`, données seulement). IC-7300MK2 (kHz) : 30-1599, 1600-1999, 2000-4999, 5000-7299,
  7300-14349, 14350-21449, 21450-29999, 50 MHz et 70 MHz chacun à part. Fiche générique : aucun segment = la plage
  d'usage seule.
- **Plages d'usage** : table de la station (`[scan]` de station.toml, réglage du Pi seulement), défaut = bandes
  amateur de la table existante + CB 27150-27970 + 6125-6846 + 2000-5000 + 1600-2000 (liste de l'utilisateur).
  La plus PETITE l'emporte : sur 3,7 MHz, c'est la bande 80 m, pas 2000-5000 ; pour balayer 2000-5000, l'opérateur
  lance le scan hors de la bande amateur.
- F dans aucune plage, ou plage de moins de 2 canaux : refus expliqué (`scan_range`).
- **Mémoires** : seulement celles dont la fréquence est dans la plage ; leur mode est appliqué (mémoires rangées par
  mode pour changer de mode le moins souvent possible).
- **Plage avec un pas** : mode du poste au lancement, départ à F vers le haut, retour au bas de la plage en fin ;
  pas proposé selon la plage (5 kHz CB, 1 kHz amateur), choix 0,5 / 1 / 2,5 / 5 / 10 / 12,5 / 25 kHz.
- **Fréquences exclues** (réglage de la station, défauts fournis) : fenêtres FT8 / FT4 / balises (± 3 kHz), pour ne
  pas perdre de temps sur des signaux qui ne sont jamais de la voix.
- À l'arrêt, le poste reste sur la fréquence en cours ; bouton « Retour » vers F (comme les Amis).

## 5. Règles de sécurité

Le scan ne fait que de la RÉCEPTION et ne déclenche jamais d'émission.

- Refusé pendant une émission ; refusé poste éteint, liaison CAT perdue, opérateur sur place actif.
- Un seul scan à la fois, opérateurs seulement (jamais un visiteur) ; un QSY ou un changement de mode d'un autre
  opérateur l'arrête.
- **PTT (toggle) pendant le scan** : scan arrêté, coupleur remis et RELU (§ 6), réponse « scan arrêté, appuyez de
  nouveau pour émettre » (refus `scan_stopped`, AUCUNE émission). Le second appui est une prise d'émission normale
  (bande vérifiée sur la fréquence relue, TOT, battements…). Coupleur pas relu remis = émission refusée avec la raison.
- Arrêt aussi sur : STOP, connexion du propriétaire du scan perdue, action sur le poste (fréquence, mode, bouton
  tourné : l'opérateur sur place a la priorité), poste éteint, liaison CAT perdue, arrêt de la passerelle.
- Superviseur : les QSY du scan sont commandés par la passerelle ; l'état du scan est publié sur le bus d'état pour
  qu'aucun QSY ne soit pris pour un « changement non commandé ».
- Tests de panne : chaque cause d'arrêt, remise en état après plantage (passerelle tuée pendant le scan), PTT pendant
  un QSY en cours.

## 6. Coupleur, filtre, waterfall : remise en état

Tout réglage changé par le scan (coupleur, FIL ou largeur, réglages du waterfall) suit le mécanisme de l'étape 439 :

1. valeur d'origine LUE puis écrite sur le disque (`<state_dir>/scan-origine.json`) AVANT d'écrire ;
2. remise à TOUT arrêt du scan, relue ;
3. remise au démarrage de la passerelle si le fichier existe (plantage) ;
4. réglage changé à la main sur le poste pendant le scan = laissé tel quel (et scan arrêté).

Coupleur déjà coupé par l'opérateur : rien d'écrit, rien de remis. Icom : le coupleur remis en marche rappelle l'accord
mémorisé de la fréquence (à vérifier, SC0). Écriture permise seulement si la fiche la déclare vérifiée.

## 7. Squelch vocal

### 7.1 Principe : trois étages, du plus rapide au plus sûr

1. **Candidats** (option, port B en service) : le spectre HF désigne les fréquences où il y a de l'énergie (§ 8) ;
   sans spectre, tous les canaux de la plage.
2. **Tri rapide** : squelch du poste (`dcd`) ou seuil du S-mètre ; canal vide rejeté en ~0,3 s (temps à mesurer).
3. **Voix** : le détecteur écoute le son reçu pendant un temps d'écoute réglable (2 s par défaut, plus long si les
   essais le demandent) ; arrêt seulement si la voix est CONFIRMÉE (score sur plusieurs fenêtres, rythme des syllabes
   3 à 8 Hz, part du temps en voix au-dessus d'un seuil).

Pause : tant que la voix continue, puis `hang` (5 s par défaut) après la dernière syllabe. Ensuite, selon le choix fait
par l'opérateur au lancement : reprendre, ou rester arrêté sur la voix.

### 7.2 Contre les fausses ouvertures

- Seuils réglés sur un BANC d'enregistrements réels (voix BLU faibles, fortes, décalées de ±500 Hz, QRM, porteuses,
  FT8, CW, bruit de bande, AM, FM), comme le banc du décodeur CW ; critère : taux de fausses ouvertures par heure et
  taux de voix manquées, mesurés avant de livrer. Enregistrements fournis par l'utilisateur.
- Canal rejeté plusieurs fois de suite (porteuse permanente) : ignoré 10 min pour ce scan.
- Bouton « Passer » (canal suivant) et « Ignorer ce canal » (pour ce scan).
- « Silence pendant la recherche » (par défaut) : le son n'est ouvert que sur une voix confirmée ; le bandeau du scan
  reste visible tout le temps (§ 13), pour que le silence ne soit jamais pris pour une panne.

### 7.3 Où il tourne

À la station, sur le son du poste AVANT tout traitement du client, dans un PROCESSUS ENFANT lancé seulement pendant le
scan (la passerelle ne doit pas porter le calcul). Candidats : Silero VAD (onnxruntime, dépendance nouvelle), WebRTC
VAD (petit, faible sur du bruit BLU), méthode maison (enveloppe et rythme syllabique). Choix après le banc (SC0) et la
mesure de charge sur minix-bzh et un Pi 4. Même détecteur ensuite pour Android Auto (F2).

### 7.5 Banc sans enregistrements fournis

Pas d'enregistrement au départ : le banc n'est pas exigé pour SC1 (scan au squelch du poste seul), il l'est pour régler
SC2. Il se construit ainsi :

1. **Captures du scan lui-même** (SC1) : à chaque arrêt du scan au squelch du poste, la station garde 10 s du son reçu
   (option de la station, hors visiteurs, effacées après 7 jours) avec fréquence, mode, S-mètre ; l'opérateur les
   marque ensuite « voix » / « pas voix » dans une petite page de la console. Quelques soirées de scan = un banc réel,
   avec SON antenne et SON QRM.
2. **Enregistrements publics** de récepteurs en ligne (WebSDR, KiwiSDR) pour compléter (usage interne au banc, jamais
   publiés).
3. **Voix synthétiques** (corpus libre passé dans une simulation de BLU, bruit et décalage) : utiles pour les tests
   automatiques, jamais seules pour régler les seuils.

### 7.4 Recalage (plus tard)

Avec un pas de 1 kHz une voix BLU peut être décalée de 500 Hz : essai de ±250 / ±500 Hz autour d'une voix confirmée
pour garder le meilleur score. Hors du premier lot.

## 8. Waterfall HF pendant le scan (IC-7300, port B)

Pendant un scan « avec le spectre » : spectre en mode FIXE sur la plage (bords), niveau de référence, vitesse et
moyenne réglés pour faire ressortir les raies ; remise en état à l'arrêt (§ 6). Détection : énergie présente sur
plusieurs balayages, largeur typique d'une BLU (2 à 3 kHz), fenêtres exclues ignorées. Gros gain : 200 canaux de 40 m
ramenés à une dizaine de candidats. Commandes CI-V du spectre à relever et vérifier (SC0) ; seulement les postes dont
la fiche déclare un spectre par le port B.

## 9. Filtre pendant le scan

Réglage « filtre du scan » : un FIL du poste (Icom) ou une largeur (Yaesu), défaut = celui en cours (rien changé).
Plus étroit = moins de voisins entendus en pas de 1 kHz. Remise en état (§ 6).

## 10. FI 12 kHz : avis

L'IC-7300 peut sortir sa FI 12 kHz par l'USB (menu « USB AF/IF Output » = IF) au lieu du son démodulé. Intérêt réel :

- les deux bandes latérales et plusieurs canaux vus à la fois (environ 10 kHz) : la détection ne dépend plus du mode
  (USB / LSB / AM / FM), et un passage du scan analyse ~10 canaux d'un coup ;
- plus de matière pour le détecteur (forme du spectre d'une BLU, symétrie de l'AM…).

Mais :

- la station doit alors DÉMODULER elle-même (la chaîne de `sdr-core` pourrait servir), sinon l'opérateur n'entend
  plus rien pendant le scan ; AF et FI ensemble paraissent impossibles ;
- écriture d'un menu du poste (règles de l'étape 439, `verified_write`) et remise en AF garantie ;
- inconnu : largeur réelle de la FI, effet des filtres / NR / NB du poste sur la FI ; mesures déjà listées dans
  `docs/boite-a-idees.md` (« Vrai binaural par la FI 12 kHz »), jamais faites ;
- quelques Icom seulement (IC-7300, IC-705, IC-9700…).

Conseil : PAS dans les premiers lots. D'abord les mesures (SC0, point 6) ; le scan par le SDR (§ 11) donne les mêmes
avantages, en plus large, sans toucher au poste. La FI reste l'option des stations sans SDR.

## 11. Scan par le SDR (lot à part)

Le SDR balaie, le TRX ne bouge pas (aucune usure, plage plus large, plus rapide) ; le détecteur de voix écoute le son
démodulé par `sdr-core` ; voix trouvée = proposition « QSY du TRX » (ou QSY automatique, réglage), refusé pendant une
émission. Plus tard : plusieurs canaux démodulés à la fois dans la largeur du SDR. Mêmes plages d'usage (§ 4), sans
segment de relais.

## 12. Protocole (esquisse)

- `hello.features` : `scan` ; `hello.scan` : plage proposée, pas permis, sources, `voice` (détecteur disponible),
  `spectrum` (scan avec le spectre possible).
- Commandes : `scan_start` {source: `memories` | `range`, `favorites_only`, `step_hz`, `dwell_ms`, `listen_s`,
  `hang_s`, `resume`, `voice`, `spectrum`, `filter`}, `scan_stop`, `scan_skip`, `scan_ignore`, `scan_return`.
- État : `state.scan` {actif, propriétaire, plage, source, canal en cours, n / total, étape (recherche, écoute, voix,
  pause), raison du dernier arrêt}.
- Refus : `scan_range`, `scan_busy`, `scan_tx`, `scan_local`, `scan_stopped` (textes dans les 4 `client.<langue>.json`).
- Derniers choix de l'opérateur dans `<state_dir>/scan.json` (pas dans station.toml), comme la mesure de TOS.

## 13. Interfaces

- **Application** (téléphone, tablette) : bouton SCAN (onglet Station ou Mémoires), fenêtre des réglages, bandeau
  « SCAN 7.123 · écoute » toujours visible, Passer / Ignorer / Arrêter / Retour.
- **Page web** : même chose (parité).
- **Visiteurs** : voyant « SCAN » seulement.
- **Android Auto et mode conduite** : plus tard (lancer / arrêter, titre « SCAN … ») ; les touches du volant restent
  aux mémoires ★.
- **TRX Console** : réglages de la station `[scan]` (plages, exclusions) ; trx-monitor et tableau de bord : ligne
  « Scan ».

## 14. Lots

| Lot | Contenu |
|---|---|
| SC0 | Mesures sur l'IC-7300MK2, sans code de production : 1) délai d'un pas (QSY → S-mètre / `dcd` stables) ; 2) relais entendus à chaque borne de segment, coupleur en marche puis coupé (table des segments confirmée) ; 3) coupleur remis = accord rappelé sans nouvel accord ; 4) commandes CI-V du waterfall ; 5) banc de détecteurs de voix sur enregistrements réels, charge sur minix-bzh et Pi 4 ; 6) FI 12 kHz (largeur, effet des filtres), facultatif |
| SC1 | Station : moteur de scan dans la passerelle (mémoires et plage), fiches `[scan] segments`, `[scan]` de station.toml, coupleur et filtre avec remise en état, squelch du poste, arrêts et PTT, protocole, tests de panne, captures pour le banc (§ 7.5) |
| SC2 | Squelch vocal (processus enfant, banc, seuils, Passer / Ignorer) |
| SC3 | Scan avec le spectre HF (réglages du waterfall, candidats) |
| SC4 | Application |
| SC5 | Page web |
| SC6 | TRX Console, trx-monitor, tableau de bord, guide en 4 langues |
| SC7 | Scan par le SDR |
| SC8 | FI 12 kHz (si SC0-6 est concluant) ; Android Auto |

## 15. Questions ouvertes

Aucune (réponses de l'utilisateur du 2026-12-01 reportées au § 2, points 12 à 15).
