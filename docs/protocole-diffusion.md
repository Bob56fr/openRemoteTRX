# Protocole de diffusion : station ↔ serveur (v1)

Contrat entre le module « diffusion » de la station (lot D1, `trxstation/diffusion/`) et le serveur de diffusion
(Icecast + service des métadonnées). Cahier : [diffusion-cahier-des-charges.md](diffusion-cahier-des-charges.md).
Vecteurs : `tests/protocol/diffusion_vectors.json` (fabriqués par `python -m trxstation.diffusion.vectors`), à
reproduire octet pour octet par toute autre mise en œuvre, station ou serveur.

Le serveur de référence (Debian 13, Caddy, Icecast 2.4, service `orx-meta`) est dans un dépôt privé ; quiconque
monte son propre serveur suit ce document : un Icecast quelconque suffit pour le son (§ 2), le service des
métadonnées (§ 3 et § 4) est à écrire.

Principe (cahier § 3) : connexions SORTANTES de la station seulement ; tout ce que renvoie le serveur est une donnée
non fiable (affichée, jamais exécutée).

## 1. Réglages de la station

- `station.toml`, `[diffusion]` : serveur, port des sources (8443 sur le serveur de référence), nom de la station
  (montages et page), codec (`opus` par défaut, `mp3`).
- `diffusion.key` (0600, jamais dans station.toml, jamais affiché en entier) : mot de passe source, clé des
  métadonnées (64 caractères hexadécimaux), identifiant et mot de passe des auditeurs. Les deux premiers sont donnés
  par l'administrateur du serveur.
- Nom de la station : 2 à 32 caractères `a-z 0-9 -`.

## 2. Son : protocole source d'Icecast

- Connexion TLS à `serveur:port des sources`, c'est-à-dire à Icecast lui-même, PAS à un mandataire HTTP.
- Requête (vecteur `source`) :
  ```
  PUT /<station>-<acces> HTTP/1.1
  Host: <serveur>:<port>
  Authorization: Basic base64("source:" + mot de passe source)
  Content-Type: audio/ogg            (audio/mpeg en MP3)
  Ice-Public: 0
  Ice-Name: <pseudo>
  User-Agent: openRemoteTRX
  ```
  `<acces>` = `prive` (défaut) ou `public`, choisi avant le lancement, figé pendant la diffusion.
- **Ni `Transfer-Encoding: chunked`, ni `Content-Length`** : après la ligne vide, le flux brut, sans fin, comme
  libshout. Icecast 2.4 (celui de Debian) ne comprend pas le chunked : les en-têtes des morceaux corrompent les pages
  Ogg et l'auditeur ne reçoit rien (essai du 2026-11-17). Pour la même raison, la source ne passe pas par un
  mandataire HTTP (Caddy, nginx), qui transmettrait en chunked un corps de longueur inconnue ou le perdrait.
- Icecast répond `HTTP/1.0 200 OK` puis ne dit plus rien. La réponse se lit sur la prise elle-même : un client HTTP
  qui « lit la réponse » ferme souvent sa connexion, et l'envoi suivant en ouvrirait une autre, sans requête.
- Refus : `401` (mot de passe source), `403` (montage occupé : une autre source y est déjà), coupure.
- **Fin : fermer la connexion SANS « close_notify » TLS** (fin TCP nette). Icecast 2.4.4, quand il fait lui-même le
  TLS, tourne en boucle à 100 % d'un cœur sur un close_notify et garde le montage occupé pour toujours : toute
  reconnexion reçoit alors 403 (essai du 2026-11-17, avec le client asyncio de la station). Côté serveur, le TLS du
  port des sources se confie à un terminateur TCP (stunnel sur le serveur de référence, qui transmet en clair à
  Icecast en 127.0.0.1) plutôt qu'au TLS d'Icecast ; la connexion s'établit aussi bien plus vite (0,4 s au lieu de
  3 s).
