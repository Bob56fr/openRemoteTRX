# SSTV : cahier des charges (lot SS0)

Version 1.0 (étape 585, 2026-12-17). Aucun code. Demande de l'utilisateur du 2026-12-17 : « Ajout du SSTV […] afin
de pouvoir l'utiliser entre autres sur le smartphone. L'opérateur prend une photo, la recadre, appose un de ses
templates qu'il a déjà préparés (sous la forme d'une image). » Décisions prises au fil de la même conversation, qui a
aussi produit le bus de canaux (`docs/canaux-cahier-des-charges.md`, lots MC0 et MC1) : la réception SSTV est un
USAGE de ce bus.

v1.1 (étape 586, 2026-12-18) : QS1 et QS2 répondues (décisions 12 et 13) ; lot SS1a FAIT (§ 13) ; contenu des lots
SS1a / SS1b précisé (§ 11) ; étalonnage de la modulation et réglages du poste en mode numérique : sujet commun à part
(§ 12 bis).
Note (étape 590, 2026-12-18, décision 21 du cahier FT8) : bouton « SSTV » dans la rangée des modes de l'application ;
son appui fait entrer dans le mode SSTV (réglages du poste et interface) et affiche l'onglet SSTV à la place
d'« Audio » ; réglage « masquer l'onglet SSTV » appelé à disparaître ; fait avec le lot W1c du FT8. Q11 du cahier
FT8 répondue (2026-12-28, étape 595) : pas de PTT de phonie en mode SSTV (refus `sstv_on`, bouton désactivé).

v1.2 (étape 588, 2026-12-18) : lot SS1b FAIT (§ 14) : protocole de la réception figé (§ 10), rubrique de la page ;
l'écran de l'application et les Photos du téléphone deviennent le lot SS1c.

v1.3 (étape 589, 2026-12-18) : lot SS1c FAIT (§ 15) ; règle de récupération précisée (§ 5.4 : images reçues depuis la
première connexion du téléphone à la station).

Avant d'écrire du code d'émission : relire « Règles de sécurité d'émission » de CLAUDE.md.

## 1. Décisions de l'utilisateur (2026-12-17)

1. **Modes d'émission de la première version** : Robot 36, Martin M1, Martin M2, Scottie S1, Scottie S2, PD 50,
   PD 90. Pas tous les modes : ceux du trafic courant de 2026.
2. **Réception large** : la station reconnaît le mode par le code VIS en tête d'image et décode une liste plus longue
   (§ 3), PD 120 de l'ISS compris. Pas de SSTV numérique (EasyPal / DRM, KG-STV).
3. **TOT** : un TOT plus court qu'une image n'a pas de sens. Une fenêtre demande l'autorisation de le dépasser ; à la
   sortie du mode SSTV, ou si l'application est tuée, on revient au TOT d'origine, JAMAIS à celui de la SSTV (§ 6.3).
4. **La fenêtre d'autorisation du TOT s'affiche UNE FOIS, au passage en mode SSTV** (pas à chaque image).
5. **Gabarits rangés SUR LA STATION** : l'opérateur les prépare sur un vrai ordinateur ; jamais une application
   exigée sur le PC de la station, qui peut n'avoir ni écran ni clavier : envoi par la page web depuis n'importe quel
   PC (§ 8).
6. **Images reçues rangées dans les Photos du téléphone.** Page web sous Windows / Linux : plus tard.
7. **Client perdu** (réseau, application fermée ou tuée) : l'image EN COURS de décodage est finie et rangée, puis la
   réception s'arrête, sauf `[sstv] rx_watch = true` (veille sans client, désactivée par défaut).
8. **Galerie de la station : 100 images** au plus (plus serait trop à trier).
9. **Image arrêtée avant 20 % de sa hauteur** : jetée ou non selon un réglage.
10. **Source de réception** : `[sstv] rx_source` = `rig` (défaut), `sdr` ou `both`.
11. **Une image reçue PENDANT sa propre émission est JETÉE** (trame `tx` du bus de canaux, § 5.3).
12. **QS1 : pas de PTT de phonie en mode SSTV**, même règle que le FT8 (décision 14 du cahier FT8) : on trafique par
    l'onglet SSTV ; l'indicatif s'annonce en phonie en sortant du mode SSTV, ou figure dans le gabarit.
13. **QS2 : la fréquence n'est PAS changée en entrant en mode SSTV** ; la liste des fréquences d'appel de la bande est
    proposée en un toucher.

Le son de l'émission est fabriqué PAR LA STATION, jamais par le téléphone ni passé par Opus (conseil de Claude
accepté au fil de la conversation : un canal Opus avec gigue et pertes casse la synchronisation des lignes, et la
porte d'émission resterait ouverte au micro pendant deux minutes).

## 2. Ce qui existe déjà et sert

- Bus de canaux, lot MC1 (`trxstation/channels/`, cahier des canaux § 16) : canal `rig` à 12 kHz, heure à
  l'antenne, drapeaux `tx`, `gap`, `resumed`. Plus tard les canaux du SDR (lot MC2) sans rien changer ici.
- Prises d'émission « normales » sans micro : SELCALL manuel (`selcall_send`, étape 75), CW armée (`cw_arm`,
  étape 413) : mêmes refus que toggle, battements, porte d'émission réservée au son fabriqué par la station.
- Cahier FT8 : réglage commun `[digital] mode` (mode du poste en numérique, fiche technique du poste ; décisions 12
  et 13), menu « Modes numériques » de TRX Console, mode de la station choisi par l'opérateur (§ 4 du cahier FT8).

## 3. Modes

