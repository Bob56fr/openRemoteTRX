# Journal de trafic : contrat (lot J0)

Cahier : `docs/journal-trafic-cahier-des-charges.md` (v2, décisions § 17). Ce contrat fixe AVANT le code du
module (lot J1) ce que la station enregistre, comment elle l'écrit en ADIF et ce qu'elle échange avec
l'application et la page. Calculs de référence : `trxstation/journal/` ; vecteurs :
`tests/protocol/journal_vectors.json` (fabriqués par `python -m trxstation.journal.vectors`, relus par les tests
de la station, puis de l'application et de la page : mêmes entrées, mêmes résultats).

Les commandes du § 7 entreront dans `docs/protocole.md` (§ 26) et dans `tests/protocol/` au lot J1, avec leur
code ; d'ici là elles ne sont pas annoncées par `hello.features`.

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

## 7. Protocole client (prévu, lot J1)

Fonction `journal` dans `hello.features` (opérateurs seulement) et `hello.journal` = `{activities: ["ra", "cb"],
probable: {seuils du § 5}, keyboard: null}`.

Commandes (toutes avec `activity`, opérateurs seulement) :

| Commande | Paramètres | Résultat |
| --- | --- | --- |
| `journal_list` | `status`, `call`, `before_ms`, `limit` (100 au plus) | `qsos`, `more` |
| `journal_get` | `id` | `qso`, `history` (révisions) |
| `journal_save` | `id` (absent = saisie manuelle), `revision`, `fields` | `qso` |
| `journal_validate` | `id`, `revision` | `qso` (refus sans `call`) |
| `journal_delete` / `journal_restore` | `id`, `revision` | `qso` |
| `journal_mark` | (rien : heure, fréquence, mode du poste) | `qso` (brouillon `mark`) |
| `journal_history` | `call` | `count`, `last`, `qsos` (10), `note`, `equipment` |
| `journal_note` | `call`, `note` | `note` |
| `journal_settings` | seuils du § 5 | `probable` |
| `journal_export` | `from_ms`, `to_ms` | morceaux `journal_export_part` {`seq`, `last`, `data`} de 48 ko au plus (canal de données limité à 64 ko) |

Une `revision` qui n'est plus la dernière = refus `journal_conflict` (deux écrans qui modifient le même QSO).
Refus : `journal_off`, `journal_activity`, `journal_call`, `journal_conflict`, `journal_unknown`, `journal_status`
(textes dans les 4 `client.<langue>.json` au lot J1). Message `journal` à chaque changement : `drafts` (brouillons
en attente : `id`, `activity`, `origin`, `time_on_ms`, `freq_hz`, `mode`), `last` (dernier QSO validé), `outbox`
(état par destination, V2).

## 8. Application et page

- Application : ONGLET « Log » en bas, entre « Mémoires » et « Amis » (décision de l'utilisateur du 2026-12-04),
  qu'on peut masquer dans les Réglages ; absent si la station n'annonce pas `journal`. Page QSO, grand clavier
  (trois dispositions ABCD / AZERTY / QWERTY, sans mot phonétique), mini-bandeau PTT. Android Auto : « Marquer
  QSO » seul.
- Page web : même page QSO sur deux colonnes, saisie au clavier physique (lot J5).

## 9. À vérifier en vrai (critère 7 du cahier)

- Longueurs ADIF en octets avec accents : relecture par Log4OM et Wavelog.
- Indicatif CB avec espaces dans `CALL` et QSO CB sans `BAND` : acceptés par Log4OM et Wavelog ?
- `DIGITALVOICE` / `FREEDV` (ADIF 3.1.4) reconnu par les logiciels visés.
