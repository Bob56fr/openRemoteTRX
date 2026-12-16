# Statistiques d'usage des stations : cahier des charges

Version 1.5 (étape 505, 2026-12-13 ; décisions et début du travail le 2026-12-15 ; v1.5 du 2026-12-15 : temps d'émission par bande, § 8.1). Aucun code. Demande et décisions de l'utilisateur du 2026-12-13.
Maquette de la page publique : https://claude.ai/artifact/9tgTcAWNS7YJdZPzKDBpYu (privée, § 7.5).

## 1. But

Savoir combien de stations openRemoteTRX sont en service, dans quels pays, avec quels postes, et combien elles
émettent. Ces chiffres servent à choisir les postes à qualifier, les langues à soigner et à mesurer la diffusion du
logiciel. Ils ne servent jamais à autoriser, refuser ou commander quoi que ce soit.

## 2. Décisions de l'utilisateur (2026-12-13)

1. **Changement de la règle de collecte.** Le principe « rien ne part sans action de l'utilisateur, ni télémétrie »
   (`docs/collecte-azure-cahier-des-charges.md` § 3) a désormais UNE exception : la trame de statistiques décrite ici.
   La règle reste entière pour tout le reste (rapports de dépannage, journaux, captures).
2. **Toujours actif**, comme les cookies obligatoires d'un site : l'opérateur est **prévenu à l'installation**.
3. **Transparence** : chaque trame envoyée est écrite **avec son contenu** dans le journal de la station.
4. **Contenu** : GUID de la station, code pays, modèle de TRX et son numéro Hamlib, temps passé en émission depuis
   l'installation (compteur à créer), et le SYSTÈME de la station : Windows, Linux ou Raspberry Pi (ajouté le même
   jour). Ajouts du même jour : la VERSION du paquet d'installation de la station, et le temps d'émission
   DÉTAILLÉ PAR TYPE DE CLIENT (application Android, Android Auto, page web) avec le temps total (§ 8).
5. **Rythme** : à l'allumage ou une fois par jour à une heure tirée au hasard (forme précise au § 5).
6. **Pays calculé deux fois, sans l'indicatif** :
   - la **station** demande son pays à un service internet de géolocalisation ;
   - le **VPS** refait le calcul avec l'adresse IP d'où vient la trame ;
   - le VPS journalise le résultat de la comparaison : **succès** (même pays) ou **échec** (pays différents) ;
   - l'adresse IP reçue n'est **jamais** gardée dans les journaux du VPS.
7. **Client source et navigateur** : chaque seconde d'émission est rangée selon le client qui a pris l'émission ;
   pour la page web, aussi selon le NAVIGATEUR (un opérateur qui utilise plusieurs navigateurs a un temps par
   navigateur) (§ 8).
8. **Affichage sur le site WordPress** : toutes les X heures, le VPS transmet les chiffres au WordPress de
   rf-diy.com, qui les range dans sa propre base et les affiche par un PLUGIN à écrire ; aucun doublon, ni dans la
   base du VPS, ni dans celle du WordPress (§ 7.2, § 7.6).

## 3. Points à signaler (avis de Claude)

- **RGPD.** L'analogie des cookies obligatoires ne tient pas tout à fait. Les cookies exemptés de consentement sont
  ceux sans lesquels le service demandé ne marche pas, ce qui n'est pas le cas d'une statistique. La base juridique
  défendable est l'**intérêt légitime** (art. 6.1.f) : information claire, données minimales, durée limitée, et un
  **droit d'opposition**. La CNIL exempte de consentement la mesure d'audience à ces conditions, droit d'opposition
  compris. Le GUID est une donnée **pseudonyme**, donc personnelle : il faut pouvoir effacer une station sur demande.
  **Recommandation** : garder un moyen de s'opposer, même discret (réglage expert `[stats] enabled`, documenté dans la
  notice de station.toml et dans l'avertissement d'installation). DÉCISION DE L'UTILISATEUR (2026-12-15, Q1) :
  AUCUN moyen de s'opposer, envoi toujours actif ; la réserve ci-dessus reste écrite.