- Opus : Ogg, pages de 100 ms, 32 kb/s mono, 48 kHz (MP3 : 64 kb/s). Mesuré sur le serveur de référence : 0,14 à
  0,19 s entre l'envoi d'un échantillon et sa réception par un auditeur connecté ; un nouvel auditeur reçoit environ
  1 s de réserve (`burst-size` 4 ko) ; un navigateur met quelques secondes à démarrer la lecture.
- Coupure : nouvel essai après 2, 4, 8, 16, 32 puis 60 s (vecteur `reconnexion_s`). Icecast coupe une source muette
  depuis 10 s : la station envoie du son en continu (silence compris).

## 3. Requêtes signées de la station (HTTPS 443)

- `POST https://<serveur>/api/v1/<station>/<action>`, `Content-Type: application/json`, corps ≤ 4 ko.
- `X-Orx-Signature` = HMAC-SHA256(clé des métadonnées, `"POST" + "\n" + chemin + "\n" + corps`), en hexadécimal
  minuscule ; `chemin` = `/api/v1/<station>/<action>`, sans hôte ni paramètre ; `corps` = les octets EXACTS envoyés
  (la station envoie du JSON compact UTF-8, sans échappement des accents). La signature couvre le chemin : un corps
  signé pour `meta` ne vaut rien pour `auditeur`.
