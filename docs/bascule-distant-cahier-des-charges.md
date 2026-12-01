# Réglages du poste pour le pilotage à distance : lecture, bascule, remise en état

Cahier des charges v2 (étape 437, 2026-12-01). Aucun code. Décisions de l'utilisateur du 2026-12-01 au § 2 (v2 :
points 9 à 11).

## 1. Objet

Certains réglages de MENU du poste conditionnent un bon usage à distance : source de la modulation en mode données,
coupleur d'antenne qui s'accorde seul, TOT du poste, extinction automatique. Aujourd'hui la station les LIT (IC-7300MK2
seulement, `spectrum/menus.py`, `rigtot.py`) et prévient par des avis (ORT-5037, 5038, 5040, 5041) ; l'opérateur doit
aller les changer au poste, ce qu'il ne peut pas faire de loin.

But : à la connexion d'un opérateur, montrer les réglages qui ne conviennent pas au distant, les BASCULER sur demande
(ou automatiquement si la station est réglée ainsi), et REMETTRE le poste comme avant à la fin. Pour TOUTES LES MARQUES
à terme : l'architecture ne dépend d'aucune marque ni d'aucun modèle (§ 4).

## 2. Décisions de l'utilisateur (2026-12-01)

1. **Interdits d'écriture levés** : la station peut écrire le coupleur ([TUNER] Switch, PTT Start, décision du
   2026-11-19 revue) et le TOT du poste (bouton reporté du cahier `tot-poste-cahier-des-charges.md` § 9), dans les
   limites de ce cahier.
2. **Remettre le poste comme avant** à la fin, pour tous les réglages basculés ; « on verra à l'usage si ce n'est pas
   tenable » (usure de la mémoire du poste, § 8.4).
3. **Modèles** : l'IC-7300MK2 d'abord, puis chaque Icom compatible une fois QUALIFIÉ ; les autres marques ensuite par
   le même mécanisme. Les outils de qualification vérifient que chaque menu se LIT et s'ÉCRIT (§ 10).
4. **Fenêtre à la connexion** quand des réglages ne conviennent pas au distant (§ 6).
5. **Architecture indépendante des marques** : aucun code de la page, de l'application ni de la logique de la station
   ne dépend d'Icom (§ 4).