- **Service de géolocalisation tiers.** En le contactant, la station lui montre son adresse IP. Il faut le dire dans
  l'avertissement d'installation et choisir un service sans compte ni clé (§ 6.1).
- **Journaux du VPS.** Caddy écrit l'IP de chaque requête dans ses journaux d'accès. La route des statistiques doit
  avoir ses journaux d'accès coupés, sinon la décision 6 n'est pas tenue (§ 7.3).
- **Chiffres approximatifs.** N'importe qui peut fabriquer une trame avec un GUID inventé, et une station en VPN
  donne le pays de son VPN (aux deux calculs). Les chiffres sont des ordres de grandeur, jamais des preuves.
- **Transport.** La première idée était une trame UDP. Recommandation : une requête **HTTPS POST**. UDP n'a ni
  chiffrement ni accusé de réception, et il est bloqué par certains réseaux. HTTPS coûte autant et réutilise Caddy
  sur le VPS. DÉCIDÉ (utilisateur, 2026-12-15, Q2) : HTTPS POST.

## 4. Contenu de la trame

JSON, 2 Ko au plus :

```json
{
  "v": 1,
  "station_id": "3f2b…-uuid4",
  "pays_station": "FR",
  "geo_service": "cloudflare",
  "rig_hamlib": 3094,
  "rig_mfg": "Icom",
  "rig_model": "IC-7300MK2",
  "tx_s": {
    "total": 118889,
    "android": 70210,
    "android_auto": 9800,
    "web": {
      "chrome": 30120,
      "firefox": 6559,
      "edge": 2200,
      "safari": 0,
      "samsung": 0,
      "opera": 0,
      "autre": 0
    },
    "autre": 0,
    "bandes": { "80m": 15000, "40m": 60000, "20m": 40000, "2m": 3889 }
  },
  "version": "0.371.0",
  "os": "linux",
  "n": 412
}
```

- `station_id` : le GUID existant (`station-id`, UUID v4, `trxstation/station_id.py`, étape 41), le même que pour la
  collecte des rapports.
- `pays_station` : code ISO 3166-1 alpha-2, ou `"??"` si la station n'a pas pu le connaître (§ 6.1).
- `rig_mfg`, `rig_model` : marque et modèle selon Hamlib (`rigctl -l`), deux champs pour l'écran « par marque »
  (2026-12-15, remplace `rig_name`), jamais le numéro de série ; vides et `rig_hamlib` = 0 si aucun poste n'est
  configuré.
- `tx_s` : secondes d'émission depuis l'installation, par client source ; `web` détaillé par navigateur (liste
  fermée, § 8) ; `total` = somme de toutes les cases, navigateurs compris (§ 8). Les heures sont calculées à
  l'affichage.
- `n` : numéro de la trame, augmenté de 1 à chaque envoi réussi (gardé dans `stats-state.json`) : le VPS ignore une
  trame dont le numéro n'est pas plus grand que le dernier reçu pour ce GUID (§ 7.2).
- `os` : DÉCIDÉ (utilisateur, 2026-12-13) : `windows`, `linux` (PC sous Debian, Ubuntu et dérivées) ou `raspberry`
  (Raspberry Pi reconnu par la station elle-même, d'après `/proc/device-tree/model`) ; toute autre valeur est
  refusée par le VPS.
- `version` : DÉCIDÉE (utilisateur, 2026-12-13) : version du paquet d'installation de la station (celle de
  `pyproject.toml`, la même que la Release : `0.371.0`) ; forme `X.Y.Z` vérifiée par le VPS. Une version d'essai
  (`X.Y.Z.devN+…`) est envoyée telle quelle et comptée à part.
- Jamais : indicatif, nom, adresse IP, nom de machine, adresse MAC, fréquences, journal de trafic.

## 5. Rythme d'envoi

