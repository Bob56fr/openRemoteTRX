# Journal de trafic : contrat (lot J0)

Cahier : `docs/journal-trafic-cahier-des-charges.md` (v2, décisions § 17). Ce contrat fixe AVANT le code du
module (lot J1) ce que la station enregistre, comment elle l'écrit en ADIF et ce qu'elle échange avec
l'application et la page. Calculs de référence : `trxstation/journal/` ; vecteurs :
`tests/protocol/journal_vectors.json` (fabriqués par `python -m trxstation.journal.vectors`, relus par les tests
de la station, puis de l'application et de la page : mêmes entrées, mêmes résultats).

Lot J1 FAIT (station 0.356.0) : module `trxstation/journal/service.py`, base `store.py`, champs `fields.py`,
commande `journal` en § 26 de `docs/protocole.md`.

## 1. Place dans la station

- Module du bus « journal » (comme la présence ou la diffusion), SANS AUCUN droit sur le poste : il lit les
  événements `ptt`, `freq_mode` et l'état (`get_state()` à sa connexion et sur `on_gap`), ne commande jamais
  le poste, ne prend jamais l'émission. Aucune règle de sécurité d'émission ne change.
- Les logiciels de log ne touchent jamais rigctld (décision v2) : ils reçoivent des QSO (ADIF) et, en V2, la
  fréquence et le mode en LECTURE SEULE.
- Commandes des clients par le droit `client_commands` du bus ; réponses et message `journal` aux OPÉRATEURS
  seulement (`scope: "operators"`). Un visiteur ne voit rien et ne peut rien.
- Secrets (annuaires, services) dans `<config>/journal.key` (0600), écrit par la console ; jamais dans
  `station.toml`, jamais envoyés à un client.
- Rien du journal dans le rapport de dépannage, le monitoring ni la diffusion (données personnelles).

## 2. Activités

`ra` (radioamateur) et `cb`. Une base par activité, jamais de QSO d'une activité dans l'autre ni vers un service
de l'autre. Activité d'une fréquence (`model.activity_of`) : `ra` dans une bande amateur (par défaut plan IARU
Région 1 du Cluster DX sans le 11 m, réglable au lot J6), `cb` partout ailleurs (45 m, 85 m, 26 à 28 MHz…). Le
badge de l'application montre l'activité de la fréquence du poste ; l'opérateur peut la changer pour une saisie
manuelle ou la consultation (cahier § 3). Activité CB désactivée (question de l'assistant) = une seule base `ra`,
badge absent, et une émission hors bande amateur ne crée aucun brouillon.

## 3. Un QSO

Heures en millisecondes UTC, fréquences en Hz entiers, puissances en W. Noms des champs (ceux de l'ADIF en
minuscules, sauf mention) :

| Champ | Contenu |
| --- | --- |
| `id` | identifiant unique (32 caractères hexadécimaux), donné par la station |
| `activity` | `ra` ou `cb` |
| `status` | `draft` (brouillon), `valid`, `deleted` (jamais effacé) |
| `origin` | `probable`, `mark` (« Marquer QSO »), `manual`, `decoded` (modems, projet suivant), `import` |
| `revision` | entier, +1 à chaque changement ; exigé pour modifier (§ 7) |
| `call` | indicatif normalisé (`model.normalize_call`) ; absent d'un brouillon pas encore rempli |
| `time_on_ms`, `time_off_ms` | début (premier passage en émission), fin |
| `freq_hz`, `freq_rx_hz` | émission ; réception si différente (split) |
| `mode`, `submode` | MODE / SUBMODE ADIF (`model.adif_mode`) |
| `rst_sent`, `rst_rcvd` | texte (« 59 », « 599 », « -12 ») ; défaut `model.default_rst` |
| `tx_pwr_w` | puissance de la station |
| `station_callsign`, `operator`, `my_gridsquare`, `my_rig`, `my_antenna` | profil de station, compte connecté |
| `name`, `qth`, `gridsquare`, `rig`, `rx_pwr_w` | correspondant |
| `qsl_via`, `qsl_sent`, `qsl_rcvd`, `sig`, `sig_info`, `pota_ref`, `sota_ref`, `iota`, `wwff_ref` | références, QSL |
| `comment`, `notes` | note du QSO ; notes |
| `app` | champs propres, valeurs TEXTE : `AMP_W`, `AMP`, `ANTENNA`, `ANTENNA_HEIGHT_M`, `ORIGIN`, champs personnalisés `F_<NOM>` |

**Indicatif** : RA = majuscules sans espace, lettres / chiffres / « / », 20 caractères au plus ; CB = saisie
libre ASCII (lettres, chiffres, « / », « - », espace), espaces regroupés, majuscules, 64 au plus (cahier : au moins
25). Refusé sinon. Analyse de forme RA (`model.ra_call_looks_valid`) : aide à la saisie seulement, jamais un refus ;
coupée par « Indicatif spécial », toujours coupée en CB. **Correspondant** (historique, note permanente,
équipement) : `model.base_call` (F/EA8XYZ/P -> EA8XYZ ; CB : identifiant sans espace).

**Mode** : le mode Hamlib du poste donne le mode ADIF ; les modes PKT* comptent comme la PHONIE correspondante
(sur cette station la phonie passe par l'USB en PKTUSB) ; un mode décodé (`FT8`, `FT4`, `FREEDV`…) l'emporte.

**Doublon** (`model.same_qso`) : même activité, même correspondant, même MODE, débuts à 5 min près, même bande
ADIF (hors bande ADIF : fréquences à 10 kHz près). Un doublon n'est pas envoyé une seconde fois à une
destination ; la page QSO le signale à la saisie.

## 4. ADIF (format ADI)

- Écriture (`adif.qso_fields`, `encode_record`, `encode_file`) : ADIF 3.1.4, UTF-8, longueur en OCTETS UTF-8,
  champs dans un ordre fixe, une ligne par QSO ; en-tête `ADIF_VER`, `PROGRAMID` openRemoteTRX, `PROGRAMVERSION`,
  `CREATED_TIMESTAMP`.
- `FREQ` en MHz sans zéro inutile (14.195) ; `BAND` d'après l'énumération ADIF. Le 11 m, le 45 m et le 85 m n'ont
  PAS de bande ADIF : un QSO CB part sans `BAND`, sa bande dans `APP_OPENREMOTETRX_BAND`.
- Champs propres : `APP_OPENREMOTETRX_QSO_ID`, `_ACTIVITY`, `_BAND`, et ceux de `app`, avec une copie lisible
  à la fin de `COMMENT` (« [openRemoteTRX: AMP_W=500; ANTENNA=Yagi 3 él.] ») pour les logiciels qui ignorent
  les champs APP ; retirée à la relecture d'un QSO qui porte notre `QSO_ID`.
- Lecture (`adif.parse`, `record_to_qso`) : noms en casse libre, longueur en octets d'abord, en caractères si
  la lecture en octets ne tombe pas sur une fin de champ ; champ qui déborde du fichier = refus. Un enregistrement
  sans nos champs prend l'activité de sa fréquence.

## 5. QSO probables (`probable.Tracker`)

Interrupteur marche / arrêt et seuils réglables par l'opérateur (décision v2), bornés :

| Seuil | Défaut | Bornes | Rôle |
| --- | --- | --- | --- |
| `enabled` | vrai | | fonction en service |
| `min_tx_s` | 1 s | 0 à 30 | émission plus courte ignorée (appui bref) |
| `min_passes` | 2 | 1 à 10 | passages au même endroit pour ouvrir un brouillon |
| `min_rx_s` | 2 s | 0 à 60 | réception minimale entre deux passages (sinon même passage) |
| `freq_tol_hz` | 500 Hz | 0 à 5000 | « même endroit » (et même mode) |
| `close_after_s` | 600 s | 60 à 3600 | brouillon fermé sans émission au même endroit |

Événements : `opened` (début = premier passage), `updated` (fin = dernier passage), `closed` (délai, QSY ou
changement de mode). Un brouillon fermé reste en attente jusqu'à l'indicatif ou sa suppression. Valeurs par
défaut à régler après essais réels. Toutes les émissions vont en plus au journal technique (`tx_log`).

## 6. Stockage (`schema.py`)

SQLite, `<state_dir>/journal/journal-ra.sqlite` et `journal-cb.sqlite`, écrites par le module seul. Tables :
`meta` (version du schéma), `qso`, `qso_history` (ligne complète AVANT chaque changement : corrections tracées),
`correspondent` (note permanente, équipement connu), `tx_log`, `lookup_cache`, `outbox` (file d'envoi par
destination et révision). Cible : 100 000 QSO sans ralentissement de la page QSO (essai du lot J1).

## 7. Protocole client (lot J1, `docs/protocole.md` § 26)

Fonction `journal` dans `hello.features` (opérateurs seulement). UNE commande `journal` {`action`, `args`}, comme
`friends`, `monitoring` ou `diffusion` : la passerelle vérifie l'action et la taille (8 000 octets), ajoute le
compte et le pseudo de l'opérateur, le module vérifie le reste. Activités, seuils et indicatifs : action `info`.

Actions (avec `activity` dans `args`, opérateurs seulement) :

| Action | Paramètres (`args`) | Résultat |
| --- | --- | --- |
| `list` | `status`, `call`, `before_ms`, `limit` (100 au plus) | `qsos`, `more` |
| `get` | `id` | `qso`, `revisions` (corrections tracées) |
| `save` | `id` (absent = saisie manuelle), `revision`, `fields`, `validate` | `qso` |
| `validate` | `id`, `revision` | `qso` (refus sans `call`) |
| `delete` / `restore` | `id`, `revision` | `qso` |
| `mark` | (rien : heure, fréquence, mode du poste) | `qso` (brouillon `mark`) |
| `history` | `call` | `count`, `last`, `qsos` (10), `note`, `equipment` |
| `suggest` | `text` (1 à 64 caractères) | `text`, `calls` (8 indicatifs validés qui contiennent le texte, ceux qui commencent par lui d'abord, puis les plus récents), `country`, `continent` (RA seulement, d'après le `cty.dat` du Cluster DX, `null` sans lui) ; grand clavier (lot J3, station 0.357.0) |
| `lookup` | `call`, `refresh` (vrai : ignorer le cache) | Fiche annuaire (lot J4, station 0.358.0) répondue AUSSITÔT depuis le cache : `call`, `call_key` (indicatif de base cherché), `found`, `fields` (`name`, `qth`, `gridsquare`, `state`, `country`, `dxcc`, `cqz`, `ituz`, `utc_offset`, `qsl_via`, `lotw` / `eqsl` = `Y` ou `N` ; jamais d'adresse ni de courriel), `sources` (champ -> `hamqth` / `qrz`, la source la plus prioritaire de `[journal] lookup` l'emporte), `fetched_ms`, `pending` (vrai : recherche sur Internet en cours, la fiche complète arrive par le message `lookup`), `problems` (liste de {`source`, `kind`} : `nokey` aucun compte, `keyfile` journal.key refusé, `auth` identifiants refusés (pause 10 min), `network`, `format`) ; RA seulement (CB : fiche vide) |
| `note` | `call`, `note` | `note` |
| `settings` | seuils du § 5 | `probable` |
| `export` | `from_ms`, `to_ms`, `part` | ADIF par morceaux de 48 000 octets : `part`, `parts`, `size`, `name`, `data` (base64) ; partie 0 = nouvel export, gardé 120 s |
| `info` | (rien) | `enabled`, `activities`, `probable`, `callsigns`, `locator`, fréquence, mode et activité du poste |

Une `revision` qui n'est plus la dernière = refus `journal_conflict` (deux écrans qui modifient le même QSO).
Refus : `journal_unavailable`, `journal_error`, `journal_off`, `journal_activity`, `journal_cb_off` (poste hors bandes radioamateur, journal CB pas activé), `journal_unknown`,
`journal_conflict`, `journal_call`, `journal_field`, `journal_status`, `journal_rig`, `journal_args` (4 langues dans
`client.<langue>.json`). Message du module (type `module`, module `journal`, opérateurs seulement) à chaque
changement : `kind` = `journal`, `activity`, `drafts` (brouillons en attente : `id`, `origin`, `call`, `time_on_ms`,
`freq_hz`, `mode`, `revision`), `changed`. Les mises à jour d'heure de fin d'un brouillon probable par la station
augmentent sa révision sans ligne d'historique (corrections tracées pour les changements des opérateurs).
Message `kind` = `lookup` (lot J4) : `activity`, `card` (même forme que la réponse de l'action `lookup`, `pending` faux),
envoyé aux opérateurs quand une recherche sur Internet se termine. Comptes des annuaires dans `journal.key` (JSON
{`hamqth`: {`user`, `password`}, `qrz`: {…}}, menu 5.7 de la console), jamais envoyés à un client ; cache dans la
table `lookup_cache` (durée `[journal] lookup_cache_days`, 30 jours ; indicatif absent : un jour), effacé au-delà ;
au plus 20 recherches sur Internet par minute.

## 8. Application et page

- Application (lot J2 FAIT, application 0.112.0 : `logic/Journal.kt`, `app/LogTab.kt`) : ONGLET « Log » en bas, entre « Mémoires » et « Amis » (décision de l'utilisateur du 2026-12-04),
  qu'on peut masquer dans les Réglages ; absent si la station n'annonce pas `journal`. Page QSO, grand clavier
  (trois dispositions ABCD / AZERTY / QWERTY, sans mot phonétique), mini-bandeau PTT. Android Auto : « Marquer
  QSO » seul.
- Page web (lot J5 FAIT, station 0.359.0 : `static/journal.js`, rubrique « Journal de trafic » de ui.js) : même page QSO
  sur deux colonnes (saisie et notes à gauche, historique et fiche annuaire à droite ; une colonne sur un écran étroit,
  historique et fiche juste sous l'indicatif), saisie au clavier physique (suggestions en liste du navigateur et en
  boutons), brouillons, journal par correspondant avec « Plus anciens » (`before_ms`), export ADIF réuni par morceaux.

## 8 bis. Destinations (lot J6, `destinations.py`)

- Réglages dans `journal.key`, champ `destinations` (8 fiches au plus) : `{id, software, activity, enabled}` plus
  `host`, `port` (`software` = `log4om` ou `adif_udp`) ou `url`, `key`, `station_id` (`wavelog`, `cloudlog` ; journal
  radioamateur seulement). Écrit par la console (menu 5.7, choix 7), relu par le module dans la minute.
- Un QSO qui passe à `valid` (validation, enregistrement validé, restauration) entre dans `outbox` pour chaque
  destination ACTIVE de son activité, UNE fois par destination : une correction faite après l'envoi n'est pas renvoyée,
  une suppression non plus. Un QSO supprimé avant l'envoi est sauté (`skipped`).
- Envoi en tâche de fond toutes les 5 s : enregistrement ADIF du § 4 (une ligne, `<EOR>`). ADIF UDP : un datagramme,
  socket connectée, attente d'une erreur ICMP (4 s pour le premier envoi d'une passe, 0,3 s ensuite) : port fermé ou PC
  injoignable = nouvel essai ; sans erreur = envoyé (UDP n'a pas d'accusé : sur un réseau local un PC éteint se voit en
  général, derrière un routeur ce n'est pas garanti). Wavelog / Cloudlog : `POST <url>/index.php/api/qso`
  (`key`, `station_profile_id`, `type: "adif"`, `string`), sans `STATION_CALLSIGN` (celui du profil) ; « duplicate »
  = envoyé ; refus du QSO = `failed` sans nouvel essai ; clé refusée, erreur 5xx ou réseau = nouvel essai.
- Nouvel essai après 30 s × 2^essais (plafond 15 min), sans limite de durée ; une destination muette n'est plus
  essayée pendant la passe.
- État pour la console : `<state_dir>/journal/destinations.json`, `{"destinations": {id: {pending, sent, failed,
  last_ok_ms, last_error, last_error_ms}}, "updated_ms"}` (ni clé ni adresse).
- Rien n'est envoyé aux clients : la page et l'application ne changent pas.

## 9. À vérifier en vrai (critère 7 du cahier)

- Longueurs ADIF en octets avec accents : relecture par Log4OM et Wavelog.
- Indicatif CB avec espaces dans `CALL` et QSO CB sans `BAND` : acceptés par Log4OM et Wavelog ?
- `DIGITALVOICE` / `FREEDV` (ADIF 3.1.4) reconnu par les logiciels visés.
- Lot J6 : chemin des menus de Log4OM (connexion « UDP inbound », ADIF_MESSAGE), PC éteint vu par l'erreur ICMP sur le réseau local et par le VPN, réponse de Wavelog à un doublon (texte « duplicate » ?), refus d'un `STATION_CALLSIGN` différent du profil.