Valeurs de référence à vérifier contre la spécification publiée de chaque mode au lot SS1a (vecteurs d'essai).

| Mode | VIS | Image | Durée | Émission v1 | Réception |
|---|---|---|---|---|---|
| Robot 36 | 8 | 320 × 240 | 36 s | ✅ | ✅ |
| Robot 72 | 12 | 320 × 240 | 72 s | | ✅ |
| Martin M1 | 44 | 320 × 256 | 114 s | ✅ | ✅ |
| Martin M2 | 40 | 320 × 256 | 58 s | ✅ | ✅ |
| Scottie S1 | 60 | 320 × 256 | 110 s | ✅ | ✅ |
| Scottie S2 | 56 | 320 × 256 | 71 s | ✅ | ✅ |
| Scottie DX | 76 | 320 × 256 | 269 s | | ✅ |
| PD 50 | 93 | 320 × 256 | 50 s | ✅ | ✅ |
| PD 90 | 99 | 320 × 256 | 90 s | ✅ | ✅ |
| PD 120 | 95 | 640 × 496 | 126 s | | ✅ (ISS) |
| PD 160 | 98 | 512 × 400 | 161 s | | ✅ |
| PD 180 | 96 | 640 × 496 | 187 s | | ✅ |
| PD 240 | 97 | 640 × 496 | 248 s | | ✅ |
| PD 290 | 94 | 800 × 616 | 289 s | | ✅ |
| Wraase SC2-180 | 55 | 320 × 256 | 182 s | | ✅ |

- Les modes sont une TABLE DE DONNÉES (timings de chaque partie de ligne, ordre des couleurs, VIS, taille) : ajouter
  un mode = une ligne et ses vecteurs d'essai, jamais un `if mode ==` dispersé.
- Émission v1 : deux formats d'image seulement, 320 × 256 et 320 × 240 (Robot 36). Correction d'une indication
  donnée pendant la discussion : PD 90 est en 320 × 256, pas en 640 × 496.
- Avec le plafond actuel du TOT (120 s), tous les modes d'émission v1 passent ; Martin M1 (114 s) de justesse avec la
  marge du § 6.3. Un mode plus long que le plafond reste en réception seule.

## 4. Le mode « SSTV » de la station

- L'opérateur choisit « SSTV » comme il choisit « FT8 » (cahier FT8 § 4) : le poste est mis dans `[digital] mode`
  (commande de mode ORDINAIRE de l'opérateur, jamais d'elle-même par la station), l'onglet SSTV s'affiche.
- En entrant : fenêtre d'autorisation du TOT si le mode d'émission le plus long proposé dépasse le TOT de l'opérateur
  (décision 4, § 6.3).
- En sortant (autre mode choisi, onglet fermé, client déconnecté) : autorisation du TOT perdue, envoi en cours coupé
  (§ 6.4), décodage selon la décision 7.
- Pas d'émission SSTV depuis Android Auto, le mode conduite, ni par un visiteur (comme la CW). Un visiteur peut voir
  les images reçues (comme les messages FT8, décision 10 du cahier FT8) si l'opérateur l'a permis.

## 5. Réception

### 5.1 Chaîne

- Usage du bus de canaux : `ChannelRequest("sstv", category="poste" ou "veille", out_rate=12000)` sur `rig` ; sur le
  SDR (`sdr` ou `both`) quand le lot MC2 existera, à la fréquence `[sstv] sdr_freq`.
- Décodeur sur la station (pas sur le téléphone : son à pleine qualité, rien ne passe par Opus) : démodulation de
  la fréquence instantanée, détection du VIS, synchronisation des lignes, correction de pente (horloge de l'émetteur),
  couleurs ; lignes envoyées aux clients au fil de l'eau (aperçu qui se remplit).
- Langage : Python + numpy d'abord (12 kHz, coût faible) ; un module C seulement si une mesure sur un Pi l'exige.
  Références de lecture : slowrx, QSSTV (GPL, compatibles AGPL) ; écriture propre, table des modes du § 3.
- `both` : deux usages, deux décodeurs ; chaque image porte sa source.

### 5.2 Fin d'une image

Une image est **complète** (toutes ses lignes), **incomplète** (signal perdu, bruit, nouvelle image qui commence) ou
**jetée**. Elle est jetée si :
- elle chevauche une émission du poste (décision 11 : une trame `tx` pendant son décodage) ;
- `[sstv] discard_partial = true` et elle s'arrête avant `partial_min_pct` (20 %) de sa hauteur (décision 9) ;
- le bus signale un trou (`gap`, `resumed`) : l'image est close comme incomplète à cet endroit (puis même règle).

### 5.3 Galerie de la station

- Images gardées dans le dossier de données de la station : PNG, avec date et heure UTC, fréquence, mode, source,
  état (complète / incomplète), marque « garder ».
- 100 images au plus (`gallery_max`, décision 8) : la plus ancienne non marquée « garder » s'en va d'abord.
- Veille (`rx_watch`) : décodage sans client ; sinon décodage seulement tant qu'un opérateur est en mode SSTV, plus
  l'image en cours quand il part (décision 7).

### 5.4 Téléphone

- À chaque image complète, et à la reconnexion pour celles qui manquent : enregistrée dans Photos (album
  « openRemoteTRX SSTV », MediaStore ; aucune permission depuis Android 10). openRemoteTRX Lite (Android 8-9) : hors
  du sujet.
- Une image incomplète reste dans la galerie de la station, avec un bouton « Enregistrer ».
- Nom : `AAAA-MM-JJ_HHMMSS_<fréquence>kHz_<mode>[_SDR].png`, mêmes renseignements dans la description de la photo.

## 6. Émission

### 6.1 Image envoyée à la station

- Le téléphone compose l'image (§ 7) et l'envoie à la TAILLE EXACTE du mode (320 × 256 ou 320 × 240) par une route
  HTTPS authentifiée de la passerelle (une image dépasse la limite de 64 ko d'un message du canal de données). La
  station refuse tout autre format ou taille, et ne garde que la dernière image du client.
- La station fabrique le son : en-tête (calibrage et VIS) puis les lignes, d'après la table du § 3, à la cadence de la
  carte son du poste, niveau `tx_gain_db` de la station.

### 6.2 `sstv_send` : une prise d'émission normale

- Mêmes refus que toggle (verrou mono-client, opérateur sur place, bandes vérifiées sur la fréquence porteuse réelle,
  décalage relais, mise en sécurité, carte son absente…), mêmes battements (500 ms, coupure à 2 s), TOT (§ 6.3).
- Le poste doit déjà être dans `[digital] mode`, sinon refus `sstv_mode` et bouton « Passer en … » (comme la CW) : la
  station ne change jamais le mode d'elle-même.
- Porte d'émission RÉSERVÉE au son SSTV fabriqué par la station : le micro du client reste fermé du début à la fin.
- Avis au premier envoi : une image, c'est une porteuse pleine pendant jusqu'à deux minutes ; puissance à réduire
  selon le poste. Alerte seule, rien d'imposé.
- Désactivé par défaut (`[sstv] enabled = false`).

### 6.3 TOT

- Le réglage du TOT de l'opérateur n'est JAMAIS modifié. Chaque `sstv_send` reçoit SON TOT, réservé à cette émission :
  durée du mode + `tot_margin_s` (5 s), jamais au-delà du plafond de la station (`tot_ceiling_s`, réglable sur la
  station seulement). Au-delà du plafond : refus `sstv_tot_ceiling`.
- Fenêtre d'autorisation (décision 4) : au passage en mode SSTV, si le mode d'émission le plus long proposé dépasse le
  TOT de l'opérateur : « Une image Martin M1 dure 114 s, ton TOT est de 90 s. Autoriser les images SSTV jusqu'à
  119 s ? ». Refusée : seuls les modes qui tiennent dans le TOT de l'opérateur sont proposés.
- L'autorisation vit EN MÉMOIRE de la station, attachée à la connexion du client et au mode SSTV ; elle tombe à la
  sortie du mode SSTV, à la déconnexion, au redémarrage de la passerelle. Rien à « remettre » : rien n'a été écrit
  (décision 3 : on revient toujours au TOT d'origine, application tuée comprise).
- Bip d'avertissement 10 s avant la fin du TOT réservé : seulement si l'image n'est pas finie à ce moment (blocage).

### 6.4 Coupures

STOP, battement perdu, déconnexion, sortie du mode SSTV, TOT, opérateur sur place, toute coupure existante : son
coupé net (pas de fin d'image), puis « T 0 » et la suite habituelle. Fin normale de l'image : retour en réception
comme un toggle relâché par le propriétaire (roger bip ou SELCALL de fin selon les réglages, règles du § « bips de
fin » de CLAUDE.md, seulement si le TOT réservé le contient encore).

### 6.5 Tests de panne exigés (lot SS2)

Battement perdu pendant une image, connexion fermée, gel de la passerelle (superviseur), TOT réservé dépassé, STOP,
sortie du mode SSTV, image refusée (taille, format), poste pas dans `[digital] mode`, autorisation perdue à la
reconnexion, aucune autorisation qui survive à une nouvelle connexion, micro jamais ouvert, modèle factice Hamlib.

## 7. Composition sur le téléphone

1. Photo (appareil photo) ou image de la galerie (sélecteur de photos d'Android).
2. Mode d'émission choisi AVANT le recadrage : il fixe le cadre (5:4 pour 320 × 256, 4:3 pour 320 × 240).
3. Recadrage au toucher dans ce cadre (déplacer, agrandir).
4. Gabarit (§ 8) posé par-dessus, choisi dans la liste de la station ; « aucun » possible.
5. Aperçu à la taille RÉELLE de l'image (un texte fin devient illisible en 320 pixels de large) ; rappel : l'indicatif
   doit figurer dans l'image ou être annoncé (avis seul, aucun contrôle).
6. Envoi (§ 6.1), puis « Émettre » (§ 6.2). Progression de l'émission ligne par ligne, temps restant, STOP.

## 8. Gabarits (sur la station)

- PNG avec transparence, dans le dossier de données de la station ; aux tailles 320 × 256 et 320 × 240 (un gabarit
  d'une taille sert aux modes de cette taille ; l'autre taille : proposé avec un avertissement, mis à l'échelle).
- Rubrique « Gabarits SSTV » de la page web, ouverte depuis le navigateur de n'importe quel PC (décision 5) :
  envoyer, voir, renommer, supprimer. Propriétaire ou administrateur seulement, jamais un visiteur.
- Contrôles : PNG seulement, taille maximale du fichier, dimensions exactes, nom nettoyé, nombre maximal.
- Gabarits vierges à télécharger depuis la page (cadre, zone libre au centre conseillée, emplacements de texte).
- Plus tard (SS5) : zones de texte remplies à l'envoi (`{CALL}`, `{RST}`, `{DATE}`, indicatif du correspondant lu dans
  le journal de trafic).

## 9. Configuration (`station.toml`, section `[sstv]`, noms figés au lot qui les livre)

| Clé | Défaut | Rôle |
|---|---|---|
| `enabled` | `false` | émission SSTV possible |
| `rx_watch` | `false` | veille sans client (décision 7) |
| `rx_source` | `"rig"` | `rig`, `sdr` ou `both` (décision 10) |
| `sdr_freq` | `14230000` | fréquence de la veille par le SDR (lot SS6) |
| `gallery_max` | `100` | images gardées sur la station (décision 8) |
| `discard_partial` | `true` | jeter une image arrêtée trop tôt (décision 9) |
| `partial_min_pct` | `20` | seuil de hauteur (décision 9) |
| `tot_margin_s` | `5` | marge ajoutée à la durée d'une image pour son TOT réservé (§ 6.3) |
| `templates_max` | `50` | gabarits gardés |

Mode du poste : `[digital] mode` (commun, cahier FT8 § 10.1). Menu « Modes numériques » de TRX Console : SSTV ajouté.

## 10. Protocole (noms provisoires, figés au lot qui les livre, `docs/protocole.md`)

FIGÉ au lot SS1b pour la RÉCEPTION (`docs/protocole.md` § 30) : une seule commande `sstv` à actions (`set` {on} =
mode SSTV de ce client côté réception, `gallery`, `image` {image, part} = PNG par morceaux base64 sur le canal de
données, sans route HTTPS, `keep`, `delete`), message `sstv_rx` (`start`, `rows`, `end`), refus `sstv_unavailable`,
`sstv_image`. Pas de `state.sstv` en réception (la réponse de `set` et les messages suffisent). Les noms ci-dessous
restent provisoires pour l'émission (SS2) : `sstv_set` deviendra l'action `set` complétée (modes proposés,
`tot_needed`), `sstv_tot_ack`, `sstv_send`, `sstv_stop` pourront rester des commandes à part (prises d'émission).

- `sstv_set {on}` : entrée et sortie du mode SSTV ; réponse avec la liste des modes proposés et `tot_needed`.
- `sstv_tot_ack` : autorisation du TOT (§ 6.3).
- Route HTTPS `POST /sstv/image` (§ 6.1) ; `sstv_send {mode}` ; `sstv_stop`.
- `state.sstv` : en émission (mode, ligne, temps restant), en réception (mode reconnu, ligne, source).
- `sstv_rx` : lignes d'une image en cours, puis fin (complète / incomplète / jetée et motif).
- Galerie : `sstv_gallery` (liste), route HTTPS pour une image, `sstv_keep`, `sstv_delete`.
- Gabarits : `sstv_templates` (liste), routes HTTPS d'envoi, de lecture et de suppression.
- `hello.features` : `sstv` ; refus `sstv_mode`, `sstv_tot_ceiling`, `sstv_off`, `sstv_image` dans les cinq
  `client.<langue>.json`.

## 11. Découpage en lots

| Lot | Contenu |
|---|---|
| SS0 | ce cahier |
| SS1a | FAIT (étape 586, § 13) : moteur de réception sur la station : table des modes, encodeur (essais, banc), décodeur (VIS, synchronisation, pente, rattrapage d'un saut, couleurs), usage du bus sur `rig` (et `sdr` en attente du lot MC2), galerie de 100 images, image jetée pendant une émission et arrêtée trop tôt, veille, section `[sstv]`, banc `python -m trxstation.sstv.bench` |
| SS1b | FAIT (étape 588, § 14) : protocole de la réception (commande `sstv`, message `sstv_rx`), rubrique « SSTV » de la page (aperçu en direct, galerie : voir, enregistrer, garder, effacer), onglet SSTV du modèle B ; essai réel sur 14,230 MHz |
| SS1c | FAIT (étape 589, § 15) : application : onglet SSTV, aperçu, galerie, images complètes rangées dans Photos (album « openRemoteTRX SSTV »), récupération à la reconnexion de celles qui manquent |
| SS2a | FAIT (étape 615, § 16) : émission côté station : image reçue par morceaux, `sstv_tot_ack`, `sstv_send`, `sstv_stop`, TOT réservé, refus, coupures, tests de panne |
| SS2b | FAIT (étape 616, § 17) : émission depuis l'application (photo recadrée au centre, envoi, autorisation du TOT, progression, STOP) ; SUIVANT essai sur charge fictive avec un second récepteur qui décode |
| SS3 | FAIT (étape 618, § 19) : gabarits sur la station : rubrique de la page, gabarits vierges |
| SS4 | FAIT (étape 619, § 20) : composition dans l'application (galerie ou appareil photo, cadrage au doigt, gabarit posé dessus, aperçu, envoi) |
| SS5 | FAIT (étape 620, § 21) : zones de texte des gabarits (page), remplies par l'application, correspondant lu dans le journal de trafic |
| SS6 | FAIT (étape 622, § 22) : réception par les canaux du SDR (`sdr`, `both`, `sdr_freq`), état des canaux dit aux clients |
| SS7 | FAIT (étape 637, § 24) : émission SSTV dans la page (composition à la souris, gabarit et zones, envoi, autorisation du TOT, STOP), panneau d'étalonnage dans la rubrique SSTV |

Page web : composition et émission plus tard (décision 6 pour les images reçues ; même ordre que le FT8, décision 11
du cahier FT8).

Essais réels : SS1a sur minix-bzh (IC-7300MK2, 14,230 MHz) ; SS2 sur charge fictive, le son émis décodé par un autre
récepteur (ou le SDR de la station) ; puis sur antenne avec un correspondant connu.

## 12 bis. Étalonnage de la modulation et réglages du poste en numérique (demande de l'utilisateur, 2026-12-18)

« Il faut prévoir une phase obligatoire d'étalonnage de la modulation pour éviter la distorsion, surtout en FT8, et un
contrôle à l'émission que les réglages n'ont pas été changés par l'opérateur (gain micro, gain audio USB, égaliseur du
poste, DNR, NR…). On peut proposer à l'opérateur de faire ces changements pour lui quand il passe en mode numérique et
de remettre les anciens quand il en sort. » Sujet COMMUN au FT8, à la SSTV et aux modes numériques à venir : cahier à
part : `docs/numerique-etalonnage-cahier-des-charges.md` (étape 593). La SSTV n'émet pas avant que ce
sujet ait au moins décidé son contrôle avant émission (lot SS2).

## 12. Questions à l'utilisateur (QS1 et QS2 répondues le 2026-12-18 : décisions 12 et 13)

- **QS1 : PTT de phonie en mode SSTV.** Le cahier FT8 le refuse en mode FT8 (décision 14 : on trafique par l'onglet).
  Proposé : même règle en SSTV (on annonce son indicatif en phonie en sortant du mode SSTV, ou par le gabarit). D'accord,
  ou faut-il garder le PTT de phonie en mode SSTV (annonce vocale avant ou après une image) ?
- **QS2 : fréquence en entrant en mode SSTV.** En FT8, la station règle la fréquence FT8 de la bande (décision 6).
  Proposé pour la SSTV : NE PAS changer la fréquence (fréquences d'appel moins figées : 14,230 / 14,233, 7,165 /
  7,171…), mais proposer la liste des fréquences d'appel de la bande en un toucher. D'accord ?

## 13. Lot SS1a FAIT (étape 586, station 0.446.0)

- `trxstation/sstv/` : `modes.py` (15 modes en DONNÉES : parties du motif, synchronisations, VIS, taille ; durées
  vérifiées par les essais), `color.py` (YUV BT.601), `encoder.py` (phase continue, chaque partie à son instant exact),
  `decoder.py` (piste de fréquence par démodulation à 1 700 Hz ± 900 Hz, en-tête VIS sur la piste lissée avec parité,
  synchronisations par filtre adapté, droite des moindres carrés = correction de pente, rattrapage sur une fenêtre
  large après deux motifs sans synchronisation, aperçu ligne par ligne puis rendu final, fin complète / incomplète),
  `gallery.py` (PNG + index, 100 images, « garder »), `service.py` (usage du bus de canaux, règles du § 5.2 : image
  jetée sur une trame `tx`, close sur un trou, trop courte jetée selon le réglage ; décision 7 : image en cours finie
  puis arrêt), `bench.py`.
- Passerelle : `_start_sstv` (`gateway/main.py`), `manager.sstv`. Section `[sstv]` : `rx_watch`, `rx_source`, `sdr_freq`,
  `gallery_max`, `discard_partial`, `partial_min_pct` (notice en cinq langues). `operator_active` reste faux jusqu'au
  lot SS1b : sans veille, rien n'est décodé.
- Mesures sur signaux fabriqués (tests `tests/test_sstv_ss1a.py`) : VIS reconnu pour les 15 modes avec du bruit
  (instant de début à moins de 3 ms) ; images complètes Robot 36, Martin M2, Scottie S2, PD 50 avec un rapport
  signal / bruit de 20 dB (écart médian de couleur < 8 sur 255) ; émetteur décalé de 0,3 % : pente corrigée ; saut de
  20 ms du son : rattrapé ; signal perdu à 30 % : image close à 30 % ; bruit seul : aucune fausse image.
- Reste à prouver sur un VRAI signal : un enregistrement réel (14,230 MHz ou ISS) passé au banc, puis la veille sur
  minix-bzh (essais de l'étape 586).

## 14. Lot SS1b FAIT (étape 588, station 0.447.0)

- Station : `trxstation/sstv/clients.py` (`SstvClients`) : spectateurs = opérateurs en mode SSTV ; `operator_active`
  du récepteur = au moins un spectateur ; le dernier qui part (action `set` {on: false} ou connexion fermée) laisse
  finir l'image en cours (décision 7) ; messages `sstv_rx` : `start`, `rows` (RGB en base64, 15 000 octets bruts au
  plus par message), `end` (avec l'identifiant de la galerie) ; heures en millisecondes (`utc_ms`, sûres en
  JavaScript) ; galerie : liste, PNG par morceaux de 36 000 octets, garder, effacer. Commande `sstv` (protocole,
  accès : opérateurs seulement, session, `hello.features` « sstv »). Rien ne touche au poste ni au PTT.
- Page : rubrique « SSTV » (`sstv.js`) : rubrique ouverte = mode SSTV (fermée = sortie ; reconnexion = mode SSTV
  redemandé si la rubrique est ouverte), aperçu qui se dessine ligne par ligne, motif de fin, galerie (voir dans la
  page sans URL d'image, enregistrer sous le nom du § 5.4, garder, effacer en deux appuis) ; onglet SSTV du modèle B.
- Application : commande `Sstv` du protocole seulement (contrat) ; écran au lot SS1c.
- Tests : `tests/test_sstv_ss1b.py`, `tests/js/sstv_test.js`, exemples du contrat (`commands.json`, `messages.json`).

## 15. Lot SS1c FAIT (étape 589, station 0.448.0, application 0.125.0)

- Logique (`android/logic/.../Sstv.kt`, `SstvClient`, même rôle que `sstv.js`) : onglet affiché = action `set`
  {on: true}, quitté = {on: false} ; reconnexion = galerie relue et mode SSTV redemandé si l'onglet est ouvert ;
  aperçu ARGB rempli ligne par ligne ; galerie ; téléchargement par morceaux, un à la fois ; nom de fichier et
  textes identiques à la page (catalogue `shared`, même clé des deux côtés).
- Photos (`android/core/.../SstvPhotos.kt`) : album « openRemoteTRX SSTV » (MediaStore, Android 10+, sans
  autorisation), nom du § 5.4, description = ligne de la galerie, date de prise de vue = heure de l'image. Rangées
  d'office : les images COMPLÈTES qui manquent, à chaque fin d'image et à chaque connexion (galerie relue). Pour ne
  pas verser d'un coup la galerie d'une station déjà pleine, seules les images reçues DEPUIS la première connexion du
  téléphone à cette station (compte) sont rangées d'office ; les autres, et les incomplètes, par le bouton « Photos ».
  Une image rangée est retenue (par compte), même si l'écriture a échoué (pas de boucle) : le bouton la refait.
- Onglet « SSTV » (`app/.../SstvTab.kt`) : état de la réception, aperçu, motif de fin, image ouverte, galerie (voir,
  Photos, garder, effacer en deux appuis) ; masquable dans « Fonctionnalités mobiles » (affiché par défaut) ;
  tablette : section SSTV. Pas dans Android Auto ni le mode conduite (aucun onglet là-bas).
- Tests : `SstvTest.kt` (exemples du contrat), `ContractTest` (`sstv_rx`).

## 16. Lot SS2a FAIT (étape 615, station 0.472.0) : émission côté station

- `trxstation/gateway/sstv_tx.py` (`SstvTransmitter`) : modes proposés à l'émission, TOT réservé (durée + `[sstv]
  tot_margin_s`, 5 s par défaut, 4 à 15), image gardée par client (la dernière), autorisation du TOT gardée en
  mémoire pour la connexion et ce passage en mode SSTV, contrôles avant la prise, suivi de l'image (progression,
  ALC, fréquence), fin. Protocole : `docs/protocole.md` § 30.1.
- `PttController.send_sstv_image` (`safety/ptt.py`) : UNE prise normale (chemin de `selcall_send` et du FT8 :
  mêmes refus, verrou, battements, opérateur sur place, porte du micro FERMÉE) dont le TOT est remplacé, pour CETTE
  prise seulement, par le TOT réservé ; refus si le TOT réservé dépasse `[safety] tot_ceiling_s` ou ne contient pas
  la séquence ; le réglage du TOT de l'opérateur n'est jamais changé ; toute coupure remet le TOT normal. Bip de
  10 s avant la fin seulement si l'image n'est pas finie à ce moment (une image qui tient dans son TOT ne bipe pas).
  Code ORT-5056 « Émission SSTV arrêtée » à toute fin autre que l'image finie.
- Contrôles avant la prise : mode SSTV de ce client, image du mode demandé, TOT réservé sous le plafond et
  autorisé s'il dépasse le TOT de l'opérateur, poste dans son mode numérique (`[digital] mode`, jamais changé par
  la station), bandes vérifiées aux deux bords du signal (1100 et 2300 Hz) et à la fréquence affichée, étalonnage
  numérique valable (`digital_check`, § 12 bis) ; le son est fabriqué AVANT la prise (dans un fil à part).
- Coupures (§ 6.4) : STOP / `sstv_stop`, battement perdu, connexion fermée, sortie du mode SSTV (`sstv_off`),
  fréquence changée (`sstv_qsy`, ou l'opérateur sur place), TOT, image plus longue que prévu (`sstv_timeout`),
  erreur du son (`sstv_failed`) ; une seule image à la fois (`sstv_busy`, CW ou FT8 armés compris).
- ÉCARTS au cahier (à valider par l'utilisateur) : l'image monte par le canal de données en morceaux base64
  (`sstv_upload`, comme la galerie de la réception), pas par une route HTTPS ; réglage `[sstv] tx_enabled` (et
  non `enabled`, comme le FT8) ; pas de roger bip ni de trame SELCALL en fin d'image (retour en réception simple,
  `sstv_sent`) ; `sstv_set` du § 10 = champ `tx` de la réponse de l'action `set` existante.
- Tests de panne (§ 6.5) : `tests/test_sstv_tx.py` (refus sans émission, plafond, autorisation oubliée avec le mode,
  image = une prise avec son TOT réservé et micro fermé, STOP, battement perdu, sortie du mode, connexion fermée,
  changement de fréquence, seconde image refusée).
- AUCUNE émission réelle à ce lot. SUIVANT SS2b (application), puis essai sur charge fictive avec un second
  récepteur qui décode.

## 17. Lot SS2b FAIT (étape 616, station 0.473.0, application 0.139.0) : émission depuis l'application

- Logique (`android/logic/.../SstvTx.kt`, `SstvTxClient`) : champ `tx` de la réponse de l'action `set`, fenêtre du
  TOT réservé UNE fois au passage en mode SSTV (décision 4 ; « Non » = seuls les modes qui tiennent dans le TOT de
  l'opérateur ; « Autoriser les modes longs » la rouvre), photo envoyée par morceaux (`sstv_upload`, un à la fois,
  remplacée si une autre photo est choisie), « Émettre l'image » (`sstv_send`, même double sécurité que le PTT :
  « Émission autorisée » exigée, rien pendant une autre émission), battements de la demande à la fin de l'image (le
  son est fabriqué avant la prise), message `sstv_tx` (bandeau, temps restant, alerte ALC, fin), STOP
  (`sstv_stop`), « Émission autorisée » retirée = STOP ; sortie du mode SSTV = tout oublié, comme la station.
- Écran (`app/.../SstvTxPanel.kt`, dans l'onglet SSTV) : mode choisi AVANT la photo (§ 7.2), photo du sélecteur
  d'Android recadrée AU CENTRE au format du mode et réduite à sa taille exacte (PNG), aperçu à la taille réelle
  (§ 7.5), rappels de l'indicatif et de la puissance (avis seuls). Écran tactile seulement : ni Android Auto ni
  mode conduite (aucun onglet SSTV là-bas).
- Reste du § 7 pour SS4 : appareil photo, recadrage au toucher (déplacer, agrandir), gabarit posé par-dessus
  (SS3, SS5). Page web : plus tard (décision 6).
- Tests : `SstvTxTest.kt` (fenêtre du TOT, envoi par morceaux sans émission, photo trop lourde ou refusée, double
  sécurité, battements, progression, fin, coupure, sortie du mode, station sans émission), `ContractTest`
  (`sstv_tx`). AUCUNE émission réelle à ce lot.

## 18. Correctif de l'étape 617 (station 0.474.0, application 0.140.0)

Premier essai réel (2026-12-29) : autorisation du TOT reçue, photo préparée, mais envoi bloqué à 0 % : le morceau
(48 000 caractères) dépassait la limite de 2 048 octets des messages, la station répondait `error too_large` sans
`id` et l'application attendait. `sstv_upload` entre dans les gros messages (`LARGE_MESSAGES`, 49 000 octets) ; une
commande de l'émission SSTV sans réponse débloque l'onglet (envoi à refaire, « Émettre » de nouveau possible).
Tests avec un morceau de taille réelle des deux côtés.

## 19. Lot SS3 FAIT (étape 618, station 0.475.0) : gabarits sur la station

- `trxstation/sstv/templates.py` (`Templates`) : dossier `state_dir/sstv/gabarits/`, `index.json` ; PNG de 300 ko
  au plus, dimensions 320 × 256 ou 320 × 240 lues dans l'en-tête AVANT tout décodage, transparence exigée (refus
  `sstv_template_opaque` : un gabarit opaque cacherait la photo), nom nettoyé (40 caractères), `[sstv]
  templates_max` (50, 1 à 200) ; le PNG est RÉÉCRIT par la station (RGBA, sans métadonnées). Renommer ou supprimer :
  le compte qui l'a envoyé, ou un administrateur (`admin = true`).
- Protocole (`docs/protocole.md` § 30.2) : actions `templates`, `template`, `template_upload`, `template_rename`,
  `template_delete` de la commande `sstv` ; ÉCART au § 10 : pas de route HTTPS, le PNG passe par le canal de
  données en morceaux (comme la galerie et l'image à émettre) ; seule `template_upload` a droit aux gros messages.
- Page : partie « Gabarits de l'émission » de la rubrique SSTV (liste, voir sur un damier qui montre la
  transparence, envoyer, renommer, supprimer en deux appuis) et gabarits VIERGES fabriqués par la page (cadre,
  bandeau du haut pour l'indicatif, bandeau du bas pour report, date, lieu, centre libre en pointillés), à compléter
  dans un logiciel de dessin. Pas d'autre taille que celles des modes : le cas « autre taille mise à l'échelle avec
  un avertissement » du § 8 n'est pas fait (refus net, plus simple et sans surprise).
- Tests : `tests/test_sstv_templates.py` (contrôles, réécriture, droits, envoi dans l'ordre, relu après
  redémarrage, protocole), `tests/js/sstv_test.js`.
- SUIVANT SS4 : gabarit choisi dans l'application et posé sur la photo avant l'envoi.

## 20. Lot SS4 FAIT (étape 619, station 0.476.0, application 0.141.0) : composition dans l'application

- Photo : galerie (sélecteur de photos) ou appareil photo (`TakePicture`, fichier `cache/sstv/photo.jpg` partagé
  par le FileProvider), réduite à 1 600 points au plus à la lecture.
- Cadrage au doigt (`logic/SstvTx.kt`, `SstvCrop` / `SstvCrops`) : le cadre a les proportions du mode ; glisser
  déplace la photo, pincer l'agrandit (×1 à ×8) ; le centre est toujours ramené dans la photo : jamais de bord vide.
- Gabarit : la station annonce `hello.features « sstv_templates »` (0.476.0+) ; l'application lit la liste
  (`templates`), ne propose que ceux à la taille du mode choisi, télécharge le PNG choisi par morceaux (`template`,
  cache de 8 gabarits) et le pose sur la photo dans l'éditeur ; gabarit supprimé entre-temps = avis, liste relue.
- « Utiliser cette image » : photo cadrée à la taille exacte du mode, gabarit dessiné par-dessus, PNG ; la suite est
  celle du lot SS2b (aperçu à la taille réelle, envoi à la station, TOT, « Émettre l'image », STOP) : AUCUNE
  nouvelle prise d'émission, aucune règle de sécurité changée.
- Tests : `SstvTxTest` (cadrage, zoom borné, bords), `SstvTest` (liste, morceaux, cache, refus, rien sans la
  fonction), `tests/test_sstv_templates.py`.
- SUIVANT SS5 (zones de texte des gabarits, indicatif lu dans le journal de trafic).

## 21. Lot SS5 FAIT (étape 620, station 0.477.0, application 0.142.0) : zones de texte des gabarits

- Station (`sstv/templates.py`, `clean_zones`) : 8 zones au plus par gabarit, rangées dans `index.json` ; zone =
  rectangle dans l'image (8 points au moins), texte de 1 à 60 caractères, champs `{CALL}`, `{TO}`, `{RST}`, `{DATE}`,
  `{TIME}`, `{FREQ}`, `{MODE}`, `{LOC}` (tout autre refusé : faute de frappe vue tout de suite), taille 8 à 64,
  couleur `#rrggbb`, alignement, gras, contour ; mêmes droits que renommer. Action `template_zones` de `sstv`
  (protocole § 30.2), refus `sstv_template_zones`. La station NE DESSINE RIEN.
- `{CALL}` et `{LOC}` : `[journal] callsign` et `locator`, envoyés dans le champ `tx` de `sstv set` (`identity()`).
- Page : bouton « Voir » d'un gabarit = aperçu avec ses zones (cadres pointillés, valeurs d'exemple), une ligne par
  zone (texte, position, taille, couleur, alignement, gras, contour, retirer), « Ajouter une zone », « Zones types »
  (indicatif dans le bandeau du haut, correspondant, report, date et heure dans celui du bas, comme les gabarits
  vierges), « Enregistrer les zones ». Les gabarits vierges se téléchargent désormais SANS texte d'exemple (les
  textes viennent des zones).
- Application : zones dessinées sur la photo dans l'éditeur et dans l'image émise (`SstvZones` : remplissage,
  taille réduite d'un point jusqu'à tenir, contour noir), À L'IDENTIQUE de la page (mêmes cas de test des deux
  côtés) ; cases « Correspondant » (dernier QSO du journal, modifiable) et « Report » (595) seulement si une zone
  les utilise ; avis si `{CALL}` est demandé et l'indicatif de la station vide. Date et heure prises à la minute
  de la composition.
- Rien ne change à l'émission (même chemin que les lots SS2b et SS4).
- Tests : `tests/test_sstv_templates.py`, `tests/js/sstv_test.js`, `SstvZonesTest`.
- SUIVANT SS6 (réception par les canaux du SDR, après MC2).

## 22. Lot SS6 FAIT (étape 622, station 0.479.0, application 0.143.0) : réception par le SDR

- La demande de canal `sdr` existait depuis SS1a (`requests()` : `sdr_freq`, LSB sous 10 MHz, USB au-dessus, 3 kHz,
  AGC lente) ; elle trouve désormais la source `sdr` du bus (lot MC2a du cahier des canaux) : un canal de fond du SDR,
  sans rien changer à l'écoute du SDR ni à son waterfall. Images rangées avec `source = "sdr"` (« SDR » dans la page,
  nom de fichier `_SDR`), heure à l'antenne donnée par sdr-core.
- Image chevauchant une émission du poste : jetée, comme sur le canal `rig` (drapeau `tx` du bus, décision 11).
- Depuis l'étape 624 (lot MC2c) : `[sstv] sdr_retune = true` permet à la veille de recaler le centre du SDR (100 kHz
  sous `sdr_freq`) quand personne ne l'utilise ; un opérateur ne peut plus déplacer le SDR au point de faire sortir
  un canal SSTV actif (refus clair). Sans `sdr_retune`, ce qui suit reste vrai.
- La station NE DÉPLACE PAS le centre du SDR (lot MC2c du cahier des canaux) : `sdr_freq` hors de la bande du SDR =
  canal `suspendu` / `hors_plage`, repris quand un opérateur y met le centre ; SDR en veille ou arrêté =
  `source_absente` (un canal ouvert empêche la veille : avec `rx_watch` et `sdr`, le SDR reste allumé) ; bridage =
  `charge` ; module SDR absent = `en_attente`.
- Clients : `channels` porte `reason` et `freq_hz` ; tout changement d'état d'un canal déjà ouvert est poussé
  (`sstv_rx` `state`, même contenu que la réponse de `set`) ; texte commun page / application (`sstv.wait_*`).
- Tests : `tests/test_sstv_ss6.py` (Robot 36 décodé par le canal du SDR, états poussés), `tests/js/sstv_test.js`,
  `SstvTest`.
- SUIVANT : essai avec le vrai SDR (E910) sur une fréquence SSTV active ; recalage du centre par la veille (MC2c).

## 23. Réception active dite (étape 628, station 0.485.0, application 0.145.0)

- Demande de l'utilisateur (2026-12-30) : « voir dans l'onglet SSTV sur quelle fréquence la réception de fond est
  active » ; la ligne d'état ne disait que « La station écoute (veille permanente réglée sur la station). ».
- La ligne d'état de la rubrique SSTV (page) et de l'onglet SSTV (application) ajoute « Réception active : poste, sur
  sa fréquence, SDR sur 14,230 MHz. » : le canal du poste suit la fréquence du poste (déjà affichée), celui du SDR une
  fréquence fixe (`sdr_freq`) ; les canaux en attente restent dits après (« En attente : … »).
- Textes communs `sstv.state_active`, `sstv.active_rig`, `sstv.active_sdr` (5 langues) ; `sstv.js activeText`,
  `Sstvs.activeText`, `SstvState.active` ; aucun changement du protocole (champ `channels` de l'étape 622).
- Tests : `tests/js/sstv_test.js`, `SstvTest`.

## 24. Lot SS7 FAIT (étape 637, station 0.494.0, 2026-12-30) : émission SSTV dans la page

« Oui, lance l'émission SSTV dans la page » (utilisateur, 2026-12-30). AUCUNE émission réelle à ce lot ; rien ne
change côté station : la page envoie les MÊMES commandes que l'application (protocole § 30.1), avec les mêmes gardes.

- Cadre « Émission SSTV » (`#sstv-tx`, construit par `sstvtx.js`) dans la rubrique SSTV de la page (et l'onglet SSTV
  du modèle B, marqué désormais « émet », jamais détachable) ; opérateurs, fonction `sstv_tx`, rubrique ouverte
  (mode SSTV de la station).
  - Fenêtre du TOT réservé (dans le cadre, pas une boîte du navigateur) UNE fois au passage en mode SSTV, comme
    l'application ; « Non, modes courts seulement », « Autoriser les modes longs » la rouvre.
  - Mode choisi d'abord (il fixe le cadre) ; « Choisir une photo » (fichier du PC, réduit à 1 600 points au plus) ;
    éditeur à la taille du mode : glisser à la souris pour déplacer, molette ou curseur « Agrandissement » (×1 à ×8),
    la zone reste toujours dans la photo (mêmes règles que `SstvCrops`) ; gabarit de la station à la taille du mode
    posé dessus, zones de texte remplies (indicatif et locator de la station, correspondant et report saisis, date,
    heure UTC, fréquence du poste, mode) avec les règles de `sstv.js drawZones`.
  - « Utiliser cette image » : PNG à la taille EXACTE du mode, envoyé par morceaux (`sstv_upload`, 48 000 caractères,
    un à la fois, 12 au plus ; trop lourde = refusée avant l'envoi) ; aperçu à la taille réelle (pixels nets) ;
    progression ; n'émet RIEN.
  - « Émettre l'image (mode, durée) » : actif quand l'image de ce mode est prête sur la station et qu'aucun autre
    opérateur n'émet une image ; « Émission autorisée » exigée et poste en réception, sinon rien n'est envoyé ;
    `sstv_send` avec `origin` = `web` ; « Préparation du son par la station… » puis bandeau rouge « ÉMISSION SSTV :
    mode, reste N s », barre de progression, STOP rouge ; fin (« Image … émise » ou « coupée : raison ») et alertes
    ALC dites dans le cadre et le journal de la page.
  - Refus `sstv_mode` (poste hors de son mode numérique) : bouton « Passer en PKTUSB » (mode de `hello.digital`,
    sinon FT8, CW ou fiche du poste) = commande `set_mode` ORDINAIRE de l'opérateur ; la page ne change jamais le mode
    d'elle-même.
- Gardes de la liaison (`client.js`) : battements de la demande (`sstv_send` attend jusqu'à 20 s : la station fabrique
  le son avant la prise) jusqu'à la fin de l'image ; micro du navigateur jamais ouvert pendant l'image ; STOP
  (`sstv_stop`) quand « Émission autorisée » est décochée, quand la page est masquée, quand la rubrique se ferme (STOP
  envoyé AVANT la sortie du mode SSTV), et quand `sstv_send` reste sans réponse (dans le doute) ; sortie du mode SSTV
  et nouvelle connexion : autorisation et image oubliées, comme la station.
- Étalonnage de l'émission numérique : le panneau « Émission numérique » (lot N4a, § 23 du cahier numérique) est
  désormais montré dans la rubrique SSTV ouverte (un seul panneau, déplacé entre les rubriques FT8 et SSTV).
- Textes : ceux de l'émission SSTV de l'application passés au tronc commun (`shared.*.json`, mêmes clés
  `sstvtab.tx_*`, `sstvtx.*`) ; propres à la page : `sstvtx.page_arm_first`, `page_hidden`, `page_crop_hint`,
  `page_zoom`, `page_mode_switch` (5 langues).
- Tests : `tests/js/sstvtx_test.js` (morceaux, modes, cadrage au centre et à la souris, valeurs des zones, état avec
  les exemples du contrat, panneau monté sur un faux document : fenêtre du TOT, photo, envoi, Émettre, STOP,
  « Passer en … », image d'un autre opérateur, fonction absente), `tests/js/client_test.js` (tests de panne : case et
  réception exigées, battements de la demande à la fin, micro fermé, case décochée, page masquée, rubrique fermée =
  STOP avant la sortie, sans réponse = STOP, refus du mode, morceaux un à la fois, refus et absence de réponse à
  l'envoi, visiteur) ; `test_script_only_sends_commands_the_server_knows` : les quatre commandes de l'émission SSTV
  ne sont plus « plus tard ».
- Pas encore : essai dans un vrai navigateur, puis sur charge fictive avec l'accord de l'utilisateur ; décodage par
  un second récepteur.

## 25. Corrections (étape 638, station 0.495.0, application 0.149.0, 2026-12-30)

- Page 0.494.0 : connexion bloquée sur « Station vérification… » (essai de l'utilisateur, paquet 494). `client.js` lit
  `TrxSstvTx` au chargement, mais `sstvtx.js` était chargé APRÈS lui dans `index.html` : le client ne se créait plus.
  Les tests Node chargent les scripts par `require` et ne pouvaient pas le voir. Corrigé : `sstv.js` et `sstvtx.js`
  chargés avant `client.js` ; `sstvtx.js` lit `sstv.js` à l'usage. Deux tests nouveaux :
  `test_scripts_read_at_load_by_client_js_come_before_it_in_the_page` (ordre des scripts) et
  `tests/js/load_order_test.js` (scripts d'`index.html` exécutés comme dans un navigateur, sans `require`, puis client
  créé ; il reproduit la panne avec l'ancien ordre).
- Application : « Voir » de la galerie ne montrait plus rien (signalé par l'utilisateur). Les images se téléchargent
  une à la fois ; une réponse perdue (délai de 5 s) laissait le téléchargement en cours pris pour toujours, et tous les
  « Voir » suivants attendaient sans rien dire jusqu'à la reconnexion ; en plus, « Voir » passait après les images à
  ranger dans Photos. Corrigé (`SstvClient.onTimeout`, appelé par la session sur une commande `sstv` sans réponse) :
  file débloquée, avis « La station n'a pas répondu à la demande d'image : touche de nouveau « Voir ». », image pour
  Photos redemandée à la lecture suivante de la galerie ; « Voir » passe en tête de file. Même déblocage pour un
  gabarit. Test `SstvTest`.