- Une fois par jour, à une **heure tirée au hasard à l'installation** (gardée dans `stats-state.json`), plus ou moins
  30 min tirées à chaque fois. Les stations ne frappent donc pas le VPS toutes à la même minute.
- **À l'allumage**, seulement si le dernier envoi réussi date de plus de 24 h (un PC allumé seulement le soir est
  quand même compté). Envoi 5 à 15 min après le démarrage, pas pendant la mise en route.
- Échec : nouvel essai au prochain créneau, jamais de rafale.
- Jamais pendant une émission : l'envoi attend le retour en réception (simple prudence, la trame ne coûte rien).

## 6. Pays

### 6.1 Côté station

- Service principal : `https://www.cloudflare.com/cdn-cgi/trace` (ligne `loc=FR`), sans compte ni clé, HTTPS.
- Service de secours : `https://api.country.is/` (logiciel libre, JSON `{"country": "FR"}`).
- Délai 10 s, réponse validée (deux lettres majuscules), sinon `"??"`. Le nom du service qui a répondu part dans
  `geo_service`.
- Demandé au moment de l'envoi (le pays peut changer : station portable, valise).
- L'indicatif de l'opérateur n'est **pas** utilisé (décision 6).

### 6.2 Côté VPS

- Base GeoIP **locale** : db-ip « IP to Country Lite » (licence CC BY 4.0, mise à jour mensuelle, sans compte).
  Aucun appel extérieur au moment de la réception.