- Champs communs : `v` = 1, `station` (identique au chemin), `ts_ms` = heure de la station en millisecondes Unix,
  STRICTEMENT croissant d'une requête à l'autre (même si l'horloge recule). Le serveur refuse `|ts_ms − son heure| >
  120 s` (400) et un `ts_ms` qui n'est pas plus grand que le dernier accepté pour cette station (409, rejeu). Pas de
  nonce : une seule station par clé.
- Réponses JSON ; erreur `{"erreur": "<texte>"}` : 400 (corps), 401 (signature), 404 (station inconnue), 409 (rejeu),
  413 (taille), 429 (cadence).

### 3.1 `meta` : métadonnées

```json
{"v":1,"station":"bob56fr","ts_ms":1800000000000,"acces":"prive","meta":{"pseudo":"BOB-56-FR"}}
```

- `acces` : le montage en cours. Envoi au lancement, à chaque changement (au plus une fois par seconde ; le serveur
  refuse deux envois en moins de 0,5 s) et au moins toutes les 30 s pendant la diffusion (le nombre d'auditeurs
  revient dans la réponse).
- `meta` : SEULS champs permis (champ inconnu = 400), tous facultatifs ; l'opérateur choisit lesquels envoyer
  (cahier § 7 : tout par défaut depuis la station 0.192.0). Aucun caractère de contrôle. Jamais d'adresse IP, de nom de machine, de
  locator précis, de numéro de série.

  | Champ | Type | Limite |
  |---|---|---|
  | `pseudo` | texte | 32 caractères |
  | `indicatif` | texte | 16 |
  | `frequence_hz` | entier | 0 à 300 000 000 000 |
  | `mode` | texte | 12 |
  | `bande` | texte | 12 |
  | `tx` | booléen | émission en cours |
  | `s_metre` | texte | 8 (ex. `S9+20`) |
  | `filtre` | texte | 8 (largeur, ex. `2.4k`) ; depuis 0.192.0 |
  | `voyants` | liste | 10 au plus de `[texte (12 au plus), allumé]`, ex. `["NB", true]` ; depuis 0.192.0 |
  | `s` | liste | 40 au plus de `[âge ms 0..10000, dB / S9 -80..100, squelch ouvert ou null]`, le plus récent d'abord : S-mètre des 4 dernières secondes (envoyé avec `s_metre`, une fois par seconde) ; depuis 0.192.0 |
  | `message` | texte | 140 |

- `silence` (facultatif, hors de `meta`, depuis la station 0.191.0) : pourquoi les auditeurs n'entendent rien en ce
  moment, pour le leur dire. TOUJOURS envoyé quand il s'applique (aucune donnée personnelle), absent quand le son
  passe. Valeurs : `hors_bandes` (réception hors des bandes autorisées, `[diffusion] outside_bands = false`),
  `emission` (l'opérateur émet et sa voix n'est pas diffusée), `pas_de_son` (le son du poste n'arrive plus au module
  depuis 2 s), `poste_eteint` (station 0.226.0+ : poste éteint par l'allumage à distance ou au shack ; serveur à jour
  le 2026-11-19). Le serveur refuse (400) une autre valeur ; un serveur plus ancien l'ignore. Exemple signé : vecteur
  « meta publique, silence hors bandes ».

  ```json
  {"v":1,"station":"bob56fr","ts_ms":1800000003000,"acces":"public","meta":{"pseudo":"BOB-56-FR"},"silence":"hors_bandes"}
  ```

- Réponse : `{"ok":true,"auditeurs":{"prive":N,"public":M}}` (`auditeurs` = `null` si Icecast ne répond pas). La
  station la vérifie (entiers de 0 à 10 000, sinon ignorée) et ne fait que l'afficher.

### 3.2 `auditeur` : identifiant et mot de passe du montage privé

```json
{"v":1,"station":"bob56fr","ts_ms":1800000002000,"user":"auditeur","password":"Abcdef123456"}
```

- `user` : 1 à 32 caractères `A-Z a-z 0-9 . _ -` ; `password` : 8 à 64 lettres ou chiffres (à dicter et à taper sur
  un téléphone ; « En générer un » : 12 caractères sans 0, O, 1, l, I).
- Effet immédiat : anciens identifiants et pages connectées refusés ; un auditeur déjà en écoute n'est PAS coupé.
- La station renvoie ses identifiants à chaque lancement d'une diffusion privée : un serveur refait n'a rien à
  sauvegarder.

### 3.3 `analyse` : analyse du signal (station 0.378.0+, lot AN3b)

Seulement pendant une diffusion lancée avec l'analyse (`[diffusion] analysis = true`, source SDR, mode B « station
reçue » ; mode A « mon émission » depuis la station 0.390.0, lot AN5a : `"mode":"A"`). Toutes les 0,5 s, en `POST /api/v1/<station>/analyse`, signé comme § 3 ; les
envois de la station (meta, auditeur, analyse) partent UN PAR UN, `ts_ms` arrive donc toujours croissant. Corps de
32 768 octets au plus (au-delà, la station renvoie le dernier résultat seul, sans waterfall). Exemple signé : vecteur
« analyse du signal, mode B, un résultat et les gabarits » de `tests/protocol/diffusion_vectors.json`.

```json
{"v":1,"station":"bob56fr","ts_ms":…,"acces":"public","analyse":{"mode":"B","sous_mode":"X","r":[…],"gabarits":[…],"audio_f_hz":[…]}}
```

- `r` : un ou deux résultats (un toutes les 250 ms), du plus ancien au plus récent. Champs repris tels quels du moteur
  (`trxstation/sdr/analyse.py`) : `t` (s), `mode`, `state` (`ok`, `pas_de_signal`, `non_significatif`, `interrompu`,
  `transition` = pause pendant une émission de la station ; en mode A, réglage du SDR pour l'émission (garde) ;
  0.390.0+, mode A : `attente_tx` = en réception, en attente de la prochaine émission, `trop_courte` = émission finie
  pendant la garde), `cause`, `marks`, `events`, `chan_dbfs`,
  `floor_dbfs_hz`, `snr_db`, `pep_dbfs`, `mean_dbfs`, `ind`, `occupied_hz`, `acpr`, `masks` (verdicts par gabarit),
  `f` (Hz écoutés), `m` (mode du SDR). Compactés : `spec` = {`f0_hz`, `f1_hz`, `avg`, `peak`, `hold`} (`hold`, crête
  maintenue, une fois par seconde), `env` = {`max`, `flat_top_pct`}, `audio` = {`spec`, `hum`, `masks`, `low_hz`,
  `high_hz`}, `wf` = lignes de waterfall en base64 (256 cases, 512 depuis 0.385.0) (octet = (dBFS + 150) / 0,5, comme les trames du SDR).
- Station 0.379.0+ (lot AN3d, champs AJOUTÉS, un lecteur plus ancien les ignore) : `zone_hz` = [bas, haut] de la zone
  de l'émission (énergie continue autour du canal, arrêtée au premier creux de bruit de 300 Hz) ; `spec.fin` =
  {`f0_hz`, `f1_hz`, `avg`, `peak`} : spectre fin, centre de l'émission ± 5 kHz, cases de 23,4 Hz (11,7 Hz depuis 0.382.0) ; `wf_fin` = {`f0_hz`,
  `f1_hz`, `l`} : waterfall fin (cases de 46,9 Hz, 23,4 Hz depuis 0.382.0 ; centre ± 10 kHz depuis 0.385.0) ; `hold` = crête des 10 dernières secondes rapportée à la plus forte
  PEP de ces 10 s (avant : depuis le début, rapportée à la PEP de la période). Verdict de gabarit RF `voisin` (en plus
  de `dans`, `hors`, `non_mesurable`) : la limite n'est dépassée que par une énergie SÉPARÉE de l'émission qui ne suit
  pas son niveau (corrélation sur 5 s) ; `voisin` = {`excess_db`, `at_hz`} dans le gabarit, et dans chaque palier
  concerné {`max_dbc`, `at_hz`}. Une énergie séparée qui suit le niveau de l'émission (raie de l'émetteur) reste `hors`.
- Station 0.391.0+ (oscilloscope de l'enveloppe, étape 528, champs AJOUTÉS) : `env.plateau_ms` = plus long passage
  d'un seul tenant où l'enveloppe lissée sur 1 ms reste à plus de 95 % de son maximum (ms) ; `scope` = {`ms` (durée
  de la trace, 50 ms), `t0` (s, début de la trace dans la période), `max`, `min`} : 400 points centrés sur la crête
  de la période, enveloppe LINÉAIRE (amplitude / amplitude de crête), par point le maximum et le minimum, octet =
  valeur × 255, puis base64. Événements `ecretage` {`plateau_ms`, `level` = `alerte`} (BLU : plateau d'au moins
  3 ms sur un signal modulé, facteur de crête ≥ 2 dB) et `surmodulation` {`level` = `alerte`} (AM : passage à zéro),
  au DÉBUT de chaque épisode seulement. Indications : en mode B, la chaîne de réception (AGC, filtres) peut créer ou
  masquer un plateau.
- Station 0.392.0+ (étape 529) : l'événement `ecretage` n'est PLUS émis (les filtres arrondissent les plateaux en
  BLU ; un lecteur le garde pour les anciennes captures). BLU, dans `ind` : `peak_sd_db` = écart-type (dB) des 10
  plus hautes crêtes locales de la dernière seconde (plafond des crêtes ; petit = limiteur qui travaille) ;
  `sat_excess_db` = remontée hors canal (côté opposé 300 à 2 300 Hz de la porteuse, au-delà du canal 800 à
  2 300 Hz) des trames de 10 ms les plus fortes moins celle des trames 6 à 12 dB plus faibles, sur 3 s, bruit
  retiré (0 ou moins : chaîne linéaire, audio large compris ; plusieurs dB : saturation de l'amplificateur), `null`
  si non mesurable ; `sat_measurable` (booléen : la remontée des trames fortes sort du bruit). Événements
  `limitation` {`sd_db`, `level` = `info`} (écart ≤ 0,5 dB sur un signal modulé, facteur de crête ≥ 5 dB ; fin
  au-dessus de 0,8 dB) et `saturation` {`excess_db`, `level` = `alerte`} (≥ 6 dB ; fin sous 3 dB), au début de
  chaque épisode.
- Station 0.393.0+ (lot AN5b, MODE A seulement, champ AJOUTÉ) : `ref` = référence du son envoyé au poste :
  {`state` (`ok` | `absente` : aucun son envoyé par la station (micro du poste, CW, SELCALL) | `non_alignee` :
  corrélation trop faible | `indisponible` : mode autre que BLU | `erreur`), et si `ok` : `delay_ms` (retard
  écriture vers le poste → IQ reçu), `conf` (0 à 1, corrélation des enveloppes), `df_hz` (écart de fréquence),
  `sinad_db` (émission prédite / ce que la chaîne ajoute), `comp_db` (perte de gain des crêtes par rapport aux
  niveaux moyens), `resp` (réponse de la chaîne |H|² aux points du spectre audio, codée comme les spectres, 0 dB =
  maximum de 300 à 2 700 Hz, absente = 255 là où le son envoyé est trop faible), et une fois par seconde (avec
  `hold`) `xy` = {`bins` (40), `max` (1,25), `h`} : histogramme de |prédit|/crête (colonne ix) contre
  |reçu|/crête (ligne iy) sur [0, `max`], indice iy × `bins` + ix, densité logarithmique 0 à 255, base64}. Le
  serveur accepte des textes de 4 096 caractères au plus (2 000 avant).
- Station 0.396.0+ (lot AN5c, champ AJOUTÉ, tous modes) : `tones` = essai deux tons ou porteuse pure reconnu dans
  la période (absent sinon ; cahier § 40) : {`kind` (`deux_tons`, BLU seulement, ou `porteuse`), `f_hz` [une ou
  deux fréquences, Hz, comme l'IQ], `dbfs` [niveau de chaque raie], `share_pct` (part de la puissance du canal),
  `periods` (périodes moyennées)} ; deux tons : `diff_db`, `spacing_hz`, `floor_db_tone` (bruit dans la largeur
  d'une raie, par rapport à un ton) et `imd` = liste de {`n` (3, 5, 7, 9), `lo`, `hi` (dB par rapport à un ton, de
  chaque côté, null hors des ±21,6 kHz), `db_tone` (pire côté), `dbc_pep` (= `db_tone` − 6,02), `below` (à moins
  de 3 dB du bruit)} ; porteuse : `floor_dbc_hz` et `pn` = liste de [écart Hz (1 000, 2 000, 5 000, 10 000,
  20 000), dBc/Hz au-dessous, dBc/Hz au-dessus (null hors des ±21,6 kHz), à moins de 3 dB du plancher]. Tel quel
  dans le résultat compact, une fois par seconde (avec `hold` ; taille du corps) ; dans une capture, `results.json` le porte et `summary.json` porte `tones` = {`kind`,
  `periods`, `f_hz`, `imd` [{`n`, `dbc_pep`, `below`}] ou `pn` [[écart, pire dBc/Hz, au plancher]]} (médianes).
- Spectres (`avg`, `peak`, `hold`, `max`, `audio.spec`) : octet = −dBc × 2 (0 = 0 dBc, pas de 0,5 dB), borné à 0..255,
  valeur absente = 255, puis base64 ; points également répartis de `f0_hz` à `f1_hz` (exemple `analyse_octets`).
- `gabarits` : au premier envoi puis toutes les 10 s : {`id`, `type` (`rf`, `largeur`, `audio`), `source` (texte de
  référence cité), `nom` (par langue)} ; `audio_f_hz` : bornes des points du spectre audio, envoyées avec eux.
- Réponse : `{"ok":true}`. Tout autre statut : la station le signale une fois par diffusion (ORT-6111) et continue ;
  le son des auditeurs n'est jamais touché. Un serveur sans page d'analyse répond 404.

### 3.4 `capture` : fichier de capture partagé (station 0.384.0+, lot AN4b)

Pendant une diffusion avec l'analyse, quand une capture (§ 5) est prête, la station l'envoie UNE fois, en morceaux,
par `POST /api/v1/<station>/capture`, signé comme § 3 (même file que les autres envois, `ts_ms` croissant) :

```json
{"v":1,"station":"bob56fr","ts_ms":…,"acces":"public","capture":{"id":"<SHA-256 du fichier, hexadécimal>","taille":T,"morceau":k,"morceaux":n,"donnees":"<base64>"}}
```

- Morceaux de 196 608 octets (192 Kio) bruts, le dernier plus court ; `morceaux` = taille / 192 Kio arrondi au-dessus ;
  corps de 300 Kio au plus ; fichier de 16 Mio au plus. Délai d'attente de 30 s par morceau, 3 essais par morceau.
- Seul le dernier fichier de la station compte (`last.orxa`, dossier des captures du module SDR ; sur un Raspberry Pi,
  en mémoire) ; un fichier fini plus de 5 s avant le début de la diffusion n'est pas envoyé.
- Serveur : assemble les morceaux (un envoi resté incomplet 10 min est abandonné), vérifie le SHA-256 puis le fichier
  (zip, manifeste `format` 1, tailles de `iq.bin` et `scales.bin`, fréquence, mode, début) ; il garde la DERNIÈRE capture
  de la station, en mémoire seulement, effacée à la fin de la diffusion ou si l'accès change. Réponse
  `{"ok":true,"complet":false|true}` ; tout autre statut : la station l'affiche (« Capture refusée par le serveur de diffusion ») et le signale
  (ORT-6111), la diffusion continue.

### 3.5 `garde` : captures sauvegardées gardées par le serveur (station 0.387.0+, lot AN4d)

Les captures SAUVEGARDÉES par l'opérateur sur la station (lot AN4c, 1, 7, 30 jours ou sans limite) sont gardées par le
serveur jusqu'à la même échéance et proposées sur la page d'analyse, même hors antenne. Pendant une diffusion avec
l'analyse, la station compare toutes les 10 s ses captures sauvegardées à celles que le serveur garde, par
`POST /api/v1/<station>/garde`, signé comme § 3 (corps de 4 Kio au plus) :

```json
{"v":1,"station":"bob56fr","ts_ms":…,"acces":"public","garde":{"op":"liste"}}
{"v":1,"station":"bob56fr","ts_ms":…,"acces":"public","garde":{"op":"garder","id":"<SHA-256>","jusqu":1767225600}}
{"v":1,"station":"bob56fr","ts_ms":…,"acces":"public","garde":{"op":"oublier","id":"<SHA-256>"}}
```

- `liste` → `{"ok":true,"gardees":[{"id","jusqu","acces"}…]}` (réponse de 16 Kio au plus).
- `garder` : `jusqu` = échéance en secondes depuis 1970 (UTC), ou `null` = sans limite ; refusée au-delà de 400 jours.
  Capture déjà gardée : échéance et accès mis à jour. Capture inconnue du serveur : 404 ; la station envoie alors le
  fichier par `capture` (§ 3.4) avec `"garde":{"jusqu":…}` dans l'objet `capture` : le serveur le range sur son disque
  sans toucher la capture partagée de la diffusion, réponse `{"ok":true,"complet":true,"gardee":true}` au dernier
  morceau.
- `oublier` : capture effacée sur la station (ou échéance passée) : effacée du serveur.
- La capture gardée prend l'accès de la diffusion qui l'a envoyée (`prive` : montrée seulement aux auditeurs
  connectés). Serveur de référence : 30 captures et 300 Mio au plus par station, sinon 507 ; échéances vérifiées
  toutes les 10 min. Un refus (507, serveur d'avant 0.387.0 qui répond 404 à `liste`) est montré dans la rubrique
  (« place pleine sur le serveur », « ne garde pas encore ») et n'est pas réessayé pendant la diffusion ; ni le son
  ni l'analyse ne s'arrêtent. Hors diffusion, rien n'est envoyé : une capture effacée sur la station reste sur le
  serveur jusqu'à la diffusion avec analyse suivante ou jusqu'à son échéance.

## 4. Côté auditeurs (rien à faire pour la station)

- Page : `https://<serveur>/ecoute/<station>` (lecteur, métadonnées, connexion pour le montage privé). C'est
  l'adresse que l'opérateur transmet ; la station l'affiche avec l'identifiant (le mot de passe sur demande).
- Lecteurs (VLC, applications de radio) : `https://<serveur>/<station>-prive` (identifiant demandé) ou `-public`.
- Service de la page (serveur de référence) : `GET /api/v1/<station>/etat` → `{"en_direct":false}` ou
  `{"en_direct":true,"acces":…,"montage":…,"meta":{…},"silence":…,"maj":<s>,"age_ms":A,"auditeurs":N,"places":P}`
  (`age_ms` : âge des métadonnées au serveur, pour caler le S-mètre sur le son ; `silence` :
  dernière raison reçue de la station, null si le son passe ; `places` : auditeurs au plus par montage) ; montage privé sans connexion :
  401 `{"en_direct":true,"acces":"prive","connexion":true}`. `POST /api/v1/<station>/connexion`
  `{"user","password"}` : cookie de 12 h (HttpOnly, Secure, SameSite=Strict) ; 5 échecs d'une même adresse en 10 min
  = 429.
- Page d'analyse du signal (serveur de référence, 2026-12-15) : `https://<serveur>/analyse/<station>`, même accès que
  l'écoute. `GET /api/v1/<station>/analyse?depuis=N` → comme `etat`, plus `analyse` (true si un envoi § 3.3 du même
  accès date de moins de 5 s), `mode`, `seq` (numéro du dernier résultat), `r` (résultats de numéro > N, 12 au plus,
  chacun avec son `seq`), `gabarits`, `audio_f_hz`, `age_ms`. Le serveur garde les 40 derniers résultats en mémoire
  seulement ; il refuse (400) un envoi trop imbriqué, trop grand, ou avec une clé qui n'est pas `[a-z][a-z0-9_]*`.
