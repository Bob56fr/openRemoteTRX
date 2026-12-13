# Statistiques d'usage des stations : cahier des charges

Version 1.2 (étape 505, 2026-12-13). Aucun code. Demande et décisions de l'utilisateur du 2026-12-13.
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

## 3. Points à signaler (avis de Claude)

- **RGPD.** L'analogie des cookies obligatoires ne tient pas tout à fait. Les cookies exemptés de consentement sont
  ceux sans lesquels le service demandé ne marche pas, ce qui n'est pas le cas d'une statistique. La base juridique
  défendable est l'**intérêt légitime** (art. 6.1.f) : information claire, données minimales, durée limitée, et un
  **droit d'opposition**. La CNIL exempte de consentement la mesure d'audience à ces conditions, droit d'opposition
  compris. Le GUID est une donnée **pseudonyme**, donc personnelle : il faut pouvoir effacer une station sur demande.
  **Recommandation** : garder un moyen de s'opposer, même discret (réglage expert `[stats] enabled`, documenté dans la
  notice de station.toml et dans l'avertissement d'installation). Question Q1.
- **Service de géolocalisation tiers.** En le contactant, la station lui montre son adresse IP. Il faut le dire dans
  l'avertissement d'installation et choisir un service sans compte ni clé (§ 6.1).
- **Journaux du VPS.** Caddy écrit l'IP de chaque requête dans ses journaux d'accès. La route des statistiques doit
  avoir ses journaux d'accès coupés, sinon la décision 6 n'est pas tenue (§ 7.3).
- **Chiffres approximatifs.** N'importe qui peut fabriquer une trame avec un GUID inventé, et une station en VPN
  donne le pays de son VPN (aux deux calculs). Les chiffres sont des ordres de grandeur, jamais des preuves.
- **Transport.** La première idée était une trame UDP. Recommandation : une requête **HTTPS POST**. UDP n'a ni
  chiffrement ni accusé de réception, et il est bloqué par certains réseaux. HTTPS coûte autant et réutilise Caddy
  sur le VPS. Question Q2.

## 4. Contenu de la trame

JSON, 1 Ko au plus :

```json
{
  "v": 1,
  "station_id": "3f2b…-uuid4",
  "pays_station": "FR",
  "geo_service": "cloudflare",
  "rig_hamlib": 3094,
  "rig_name": "Icom IC-7300MK2",
  "tx_s": {
    "total": 123456,
    "android": 70210,
    "android_auto": 9800,
    "web": 38879,
    "local": 4567,
    "autre": 0
  },
  "version": "0.371.0",
  "os": "linux"
}
```

- `station_id` : le GUID existant (`station-id`, UUID v4, `trxstation/station_id.py`, étape 41), le même que pour la
  collecte des rapports.
- `pays_station` : code ISO 3166-1 alpha-2, ou `"??"` si la station n'a pas pu le connaître (§ 6.1).
- `rig_name` : le nom du modèle selon Hamlib (`rigctl -l`), jamais le numéro de série. `rig_hamlib` = 0 si aucun
  poste n'est configuré.
- `tx_s` : secondes d'émission depuis l'installation, par type de client, et `total` = somme des autres champs
  (§ 8). Les heures sont calculées à
  l'affichage.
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
  Question Q4.

## 7. Côté VPS

### 7.1 Réception

- `POST https://relay.rf-diy.com/stats/v1` (ou un sous-domaine `stats.`, à choisir au lot ST0), `Content-Type:
  application/json`, 1 Ko au plus, schéma strict (champ inconnu ou mauvais type = refus 400).
- Réponse `204` sans corps. **Aucune réponse du VPS ne déclenche d'action sur la station.**
- Limite : 10 trames par heure et par IP, compteur gardé en mémoire seulement.

### 7.2 Rangement

SQLite (comme le relais) :

- `stations` : `station_id`, `premiere_vue`, `derniere_vue`, `pays_station`, `pays_vps`, `geo_accord`, `rig_hamlib`,
  `rig_name`, `tx_s_total`, `tx_s_android`, `tx_s_android_auto`, `tx_s_web`, `tx_s_local`, `tx_s_autre`,
  `version`, `os` (dernière trame seulement).
- `jours` : une ligne par station et par jour vu (pour les « actives sur 30 jours »).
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

Servie par le VPS, intégrée à rf-diy.com par un bloc WordPress iframe comme les autres pages publiques, 4 langues,
thème sombre des pages du projet. Maquette : https://claude.ai/artifact/9tgTcAWNS7YJdZPzKDBpYu. Quatre vues par
onglets, période au choix (24 h, 30 jours, 365 jours, depuis le début) :

