# Scan de fréquences : mémoires et plage, squelch vocal

Cahier des charges v3 (étape 444, 2026-12-01, demande et décisions de l'utilisateur du même jour ; v2 : réponses du § 15 ;
v3, étape 446 : mesures SC0 sur l'IC-7300MK2, § 16). Aucun code.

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
16. **CAG en FAST pendant le scan**, remis à sa valeur d'origine en sortant (SC0 : en SLOW le S-mètre traîne plus de
    1,2 s d'un canal à l'autre).
17. **Waterfall FIXE pendant le scan, pour la DÉTECTION, pas pour l'opérateur** (précision de l'utilisateur, 2026-12-01) :
    le scan s'en sert pour REPÉRER les stations d'une bande peu occupée au lieu de balayer au hasard toute une bande
    silencieuse ; en mode centré l'image se décale à chaque QSY et devient brouillée, en fixe les raies restent en place
    et sont « bien plus lisibles » (essai de l'utilisateur, 200 kHz sur 40 m).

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
- **Bande latérale** (remarque de l'utilisateur, SC0 fait en USB sur 40 m) : la BLU d'usage est LSB sous 10 MHz (sauf 60 m)
  et USB au-dessus ; une voix écoutée sur la mauvaise bande est inversée et le détecteur de voix la jugerait mal. Le scan
  garde le mode du poste mais l'AVERTIT au lancement si la bande latérale n'est pas celle d'usage (table de données, rien
  de changé d'office). Les mesures de SC0 (temps, CAG, squelch) n'en dépendent pas : le S-mètre mesure l'énergie reçue.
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

Tout réglage changé par le scan (coupleur, CAG, FIL ou largeur, réglages du waterfall) suit le mécanisme de l'étape 439 :

1. valeur d'origine LUE puis écrite sur le disque (`<state_dir>/scan-origine.json`) AVANT d'écrire ;
2. remise à TOUT arrêt du scan, relue ;
3. remise au démarrage de la passerelle si le fichier existe (plantage) ;
4. réglage changé à la main sur le poste pendant le scan = laissé tel quel (et scan arrêté).

Coupleur déjà coupé par l'opérateur : rien d'écrit, rien de remis. Icom : le coupleur remis en marche rappelle l'accord
mémorisé de la fréquence (non essayé en SC0, à voir au premier essai de SC1). Écriture permise seulement si la fiche la
déclare vérifiée. CAG : FAST écrit au lancement (`L AGC`, valeurs de Hamlib pour l'IC-7300 : 2 FAST, 5 MID, 3 SLOW ;
en FM le poste n'a pas de CAG réglable, ne rien écrire), origine relue et remise à l'arrêt. Bornes fixes du waterfall :
GARDÉES PAR LE POSTE (mémoire par bande) : toujours remises à l'arrêt, avec le mode du spectre.

## 7. Squelch vocal

### 7.1 Principe : trois étages, du plus rapide au plus sûr

1. **Candidats** (option, port B en service) : le spectre HF désigne les fréquences où il y a de l'énergie (§ 8) ;
   sans spectre, tous les canaux de la plage.
2. **Tri rapide** : squelch du poste (`dcd`) ou seuil du S-mètre, CAG en FAST ; ~150 ms de retombée après le QSY puis
   ~150 ms d'observation : canal vide rejeté en ~0,3 s (SC0). Jamais sur une seule lecture : en FAST le squelch suit les
   syllabes (il s'ouvre et se ferme plusieurs fois par seconde sur une voix) : décision sur la PART DU TEMPS ouvert dans
   la fenêtre.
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

## 8. Waterfall HF pendant le scan (IC-7300)

BUT : outil de DÉTECTION du moteur du scan (station), PAS un affichage pour l'opérateur (précision de l'utilisateur du
2026-12-01). Sur une bande peu occupée, le scan ne visite que les fréquences où le waterfall montre une station, au lieu
de balayer au hasard des centaines de canaux silencieux ; ce que voit l'opérateur pendant ce temps n'est pas l'objet du
lot (le spectre du poste peut lui apparaître fixe pendant le scan, remis à l'arrêt).

Pendant un scan « avec le spectre » : spectre en mode FIXE sur la plage (bords), niveau de référence, vitesse et
moyenne réglés pour faire ressortir les raies ; remise en état à l'arrêt (§ 6). Détection : énergie présente sur
plusieurs balayages, largeur typique d'une BLU (2 à 3 kHz), fenêtres exclues ignorées. Gros gain : 200 canaux de 40 m
ramenés à une dizaine de candidats. Réglage par HAMLIB sur le port CAT (SC0) : `SPECTRUM_MODE` (1 CENTER, 2 FIXED,
3 CENTER_SCROLL, 4 FIXED_SCROLL), `SPECTRUM_EDGE_LOW` / `SPECTRUM_EDGE_HIGH`, `SPECTRUM_SPAN`, `SPEED`, `REF`, `AVG` ; les
images arrivent toujours par le port B. Seulement les postes dont la fiche déclare ces réglages (données).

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
| SC0 | FAIT le 2026-12-01 (§ 16), sauf 3), 5) et 6). Mesures sur l'IC-7300MK2, sans code de production : 1) délai d'un pas (QSY → S-mètre / `dcd` stables) ; 2) relais entendus à chaque borne de segment, coupleur en marche puis coupé (table des segments confirmée) ; 3) coupleur remis = accord rappelé sans nouvel accord ; 4) commandes CI-V du waterfall ; 5) banc de détecteurs de voix sur enregistrements réels, charge sur minix-bzh et Pi 4 ; 6) FI 12 kHz (largeur, effet des filtres), facultatif |
| SC1 | Station : moteur de scan dans la passerelle (mémoires et plage), fiches `[scan] segments`, `[scan]` de station.toml, coupleur, CAG et filtre avec remise en état, squelch du poste, arrêts et PTT, protocole, tests de panne, captures pour le banc (§ 7.5) |
| SC2 | Squelch vocal (processus enfant, banc, seuils, Passer / Ignorer) |
| SC3 | FAIT (étape 449, station 0.334.0, application 0.102.0 ; SC3b étape 451, station 0.336.0, application 0.103.0 : pas de 5 kHz / 1 kHz, mode reconnu par zoom, maintien sur le waterfall, § 17) : scan guidé par le waterfall (`scan/detect.py`, spectre FIXE sur la plage par Hamlib, remis à l'arrêt ; bande calme = aucun QSY ; spectre muet = retour au pas) |
| SC4 | Application |
| SC5 | FAIT (étape 639, station 0.496.0, § 27) : page web |
| SC6 | SC6a FAIT (étape 641, station 0.497.0, § 28) : `[scan] ranges`, état sur le bus et trx-monitor, menu 5.9 de la console, guide ; SC6b FAIT (étape 642, station 0.498.0, § 29) : tableau de bord 8450 |
| SC7 | Scan par le SDR |
| SC8 | FI 12 kHz (si SC0-6 est concluant) ; Android Auto |

## 15. Questions ouvertes

Aucune (réponses de l'utilisateur du 2026-12-01 reportées au § 2, points 12 à 15).

## 16. Mesures SC0 (IC-7300MK2, minix-bzh, 2026-12-01)

Station arrêtée, rigctld à part (Hamlib 5.0.0~git, `cache_timeout=0`), réception seule, l'utilisateur devant le poste.

| Mesure | Résultat |
|---|---|
| Temps d'une commande | QSY ~3 ms ; lecture S-mètre ~1,5 ms ; lecture `dcd` ~1,5 ms : la CAT ne limite pas le scan |
| S-mètre après un pas, CAG SLOW | retombée d'environ 1 dB toutes les 70 à 100 ms : plus de 1,2 s pour oublier le canal précédent |
| S-mètre après un pas, CAG FAST | ~30 dB en 100 à 150 ms : canal vide jugé en ~0,3 s |
| Squelch du poste (`dcd`) en BLU | suit le S-mètre (même retard) ; en FAST, s'ouvre et se ferme au rythme des syllabes d'une voix |
| Segments de relais | CONFIRMÉS par l'utilisateur : commutation à chaque entrée / sortie des plages du § 4 ; le coupleur commute aussi |
| CAG par Hamlib | lu juste (3 = SLOW en USB) ; écrit et relu (2 = FAST) ; remis sans défaut |
| Waterfall par Hamlib | `SPECTRUM_MODE 2` (FIXED) et bornes 7000-7200 kHz acceptés et relus ; image immobile, 200 kHz affichés, raies bien plus lisibles (utilisateur) ; mode CENTER et bornes 7000-7050 remis et relus |

Restent : 3) accord du coupleur rappelé à sa remise (premier essai de SC1) ; 5) banc des détecteurs de voix (captures
du scan, § 7.5) et leur charge ; 6) FI 12 kHz (facultatif).