6. **Source de modulation sur le micro du poste (Icom DATA MOD = MIC, Yaesu MOD SOURCE = MIC…) = ÉMISSION REFUSÉE**,
   avec un message qui explique pourquoi (§ 7) : en mode données le poste modulerait avec le micro du shack (son de
   la pièce envoyé sur l'air), la voix de l'opérateur distant ne passerait pas.
7. **Mode « automatique » réglé pour TOUTE LA STATION** (pas par compte), dans un menu de TRX Console aux choix
   explicites (§ 9).
8. **Versions des micrologiciels** relevées à chaque qualification, par la CAT ou les commandes du constructeur quand
   c'est possible, sinon recopiées par l'opérateur (§ 11).
9. **Automatique PAR DÉFAUT** (« sinon ça complique la mise en œuvre ») ; menu 2.11 en niveau EXPERT de la console
   (§ 9).
10. **Micro du poste ouvert = refus** : sur l'IC-7300MK2, DATA MOD « MIC,USB » laisse le micro du shack OUVERT
    (relevé de l'utilisateur) : classe `local_mic` comme « MIC » ; seule la valeur « USB » convient au distant.
11. **IC-7300MK2 sans Auto Power OFF** (relevé de l'utilisateur) : rôle `auto_power_off` absent de sa fiche.

## 3. Réglages concernés

### 3.1 Basculés (lecture, écriture, relecture, remise en état)

| Rôle (§ 4.2) | IC-7300MK2 | Valeur pour le distant | Pourquoi |
|---|---|---|---|
| `modulation_source` | DATA MOD, `1A 05 00 85` | USB | voix de la station en PKTUSB / PKTLSB |
| `tuner_auto` | [TUNER] Switch, `1A 05 00 37` | Auto | coupleur rappelé par bande |
| `tuner_ptt_start` | PTT Start, `1A 05 00 38` | ON | accord lancé seul à la prise sur une nouvelle fréquence |
| `rig_tot` | Time-Out Timer, `1A 05 00 32` | 3 min (plus grande valeur ≥ plafond du TOT de la station) | dernière barrière si la station se fige |
| `auto_power_off` | absent de ce poste (§ 2, point 11) | OFF | sinon le poste s'éteint seul à distance (autres postes) |

Numéros relevés dans le manuel CI-V et lus sur le poste (2026-11-19) ; ÉCRITURE jamais essayée : à prouver par la
qualification (§ 10) avant d'être permise.

### 3.2 Lus et signalés, JAMAIS écrits

- `ptt_line_on_port` : Icom USB SEND, USB Keying (CW), USB Keying (RTTY) ; Yaesu RPTT SELECT, PC KEYING. S'ils
  désignent une ligne du second port, ce port N'EST PAS OUVERT (refus au lieu de la coupure après coup de
  `spectrum/probe.py`, `ptt_on_open`). Écrire une mauvaise valeur peut mettre le poste en émission.
- Réglages de la LIAISON elle-même (débit CI-V, adresse, USB Echo, Transceive, fonction du second port, CAT RATE) :
  les écrire peut couper la liaison qui sert à les remettre.
- Niveaux qui fixent la puissance réelle (USB MOD Level, ALC) : réglage de qualification, pas de bascule.

### 3.3 Déjà faits autrement (inchangés)

VOX coupé à la connexion (`switch_vox_off`, Hamlib), spectre en mode centré (second port).

## 4. Architecture : aucune marque hors des dialectes

### 4.1 Trois couches

| Couche | Ce qu'elle sait | Où |
|---|---|---|
| Données du poste | numéros de menu, valeurs, classes, libellés de l'afficheur, valeur pour le distant, `verified` par menu | `trxstation/rigspec/models/<n° Hamlib>.toml`, section `[remote_settings]` |
| Dialectes | lire / écrire un menu pour une FAMILLE DE PROTOCOLE, jamais pour un modèle | `trxstation/rigsettings/dialects/` : `civ_menu` (Icom `1A 05`), `ascii_ex` (Yaesu, Kenwood `EX…;`), `hamlib` (réglage déjà exposé par Hamlib, préféré s'il existe) |
| Logique | lecture, comparaison, bascule, fichier d'origine, remise en état, refus, protocole | `trxstation/rigsettings/` (station), page, application : aucune marque ni aucun modèle |

Un dialecte fabrique la trame d'une entrée de la fiche et décode la réponse, rien d'autre ; la fiche dit lequel
(`dialect = "civ_menu"`). C'est le niveau où travaille Hamlib : compatible avec la règle « aucun code spécifique à un
modèle ».

### 4.2 Rôles et classes

La logique et les clients ne connaissent que des RÔLES (`modulation_source`, `tuner_auto`, `tuner_ptt_start`,
`rig_tot`, `auto_power_off`, `ptt_line_on_port` ; liste fermée, un nouveau rôle s'ajoute ici). Chaque VALEUR d'un menu
porte une CLASSE dans la fiche : `remote_ok`, `local_mic`, `keys_port`, `off`, `other`. Les décisions de la station
(refus du § 7, ouverture du second port) portent sur la classe, jamais sur un nombre ni un nom de menu.

### 4.3 Exemple de fiche (forme indicative)

```toml
[remote_settings]
dialect = "civ_menu"

[remote_settings.data_mod]
role = "modulation_source"
menu = "00 85"
label = "DATA MOD"                 # texte de l'afficheur du poste, non traduit
values = { 0 = ["MIC", "local_mic"], 1 = ["USB", "remote_ok"], 2 = ["ACC", "other"], 3 = ["MIC,USB", "local_mic"], 4 = ["MIC,ACC", "local_mic"], 5 = ["LAN", "other"] }
remote = 1
verified_read = true               # lecture confirmée à l'afficheur
verified_write = false             # écriture prouvée par la qualification (§ 10)
```

`MIC,USB` en `local_mic` : le micro du shack reste ouvert (relevé de l'utilisateur, § 2 point 10). Seule « USB » est
`remote_ok` ; « ACC » et « LAN » (`other`) ne sont pas refusées mais signalées (le son de la station n'y passe pas).

### 4.4 Écritures en liste fermée

Seules les trames fabriquées par un dialecte à partir d'une entrée de la fiche ET d'une valeur de `values` partent vers
le poste ; jamais un texte ni une valeur venus d'un client. Le client envoie un `id` de réglage, la station choisit la
valeur (`remote` ou l'origine). Passage par le PORT A (commande brute de rigctld, comme `rigtot.py`, écho CI-V géré) :
marche sans second port. Les lectures Yaesu brutes (`rigspec.read_queries`, deux lettres et « ; ») restent closes ; les
`EX…;` passent par le dialecte.

### 4.5 Preuve que c'est générique

- Deux dialectes dès le premier lot de code : `civ_menu` (IC-7300MK2, écriture) et `ascii_ex` (Yaesu FTDX10, LECTURE
  seule tant qu'il n'est pas qualifié ; TOT `EX030116;` déjà relevé).
- Test cliquet : aucun nom de marque, numéro de modèle ni octet de trame dans `rigsettings/` hors `dialects/`, dans la
  page ni dans l'application.
- Un faux poste par dialecte dans `devtools/fake_rigctld.py` (tests de panne).
- Réorganisation neutre D'ABORD (étape à part) : `spectrum/menus.py` et `rigtot.py` passent dans `rigsettings/` et la
  fiche TOML, comportement inchangé, avis ORT-5037 / 5038 / 5040 / 5041 identiques.

## 5. Déroulé

1. Connexion d'un OPÉRATEUR (jamais un visiteur), poste allumé et en réception : la station lit les réglages de la
   fiche (lecture « à coup sûr » de `tot-poste` § 4 : poste qui vient de répondre, réponse exacte, deux lectures
   identiques ; sinon « inconnu », jamais basculé).
2. Rien à changer, ou réglages déjà basculés par un autre opérateur connecté : rien.
3. Sinon, selon le réglage de la station (§ 9) : rien (arrêt), fenêtre (demander), bascule (automatique).
4. Bascule : valeurs d'origine ÉCRITES SUR DISQUE d'abord (`<state_dir>/reglages-poste.json`, 0644, écriture atomique),
   puis chaque écriture annoncée à la détection « opérateur sur place » (`LocalPresence.expect`), écrite, relue ;
   relecture fausse = valeur d'origine remise, réglage marqué en échec, avis.
5. Remise en état (§ 8) à la fin.

## 6. Fenêtre à la connexion (page et application, mêmes textes)

- Une ligne par réglage à changer : libellé de l'afficheur, valeur actuelle -> valeur pour le distant, explication du
  rôle (tronc commun `station.rig_settings.*`, 4 langues).
- Boutons : « Régler le poste pour le distant » (cette session ; remis à la fin), « Continuer sans », « Quitter ».
- « Continuer sans » avec `modulation_source` en classe `local_mic` : l'émission sera refusée (§ 7), dit dans la
  fenêtre.
- Remplace la fenêtre « TOT de votre poste désactivé » (étapes 325-327) : le TOT devient une ligne. Une seule fenêtre.
- Mode conduite et Android Auto : la fenêtre attend l'écran du téléphone (comme la fenêtre du TOT) ; sans réponse, rien
  n'est écrit ; Android Auto n'affiche rien (en automatique, la bascule se fait sans fenêtre).
- Jamais pendant une émission ; réponse arrivée pendant une émission = refusée, fenêtre remontrée après.
- Après une bascule, une ligne discrète « Poste réglé pour le distant (N réglages, remis à la fin) » dans la page et
  l'application, et dans trx-monitor / tableau de bord 1.3.

## 7. Refus de l'émission : modulation par le micro du poste

- `modulation_source` lu en classe `local_mic` ET mode d'émission = mode données de `tx_modes` : toute prise d'émission
  (toggle, mesure de TOS, SELCALL manuel, armement CW, rediffusion) refusée, code de refus `rig_mod_mic` (nouveau, tronc
  commun des 4 langues, code ORT à créer) : « Le micro du poste est ouvert en mode données ({reglage} = {valeur}) :
  votre voix ne passerait pas seule et le son de la pièce du poste partirait sur l'air. Réglez le poste pour le distant
  ou mettez {reglage} sur {attendu} au poste. » (libellés de l'afficheur tirés de la fiche, jamais en dur).
- Valeur « inconnue » (illisible) : PAS de refus (règle « à coup sûr » ; l'avis actuel reste).
- Réglage changé au poste PENDANT une émission : aucune relecture des menus pendant l'émission (charge CAT) ; vérifié à la
  prise suivante.
- Ne touche pas l'opérateur sur place (émission locale) ni la préqualification depuis le navigateur.

## 8. Remise en état

### 8.1 Quand

- Déconnexion du DERNIER opérateur (visiteurs ignorés), après le retour en réception ;
- avant l'extinction du poste à distance (menu 2.8, `power_off`) et avant l'arrêt / redémarrage du PC (menus 1.5 / 1.6,
  arrêt depuis l'application) ;
- au démarrage de la passerelle si `reglages-poste.json` existe encore (plantage, coupure de courant) ;
- jamais pendant une émission (attendue après).

### 8.2 Comment

Pour chaque réglage du fichier : relecture ; valeur = celle que la station a écrite -> origine écrite puis relue ;
valeur différente = changée au poste entre-temps -> LAISSÉE, ligne au journal (code ORT à créer) ; illisible -> fichier
gardé, nouvel essai à la prochaine connexion ou au prochain démarrage. Fichier effacé quand tout est remis.

### 8.3 Poste absent ou éteint

Poste éteint hors station, débranché : remise en état reportée (fichier gardé), jamais d'alerte en boucle ; une ligne au
journal et dans le tableau de bord « réglages du poste à remettre ».

### 8.4 Usure

Une bascule = au plus 2 écritures par réglage et par session. Si l'usage montre que c'est trop (connexions très
fréquentes), option future « garder » par réglage (décision de l'utilisateur à prendre alors).

## 9. TRX Console : menu 2.11 « Réglages du poste pour le distant »

Menu en fin du thème 2, niveau EXPERT (`EXPERT_MENUS` ; décision du 2026-12-01), 4 langues, aide `h`, mode d'emploi, console web. Libellés EXPLICITES (français ; à
traduire) :

- **1 — Ne jamais toucher aux réglages du poste.** La station lit seulement et prévient (avis actuels) ; le refus
  du § 7 reste.
- **2 — Demander à l'opérateur à chaque connexion.** Fenêtre du § 6 ; rien n'est écrit sans son accord ; le
  poste est remis comme avant à la fin.
- **3 — Régler automatiquement le poste à chaque connexion d'un opérateur, puis le remettre comme avant à la fin.**
  (DÉFAUT.) Aucune fenêtre ; vaut pour TOUS les opérateurs de cette station, Android Auto compris. Seuls les menus
  dont l'écriture est prouvée (`verified_write = true`, § 10) sont écrits : tant qu'un poste n'est pas qualifié, le
  défaut revient à « lire et prévenir » pour lui. Une ligne « Poste réglé pour le distant » (§ 6) dit ce qui a été
  changé ; le refus du § 7 reste si un réglage n'a pas pu être basculé.

Le menu affiche aussi : les réglages connus de ce poste avec leur valeur actuelle et la valeur pour le distant,
lesquels sont permis en écriture (qualifiés) ou en lecture seule, un fichier de remise en état en attente (et un choix
« Remettre maintenant », station démarrée, poste en réception). Réglage dans `station.toml` : `[rig_settings] mode =
"never" | "ask" | "auto"`, défaut `"auto"` (notice de station.toml en 4 langues ; une station.toml existante sans
la ligne prend le défaut).

## 10. Qualification (valise, `--explorer`)

Pour chaque entrée `[remote_settings]` de la fiche, par le dialecte, sans code par marque :

1. lecture ; l'opérateur confirme que la valeur est celle de l'AFFICHEUR (preuve du numéro de menu : un mauvais numéro
   écrirait un AUTRE réglage) ;
2. pour les réglages permis en écriture : écriture de la valeur pour le distant, relecture, confirmation à l'afficheur ;
3. écriture de la valeur d'origine, relecture, confirmation ;
4. `ptt_line_on_port` : lecture seule, valeur comparée à l'afficheur.

Résultat dans le brouillon `fiche-technique.toml` : `verified_read` / `verified_write` PAR MENU ; la station n'écrit
qu'un menu `verified_write = true`. Aucune émission dans cet essai. L'Autotest suivra plus tard.

## 11. Versions des micrologiciels à la qualification

- Relevées dans chaque rapport de qualification (valise, explorer) et dans la fiche publique du poste (« essayé avec
  … »), car un comportement peut changer d'une version à l'autre.
- Icom : cinq versions (Main CPU, Front CPU, DSP programs, DSP Data, FPGA ; écran SET > Others > Information) ; lecture
  par le CI-V à chercher dans le manuel de chaque modèle, sinon recopiées par l'opérateur dans des champs prévus.
- Autres marques : commande du constructeur si elle existe (ex. Kenwood `FV;`, Elecraft `RV…;` : à confirmer dans
  chaque manuel), sinon saisie ; Yaesu FTDX10 : à relever dans son manuel CAT.
- Données de la fiche : `[firmware] read = [...]` (lectures du dialecte, liste fermée) et noms des parties ; version
  Hamlib et numéro de modèle déjà relevés.

## 12. Protocole client

- Message `rig_settings` (opérateurs seulement) : `mode` de la station, `items` = `{id, role, label, current,
  current_class, remote, state}` (`state` : `ok`, `to_change`, `switched`, `failed`, `unknown`, `read_only`),
  `pending_restore`.
- Commande `rig_settings_apply` `{ids: [...]}` (refusée en émission, en mode « never », pour un visiteur ; valeurs
  choisies par la station).
- `hello.features` : `rig_settings`. `docs/protocole.md`, exemples `tests/protocol/`, `docs/parite-web-android.md`,
  `android/protocol`. Une nouvelle marque ne demande AUCUNE nouvelle version de la page ni de l'application.

## 13. Tests de panne (obligatoires)

Plantage de la passerelle entre la sauvegarde et la fin (remise au démarrage), coupure de courant simulée (fichier
présent), relecture fausse après écriture, poste débranché pendant la bascule, réglage changé au poste pendant la
session (laissé), deux opérateurs (une seule bascule, remise au départ du dernier), réponse de la fenêtre pendant une
émission, refus `rig_mod_mic` pour chaque type de prise d'émission, mode « never » (aucune écriture), menu non
`verified_write` (jamais écrit), dialecte inconnu dans une fiche (fiche refusée), trame hors liste fermée (impossible).

## 14. À venir, hors de ce cahier

- Yaesu : waterfall HF par un PORT USB SUPPLÉMENTAIRE qui fournira un flux d'images du waterfall (en développement chez
  l'utilisateur, 2026-12-01). À prévoir : la source du spectre ne doit pas rester propre au second port CI-V d'Icom
  (`spectrum/`), ce port à écarter des ports proposés au poste (comme l'écran d'état) et à identifier par son identité
  USB ; cahier à écrire quand le format du flux sera connu.
- Option « garder » par réglage (§ 8.4).

## 15. Lots

1. Réorganisation neutre (`rigsettings/`, dialecte `civ_menu`, fiche 3094, lecture seule ; avis inchangés). FAIT
   (étape 438, station 0.327.0).
2. Station : dialecte `ascii_ex` en lecture (FTDX10), bascule, fichier, remise en état, refus `rig_mod_mic`, protocole,
   tests de panne. FAIT (étape 439, station 0.328.0 ; § 16).
3. Page : fenêtre, ligne d'état. FAIT (étape 440, station 0.329.0 ; § 17).
4. Application : fenêtre, mode conduite. FAIT (étape 441, application 0.100.0 : même vue que la page, fenêtre dans
   l'écran normal seulement, donc en attente pendant le mode conduite ; Android Auto n'affiche rien).
5. TRX Console 2.11, trx-monitor, tableau de bord, notice station.toml, guide de l'opérateur (4 langues). FAIT
   (étape 442, station 0.330.0 ; § 18).
6. Qualification : essai des menus (§ 10) et micrologiciels (§ 11) ; IC-7300MK2 qualifié AVANT d'activer
   `verified_write`. OUTIL FAIT (étape 443, station 0.331.0 ; § 19) ; IC-7300MK2 QUALIFIÉ le 2026-12-01 (étape 444,
   station 0.332.0 : 4 menus lus, écrits, remis, confirmés à l'afficheur ; § 20).

## 16. Précisions apportées en codant le lot 2 (étape 439)

- `modes` par réglage (modes Hamlib où il agit ; vide = tous) : DATA MOD de l'IC-7300MK2 ne vaut qu'en PKTUSB, PKTLSB,
  PKTFM, PKTAM (DATA OFF MOD sinon) ; plusieurs réglages d'un même rôle permis seulement pour des modes distincts
  (FTDX10 : SSB MOD SOURCE en USB / LSB, DATA MOD SOURCE en PKTUSB / PKTLSB).
- Refus `rig_mod_mic` et bascule seulement pour un réglage dont la LECTURE est confirmée à l'afficheur
  (`verified_read = true`) : une fiche d'après le manuel seul (FTDX10) est lue et montrée, sans avis ni refus. Lecture
  refaite à chaque prise d'émission (deux lectures identiques, port A) ; illisible = pas de refus.
- `ascii_ex` en LECTURE seule (`CAN_WRITE = False`) : une fiche qui demanderait une écriture est refusée.
- Valeurs CI-V en BCD (identiques aux anciennes lectures de 0 à 9).
- Écritures : liste fermée `rigsettings.allowed_commands()` = lecture de chaque réglage livré + écriture de chacune de
  ses valeurs pour les seuls réglages `verified_write = true` (aucun au lot 2 : rien n'est encore écrit sur un vrai
  poste, défaut « auto » compris).
- Codes : ORT-5043 (poste réglé), 5044 (remis), 5045 (changé au poste, laissé), 5046 (à remettre, une ligne par attente),
  5047 (écriture en échec), 5119 (refus `rig_mod_mic`) ; refus `rig_settings_unavailable`, `rig_settings_never`,
  `rig_settings_nothing`, `rig_settings_file`.
- Remise en état aussi à l'ARRÊT de la passerelle (menus 1.2, 1.5, 1.6, mise à jour : 8 s au plus, sinon au prochain
  démarrage), et avant l'arrêt du PC depuis l'application quand il passe par l'extinction du poste.
- La fenêtre de la TOT (étapes 325-327) reste jusqu'aux lots 3 et 4.

## 17. Précisions apportées en codant le lot 3 (étape 440)

- Fenêtre UNE fois par connexion, quand la station est en « demander » avec des réglages modifiables par elle, OU quand
  une source de modulation est LUE (lecture confirmée) sur le micro du poste, quel que soit le mode (l'émission sera
  refusée : l'opérateur le sait avant de presser le PTT) ; en « automatique » sans micro du poste : ligne d'état seule.
- La fenêtre du TOT du poste (étapes 325-327) est GARDÉE tant que le TOT n'est pas modifiable par la station : elle
  avertit, la nouvelle fenêtre propose de régler ; elles se fondront quand le TOT sera qualifié en écriture.
- Textes communs page / application (`shared.*.json`, clés `rigsettings.*`), une explication par rôle ; libellés et
  valeurs de l'afficheur reçus de la station, jamais traduits.

## 18. Précisions apportées en codant le lot 5 (étape 442)

- Menu 2.11 en niveau Expert : choix actuel, réglages connus de la fiche avec la dernière lecture PUBLIÉE par la
  passerelle (champ `rig_settings` du fichier d'état, la console ne lit jamais le poste elle-même), droit de la station
  sur chacun (« peut le changer », « lu seulement », « jamais confirmé à l'afficheur »), remise en état en attente ;
  puis les trois choix explicites ; Entrée = rien ne change ; pris au prochain démarrage de la station.
- « Remettre maintenant » (§ 9) PAS fait : la remise en état est déjà automatique dès que le poste répond et qu'aucun
  opérateur n'est connecté (toutes les 10 s) ; à ajouter seulement si l'usage le demande.
- trx-monitor et tableau de bord 1.3 : ligne « Réglages du poste » seulement s'il y a quelque chose à dire (micro du
  poste source de la modulation en rouge, réglages basculés, remise en état en attente).

## 19. Précisions apportées en codant le lot 6 (étape 443)

- `trx-qualif --menus` (menu 8.3, choix 7 de la console) : rigctld propre à l'outil (station arrêtée), AUCUNE émission
  (PTT relu en réception avant chaque écriture, sinon arrêt), liste fermée À PART
  (`rigsettings.qualification_commands`, `RigctldClient.send_raw_qualification`, jamais appelée par la passerelle :
  test), écritures seulement pour un réglage qui a une valeur pour le distant, jamais `ptt_line_on_port`, et seulement
  après la lecture CONFIRMÉE à l'afficheur.
- Valeur d'essai : celle du distant ; si le poste y est déjà, une autre valeur SANS risque (classe remote_ok ou other :
  jamais le micro du poste, une ligne du port ni l'arrêt ; IC-7300MK2 : DATA MOD USB -> ACC, TOT 3 -> 5 min).
- Micrologiciel : parties dans la section `[firmware]` de la fiche (IC-7300MK2 : Main CPU, Front CPU, DSP programs,
  DSP Data, FPGA ; « MENU > SET > Others > Information > Version »), RECOPIÉES par l'opérateur (aucune lecture CI-V
  connue sur ce poste) ; sans fiche, une seule version demandée.
- Sortie : `resultat.json` et `fiche-extrait.toml` (`verified_read` / `verified_write` / `validated` par menu) reportés
  À LA MAIN par le développeur dans `trxstation/rigspec/models/<n°>.toml` : rien ne devient écrivable sans relecture.

## 20. IC-7300MK2 qualifié (étape 444, 2026-12-01)

- Essai `trx-qualif --menus` sur minix-bzh (station 0.331.0, Hamlib 5.0.0~git) : DATA MOD (USB -> ACC -> USB),
  [TUNER] Switch (Auto -> Manual -> Auto), PTT Start (ON -> OFF -> ON), TOT (3 -> 5 -> 3 min), chacun confirmé à
  l'afficheur par l'utilisateur ; micrologiciel Main CPU 1.02, Front CPU 1.01, DSP programs 1.01, DSP Data 1.00,
  FPGA 1.01. Fiche 3094 : `verified_write = true` pour les quatre.
- Réglages du coupleur changés seulement si la station déclare utiliser le coupleur (`[rig] tuner`, assistant) :
  sans coupleur, la station n'a pas à imposer [TUNER] Switch ni PTT Start.
- La fenêtre « TOT du poste désactivé » n'est plus envoyée quand la station sait régler le TOT (fiche qualifiée, mode
  autre que « jamais ») : le TOT devient une ligne de la fenêtre des réglages du poste (une seule fenêtre, § 6).