- **Carte** : monde centré sur la longitude du visiteur, déduite du FUSEAU HORAIRE du navigateur (aucune demande de
  localisation, rien n'est envoyé) ; boutons pour recentrer (Europe – Afrique, Amériques, Asie – Pacifique) ; un
  cercle par pays, taille selon le nombre de stations, détail au survol.
- **Liste** : tableau trié au clic (pays, continent, stations et part, nouvelles, heures d'émission, poste le plus
  courant), par pays ou par continent, filtre par continent, recherche.
- **Postes et systèmes** : stations par marque (clic = filtre), par modèle (numéro Hamlib, stations, heures, nombre
  de pays, état de la fiche publique du poste : ★ GO / qualifié / préparé / pas encore évalué), et par système
  (Windows, Linux, Raspberry Pi).
- **Progression** : courbes sur 12 mois par continent ou pour les 6 premiers pays, stations actives ou heures
  d'émission, valeurs au survol, même chiffres en tableau.

Vie privée : totaux par pays seulement, jamais un point par station ni un GUID ; un pays (ou un modèle) de 1 ou 2
stations s'affiche « 1–2 ». Fond de carte au lot ST3 : Natural Earth 1:110m (domaine public).

## 8. Compteur du temps d'émission

- Fichier `tx-counter.json` dans le dossier d'état de la station (`[supervisor] state_dir`), créé à l'installation à
  zéro, jamais remis à zéro par une mise à jour.
- Tenu par la **passerelle**, qui connaît l'état TX CONFIRMÉ : chaque seconde d'émission confirmée est comptée dans
  UNE case selon l'origine de la prise (décision de l'utilisateur, 2026-12-13) :
  - `android` : application Android sur l'écran du téléphone ou de la tablette (mode conduite, manipulation CW et
    openRemoteTRX Lite compris) ;
  - `android_auto` : prise venue d'Android Auto (bouton PTT de l'écran de la voiture, commande vocale, touches du
    volant reçues par la MediaSession pendant qu'Android Auto est branché) ;
  - `web` : page web de la station ;
  - `local` : micro du poste (émission locale vue par la passerelle). Question Q6 ;
  - `autre` : client qui ne dit pas d'où il vient (ancienne application, outil) ;
  - `total` : somme des cases, calculée à l'envoi (jamais tenue à part, donc toujours cohérente).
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
  d'opposition si Q1 le garde.
- `station.toml` : section `[stats]` (`url`, et `enabled` si Q1) dans la notice des 4 langues.

## 10. Information de l'opérateur

- **À l'installation** (install.sh, installer.ps1, trx-setup) : un écran court dans les 4 langues : ce qui est
  envoyé, à qui (VPS du projet ; service de géolocalisation qui voit l'IP), quand, combien de temps c'est gardé,
  comment lire les trames (journal, menu), comment demander l'effacement (et s'opposer, si Q1).
- Guide de l'opérateur (4 langues), README, page publique « Données envoyées par la station ».
- Changements par poste : entrée « * » dans `changes.toml` (les stations existantes reçoivent la fonction par une
  mise à jour : l'information doit aussi passer à la mise à jour, pas seulement à l'installation neuve).

## 11. Sécurité

- Envoi seulement : la station n'ouvre aucun port et n'exécute rien venant du VPS.
- Délai court (10 s), échec silencieux (journal), aucun effet sur la radio.
- Le service ne reçoit rien de secret ; un GUID inventé ne donne accès à rien.

## 12. Lots

- **ST0** (dépôt privé `openRemoteTRX-vps`) : route de réception, base db-ip, SQLite, Caddy sans journal d'accès,
  purge à 365 jours, essais (trame valide, refus, limite, IP absente de tous les journaux).
- **ST1** (station, application, page) : champ `origin` des commandes d'émission, compteur `tx-counter.json` par type
  de client dans la passerelle, tests de panne (plantage pendant une émission,
  fichier abîmé = recompté à partir de zéro sans bloquer la passerelle), affichage dans la console.
- **ST2** (station) : `trx-stats`, géolocalisation, timer / tâche planifiée, codes ORT, journal, menu de la console,
  `[stats]`, avertissement d'installation et de mise à jour, guide, notices.
- **ST3** : chiffres sur la page d'état du VPS ; page publique (§ 7.5) et son bloc WordPress.

## 13. Questions ouvertes

- **Q1** : garder un moyen de s'opposer (réglage expert `[stats] enabled = true` par défaut) ? Recommandé (§ 3).
- **Q2** : HTTPS POST plutôt qu'UDP ? Recommandé (§ 3).
- **Q4** : en cas d'échec de la comparaison, quel pays compter : celui de la station (proposé) ou celui du VPS ?
- **Q6** : compter aussi les émissions faites au micro du poste (case `local`, proposé) ?