- `pays_vps` est calculé dès la réception, puis l'IP est oubliée.
- Comparaison : `succes` (mêmes pays), `echec` (pays différents), `inconnu` (l'un des deux vaut `"??"`). Le résultat
  est rangé avec la trame et compté dans le journal du VPS (sans IP).
- Pays retenu pour les comptes : `pays_station` quand il est connu, sinon `pays_vps`. Les deux restent gardés.
  DÉCIDÉ (Q4, utilisateur, 2026-12-15) ; chaque désaccord écrit une ligne « pays différents … » dans le journal du
  VPS (sans IP) et `orx_stats.py pays` en fait le bilan, pour étudier le phénomène s'il devient fréquent.

## 7. Côté VPS

### 7.1 Réception

- `POST https://relay.rf-diy.com/stats/v1` (ou un sous-domaine `stats.`, à choisir au lot ST0), `Content-Type:
  application/json`, 2 Ko au plus, schéma strict (champ inconnu ou mauvais type = refus 400).
- Réponse `204` sans corps. **Aucune réponse du VPS ne déclenche d'action sur la station.**
- Limite : 10 trames par heure et par IP, compteur gardé en mémoire seulement.

### 7.2 Rangement

SQLite (comme le relais) :

- `stations` (clé `station_id`) : `premiere_vue`, `derniere_vue`, `dernier_n`, `pays_station`, `pays_vps`,
  `geo_accord`, `rig_hamlib`, `rig_mfg`, `rig_model`, `version`, `os` (dernière trame seulement).
- `compteurs` (clé `station_id` + `client` + `navigateur`, `navigateur` = `-` hors page web) : `secondes`, valeur
  CUMULÉE de la dernière trame.
- `jours` (clé `station_id` + `jour`) : une ligne par station et par jour vu, avec la copie des compteurs cumulés ce
  jour-là (pour les « actives sur 30 jours » et les heures d'émission par mois : différence entre deux jours).
- **Aucun doublon** (décision 8) :
  - chaque table a sa clé primaire ; toute écriture est un `INSERT … ON CONFLICT DO UPDATE` (upsert), jamais un
    ajout aveugle ; tout le traitement d'une trame se fait dans UNE transaction ;
  - les compteurs sont CUMULÉS (secondes depuis l'installation), jamais des « secondes depuis la dernière trame » :
    une trame reçue deux fois ou renvoyée après un échec donne exactement le même état ;
  - une trame plus ancienne que la dernière reçue (`n` plus petit ou égal) est ignorée (réponse `204` quand même) ;
  - un compteur qui DIMINUE (fichier `tx-counter.json` perdu puis recréé) est pris comme une remise à zéro : le
    calcul par mois repart de la nouvelle valeur, jamais une durée négative ;
  - limite connue : une station réinstallée qui a perdu son `station-id` reçoit un nouveau GUID et compte comme une
    nouvelle station ; l'ancien GUID s'efface au bout de 365 jours. Impossible à éviter sans donnée qui
    identifie la machine, ce que la trame refuse.
- Conservation : une station muette depuis **365 jours** est effacée (même durée que l'application d'administration).
- Effacement sur demande : par le GUID, que l'opérateur lit dans TRX Console (§ 9).

### 7.3 Journaux

- Route sans journal d'accès dans Caddy (`log` coupé pour ce chemin), vérifié par un essai au lot ST0.
- Journal du service : date, GUID, pays retenu, `geo_accord`. Jamais d'IP.

### 7.4 Lecture des chiffres

- Sur la **page d'état privée** du VPS (`orx-etat`) : stations actives sur 1, 30 et 365 jours, par pays, par poste,
  par version ; heures d'émission cumulées ; taux de succès / échec du double calcul du pays.
- Page publique : DÉCIDÉE (demande de l'utilisateur du 2026-12-13), § 7.5.

### 7.5 Page publique (maquette)

Affichée par le PLUGIN WordPress de rf-diy.com (§ 7.6) à partir de sa propre base, 4 langues, thème sombre des
pages du projet ; le visiteur du site n'interroge jamais le VPS. Maquette : https://claude.ai/artifact/9tgTcAWNS7YJdZPzKDBpYu. Quatre vues par
onglets, période au choix (24 h, 30 jours, 365 jours, depuis le début) :

- **Carte** : monde centré sur la longitude du visiteur, déduite du FUSEAU HORAIRE du navigateur (aucune demande de
  localisation, rien n'est envoyé) ; boutons pour recentrer (Europe – Afrique, Amériques, Asie – Pacifique) ; un
  cercle par pays, taille selon le nombre de stations, détail au survol.
- **Liste** : tableau trié au clic (pays, continent, stations et part, nouvelles, heures d'émission, poste le plus
  courant), par pays ou par continent, filtre par continent, recherche.
- **Postes et systèmes** : stations par marque (clic = filtre), par modèle (numéro Hamlib, stations, heures, nombre
  de pays, état de la fiche publique du poste : ★ GO / qualifié / préparé / pas encore évalué), et par système
  (Windows, Linux, Raspberry Pi). À ajouter : temps d'émission par client source et par navigateur.
- **Progression** : courbes sur 12 mois par continent ou pour les 6 premiers pays, stations actives ou heures
  d'émission, valeurs au survol, même chiffres en tableau.

Vie privée : totaux par pays seulement, jamais un point par station ni un GUID ; un pays (ou un modèle) de 1 ou 2
stations s'affiche « 1–2 ». Fond de carte au lot ST4 : Natural Earth 1:110m (domaine public).

### 7.6 Transmission du VPS vers le WordPress (décision 8)

**Ce qui part : des TOTAUX, jamais une station.** Le VPS calcule les chiffres de la page (par pays, continent,
marque, modèle, système, version, client source, navigateur ; pour 24 h, 30 jours, 365 jours, depuis le début ;
séries par mois) et n'envoie que ces totaux. Aucun GUID, aucune ligne par station n'arrive sur le WordPress : une
fuite du WordPress (mutualisé, plus exposé) ne livre rien de personnel. Les cases de 1 ou 2 stations partent
marquées « 1–2 », sans leur valeur exacte ; les totaux généraux sont calculés par le VPS.

**Comment** : le VPS POUSSE un INSTANTANÉ complet toutes les X heures (Q7 : 6 h, décidé le 2026-12-15, réglable sur le VPS) :

- `POST https://rf-diy.com/wp-json/orx-stats/v1/snapshot` (API REST du plugin), JSON de 200 Ko au plus ;
- en-têtes `X-Orx-Seq` (numéro d'instantané, toujours croissant), `X-Orx-Time` et `X-Orx-Signature` : HMAC-SHA256
  du numéro, de l'heure et du corps, clé partagée entre le VPS et le plugin ; le plugin refuse une signature fausse
  ou une heure à plus de 15 min de la sienne. (Changé le 2026-12-15 : Ed25519 était prévu, mais la bibliothèque
  standard de Python ne le fait pas et le VPS n'installe que des paquets Debian ; même sécurité en pratique, la clé
  gardée par le WordPress ne permet de fabriquer de faux chiffres que pour lui-même.)
- l'instantané est COMPLET (pas une différence) : un envoi perdu ne crée ni trou ni doublon, le suivant remet tout
  d'aplomb ; échec = nouvel essai au cycle suivant, alerte ntfy du VPS après 3 échecs de suite ;
- le WordPress n'a besoin d'aucune tâche planifiée (pas de CRON sur le mutualisé) : il reçoit, c'est tout.

**Aucun doublon dans la base du WordPress** :

- `{prefix}orx_stats_instantanes` (clé `seq`) : `recu_le`, `genere_le`, `sha256` du corps ;
- `{prefix}orx_stats_valeurs` (clé `periode` + `dimension` + `cle`) : `valeur`, `petit` (case « 1–2 »), `seq` ;
- `{prefix}orx_stats_mois` (clé `mois` + `dimension` + `cle`) : `valeur`, `seq` ;
- import dans UNE transaction : upsert de chaque ligne (`INSERT … ON DUPLICATE KEY UPDATE`), puis effacement des
  lignes de `orx_stats_valeurs` dont le `seq` est plus ancien (cases disparues, ex. un pays sans station) ; les
  mois passés sont réécrits à l'identique ;
- même `seq` reçu deux fois (même `sha256`) = rien à faire, réponse `200` ; `seq` plus ancien que le dernier =
  refus `409` ; même `seq` avec un autre contenu = refus `409` et alerte.

**Plugin `orx-stats`** (PHP 8.2, AGPL-3.0-or-later) :

- point d'entrée REST ci-dessus, trois tables créées à l'activation, effacées à la désinstallation ;
- affichage par un code court `[orx_stats]` (et un bloc Gutenberg) : les quatre vues de la maquette, chiffres
  lus dans la base du WordPress, mis en cache jusqu'à l'instantané suivant ; 4 langues (langue du site ou
  `?lang=`) ; « Données du <date> » toujours affiché, en orange si plus vieux que 2 × X heures ;
- page d'administration : dernier instantané (date, `seq`, empreinte), clé publique du VPS, état des refus ;
- aucune requête vers le VPS pendant l'affichage d'une page (le visiteur du site n'est jamais vu par le VPS).

Autre forme possible, signalée seulement : le plugin pourrait TIRER les chiffres du VPS quand sa copie a plus de
X heures (pas de point d'entrée à ouvrir sur le WordPress). La poussée demandée est gardée ; elle a l'avantage
de ne dépendre d'aucune visite du site.

## 8. Compteur du temps d'émission

- Fichier `tx-counter.json` dans le dossier d'état de la station (`[supervisor] state_dir`), créé à l'installation à
  zéro, jamais remis à zéro par une mise à jour.
- Tenu par la **passerelle**, qui connaît l'état TX CONFIRMÉ : chaque seconde d'émission confirmée est comptée dans
  UNE case selon l'origine de la prise (décision de l'utilisateur, 2026-12-13) :
  - `android` : application Android sur l'écran du téléphone ou de la tablette (mode conduite, manipulation CW et
    openRemoteTRX Lite compris) ;
  - `android_auto` : prise venue d'Android Auto (bouton PTT de l'écran de la voiture, commande vocale, touches du
    volant reçues par la MediaSession pendant qu'Android Auto est branché) ;
  - `web` : page web de la station, rangée par NAVIGATEUR (décision 7) dans une liste fermée : `chrome`, `edge`,
    `firefox`, `safari`, `samsung` (Samsung Internet), `opera`, `autre`. La station reconnaît la famille du
    navigateur d'après l'en-tête `User-Agent` de la requête qui ouvre la session (`POST /offer`) : `Edg/` = edge,
    `OPR/` = opera, `SamsungBrowser/` = samsung, `Firefox/` ou `FxiOS/` = firefox, `Chrome/` ou `CriOS/` = chrome,
    `Safari/` seul = safari, sinon autre. Seule la FAMILLE est gardée, jamais la version ni l'en-tête entier
    (minimisation ; une chaîne complète sert à reconnaître un appareil). Aucun changement de la page n'est
    nécessaire pour cette partie ;
  - micro du poste (émission locale) : NON compté (Q6, décision de l'utilisateur du 2026-12-15), ni dans `total`
    ni dans les bandes ;
  - `autre` : client qui ne dit pas d'où il vient (ancienne application, outil) ;
  - `total` : somme des cases (navigateurs compris), calculée à l'envoi (jamais tenue à part, donc toujours
    cohérente).
- Une émission est comptée dans la case du client qui l'a PRISE, jusqu'au retour en réception, quel que soit le
  client qui la coupe (STOP d'un autre appareil, TOT, superviseur).
- **Ce qu'il faut ajouter au protocole** : aujourd'hui la station ne sait PAS distinguer Android Auto de
  l'application, qui partagent la même connexion (`RigService`), et le champ `agent` de `POST /offer` est un texte
  libre. Il faut un champ facultatif `origin` (`app` | `auto` | `web`) sur chaque commande qui prend l'émission
  (`toggle`, `cw_arm`, `selcall_send`) ; absent = `autre`. Il ne sert qu'au compteur, JAMAIS à autoriser ou refuser
  une émission (un client peut mentir). Une reprise de la variante V2 de la CW garde l'origine de l'armement.
  Protocole (`docs/protocole.md`, exemples `tests/protocol/`, `Command` et `NAMES` d'`android/protocol`) au lot
  ST1 ; l'application et la page l'envoient au même lot.
- Écrit de façon atomique toutes les 60 s pendant une émission et au retour en réception : un plantage perd au plus
  une minute.
- Le compteur **lit seulement** l'état : il ne touche ni au PTT, ni à la porte audio, ni au superviseur.
- Affiché aussi dans TRX Console (§ 9) : l'opérateur y trouve son propre total d'heures d'émission.

### 8.1 Temps d'émission par bande (v1.5, décisions de l'utilisateur du 2026-12-15)

- Demande : temps d'émission total ET par bande, avec la progression mensuelle par bande sur la page publique.
- `tx_s.bandes` : secondes d'émission par bande, en plus des cases par client (même seconde comptée une fois dans sa
  case client et une fois dans sa bande ; la somme des bandes = `total`, vérifiée par le VPS). Liste FERMÉE (contrat
  `openRemoteTRX-stats/docs/contrat.md` § 1.3, qui fait foi pour les limites) : `160m` `80m` `60m` `40m` `30m` `20m`
  `17m` `15m` `12m` `10m` `6m` `4m` `2m` `70cm` `23cm` (ajoutée par l'utilisateur), `11m`, `45m`, `85m`,
  `autre_ham` (« autre bande amateur », ajoutée par l'utilisateur au cas où) et `autre` (toute autre fréquence).
- La station range chaque seconde d'après la fréquence PORTEUSE au moment de l'émission (la même que celle des bandes
  autorisées), au lot ST1.
- **Bandes privées** (décision de l'utilisateur) : 45 m et 85 m ne sont JAMAIS montrées au public ; seul un
  administrateur du WordPress les voit, sur la même page. On les garde nommées pour démarrer ; plus tard, peut-être
  fusionnées dans une catégorie « autres » qui ne les nomme pas. CHOIX DE CLAUDE (à confirmer ou annuler) : `autre`
  (hors de toute bande listée) est privée elle aussi, pour la même raison.
- Mise en œuvre (faite le 2026-12-15, service et plugin 0.1.2) : le VPS marque ces lignes `prive` ; la route
  publique et son cache ne les servent jamais ; une route `/prive` réservée aux administrateurs (`manage_options`,
  cookie + nonce) les donne à la page, par la page parente, seulement quand un administrateur la regarde ; la page
  retire d'elle-même toute ligne privée des données publiques. Elles portent la mention « visible par les
  administrateurs seulement ».
- AVIS DE CLAUDE (gardé) : 45 m et 85 m ne sont pas des bandes radioamateur ; ce qui n'est pas affiché est quand même
  envoyé par la station et gardé sur le VPS (365 jours) et sur le WordPress. L'écran d'information de l'opérateur
  (§ 10) doit dire que la bande est envoyée, sans faire de différence.
- 11 m (CB) : 26,000 à 27,999 MHz (décision de l'utilisateur, 2026-12-15). 85 m (3,400-3,499 MHz) et 45 m
  (6,500-6,999 MHz) confirmées par l'utilisateur le 2026-12-15 (contrat § 1.3).

## 9. Station

- Envoi par un outil à part, `trx-stats`, sur le modèle de `trx-update-check` : timer systemd sous Debian / Pi
  (`RandomizedDelaySec`, `Persistent=true`), tâche planifiée sous Windows. **Ni la passerelle, ni le superviseur** ne
  font l'envoi : une panne réseau ou du VPS ne peut rien leur faire.
- Nouvelle commande = `[project.scripts]`, `COMMANDS` d'install.sh, `$Commands` d'installer.ps1.
- Journal : chaque trame envoyée est écrite avec son contenu complet, par un code ORT de niveau information (nouveau
  code du catalogue, 4 langues) ; un échec d'envoi par un autre code, de niveau information aussi (jamais d'alerte
  ntfy pour ça).
- TRX Console : un menu « Statistiques envoyées » (thème à choisir) : ce qui est envoyé et pourquoi, dernière trame,
  date du prochain envoi, GUID (pour une demande d'effacement), total des heures d'émission, et le réglage
  (aucun réglage d'opposition : Q1).
- `station.toml` : section `[stats]` (`url` seulement, Q1) dans la notice des 4 langues.

## 10. Information de l'opérateur

- **À l'installation** (install.sh, installer.ps1, trx-setup) : un écran court dans les 4 langues : ce qui est
  envoyé, à qui (VPS du projet ; service de géolocalisation qui voit l'IP), quand, combien de temps c'est gardé,
  comment lire les trames (journal, menu), comment demander l'effacement.
- Guide de l'opérateur (4 langues), README, page publique « Données envoyées par la station ».
- Changements par poste : entrée « * » dans `changes.toml` (les stations existantes reçoivent la fonction par une
  mise à jour : l'information doit aussi passer à la mise à jour, pas seulement à l'installation neuve).

## 11. Sécurité

- Envoi seulement : la station n'ouvre aucun port et n'exécute rien venant du VPS.
- Délai court (10 s), échec silencieux (journal), aucun effet sur la radio.
- Le service ne reçoit rien de secret ; un GUID inventé ne donne accès à rien.

## 12. Lots

Dépôt PRIVÉ `Bob56fr/openRemoteTRX-stats` (`C:\dev\openRemoteTRX-stats`, créé le 2026-12-15 pour ne pas gêner
les conversations qui travaillent dans openRemoteTRX et openRemoteTRX-vps) : contrat des échanges
(`docs/contrat.md`, qui fait foi, et `docs/vectors.json`), service du VPS, plugin WordPress. Le déploiement sur le
VPS (Caddy, compte, minuteries) ira dans `openRemoteTRX-vps` ; la partie station dans ce dépôt-ci.

- **ST0** (`openRemoteTRX-stats/serveur/orx_stats.py`, ÉCRIT le 2026-12-15 avec ST3, 32 tests ; DÉPLOYÉ le
  2026-12-15 par `openRemoteTRX-vps` (`bash deployer.sh --stats`) : service `orx-stats` 127.0.0.1:8110, route Caddy
  `https://server-23.rf-diy.com/stats/v1` sans journal d'accès, base db-ip chargée (le 3 de chaque mois), purge chaque
  jour ; essai de bout en bout fait (trame rangée, pays FR / FR = succès, rejeu ignoré, aucune IP dans les journaux,
  essai effacé) ; instantané toutes les 6 h dès que `STATS_WP_URL` est réglé) : route de réception, base db-ip, SQLite, Caddy sans journal d'accès,
  purge à 365 jours, essais (trame valide, refus, limite, IP absente de tous les journaux).
- **ST1** (station, application, page) : champ `origin` des commandes d'émission, compteur `tx-counter.json` par type
  de client et par bande (§ 8.1) dans la passerelle, tests de panne (plantage pendant une émission,
  fichier abîmé = recompté à partir de zéro sans bloquer la passerelle), affichage dans la console. FAIT pour la station
  et la page à l'étape 548 (station 0.411.0, `trxstation/stats/`, ORT-1021 et ORT-1022), pour l'application à l'étape
  549 (application 0.119.0, station 0.412.0 : `app`, `auto` pendant qu'Android Auto est branché, envoyé seulement si
  `hello.features` contient `tx_origin`) ; affichage dans la console fait avec le menu de ST2 (1.7).
- **ST2** (station) : `trx-stats`, géolocalisation, timer / tâche planifiée, codes ORT, journal, menu de la console,
  `[stats]`, avertissement d'installation et de mise à jour, guide, notices. FAIT à l'étape 550 (station 0.413.0 :
  `trxstation/stats/send.py`, `trx-stats.timer` / tâche planifiée Windows, ORT-1023 et ORT-1024, menu 1.7, avis
  unique en tête de la console, fin d'install.sh et d'installer.ps1, guide § 7.2) ; restent l'avis de trx-setup,
  le README et la page publique « Données envoyées par la station ».
- **ST3** (même fichier, ÉCRIT : calcul des totaux, règle « 1–2 », séries par mois, instantané signé et poussé ;
  restent les chiffres sur la page d'état du VPS, la minuterie et l'alerte après 3 échecs).
- **ST4** (plugin WordPress `orx-stats`, `openRemoteTRX-stats/wp-plugin/`, ÉCRIT le 2026-12-15, version 0.1.0, non
  installé) : point d'entrée REST signé, tables sans doublon (lignes remplacées, mois réécrits mois par mois et les plus
  anciens gardés, chaque numéro importé une fois), import en transaction sous verrou, page publique (§ 7.5) par le code
  court `[orx_stats]` (iframe isolée, 4 langues, 4 vues dont temps d'émission par client et par navigateur),
  administration (état, retard, conflits, clé) ; essais faits (instantané rejoué, plus ancien, modifié, signature
  fausse, heure décalée, panne au milieu de l'import) sur un faux WordPress et dans Chromium. Fond de carte : Natural Earth
  1:110m (domaine public), simplifié. Installé sur rf-diy.com (0.1.1). 0.1.2 (2026-12-15) : temps d'émission par
  bande, bandes privées réservées aux administrateurs, progression par bande (§ 8.1). Restent : bloc Gutenberg
  (le code court suffit pour commencer), installation sur le site avec la clé dans `wp-config.php`.

## 13. Questions ouvertes

Aucune. Réglées le 2026-12-15 : Q1 (aucune opposition), Q2 (HTTPS POST), Q8 (dépôt privé `openRemoteTRX-stats`),
Q4 (pays de la station, désaccords journalisés), Q6 (micro du poste NON compté), Q7 (instantané toutes les 6 h).
Service redéployé et plugin 0.1.3 (libellé « Au micro du poste » retiré) le 2026-12-15.

Page publique : https://rf-diy.com/statistics-openremotetrx/ (code court `[orx_stats]`).