- Capture partagée (§ 3.4, serveur de référence, lot AN4b) : `analyse` porte aussi `capture` =
  {`id`, `taille`, `debut`, `duree_s`, `freq_hz`, `mode`, `fin`} quand la diffusion en cours en a envoyé une ;
  `GET /api/v1/<station>/capture` → le fichier `.orxa` (`capture-<station>-<date>.orxa`), même accès, 404 sinon. La
  page la relit dans le navigateur (vue d'ensemble, passage choisi, écoute, lien `#t=début-fin`) ; elle ouvre aussi
  un `.orxa` choisi sur l'ordinateur, sans rien envoyer.
- Captures gardées (§ 3.5, lot AN4d) : `analyse` porte toujours, même hors antenne et en réponse 401, `gardees` =
  [{`id`, `taille`, `debut`, `duree_s`, `freq_hz`, `mode`, `fin`, `jusqu`, `acces`}…] (publiques ; privées aussi pour
  un auditeur connecté), les plus récentes d'abord, et `gardees_cachees` (nombre de privées non montrées : la page
  propose la connexion). `GET /api/v1/<station>/capture?id=<SHA-256>` → ce fichier (401 s'il est privé et
  l'auditeur pas connecté, 404 inconnu). Lien vers un passage : `#g=<SHA-256>&t=début-fin`.

## 5. Fichier de capture `.orxa` (station 0.383.0+, lot AN4a)

Format FIGÉ et versionné (cahier de l'analyse du signal § 13.5) : un ajout s'y écrit, rien ne se renomme ni ne
change de sens. Fabriqué par `trxstation/sdr/capture.py`, téléchargé depuis la page de la station (commande `sdr`,
action `capture`, `docs/protocole.md` § 18) ; relu par `capture.read_orxa` et par la page d'analyse du serveur (AN4b).
Station 0.384.0+ : le manifeste porte AUSSI `masks_info` = [{`id`, `type`, `source`, `nom` (par langue)}] (comme
`gabarits` du § 3.3), pour qu'un lecteur nomme les gabarits sans les connaître ; un lecteur plus ancien l'ignore.
Un fichier relu est une DONNÉE NON FIABLE : manifeste, format et tailles vérifiés, refus clair sinon.
Station 0.388.0+ (lot AN4e) : une analyse REFAITE dans la station sur un fichier relu porte AUSSI `reprocessed` =
{`from` (nom du fichier relu), `station_version` (version qui l'avait fabriqué), `at` (UTC ISO du nouveau traitement),
`masks` (`file` : gabarits du fichier ; `station` : gabarits réglés sur la station)} ; IQ, facteurs et `status.json`
sont ceux du fichier relu, `results.json`, `events.json` et `summary.json` ceux du moteur de la station qui refait
l'analyse ; nom du fichier : celui de la capture (date du signal) suivi de `-r<HHMMSS>` (heure UTC du traitement).
Station 0.390.0+ (lot AN5a) : `analysis_mode` vaut `A` pour une capture de l'émission de la station (elle commence
à la fin de la garde et finit avec l'émission, `end` = `fin_emission`), et le manifeste porte AUSSI `montage`
(`bascule_b`, `derivation` ou `coupleur`) ; un lecteur plus ancien les ignore.
Station 0.395.0+ (référence du mode A, cahier § 39) : une capture du mode A qui a reçu le son envoyé au poste porte
AUSSI, APRÈS `summary.json`, `ref.bin` (ce son ramené à 16 kHz par FFT, chaque émission d'un seul tenant, int16
petit-boutien, 320 échantillons par trame de 20 ms, trames dans l'ordre de `ref.json`) et `ref.json` = {`fs`
(16 000), `frames` [[numéro de trame, instant]…], `iq` [[échantillons d'IQ reçus depuis le début, instant]…]},
instants en secondes depuis le début de la capture (horloge monotone de la station) ; le manifeste porte `ref` =
{`file`, `type` (`int16le`), `fs`, `frame` (320), `frames`, `times` (`ref.json`)} et les cite dans `files`. Le
traitement (et une analyse refaite) rejoue l'alignement : trames remontées à 48 kHz et données au moteur au rythme
de leur arrivée ; `results.json` porte alors `ref` (§ 3.3, avec `resp_db` en dB et `xy.h` en liste d'entiers) et
`summary.json` porte `ref` = {`periods_ok`, `delay_ms`, `sinad_db`, `comp_db`, `df_hz`} (médianes). Taille : environ
1,6 Mo de plus pour 60 s. Relecture : tailles, numéros et instants vérifiés, fichier refusé sinon.

Zip contenant, dans cet ordre :

| Fichier | Contenu |
| --- | --- |
| `manifest.json` | `format` (1), `kind` = `openremotetrx-analysis-capture`, `station_version`, `analysis_mode` (`B`), `started` (UTC ISO), `freq_hz` (fréquence écoutée), `mode`, `fs` (48 000), `samples` (échantillons complexes), `duration_s`, `iq` {file `iq.bin`, type `int16le`, layout `IQ`, block (960), scales `scales.bin`, scale_type `float32le`, blocks}, `end` (cause de fin), `masks` (gabarits), `snr_min_db`, `narrow` (fenêtre resserrée du SDR), `engine` {nfft, period_s}, `files` |
| `iq.bin` | IQ du canal (48 kHz, centré comme pour l'analyse au fil de l'eau : BLU porteuse supprimée, CW fréquence écoutée moins 700 Hz), I et Q entrelacés en entiers 16 bits petit-boutiens, NON compressé ; `samples` × 4 octets |
| `scales.bin` | un facteur float32 petit-boutien par bloc de `block` échantillons : valeur = entier × facteur (pleine échelle du SDR = 1,0) ; `blocks` × 4 octets |
| `status.json` | changements d'état du SDR pendant la capture : `[[échantillon, saturation 0/1, trous cumulés], …]` |
| `results.json` | résultats du moteur rejoué sur l'IQ ENREGISTRÉ (un toutes les 0,25 s, mêmes clés que l'analyse au fil de l'eau : `docs/analyseur-signal-cahier-des-charges.md` § 22 ; 0.391.0+ : `scope` {`ms`, `t0`, `max`, `min`} en listes d'entiers 0 à 255 et `envelope.plateau_ms`) |
| `events.json` | événements de ces résultats, à plat (`t` en s depuis le début de la capture) |
| `summary.json` | `duration_s`, `periods`, `states` {état : nombre de périodes}, `masks` {id : {verdict (`hors` > `dans` > `voisin` > `non_mesurable`), verdicts {verdict : nombre}, worst_margin_db, worst_margin_hz}}, `pep_max_dbfs`, `end` |

Contenu : ni adresse IP, ni nom de machine, ni numéro de série. Taille : environ 11,5 Mo pour 60 s (l'IQ domine).