## 17. Scan guidé, lot SC3b (remarques et décisions de l'utilisateur du 2026-12-02, après l'essai en 11 m)

1. **Fréquence d'arrêt sur le pas** : plage à canaux (CB) = CENTRE du signal arrondi au pas (5 kHz : un canal, quel
   que soit le mode) ; bande amateur = bord du signal selon la BLU, arrondi au pas de 1 kHz.
2. **Mode reconnu d'après la forme du signal** : zoom bref du spectre (mode centré, ±5 kHz, environ 20 Hz par point,
   1 à 2 s) sur la station repérée : AM (porteuse fine au centre et bandes latérales symétriques), LSB (énergie sous
   le canal, sans porteuse), USB (au-dessus), FM (bande d'environ 8 à 10 kHz à niveau presque constant) ; CW et
   numérique étroit ÉCARTÉS (jamais d'arrêt) ; forme ambiguë = mode courant gardé (à revoir aux essais). L'analyse
   COMMENCE par le mode habituel de la bande amateur scannée (LSB sous 10 MHz sauf 60 m, USB au-dessus).
3. **Pause et reprise jugées sur le waterfall SEUL** en mode guidé (plus de squelch) : arrêt dès que la station est
   vue, maintien tant qu'elle reste visible (zoom), reprise après le temps d'attente choisi sans elle ; le squelch reste
   utilisé pour le scan des mémoires et le scan avec un pas sans waterfall.
4. **Détection de la voix humaine** (demande de l'utilisateur) : c'est le lot SC2 ; en mode guidé elle devient l'étape
   de CONFIRMATION (station repérée, mode reconnu, puis voix confirmée sur le son, sinon canal suivant).

## 18. Essai du 2026-12-02 en 11 m et correctif SC3c (étape 452, station 0.337.0)

Constat de l'utilisateur : « le repérage par raie ne fonctionne pas, il s'arrête partout ». Cause trouvée dans le
journal de minix-bzh : aucun balayage en mode fixe n'a été accepté par le scan en 5 s, qui est RETOMBÉ sur le scan avec
un pas au squelch (165 canaux de la CB, arrêts partout), puis l'écouteur des balayages a planté (défaut corrigé).
Décisions et correctifs :
- en mode guidé, plus JAMAIS de retour au pas : waterfall inutilisable = scan arrêté avec sa raison (`scan_spectrum`)
  et au journal ORT-5603 le nombre de balayages reçus et l'en-tête du dernier refusé (mode, bornes, points), pour
  trouver la vraie cause au prochain essai ;
- REF du spectre réglée par la station (demande de l'utilisateur) : bruit de fond posé bas dans l'échelle du poste
  (cible 30 sur 160, entre 18 et 45), au plus 4 réglages relus, sens inversé si le poste réagit à l'envers ; REF
  d'origine sur disque et remise à l'arrêt.

Second essai du 2026-12-02 (station 0.337.0) : arrêt « spectre du poste indisponible » ; diagnostic au journal =
balayages en mode CENTRÉ (27 431 500 Hz, ± 10 kHz) refusés ; essai d'écriture du mode par le rigctld de la station : le
port B suit le mode aussitôt (fixe = bornes de la CB, centré = 27 431 500 ± 10 kHz). Causes : (1) en mode centré l'Icom
centre le spectre sur le MILIEU DU FILTRE (+1,5 kHz en USB), le zoom refusait tout centre décalé de plus de 200 Hz et ne
reconnaissait donc aucune station ; (2) après chaque zoom, la fenêtre vidée déclenchait aussitôt « waterfall muet ».
Correctif SC3d (étape 453, station 0.338.0) : centre accepté à ± 5 kHz, décalage mesuré (`ZoomWindow.offset_hz`) et
porteuse placée sur le cadran dans `classify` / `signal_present` ; délai du « waterfall muet » reparti à chaque retour au
mode fixe.

## 19. Cycle du scan guidé, lot SC3e (proposition et décisions de l'utilisateur du 2026-12-02, étape 454)

1. ACQUISITION LARGE du waterfall pendant 20 s (réglable de 10 à 60 s), son coupé, aucun QSY : la plage est découpée
   en fenêtres de 500 kHz au plus (~1 kHz par point ; CB : 2 fenêtres, 40 m : une seule) ; sur 20 s (~70 balayages à
   3,4 par seconde, relevé sur l'IC-7300MK2) une raie occupée 10 % du temps suffit.
2. Chaque raie : ZOOM étroit (son coupé) : station encore là, mode reconnu ; CW, numérique étroit ou plus rien =
   station suivante sans ouvrir le son.
3. Station validée : poste calé et mis dans son mode, SON OUVERT, présentée pendant 10 s (réglable de 5 à 60 s) ;
   « Rester » (= arrêt du scan sur place), PTT, QSY ou mode changé = arrêt sur place ; « Passer » = suivante ; sans
   action, suivante à la fin du temps.
4. Liste épuisée : nouvelle acquisition large, en boucle. « Rester sur la première station » (resume = stop) : arrêt
   sur la première station validée.

## 20. Essai du cycle en 11 m (2026-12-02) et correctif SC3f (étape 455, station 0.340.0)

Constats de l'utilisateur : « beaucoup d'arrêts avec audio ouvert sur du QRM, des porteuses ou du numérique, un seul
arrêt sur une station humaine » ; journal : arrêt en erreur en passant à la fenêtre 2/2 (borne basse 27 560 kHz
envoyée avant la haute, refusée par le poste, RPRT -9). Demande : vitesse du waterfall sur FAST pour l'analyse.
Correctifs : bornes envoyées dans l'ordre du déplacement (`_set_edges`) ; vitesse FAST pendant le scan par le port B,
d'origine remise à l'arrêt ; tri : PORTEUSE SEULE toujours écartée (plus de « AM » en CB), bande latérale à énergie
CONSTANTE d'un balayage à l'autre = numérique écarté (une voix fluctue), plus de 14 kHz dans le zoom = QRM écarté,
forme AMBIGUË écartée (changement de la décision du 2026-12-02 « mode courant gardé », vu les arrêts sur du bruit).
Limite assumée : la forme seule ne prouve pas une voix humaine ; c'est le rôle du squelch vocal (SC2) : écoute du son
démodulé, son coupé pour l'opérateur, ouvert seulement sur une voix confirmée.

Essai suivant (2026-12-02, station 0.340.0) : cycle en 11 m « beaucoup mieux » (utilisateur) : fenêtres 1/2 et 2/2
sans erreur, nombreuses raies sautées sans ouvrir le son, stations présentées en AM et en FM ; défauts : CAG pas remis
après un arrêt sur une station FM (l'IC-7300 n'a pas de CAG en FM, RPRT -9, nouvel avertissement toutes les 10 s) et
scan guidé impossible sur 20 m (haut de la plage = segment 14 349 999 Hz, relu 14 349 000 par le poste : « spectre pas
réglé »). Correctif SC3g (étape 456, station 0.341.0) : bornes au kHz avant l'envoi et relecture à ± 1 kHz, fenêtres
d'acquisition au kHz ; en FM la remise du CAG attend sans avertissement que le poste en sorte. Vitesse FAST relevée :
4,0 à 4,2 balayages par seconde (3,4 avant).

Essai sur 20 m (2026-12-02, station 0.341.0) : « QSO sur 14,250 détecté en 14,249 sans ouvrir le son ; 14,225 QSO
mais sans ouvrir le son ; souvent calé à 1 kHz de la bonne fréquence ». Causes : le waterfall large ne voit qu'à
~735 Hz par point sur 20 m (arrondi au kHz voisin une fois sur deux) ; le critère « numérique » de SC3f (énergie TOTALE
constante) écartait une voix qui parle sans pause. Correctif SC3h (étape 457, station 0.342.0) : fréquence recalée
d'après le zoom (~40 Hz par point : la voix commence 300 Hz au-dessus de la porteuse en USB, finit 300 Hz au-dessous en
LSB, arrondi au pas, bandes amateur seulement) ; « numérique » = chaque point OCCUPÉ presque constant (écart-type
relatif médian < 0,15), une voix fait fluctuer chaque fréquence ; zoom de 4 s (~16 balayages). La preuve d'une voix
humaine reste le squelch vocal (SC2).

## 21. Portions de phonie des bandes amateur (demande de l'utilisateur du 2026-12-02, étape 458, station 0.343.0)

Source : plan de bandes IARU Région 1, HF, en vigueur depuis le 16 octobre 2020 (édité par DF5JL, PDF de l'UBA et de
l'IRTS). Portions SCANNÉES (kHz, réglage du poste) : 160 m 1843-2000 ; 80 m 3603-3800 ; 60 m 5354-5363 ; 40 m
7053-7200 ; 30 m aucune (CW et numérique seulement) ; 20 m 14112-14347 ; 17 m 18120-18165 ; 15 m 21151-21447 ; 12 m
24940-24987 ; 10 m 28320-29200 et 29520-29697. Règles du plan appliquées : plus bas réglage LSB 1843 / 3603 / 7053
kHz, plus haut réglage USB 5363 kHz sur 60 m, voix 3 kHz sous le haut de bande de 20 à 10 m ; CW, modes étroits,
numériques, balises, satellites et canal de garde retirés. Effets : scan avec un pas limité à ces portions ; scan
guidé : fenêtres d'acquisition sur ces portions seulement (40 m : 147 kHz au lieu de 200, meilleure résolution) et
station repérée hors phonie jamais présentée ; mémoires NON filtrées (choix de l'opérateur) ; CB, 6 m et 4 m inchangés
(hors du plan HF). Données : `PHONE_KHZ` de `trxstation/scan/plan.py` (Région 1 seulement).

Essai du 2026-12-02 (station 0.343.0) : « pas d'audio dans le S25, la reconnaissance de la voix humaine pose problème,
bien meilleur calage même si parfois 1 kHz en moins ». Étape 459 (station 0.344.0) : chaque raie analysée est notée au
journal (`scan guidé : <kHz>, <n> balayages, verdict <mode>`) et son zoom enregistré dans `<state_dir>/scan-zoom.jsonl`
(150 derniers, points du waterfall seulement, aucun son) ; la reconnaissance sera réglée sur ces zooms réels.

Essai sur 20 m (2026-12-02, station 0.344.0, zooms relevés) : TOUTES les raies jugées « QRM », aucun son ; QSO notés
par l'utilisateur : 14 196, 208, 250, 279, 300, 307, 320, 160, et 147 / 278 vus 1 kHz trop bas. Cause lue dans les
zooms : en zoom le bruit varie de 0 à 30 d'un balayage à l'autre ; le plancher pris sur les 20 % des valeurs les plus
basses (~6) mettait le bruit au-dessus du seuil 40 % du temps : tout le zoom « occupé ». Correctif SC3k (étape 460,
station 0.345.0) : plancher = médiane des moyennes de la moitié la plus basse des points, seuil = 2,5 fois la
dispersion d'un balayage sur ces points ; signal analysé = le point occupé le plus fort à ± 2 kHz du cadran puis les
points occupés d'un seul tenant (trous de 400 Hz), voisins exclus ; niveau minimal (trace de bruit écartée) ; côté
d'une BLU lu au milieu de la voix quand le cadran est faux d'environ 1 kHz ; recalage par un GABARIT de BLU (voix de 0
à +2,6 kHz, rien juste dessous ni au-delà de +3,1 kHz) essayé à chaque kHz à ± 2 kHz. Sur les 22 zooms : 18 justes
(mode et kHz), 14 300 manqué (très faible pendant le zoom). Cinq zooms gardés pour les tests
(`tests/data/scan_zooms_20m.jsonl`).

Essai sur 20 m (2026-12-02, station 0.345.0) : stations enfin présentées (14 196, 200, 226, 240, 244, 250, 256, 273 en
USB) ; une voix vue en LSB (14 215, cadran 1,5 kHz trop haut) a basculé le poste en LSB pour la suite. Correctif SC3l
(étape 461, station 0.346.0) : bande amateur = BLU toujours sur la bande latérale d'usage (`runner.amateur_side`), le
côté lu sur le zoom ne sert qu'en CB ; ligne « station présentée sur … » au journal. Essai noté par l'utilisateur : « beaucoup mieux » (200, 226, 240, 244, 250, 256 justes, 147 -> 148 corrigé ; 195 au lieu de 196 et 274 au lieu de 275) ; recalage : le premier kHz de la voix compte double dans le gabarit (le plus fort d'une voix), 22 justes sur 26 zooms réels.

## 22. Zone DX du 27 MHz (demande de l'utilisateur du 2026-12-02, étape 462, station 0.347.0, application 0.105.0)

« Quand on est sur la bande 27 MHz, proposer un bouton Zone DX qui ne scanne que du 27,400 au 27,800. » Zones = données
de la station (`plan.ZONES_KHZ`, aujourd'hui `dx` : CB, 27 400 à 27 800 kHz), annoncées dans `hello.scan_zones` avec la
plage parente (fonction `scan_zone`) ; l'application propose « Toute la plage » / « Zone DX (27,400–27,800 MHz) » dans
la fenêtre de lancement quand le poste est dans la plage CB ; `scan_start` `zone` restreint la plage (mémoires, pas,
scan guidé : une seule fenêtre d'acquisition de 400 kHz). Aucune fréquence en dur dans l'application.

Essai de la zone DX (2026-12-02, station 0.347.0) : « ça marche plutôt bien » ; QSO 27,585, 490, 540, 455 présentés en
USB ; 27,425 présenté alors que c'était une porteuse pure (un « tune ») à +2,5 kHz du canal, hors de la zone de
recherche du signal (± 2 kHz) : un reste de bruit près du centre était pris pour une voix faible. Correctif (étape 463,
station 0.348.0) : porteuse (présente dans 80 % des balayages) au moins 5 fois plus forte que le signal analysé, à
± 3 kHz et hors de lui = « narrow », jamais présentée ; sur les 308 zooms relevés, seule cette porteuse change de verdict.

## 23. Stations entendues (demandes de l'utilisateur du 2026-12-02, étape 464, station 0.349.0, application 0.106.0)

« Masquer les mémoires pendant le SCAN pour afficher les fréquences avec audio (27.555 USB S-7) afin que l'opérateur
puisse forcer un QSY s'il est un peu lent ; ne pas tout effacer à chaque passage : les fréquences qui disparaissent
descendent ; une fréquence qui sort souvent : 1 à 3 étoiles. » « Si le TRX ne présente pas de WF, ne proposer que les
mémoires. » Décisions (réponses du même jour) : toucher = arrêt du scan et QSY (fréquence et mode) ; étoiles à 2 / 4 / 6
acquisitions, remises à zéro à chaque scan. Station : champ `heard` du message `scan` (30 au plus, S-mètre le plus fort de
la présentation, `fresh` = vue à la dernière acquisition de sa fenêtre) ; application : panneau « Stations entendues »
à la place des mémoires pendant tout scan, anciennes en gris plus bas ; « Toute la bande » proposé seulement si la
station annonce `scan_spectrum`, toujours guidé (case « Guidé par le waterfall » retirée).

## 24. Interface du scan et fréquences sautées (demandes de l'utilisateur du 2026-12-02, étape 465, station 0.350.0, application 0.108.0)

« Quand on fait un QSY, on perd la liste : deux accordéons Mémoires et Scan ; la liste du scan ne s'efface qu'au
lancement d'un nouveau scan, avec depuis combien de minutes elle existe ; lignes 15 % moins hautes ; filet léger autour
des boutons ; écoute par canal 1 s par défaut, 2 s, 3 s ; Cluster DX dans les Réglages avant les fonctionnalités
mobiles. » « 27,430 LSB sort souvent alors que c'est une porteuse pure : liste de fréquence / mode sautés par le scan,
gardée sur le PC pour l'application et la page. » Station : `<state_dir>/scan-sauts.json` (200 au plus, à 1 kHz près et
même mode), `scan_exclude_add` / `scan_exclude_remove`, `hello.scan_excludes`, champ `excludes` du message `scan`,
fonction `scan_exclude` ; scan guidé : station de la liste jamais présentée (ligne « sautée » au journal).
Application : accordéons (`Accordion`, `LightButton`), liste gardée par `RigSession` (effacée à la phase
« preparing »), âge en minutes, lignes de 34 dp, « Exclure » dans le bandeau (ajout + station suivante), appui long
sur une station entendue, fenêtre « Fréquences sautées » (✕ = rendre au scan), écoute par canal 1 / 2 / 3 s, Cluster
DX dans les Réglages.

## 25. Modèles de scan nommés (demande de l'utilisateur du 2026-12-02, étape 466, station 0.351.0, application 0.109.0)

« Sauvegarder les paramètres d'un scan avec WF sous un nom pour le rappeler, limiter un scan WF à une portion de
fréquence, choisir les modes recherchés USB LSB FM AM (plusieurs, tous par défaut) ; ouvrir, mettre à jour, « mettre à
jour » ou « enregistrer sous », supprimer. » Décisions : gardés sur la STATION (application et page) ; contenu = plage
bas / haut, modes, durées (acquisition, présentation), reprise et silence. Station : `scan/templates.py`
(`<state_dir>/scan-modeles.json`, 50 au plus, nom de 40 caractères, comparaison sans casse), `scan_template_save`
(`replace`), `scan_template_delete`, `hello.scan_templates`, champ `templates` du message `scan`, fonction
`scan_template` ; `scan_start` `low_hz` / `high_hz` (`plan.custom_range` : une seule plage d'usage et un seul segment de
relais, 5 kHz au moins) et `modes` (station d'un autre mode jamais présentée, ligne « mode non cherché » au journal).
Application : ligne « Modèles » de la fenêtre SCAN (un toucher remplit la fenêtre), champs De / À (kHz), modes en
puces (un au moins), boutons « Mettre à jour », « Enregistrer sous… » (nom), « Supprimer » (confirmation).

## 26. SQLvox : le squelch vocal hors scan (demande et décisions de l'utilisateur du 2026-12-07, étape 496)

Demande : un appui sur le mot « SQL » (page et application) passe en « SQLvox » ; le son ne s'ouvre plus sur la force du
signal mais sur la PRÉSENCE D'UNE VOIX HUMAINE ; le curseur règle alors la sensibilité du détecteur. Constat : aucun
détecteur de voix n'existe encore (la reconnaissance du scan guidé, § 20, juge la FORME d'un signal sur le waterfall,
pas la voix) ; le SQLvox est donc le détecteur du lot SC2, servi en continu. Décisions de l'utilisateur (« ok pour
tout ») :

1. Détecteur à la STATION, sur le son du poste, dans un processus enfant lancé seulement quand au moins un client a
   choisi SQLvox (comme le § 7.3) ; candidat Silero VAD, dépendance onnxruntime ACCEPTÉE (charge à mesurer sur
   minix-bzh et un Pi 4).
2. Choix PROPRE À CHAQUE CLIENT (un client en SQLvox ne coupe pas le son des autres) ; le détecteur tourne une fois.
3. Son retardé d'environ 0,3 s en SQLvox seulement, pour ne pas couper la première syllabe ; maintien 1 à 2 s après
   la dernière syllabe.
4. Le squelch du poste n'est pas touché ; s'il est fermé, rien n'arrive au détecteur : l'afficher clairement.
5. Seuils réglés sur le banc d'enregistrements réels (§ 7.2) AVANT de livrer ; même détecteur pour le scan et Android
   Auto (livraison 3).

Lots (étape 497) :

| Lot | Contenu |
|---|---|
| SV1 | FAIT (étape 497, station 0.368.0, application 0.116.0) : banc étiqueté par l'opérateur. `[sqlvox] bench = true` : boutons « Voix » / « Pas voix » sous le squelch (opérateurs) ; un appui garde les 10 dernières secondes REÇUES (WAV 48 kHz + JSON) dans `state_dir/sqlvox-banc/` ; anneau vidé pendant l'émission ; protocole § 28 |
| SV2 | Banc : Silero VAD, WebRTC VAD et méthode maison (enveloppe, rythme syllabique 3 à 8 Hz) sur les extraits, sur la tour radio ; taux de voix manquées et de fausses ouvertures ; charge sur minix-bzh (et un Pi 4) ; choix du détecteur |
| SV3 | Détecteur en processus enfant (lancé quand un client choisit SQLvox), porte par client avec retard de 0,3 s et maintien, appui sur « SQL » = « SQLvox », curseur = sensibilité ; page puis application ; même détecteur pour le scan (SC2) et Android Auto |

## 27. Scan dans la page (lot SC5, étape 639, station 0.496.0, 2026-12-30)

Parité avec l'application (`logic/Scan.kt`, `ScanViews.kt`, onglet Mémoires) ; aucune commande nouvelle, aucun
changement de la station.

- `scan.js` (`TrxScan`) : mêmes règles que `Scan.kt` (vue du message `scan`, bandeau, silence pendant la recherche,
  présentation, lignes des stations entendues, S-mètre, zones, modèles, plage De / À de 5 kHz au moins, sauts à 1 kHz
  près et du même mode) et mêmes paramètres de `scan_start` que `RigSession.scanStart` (toute la bande seulement
  guidée par le waterfall du poste ; plage et modes seulement avec `scan_template` ; zone seulement sur sa plage).
- BANDEAU sous l'en-tête, pour TOUS (visiteurs compris, sans aucun bouton) : « SCAN 40m · 7.122.00 · recherche… » ou
  « SCAN de … » ; opérateurs : « Exclure » (station présentée : saut puis « Passer »), « Passer », « Arrêter » /
  « Rester » ; après l'arrêt, le motif et les réglages pas remis, « Retour » (celui qui l'a lancé) et ✕ ; avertissement
  de bande latérale ; refus du lancement (« Scan refusé : … »).
- Partie « Scan » en tête de la rubrique Mémoires (opérateurs) : bouton SCAN (grisé pendant une émission ou un scan),
  fenêtre des choix sur place (modèles, source, favorites, plage, modes, acquisition, présentation, pas, zone, écoute
  par canal, après un signal, attente, silence ; « Mettre à jour », « Enregistrer sous… », « Supprimer » avec
  confirmation), choix gardés dans le navigateur (`trx.scan.choice`) ; « Sautées (n) » ouvre la liste des fréquences
  sautées (✕ = retirer) ; stations entendues avec leur âge : clic = QSY ordinaire (refusé pendant l'émission, la
  station arrête le scan d'abord), « Exclure » = ne plus la présenter, en gris celles plus vues au dernier passage.
- Son : `client.scanMuted()` coupe le son du poste pendant la recherche, comme l'application (`RigService`), visiteurs
  compris ; le son du SDR n'est pas touché ; la case « Muet » et la sortie vers le poste gardent leur effet.
- Script chargé avant `client.js` (lu au chargement, piège de l'étape 638). Tests : `tests/js/scan_test.js` (règles,
  paramètres, vue sur les exemples du contrat, montage, visiteur sans bouton), test de `client_test.js` (listes du
  hello, refus, silence, liste gardée puis effacée, saut puis passer, visiteur : rien ne part) ; le test des commandes
  de la page lit aussi les commandes `scan_*` (plus aucune « à venir »).

## 28. Console, trx-monitor et plages de la station (lot SC6a, étape 641, station 0.497.0, 2026-12-30)

- PLAGES DE LA STATION : `[scan] ranges` de station.toml (réglage de la station seulement, jamais depuis un client),
  « Nom: bas-haut » en kHz, 20 au plus, nom de 24 caractères au plus sans « : » et pas deux fois le même, 100 à
  470000 kHz, 10 kHz au moins (`config.scan_range_parts`, refus bloquant au chargement). Elles s'AJOUTENT aux plages
  fixes (§ 4) avec le genre `station` (pas de 1 kHz, aucun découpage en portions de phonie) ; la plus petite plage
  qui contient la fréquence du poste l'emporte toujours, coupée aux segments de relais du poste ; un modèle (plage
  De / À) doit tenir dans l'une d'elles. Prises au démarrage de la passerelle (`plan.usage_ranges`). Réception
  seule : une plage du scan ne permet jamais d'émettre.
- BUS D'ÉTAT : champ `scan` du fichier d'état (`ScanRunner.status` : `active`, `owner`, `range`, `phase`, `hz`,
  `index`, `total`, `reason`, `source`, `spectrum`, `candidates`) ; absent d'une passerelle d'avant = `{}`.
- TRX-MONITOR : ligne « Scan » pendant un scan (plage, fréquence, phase, opérateur), 5 langues.
- CONSOLE, MENU 5.9 « Scan de fréquences » (niveau normal) : scan en cours (lu sur le bus), plages fixes, plages de
  la station, fréquences sautées et modèles (fichiers de la passerelle, LECTURE seule : ils appartiennent au compte de
  la passerelle et se gèrent depuis la page ou l'application) ; choix 1 ajouter une plage, 2 en retirer une, par le
  chemin vérifié du menu 8.1. La console ne lance jamais de scan.
- SC6b : ligne du scan sur le tableau de bord 8450 (étape 642, § 29).
- Tests : `tests/test_scan_sc6.py` (forme et refus des plages, écriture et relecture de station.toml, plus petite
  plage, segments du poste, bus d'état, ligne de trx-monitor, menu 5.9 : affichage, ajout, refus, retrait).

## 29. Tableau de bord 8450 (lot SC6b, étape 642, station 0.498.0, 2026-12-30)

- `dashboard/station.py` lit le champ `scan` du fichier d'état (lot SC6a) : plage, phase, opérateur, fréquence,
  seulement pendant un scan en cours.
- `dashboard/view.py` : « SCAN CB · recherche · PC » en tête de la ligne du poste (filtre, bande) en réception ;
  rien pendant une émission ni quand l'état du poste est inconnu ; champ `scan` de l'état du tableau. La page du
  tableau, l'écran USB et l'écran simplifié reprennent cette ligne telle quelle. Lecture seule.
- Tests : `test_dashboard_station.py`, `test_dashboard_view.py`. Le lot SC6 est fini.

