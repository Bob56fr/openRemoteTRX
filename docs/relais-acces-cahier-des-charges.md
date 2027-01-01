# Accès par Internet sans réglage de la box (relais d'accès de rf-diy.com)

Cahier des charges v2.6 (étape 672, 2027-01-01 ; v2.6 : la station prévient le relais d'un certificat étranger, § 27 ; v2.5 : vérification des journaux par le VPS, § 26 ; v2.4 : lot R5, surveillance Certificate Transparency par la station, § 25 ; v2.3 : message du service montré dans la page et l'application, § 24 ; v2.2 : lot R4 fait, clé de la station épinglée par l'application, § 23 ; v2.1 : lot R3 fait, console d'administration, § 22 ; v2.0 : lots R2b et R2c faits, § 21.4 ; v1.9 : demande d'accès validée par l'administrateur, § 21 ; v1.0 étape 656 ; v1.1 étape 657 : montée en charge, § 14 ; v1.2 étape 658 : questions Q1 à Q5 tranchées, § 2 et § 16 ; v1.3 étape 659 : lot R0a fait, § 17 ; v1.4 étape 660 : DNS du lot R0b, § 18 ; v1.5 étape 661 : lot R0b fait, essai en 4G réussi, § 19 ; v1.6 étape 662 : lot R1 découpé, R1a fait, contrat du protocole, § 20 ; v1.7 étape 663 : R1b fait, § 20.3 ; v1.8 : R1c fait, § 20.4). Aucun code. Le code côté VPS ira dans le dépôt PRIVÉ
`openRemoteTRX-vps` (comme le relais de présence) ; le code côté station dans ce dépôt.

## 1. Objet

Permettre à un opérateur qui ne sait pas régler sa box (redirection de port, nom de domaine, certificat, CGNAT) de
joindre sa station depuis Internet. La station ouvre elle-même une connexion SORTANTE vers le VPS de rf-diy.com ;
le téléphone joint la station par une adresse `https://<id>.acces.rf-diy.com`. Aucun VPN, aucun port ouvert sur la box.

Les deux modes existants (`docs/acces-distant.md` : A = VPN, B = port exposé) restent inchangés et prioritaires pour
qui sait les mettre en place. Ce mode est un troisième chemin, « C ».

## 2. Décisions de l'utilisateur (2026-12-31)

1. **Inscription** : ouverte à tous au lancement ; plus tard, ouverture sur validation par l'administrateur du
   projet. Une participation des utilisateurs aux frais du VPS est possible plus tard.
2. **Adresse** : un identifiant LONG tiré au hasard, jamais l'indicatif.
3. **Réglage dans `trx-setup`** : une case « Accès par Internet sans réglage de la box », **activée par défaut**. Si
   le nombre de stations inscrites est atteint, l'opérateur en est informé par un message cordial.
4. **Pas de visiteurs** par ce chemin : les visiteurs en réception seule passent uniquement par un accès direct (box)
   si l'opérateur l'a mis en place.
5. **Console d'administration** propre à ce service, pour que l'administrateur de rf-diy.com suive et pilote le
   service offert aux utilisateurs.
6. **Plusieurs VPS plus tard** (redondance, haute disponibilité) : à prévoir dès la conception.
7. **Pas de seconde adresse IP** sur le VPS. **Aiguilleur HAProxy sur le port 443 dès le départ** (option 2), tant
   que le service n'a que deux utilisateurs : les gros chantiers avant la production.
8. **SharedTodoList** (projet secondaire du même VPS) peut être coupé pendant la bascule et remis à jour plus tard.
9. **Contact** (Q1) : adresse électronique demandée à l'inscription, FACULTATIVE, jamais publiée ni montrée hors de
   la console d'administration ; sert à la validation, aux frais et aux avis de service.
10. **Purge** (Q2) : une station inscrite qui ne s'est pas connectée depuis 90 jours est supprimée ; avis à la station
    (écran, ntfy si réglé) et par courriel si un contact est donné, à 60 jours.
11. **Console web de la station (8444)** (Q3) : JAMAIS par le tunnel.
12. **Plafond initial** (Q4) : 50 stations.
13. **Nom affiché** (Q5) : « Accès par Internet (rf-diy.com) » (traduit dans les 5 langues).

## 3. Règle de sécurité centrale : le VPS ne déchiffre pas

Un VPS qui déchiffrerait le trafic verrait les mots de passe et pourrait envoyer des commandes, PTT compris, à TOUTES
les stations inscrites : un seul serveur compromis = toutes les stations qui émettent. Refusé.

- Le VPS **aiguille sans déchiffrer** (lecture du nom demandé, SNI, au début de la connexion TLS) et relaie les octets.
- Le **certificat de la station est sur la station** ; sa clé privée ne la quitte jamais (§ 7).
- Le son WebRTC est chiffré de bout en bout (DTLS-SRTP) ; le TURN du VPS relaie sans pouvoir lire. L'empreinte DTLS
  circule dans la signalisation, elle-même dans le TLS de bout en bout.
- **L'administrateur peut couper un tunnel, jamais commander un poste.** Il ne voit ni mots de passe ni contenu.
- **Limite assumée** : celui qui tient le DNS de `acces.rf-diy.com` (le VPS) peut obtenir un certificat valide pour
  le nom d'une station. Un VPS compromis pourrait donc intercepter, mais seulement en faisant émettre un certificat,
  inscrit dans les journaux publics (Certificate Transparency) : interception détectable, au lieu d'être silencieuse.
  Parades : la station surveille ces journaux pour son nom (alerte ntfy et écran, § 12) ; l'application Android
  **épingle la clé publique de la station** reçue par le QR code (§ 10) et refuse toute autre clé.

## 4. Les règles d'émission ne changent pas

- Toutes les sécurités de la station s'appliquent telles quelles (TOT, battements 500 ms / 2 s, verrou mono-client,
  bandes, opérateur sur place, superviseur).
- Tunnel coupé, VPS en panne, suspension par l'administrateur = connexion perdue = **retour immédiat en réception**
  (règle existante). Le relais ne peut que couper.
- Le tunnel n'apporte aucun droit : un client passé par le tunnel s'authentifie comme tout client (identifiant + mot
  de passe de la station) et subit le freinage des essais de la station, avec l'adresse réelle du client transmise
  par le VPS (§ 6).
- Fail-safe : en cas de doute sur le tunnel (certificat absent, état incohérent), la station n'ouvre pas le tunnel ;
  elle reste joignable en local.

## 5. Architecture

```
téléphone ──TLS (SNI <id>.acces.rf-diy.com)──► VPS :443 HAProxy ──► orx-acces (relaie les octets, sans déchiffrer)
                                                    │                      ▲
                                                    │                      │ tunnel sortant permanent (WebSocket TLS)
                                                    ├──► Caddy (127.0.0.1) : tous les sites actuels
                                                    └──► coturn (TURN sur TLS, SNI turn.acces.rf-diy.com)
station : client de tunnel ──► déchiffre avec SON certificat ──► passerelle (port local dédié, § 6)
son : WebRTC direct (STUN) dans la plupart des cas ; sinon par le TURN du VPS (UDP 3478, ou TLS sur 443)
```

### 5.1 VPS (un seul au départ, `server-23`)

- **HAProxy** sur le TCP 443 (paquet Debian) :
  - `*.acces.rf-diy.com` → `orx-acces` (sans déchiffrer) ;
  - `turn.acces.rf-diy.com` → coturn en TURN sur TLS (traverse les réseaux qui ne laissent passer que le 443) ;
  - `tunnel.acces.rf-diy.com` → `orx-acces` (point d'entrée des stations, TLS terminé par `orx-acces` avec son propre
    certificat) ;
  - tout le reste → Caddy déplacé sur 127.0.0.1, avec le **PROXY protocol** (Caddy voit toujours l'adresse réelle).
  - Le port 80 et le HTTP/3 (UDP 443) restent à Caddy ; stunnel (8443, sources Icecast) inchangé.
  - Journal de HAProxy sans adresse IP complète (même règle que Caddy).
- **Caddy officiel** (2.7 ou plus, dépôt de Caddy) à la place du 2.6.2 de Debian : nécessaire pour le PROXY protocol.
- **orx-acces** (service maison, Python asyncio, stdlib d'abord) : registre des stations, inscription, tunnels,
  aiguillage, quotas, émission des identifiants TURN, commande des certificats (§ 7), API de la console (§ 11).
- **DNS** : la zone `acces.rf-diy.com` est **déléguée** au VPS (enregistrements NS créés par l'utilisateur chez le
  registraire de rf-diy.com) ; serveur faisant autorité sur le VPS (Knot DNS, paquet Debian, mises à jour
  dynamiques locales signées TSIG). Joker `*.acces.rf-diy.com` → adresses du VPS ; enregistrements TXT des défis
  ACME écrits par `orx-acces` seulement.
- **coturn** (paquet Debian) : identifiants à durée limitée (secret partagé avec `orx-acces`), quotas de débit et
  de sessions par station, plage UDP de relais ouverte dans le pare-feu.

### 5.2 Station (`trxstation/remoteaccess/`, nom de module provisoire)

- Client de tunnel : connexion sortante permanente vers chaque relais de la liste (§ 13), reconnexion avec délai
  croissant, battement.
- Authentification de la station auprès du relais par une **paire de clés Ed25519** créée à l'inscription (clé
  privée dans le dossier d'état de la station, jamais dans `station.toml`).
- Chaque connexion d'un client arrive comme un flux du tunnel ; le client de tunnel la déchiffre avec le certificat
  de la station et la remet à la passerelle sur un **port local dédié** (127.0.0.1), avec l'adresse réelle du client.
- La passerelle sait ainsi, sans en-tête falsifiable, qu'une connexion vient du tunnel (§ 6).
- Identifiants TURN reçus du relais par le tunnel, passés au client dans la description des serveurs ICE.

## 6. Ce qui est permis par le tunnel

| | Par le tunnel |
|---|---|
| Page de pilotage et application (opérateurs) | oui |
| Visiteurs en réception seule | **non** (décision 4) : refus avec un message clair, 5 langues |
| Écran de connexion avec l'état avant le mot de passe (`public_status`) | non (les robots trouvent les noms, § 9) |
| Console web de la station (8444, administration complète) | **non** (décision 11) |
| Rapport de dépannage, mises à jour | non concernés (sortants, inchangés) |

Le freinage des essais de la station s'appuie sur l'adresse réelle transmise par le relais. `orx-acces` limite en
plus le nombre de connexions par adresse et par station AVANT de relayer.

## 7. Certificat de la station

- La station crée sa clé et une demande de certificat (CSR) ; elle l'envoie par le tunnel authentifié.
- `orx-acces` commande le certificat à Let's Encrypt (DNS-01 dans sa zone, pour le seul nom de cette station), puis
  le rend à la station. La clé privée ne quitte jamais la station ; un seul compte ACME pour le service.
- Renouvellement automatique (à 30 jours de l'échéance), même chemin.
- Limite de Let's Encrypt : 50 nouveaux certificats par semaine pour `rf-diy.com` (les renouvellements ne comptent
  pas). Au-delà : file d'attente côté `orx-acces`, puis hausse de limite (§ 14.2).

## 8. Inscription

- États du service, réglés dans la console (§ 11) : `ouvert` → `sur validation` → `complet`.
  - `ouvert` : inscription immédiate tant que le plafond n'est pas atteint.
  - `sur validation` : la demande attend l'accord de l'administrateur ; la station affiche « demande envoyée,
    en attente » et vérifie de temps en temps.
  - `complet`, ou plafond atteint : message cordial (5 langues) : le service est complet pour l'instant, la station
    reste utilisable en local, par VPN ou par la box ; inscription en liste d'attente si le service le permet.
- Ce que la station envoie : sa clé publique, sa version, sa langue. **Ni indicatif, ni adresse, ni modèle de poste.**
  Plus une adresse électronique de contact FACULTATIVE (décision 9).
- Identifiant attribué : 128 bits tirés au hasard, en base 32 minuscule (26 caractères), par ex.
  `k3v9….acces.rf-diy.com`. Jamais tapé : donné par lien et QR code.
- Désinscription depuis la station (efface l'identifiant sur le relais) ; purge des stations muettes depuis 90 jours,
  avis à 60 jours (décision 10).
- Participation aux frais : RIEN dans le logiciel (aucun paiement, aucune donnée bancaire). Paiement par un moyen
  externe ; une simple case « soutien » dans la console. Dès que des utilisateurs paient : conditions d'utilisation
  et mention sur les données personnelles à rédiger (hors de ce cahier).

## 9. L'identifiant n'est pas un secret

Chaque certificat est publié dans les journaux Certificate Transparency : tous les noms `<id>.acces.rf-diy.com` y
sont lisibles. L'identifiant **cache l'indicatif** (vie privée), mais la seule barrière reste le mot de passe de la
station. Conséquences :
- la station REFUSE d'ouvrir le tunnel sans au moins un compte d'opérateur au mot de passe conforme à la règle
  existante (12 caractères, etc.) ; un compte sans mot de passe ou à jeton en clair bloque le tunnel ;
- essais de connexion ratés comptés et montrés sur le tableau de bord de la station et dans trx-monitor ;
- `orx-acces` freine les adresses qui essaient beaucoup de stations (balayage).

## 10. Côté opérateur

- **trx-setup** (et installation express) : case « Accès par Internet sans réglage de la box », cochée par défaut ;
  explication en une phrase ; résultat : adresse et QR code, ou message cordial (§ 8).
- **TRX Console** : un menu (thème Réseau) pour l'état (inscrit, en attente, connecté, dernier échange, relais
  joignables), l'adresse et son QR code, la désinscription ; textes en 5 langues, contenu de la console, aide.
- **Tableau de bord** (1.3, page, trx-monitor) : ligne « Accès par Internet » dans « Services en ligne ».
- **Application Android** : lecture du QR code (adresse + empreinte de la clé publique de la station) ; épinglage
  de cette clé ; Android Auto marche sans VPN.
- **`station.toml`** : nouvelle section (nom provisoire `[remote_access]`, `enabled = true`) ; identifiant, clés et
  certificat dans le dossier d'état, jamais dans `station.toml`. Notice de station.toml en 5 langues.
- Guide de l'opérateur, dépanneur (« je n'arrive pas à joindre ma station par Internet »), codes ORT nouveaux.

## 11. Console d'administration du service

Pour l'administrateur de rf-diy.com, sur le VPS.

- **Accès** : adresse cachée + mot de passe + code à usage unique (TOTP) ; jamais ouverte à un utilisateur.
- **Tableau de bord** : stations inscrites, connectées, en attente ; débit du tunnel et du TURN par station et au
  total ; sessions en cours ; charge du VPS ; certificats (échéances, erreurs) ; essais refusés et balayages ;
  état des relais (quand il y en aura plusieurs).
- **Actions** : état de l'inscription (`ouvert` / `sur validation` / `complet`), plafond du nombre de stations,
  quotas (débit TURN, sessions), validation ou refus d'une demande, suspension et réactivation d'une station (coupe
  son tunnel), suppression, case « soutien », message d'information affiché aux stations.
- **Alertes ntfy** (sujet existant du VPS) : service arrêté, certificat en échec, plafond presque atteint, quota
  dépassé, balayage.
- **Commande en ligne** sur le VPS (`orx-acces-admin`, par SSH) pour les mêmes actions, utile en dépannage.
- Ce qu'elle ne montre jamais : mots de passe, contenu du trafic, adresse IP complète au-delà du freinage en cours.
  Une station s'y voit par son identifiant (et la note libre de l'administrateur), jamais par son indicatif.
  MODIFIÉ par le lot R2 (décisions du 2026-12-31) : le demandeur ENVOIE lui-même son indicatif, son locator, son
  poste et son adresse avec sa demande ; la console les montre donc à l'administrateur (§ 22).

## 12. Surveillance par la station

- Tunnel : état, dernier échange, relais joignables (bus d'état, tableau de bord, ntfy si l'opérateur l'a réglé).
- Certificat : échéance ; renouvellement raté = alerte.
- **Journaux Certificate Transparency** : la station vérifie chaque jour qu'aucun certificat de son nom n'a été émis
  pour une autre clé que la sienne ; sinon alerte et fermeture du tunnel (fail-safe).

## 13. Plusieurs VPS (prévu dès la v1, fait plus tard)

- L'identifiant ne dépend d'aucun VPS.
- La station reçoit une **liste signée de relais** (même mécanique que `postes.json`) et garde **un tunnel vers
  chacun**.
- DNS : le joker donne les adresses de tous les relais ; chaque VPS est serveur de nom de la zone (NS multiples).
  Un navigateur qui n'obtient rien d'une adresse essaie la suivante ; chaque relais a déjà son tunnel : les relais
  n'ont pas à se parler pour relayer.
- coturn sur chaque relais ; la station passe au client les serveurs TURN de tous.
- À répliquer : le registre des stations et la zone DNS. Le compte ACME et la commande des certificats sur un relais
  principal au départ. Choix de la réplication au lot R6.

## 14. Capacité

Le son ne passe par le VPS que si le direct échoue (TURN) : Opus ≈ 32 à 64 kb/s par sens, environ 100 kb/s par
session relayée ; la signalisation et la page sont légères. Le VPS actuel (2 cœurs, 3,7 Go) suffit largement pour
des dizaines de stations. Plafond initial : 50 stations (décision 12), réglable dans la console.

### 14.1 Ordres de grandeur pour 10 000 stations

| Poste | Chiffre | Conséquence |
|---|---|---|
| Certificats | un par station (principe du § 3 : chaque station garde sa clé) ; renouvelés à 60 jours sur 90 : ≈ 170 par jour (≈ 300 par jour quand Let's Encrypt passera à 45 jours, prévu d'ici 2028) | charge faible pour `orx-acces` ; les renouvellements ne comptent pas dans la limite hebdomadaire |
| Nouveaux certificats | limite de 50 par semaine pour `rf-diy.com` : 10 000 stations = 200 semaines | frein principal des inscriptions : § 14.2 |
| TURN | 5 % des stations en session relayée en même temps = 500 sessions × 100 kb/s ≈ 50 Mb/s en continu | plusieurs VPS (lot R6) et participation aux frais |
| Tunnels | 10 000 connexions permanentes | possible en asyncio sur une machine, mais réparties sur plusieurs VPS (R6) |
| Console d'administration | 10 000 lignes | tri, filtres, seuils d'alerte (lot R3), pas une simple liste |

### 14.2 Nouveaux certificats : hausse de limite chez Let's Encrypt (voie principale)

- Let's Encrypt propose un formulaire de hausse de limite pour les intégrateurs qui émettent des certificats pour
  leurs utilisateurs. À remplir quand le rythme des inscriptions approche 50 par semaine (alerte de la console, § 11).
- En attendant : file d'attente des inscriptions dans `orx-acces` (la station est inscrite, son certificat arrive
  plus tard ; message « inscription enregistrée, accès prêt sous quelques jours », 5 langues).
- En secours : autres autorités gratuites compatibles ACME (Google Trust Services, ZeroSSL), avec leurs propres
  limites ; `orx-acces` doit pouvoir changer d'autorité sans toucher aux stations (la station envoie une CSR, peu
  importe qui signe). L'enregistrement CAA de la zone liste les autorités permises.

### 14.3 Public Suffix List (option, pas maintenant)

- Liste publique (GitHub `publicsuffix/list`, à l'initiative de Mozilla) qui dit où s'arrête le domaine d'un
  propriétaire ; sa partie privée accueille les services qui donnent des sous-domaines à des tiers (`github.io`,
  `duckdns.org`…).
- Inscrire `acces.rf-diy.com` ferait de chaque `<id>.acces.rf-diy.com` un domaine à part entière :
  - navigateurs : une station ne peut ni lire ni poser de cookies pour les autres ni pour `acces.rf-diy.com`
    (isolement complet entre propriétaires différents) ;
  - Let's Encrypt : limite des nouveaux certificats comptée par station (effet secondaire).
  - `rf-diy.com` et ses autres noms ne changent pas.
- Démarche : demande (pull request) sur le dépôt de la liste, preuve par un enregistrement `_psl.acces.rf-diy.com`,
  justification, contact, domaine payé au moins deux ans d'avance ; examen par des bénévoles (semaines ou mois),
  puis quelques mois avant que les navigateurs aient la liste à jour.
- **Les règles de la liste refusent une demande dont le seul motif est la limite de Let's Encrypt** (elles renvoient
  au formulaire du § 14.2). Seul motif recevable chez nous : l'isolement des stations dans le navigateur ; légitime
  mais secondaire (la page de la station n'utilise pas de cookies partagés).
- Précautions : inscription quasi définitive (en sortir est long, domaine à renouveler sans faute) ; plus aucun
  cookie possible pour `acces.rf-diy.com` lui-même : la console d'administration (§ 11) ne sera jamais sous ce nom.
- Décision proposée : rien maintenant ; à reconsidérer pour l'isolement vers quelques centaines de stations.

## 15. Lots

| Lot | Contenu | Où |
|---|---|---|
| R0a | HAProxy sur le 443, Caddy officiel avec PROXY protocol, commande de retour en arrière ESSAYÉE, vérifications de tous les sites (racine, relais, statistiques, écoute, page d'état, diffusion d'essai, garde extérieure) ; SharedTodoList coupé si besoin, remis plus tard (décision 8) | VPS |
| R0b | Délégation de `acces.rf-diy.com` (NS chez le registraire : utilisateur), Knot DNS, coturn, bouchon `orx-acces` ; essai à la main avec minix-bzh et le S25 en 4G (certificat, aiguillage, TURN) | VPS |
| R1 | `orx-acces` : registre, inscription, tunnel multiplexé, aiguillage, certificats, quotas, TURN ; client de tunnel de la station ; tests (tunnel coupé, relais gelé, reconnexion, refus de quota, clé refusée) et tests de panne d'émission par le tunnel (perte du tunnel en TX = RX) | VPS + station |
| R2 | trx-setup (case par défaut, message cordial), menu de la console, tableau de bord, refus des visiteurs, notice station.toml, codes ORT, guide, dépanneur, 5 langues | station |
| R3 | Console d'administration (web + `orx-acces-admin`, tri et filtres, alerte du rythme des inscriptions § 14.2), alertes ntfy : FAIT (étape 667, § 22) | VPS |
| R4 | Application : QR code, épinglage de la clé, Android Auto ; page web : FAIT (étape 668, § 23) | application |
| R5 | Surveillance Certificate Transparency par la station ; essais réels (4G, Wi-Fi fermé, coupure du VPS pendant un TX sur charge fictive) | station |
| R6 | Second VPS : réplication, NS multiples, liste signée de relais | VPS |

## 16. Questions

Toutes tranchées par l'utilisateur le 2026-12-31 (décisions 9 à 13 du § 2) : Q1 contact facultatif oui ; Q2 purge à
90 jours avec avis à 60 oui ; Q3 console web de la station par le tunnel non ; Q4 plafond initial 50 ; Q5 nom
« Accès par Internet (rf-diy.com) » oui.

## 17. Lot R0a : fait (2026-12-31, étape 659)

Dépôt privé `openRemoteTRX-vps` (commits 4f71b50 à 9bd0ec8, README § « Aiguilleur HAProxy »).

- HAProxy 3.0 (Debian) sur les ports publics 80 et 443 (TCP, IPv4 et IPv6, plus 127.0.1.1) ; aiguillage par le nom
  TLS sans déchiffrer : `*.acces.rf-diy.com` vers 127.0.0.1:9443 (rien encore : refus), tout le reste vers Caddy ;
  aucun journal.
- Caddy OFFICIEL 2.11.9 (dépôt de Caddy, mises à jour automatiques ajoutées) en 127.0.0.1 / ::1, PROXY protocol v2
  sur le 443 : l'adresse réelle du client est vue (vérifié en IPv4 et IPv6), masquée dans les journaux. HTTP/3 coupé.
- `deployer.sh --aiguilleur` / `--retour` : bascule et RETOUR EN ARRIÈRE, les deux essayés en vrai.
- Vérifié après la bascule : racine, écoute, analyse, statistiques, relais (401 attendu), SharedTodoList (200, jamais
  coupé), redirection HTTP -> HTTPS (308), sources TLS du 8443, certificats (46 et 50 jours), veille et page d'état
  sans défaut, garde extérieure de minix-bzh sans échec. Non fait : diffusion réelle (aucune station en direct) ;
  renouvellement d'un certificat par Let's Encrypt à travers HAProxy (attendu à 30 jours de l'échéance, surveillé par
  la veille à 14 jours).
- Constats (README du dépôt privé et `docs/pieges.md`) : le serveur de redirection du port 80 fabriqué par Caddy
  n'a pas les `listener_wrappers` (port 80 relayé sans PROXY protocol) ; Caddy 2.7+ écrit `client_ip` en clair
  (masqué) ; le nom du VPS mène à 127.0.1.1 sur le VPS (HAProxy y écoute aussi).
- UDP 443 (plus rien n'y écoute) fermé dans le pare-feu au lot R0b (§ 18).

## 18. Lot R0b, partie DNS : fait (2026-12-31, étape 660)

- Zone OVH de `rf-diy.com` (saisie par l'utilisateur) : `ns1` A et AAAA vers le VPS, `acces` NS `ns1.rf-diy.com.`.
  `rf-diy.com` est signé en DNSSEC ; la délégation de `acces` est NON signée (pas de DS), acceptée telle quelle ;
  la signer (Knot) demanderait un DS chez OVH : plus tard.
- Knot DNS 3.4 (Debian) sur le VPS fait autorité pour `acces.rf-diy.com` (port 53 public, IPv4 et IPv6) : joker
  `*` A / AAAA vers le VPS, CAA `issue "letsencrypt.org"` et `issuewild ";"` (aucun joker), limite de débit des
  réponses (`mod-rrl`, 20 par seconde), jamais récursif, aucun journal des requêtes. Mises à jour dynamiques des TXT
  (défis ACME, lot R1) depuis la boucle locale seulement (127.0.0.1:5300), signées par la clé TSIG `orx-acces`
  (`/etc/knot/orx-acces.key`, sur le VPS seulement).
- `deployer.sh --acces` (dépôt privé `openRemoteTRX-vps`) ; Knot surveillé par la veille et la page d'état.
- Vérifié : résolution par Cloudflare (1.1.1.1), Google (8.8.8.8) et Quad9 (9.9.9.9), A, AAAA et CAA ; site du VPS
  inchangé.
- Reste du lot R0b : coturn, bouchon du service d'accès (certificat par DNS-01 pour un nom d'essai, aiguillage par
  HAProxy), essai avec minix-bzh et le S25 en 4G.

## 19. Lot R0b : fait, essai réel en 4G réussi (2026-12-31, étape 661)

Dépôt privé `openRemoteTRX-vps` : `config/acces/`, `service/orx_acces_bouchon.py` (8 tests, passés sur la tour
radio), `tools/acces_essai_station.py`, `bash deployer.sh --acces`.

### 19.1 En service sur le VPS

- **Certificat des services** `tunnel.acces.rf-diy.com` + `turn.acces.rf-diy.com` obtenu par DNS-01 dans la zone
  Knot (certbot, extension rfc2136, clé TSIG, sans adresse électronique), renouvelé par `certbot.timer`, recopié
  par le crochet `orx-acces-certificats`.
- **coturn** : identifiants à durée limitée (secret partagé, `/etc/orx-vps/turn.env`), quotas (12 allocations par
  identifiant, 300 au total, 40 000 octets par seconde et par session), jamais vers la boucle locale ni un réseau
  privé ou réservé, aucun journal ; 3478 UDP et TCP, TLS par le 443 (`turn.acces.rf-diy.com`, aiguillé par
  HAProxy), relais UDP 49152 à 65535. Vérifié par `turnutils_uclient` : relais en UDP et en TCP sans perte,
  mauvais secret refusé.
- **Bouchon du service d'accès** (`orx-acces-bouchon`, prototype) : clients sur 127.0.0.1:9443 (PROXY v2 de
  HAProxy, nom lu dans le ClientHello sans déchiffrer), stations sur 127.0.0.1:9444 (TLS de `tunnel.acces`) :
  connexion de contrôle `HELLO <id> <jeton>`, `OPEN <n>` à chaque client, connexion de données `DATA <id> <n>
  <jeton>`, puis octets recopiés tels quels (premier message TLS compris). Jetons par empreinte SHA-256.

### 19.2 Essai réel

- Nom d'essai tiré au hasard (26 caractères) ; **clé privée créée sur minix-bzh** ; le VPS a obtenu le certificat à
  partir de la seule CSR (`certbot --csr`) : la clé n'a jamais quitté la station.
- minix-bzh (`acces_essai_station.py`, service utilisateur temporaire) : tunnel vers le VPS, déchiffrement local avec
  le certificat Let's Encrypt, passerelle de la station en HTTPS local.
- **S25 en 4G, sans Wi-Fi ni VPN (utilisateur)** : page de connexion avec un cadenas normal, connexion réussie,
  fréquence et S-mètre affichés, **son reçu**, émission qui semble fonctionner.
- Le **son est passé EN DIRECT par IPv6** (adresse publique de minix-bzh chez Free, IPv6 de la 4G), sans STUN ni
  TURN : la station n'avait aucun `ice_servers`. Le cas difficile (4G en IPv4 seule derrière un CGNAT) reste à
  essayer : il demande des identifiants TURN donnés par la station (lot R1, ci-dessous).
- Tunnel arrêté après l'essai.

### 19.3 Constats pour le lot R1

- **Temps** : VPS au Canada, à ≈ 110 ms aller-retour de la station : 0,2 s par requête sur une connexion ouverte
  (deux traversées), ≈ 0,9 s pour la première (la station ouvre sa connexion de données, puis la poignée de main TLS
  de bout en bout). R1 : connexions de données ouvertes d'avance (réserve par station) ; un relais en Europe
  (deuxième VPS, lot R6) diviserait ces temps par cinq environ pour les stations européennes.
- **Robots** : en 30 minutes, 77 tentatives refusées sur `tunnel.acces.rf-diy.com` et des clients sur le nom
  d'essai : les noms sont lus dans les journaux Certificate Transparency dès leur émission (§ 9 confirmé). R1 :
  clé Ed25519 par station, freinage par adresse dans le service, refus silencieux.
- **11 connexions de clients arrivées sans en-tête PROXY v2** au bouchon (refusées) : cause non trouvée, à chercher
  au lot R1 (premiers octets à relever sans adresse).
- **`ice_servers` de la station** : seulement des adresses (`RTCIceServer(urls=...)`), sans identifiant : R1 doit
  ajouter les identifiants TURN à durée limitée remis par le service d'accès, pour la station ET pour le client
  (`/api/...` qui donne `ice_servers` à la page et à l'application).
- Une première requête de l'essai a échoué sans trace (les suivantes toutes réussies) : à surveiller.

## 20. Lot R1 : découpage, R1a fait (2026-12-31, étape 662)

Contrat du protocole entre la station et le relais : `docs/protocole-acces.md` (version 1), vecteurs d'essai
`tests/protocol/acces_vectors.json` (preuve Ed25519, identifiants TURN, identifiants valides et refusés), repris
tels quels par les tests du relais (dépôt privé) et ceux de la station.

### 20.1 Découpage

| Lot | Contenu | Où |
|---|---|---|
| R1a | relais `orx-acces` : registre, inscription par clé Ed25519 (défi signé), états inscrit / attente / suspendu / inconnu / valide, connexions de données ouvertes d'avance (réserve) et à la demande, adresse réelle du client transmise à la station, identifiants TURN, certificat de la station par sa CSR (quota hebdomadaire gardé sous la limite de Let's Encrypt), freinage, suivi des suspensions ; commande d'administration en ligne de commande | VPS |
| R1b | client de tunnel dans la passerelle (`trxstation/remoteaccess/`) : clé et CSR sur la station, site TLS local réservé au tunnel, adresse réelle du client pour le verrouillage, visiteurs et page d'état publique refusés par le tunnel, identifiants TURN dans `ice_servers`, reconnexion, tests de panne (tunnel coupé pendant une émission = réception) | station |
| R1c | `[remote_access]` de station.toml (notice en 5 langues), case de trx-setup cochée par défaut, message cordial quand c'est complet, menu de la console, codes ORT, guide, dépanneur | station |

### 20.2 R1a fait

- HAProxy termine lui-même le TLS de `tunnel.acces.rf-diy.com` (certificat `acces-services` recopié par le
  crochet de certbot) et passe l'adresse de la station au relais par le PROXY protocol v2 ; les connexions des
  CLIENTS (`<id>.acces.rf-diy.com`) restent jamais déchiffrées (§ 3 inchangé) : le relais lit seulement le nom
  demandé dans le ClientHello puis recopie les octets.
- Registre SQLite sous un compte système à lui ; certificats des stations obtenus par `certbot --csr` sous ce
  compte (compte ACME distinct, sans adresse) ; inscription `ouvert` / `validation` / `complet`, plafond 50.
- Le bouchon de R0b est retiré.
- Essai réel (station factice depuis le réseau local) : inscription, identifiants TURN, client relayé avec son
  adresse réelle (IPv6 de la box), ClientHello transmis intact, désinscription ; 17 tests du relais.
- Constat « 11 connexions sans en-tête PROXY v2 » (§ 19.3) : non reproduit depuis ; le relais les refuse en
  silence, à regarder si elles reviennent.

### 20.3 R1b fait (station 0.512.0, étape 663)

- `trxstation/remoteaccess/` : `protocol.py` (fonctions pures, vecteurs partagés avec le relais), `identity.py`
  (clé Ed25519 de la station, clé P-256 et CSR, certificat reçu VÉRIFIÉ avant d'être gardé : nom, clé, dates ;
  `etat.json` sans secret pour la console), `tunnel.py` (contrôle, pings, inscription, attente, complet, suspension,
  deux connexions de données d'avance, recopie vers le site local, TURN, certificat renouvelé à 30 jours),
  `gateway.py` (site TLS local sur 127.0.0.1, port choisi par le système, même application que le site principal).
- Site du tunnel (`make_app(..., tunnel=)`) : origine = adresse réelle annoncée par le relais (port local de la
  recopie), JAMAIS X-Forwarded-For ni 127.0.0.1 (client inconnu = « tunnel-inconnu », à part) ; comptes visiteurs
  refusés (`403 tunnel_listener`, ORT-4608) ; `/public-status` et `/station-ca.crt` en 404 ; `/config` ajoute le
  STUN du relais si la station n'en donne aucun ; pour un client du tunnel SEULEMENT, la station ajoute le TURN du
  relais (UDP) à ses serveurs ICE (la collecte d'un relais TURN allonge l'offre). Le client (page, application) ne
  reçoit pas d'identifiant TURN : la station en a, cela suffit pour un téléphone derrière un CGNAT ; un réseau qui
  bloque tout l'UDP côté client demanderait le TURN côté client (TCP / TLS 443), plus tard si un essai le montre.
- `[remote_access]` (`enabled = false` par défaut, `relay`, `contact`) ; codes ORT-4601 à ORT-4608 ; aucun import de
  la sécurité d'émission, de la CAT ni de l'audio dans le module (test).
- Essai réel (2026-12-31, depuis la tour radio contre le vrai relais, station d'essai supprimée ensuite) :
  inscription, certificat Let's Encrypt obtenu par la seule CSR en 20 s, TURN, trois requêtes HTTPS servies de bout
  en bout (200, 0,5 à 0,9 s par requête sur une connexion neuve), adresse réelle du client vue par la station.
- **Constat : robots des journaux Certificate Transparency.** Dans les 2 s qui suivent la signature d'un certificat,
  des dizaines de connexions arrivent sur le nom neuf (plusieurs pays). Chacune fait ouvrir une connexion de données
  à la station ; le freinage des stations du relais (20 d'un coup) l'a bloquée. Corrigé sur le relais : freinage
  strict pour les connexions de contrôle, budget large pour les connexions de données (jeton exigé), test de rafale.
  Côté station : 32 connexions de données à la fois au plus. Le mot de passe reste le rempart (freinage par adresse
  réelle de la station).
- Reste pour R1c : case de trx-setup cochée par défaut, message cordial dans l'assistant, menu de la console
  (adresse, état, désinscription), guide, dépanneur ; puis essai sur minix-bzh et en 4G IPv4 seule.

### 20.4 R1c fait (station 0.513.0, étape 664)

- Assistant (`trx-setup`, partie « reseau » comprise) : question « Mettre en service l'accès par Internet »,
  COCHÉE par défaut pour une nouvelle installation (décision 3), choix d'avant repris sinon ; adresse électronique
  facultative (décision 9) ; texte qui renvoie au menu 4.7 pour l'adresse et pour le cas « complet ».
- Menu 4.7 « Accès par Internet » (niveau Basic) : état lu dans `state_dir/remote_access/etat.json` (joignable,
  attente de validation, complet avec le message cordial du § 8, suspendue, relais injoignable…), adresse de la
  station, échéance du certificat, marche / arrêt, adresse électronique, désinscription. La désinscription dépose
  `state_dir/remote_access-desinscrire` : la passerelle, qui seule tient la clé, envoie `desinscription` au relais,
  efface clés et certificat et arrête le tunnel ; la console met ensuite `enabled = false`. Station pas connectée :
  demande gardée, faite à la prochaine connexion (purge du relais à 90 jours sinon).
- Guide de l'opérateur, partie 5.5 (option C) en 5 langues ; dépanneur : « Pas de chemin entre toi et la maison »
  propose l'accès par Internet (menu 4.7).
- PAS ENCORE : installation express (page du premier démarrage, `trx-setup --express`) : l'accès par Internet n'y
  est pas proposé ; à décider (cocher d'office ou une case dans la page) ; QR code de l'adresse dans le menu 4.7 ;
  lien dans la page de la station.

## 21. Demande d'accès validée par l'administrateur (décisions du 2026-12-31, lot R2)

### 21.1 Décisions de l'utilisateur

« Il faut un processus de validation pour utiliser ce mode de connexion via le relais. […] On ne peut pas laisser
cette fonctionnalité ouverte à tous comme cela. » Décisions (2026-12-31) :

- Le relais passe en mode `validation` : une station n'entre qu'avec une adresse électronique VÉRIFIÉE
  automatiquement et l'accord de l'administrateur, « à son bon vouloir » (validation, ou refus avec un motif ;
  le demandeur est prévenu par courriel dans les deux cas). L'adresse devient OBLIGATOIRE pour ce mode (la
  décision Q1, contact facultatif, ne vaut plus que pour le mode `ouvert`).
- Demande rédigée depuis le menu 4.7 : formulaire prérempli avec les informations de la station (indicatif,
  locator, modèle de TRX) et un champ commentaire ; « Envoyer » écrit à l'administrateur
  (`request4relay@rf-diy.com`) avec l'utilisateur en copie.
- trx-setup ET installation express : question « Accès par Internet » NON cochée par défaut (elle mène à une
  demande).
- La station déjà inscrite (minix-bzh, inscrite pendant le mode ouvert) est validée d'office.

### 21.2 Choix techniques (avis donné et accepté)

- Les courriels partent du VPS, jamais de la station : aucun mot de passe de messagerie dans une station, adresse
  de l'administrateur absente du logiciel public. La station envoie la demande sur sa connexion de contrôle (déjà
  authentifiée par sa clé).
- Adresse VÉRIFIÉE avant toute copie : code à 6 chiffres envoyé à l'adresse (15 min, 5 essais), tapé dans la
  console ; seulement alors le courriel à l'administrateur, demandeur en Cc et Reply-To (sinon le relais
  servirait à écrire à n'importe qui au nom de rf-diy.com).
- Pas de lien « Valider » cliquable dans le courriel (les antivirus des messageries ouvrent les liens) : décision par
  `orx-acces-admin valider <id>` / `refuser <id> "motif"` sur le VPS ; page d'administration avec un vrai bouton au
  lot R3.
- Messagerie : OVH (MX et SPF « include:mx.ovh.com -all » de rf-diy.com), envoi authentifié par
  `ssl0.ovh.net:465` avec une boîte d'envoi `noreply@rf-diy.com` créée par l'utilisateur ; mot de passe déposé
  à la main dans `/etc/orx-acces/smtp.secret` (jamais dans un dépôt ni dans une conversation).
- Données gardées sur le VPS : adresse, indicatif, locator, modèle, commentaire, langue ; effacées avec la station
  (désinscription, purge à 90 jours, refus effacés 90 jours après la décision). À dire dans la page « Données
  envoyées » (lot R2c).
- Découpage : R2a (VPS), R2b (station : protocole, formulaire et code au menu 4.7, états `attente` et `refuse`
  affichés avec le motif), R2c (express et assistant non cochés, guide, dépanneur, « Données envoyées »).

### 21.3 R2a fait (étape 665, VPS seulement)

- Contrat : `docs/protocole-acces.md` § 10 (messages `demande`, `code_envoye`, `code`, état `refuse` avec motif,
  erreurs `demande_refus` + `champ`, `trop_vite`, `courriel_indisponible`, `courriel_echec`, `code_faux` + `reste`,
  `code_expire`, `demande_absente`) ; une station 0.512 / 0.513 qui envoie `inscription` en mode `validation`
  reçoit `inconnu` avec `demande: "requise"`, rien n'est créé.
- Relais `orx-acces` (dépôt privé) : registre migré (colonnes indicatif, locator, modèle, commentaire, langue,
  motif, date de décision, avis), table des demandes (empreinte du code seulement), limites (3 codes par heure et
  par station, 5 par jour et par adresse, 200 courriels par jour), courriels en 5 langues (code, demande transmise,
  acceptée, refusée avec le motif, avis de purge), purge à 60 / 90 jours (« vue » mise à jour toutes les heures
  pendant une session), `orx-acces-admin demandes | valider | refuser`.
- Recopie des clients durcie (constat de l'essai de l'étape 664) : un sens fermé laisse 60 s à l'autre, 30 min sans
  aucune donnée = fermeture, les deux côtés fermés.
- Déployé, mode `validation` en service, station de minix-bzh gardée (inscrite) ; 28 tests du relais.
- RESTE pour finir R2a : boîte d'envoi et `smtp.secret` (utilisateur), puis essai d'un courriel de code réel.

### 21.4 R2b et R2c faits (station 0.514.0, étape 666)

- Client du tunnel (`trxstation/remoteaccess/tunnel.py`) : relais en mode `validation` = plus d'inscription
  automatique ; sans formulaire, la connexion est fermée et la passerelle surveille le dossier d'état (formulaire,
  désinscription ; relais revu toutes les 6 h). Formulaire `remote_access-demande.json` et code `remote_access-code`
  DÉPOSÉS par la console (comme la désinscription), envoyés par la passerelle seule (elle seule tient la clé), effacés
  dès qu'ils sont lus. États `a_demander`, `code_attendu`, `refuse` (avec `motif`) dans `etat.json`, erreurs du relais
  (`erreur`, `champ`, `reste`) ; une station refusée peut se désinscrire auprès du relais. ORT-4609 (demande à faire),
  ORT-4610 (demande refusée, motif).
- Menu 4.7 : « 4) Demander l'accès » (formulaire prérempli : adresse de `[remote_access] contact`, indicatif et
  locator de `[journal]` ou `[freedv]`, nom du poste du tableau de bord ou de sa fiche technique ; commentaire ;
  récapitulatif et avis sur les données gardées) puis saisie du code ; « 5) Taper le code reçu » ; motif d'un refus et
  erreurs du relais affichés ; textes en 5 langues.
- Site du tunnel : une requête HTTP mal formée (robots des journaux CT) = une ligne d'information au lieu d'une trace
  d'erreur (constat de l'étape 664).
- R2c : question « Accès par Internet » NON cochée dans l'assistant (menu 2.1), l'express en mode texte et la page
  d'installation (case) ; guide partie 5.5 (demande, code, réponse, données gardées, purge), notice de station.toml
  (`enabled`, `contact`), dépanneur, en 5 langues.
- RESTE : boîte d'envoi (utilisateur), essai réel de bout en bout (station de passage ou nouvelle station), page
  d'administration avec un vrai bouton (lot R3).

## 22. Lot R3 fait : console d'administration (étape 667, VPS seulement)

### 22.1 Accès

- Service `orx-acces-web` (dépôt privé `openRemoteTRX-vps`, `service/orx_acces_web.py`, bibliothèque standard
  seule) en 127.0.0.1:8120, compte `orx-acces` (comme le relais, il écrit dans le registre), derrière Caddy.
- Trois verrous : adresse cachée tirée au hasard (`/acces-<16 chiffres hexadécimaux>/`), identifiant et mot de passe
  de Caddy (bcrypt), puis code à usage unique (TOTP, RFC 6238, 30 s, ±1 pas, un code jamais accepté deux fois,
  5 codes faux = 15 min de blocage). Secrets tirés sur le VPS au premier déploiement, lus par l'administrateur en
  `sudo` seulement, jamais dans un dépôt ni dans une conversation ; QR code du secret dans le terminal
  (`sudo orx-acces-admin totp | qrencode -t ANSIUTF8`).
- Session par témoin signé (8 h, `Secure`, `HttpOnly`, `SameSite=Strict`, limité à l'adresse cachée, perdue au
  redémarrage du service) ; jeton dans chaque formulaire et en-tête `Origin` vérifié ; pages fabriquées sur le
  serveur, AUCUN script (politique de sécurité `default-src 'none'`) ; aucun journal d'accès dans le service.

### 22.2 Pages

- Tableau de bord : stations par état (inscrites, connectées avec leurs clients, demandes en attente, suspendues,
  refusées), débit relayé, nouveaux certificats sur 7 jours face au quota (45 au relais, 50 chez Let's Encrypt),
  certificats à moins de 20 jours, clients refusés sur 10 minutes et refus par motif, courriels sur 24 h, charge,
  mémoire et disque du VPS ; mode d'inscription (`ouvert` / `validation` / `complet`) et plafond modifiables.
- Demandes : formulaire du demandeur (indicatif, locator, poste, adresse vérifiée, langue, version, commentaire),
  bouton « Valider », « Refuser » avec motif obligatoire (montré au demandeur, courriel dans sa langue).
- Stations : liste triée (création, vue, indicatif, état, certificat, version) et filtrée (état, texte, connectées,
  soutien), 100 par page ; fiche d'une station : session en cours (clients, octets, débit), certificat, actions
  (valider, refuser, suspendre, réactiver, supprimer avec case de confirmation, note libre, soutien).
- Mêmes actions que `orx-acces-admin` (une seule fonction pour les deux) ; le relais les applique en 10 s au plus.
- Jamais montrés : adresses IP (le relais n'en garde aucune), mots de passe, contenu du trafic.

### 22.3 État en direct et alertes

- Le relais écrit toutes les 10 s `/var/lib/orx-acces/vivant.json` : sessions (depuis, clients en cours et depuis
  la connexion, octets dans chaque sens, débit), connexions en attente de décision, refus par motif (depuis le
  démarrage et sur 10 minutes), certificats signés / en échec / refusés pour quota. Chiffres et identifiants
  seulement.
- Alertes ntfy par `orx-veille` (chaque minute, une alerte au passage en défaut, une au retour) :
  `orx-acces-admin veille` : relais figé (état en direct vieux de 60 s), plafond à 90 %, 35 nouveaux certificats en
  7 jours (demander la hausse de limite à Let's Encrypt, § 14.2), certificat à moins de 20 jours d'une station vue
  dans les 2 jours (renouvellement en échec), demandes en attente, 300 clients refusés en 10 minutes (balayage),
  160 courriels en 24 h ; service `orx-acces-web` surveillé comme les autres, et sur la page d'état du VPS.
- Tests : 14 nouveaux (`test_orx_acces_web.py` : vecteurs de la RFC 6238, rejeu, blocage, témoin falsifié ou
  expiré, jeton et origine, valider / refuser / supprimer, échappement, filtres et tri, veille, état en direct) ;
  42 avec ceux du relais, sur la tour radio.
- Déployé le 2027-01-01 (`deployer.sh --acces` puis `--stats`) : 401 sans identifiant, page du code avec ;
  minix-bzh reconnectée.

### 22.4 Restent (hors R3 ou plus tard)

- Message d'information affiché aux stations (§ 11) : demande un champ du protocole et l'affichage par la station
  (menu 4.7, page) : avec le lot R4 ou sur demande.
- Débit TURN par station et quotas TURN réglables depuis la console : coturn ne les donne pas sans base externe ;
  quotas fixés dans `turnserver.conf` en attendant.
- Plusieurs relais dans la même console : lot R6.

## 23. Lot R4 fait : QR code et clé de la station épinglée (étape 668, station 0.515.0, application 0.152.0)

### 23.1 Pourquoi épingler la clé

Le certificat `<id>.acces.rf-diy.com` vient de Let's Encrypt, commandé par le relais pour la station (§ 7). Celui
qui tient la zone DNS (rf-diy.com) pourrait donc en commander un AUTRE pour le même nom, et se placer au milieu.
L'application vérifie en plus la CLÉ PUBLIQUE TLS de la station, qu'elle a reçue hors du relais (QR code lu sur
l'écran de la station) : le VPS ne peut pas se faire passer pour la station (règle centrale § 3), même s'il le
voulait. La clé (`tls.key`, EC P-256) ne change pas aux renouvellements : le QR code reste valable.

### 23.2 Station (0.515.0)

- Menu 4.7, choix 6 « QR code pour l'application » (station inscrite, certificat reçu) : compte d'OPÉRATEUR à
  choisir (les visiteurs sont refusés par le tunnel), QR code `openremotetrx://pair?v=1&n=<machine> (Internet)&
  u=https://<id>.acces.rf-diy.com:443&id=<compte>&pk=<empreinte>`, empreinte affichée en deux lignes pour la comparer.
  Jamais de mot de passe.
- `pk` = SHA-256 du SubjectPublicKeyInfo DER de la clé TLS (`docs/protocole.md` § 12, exemple partagé
  `tests/protocol/pairing.json`) ; jamais avec `fp`. La passerelle l'écrit dans `remote_access/etat.json`
  (`empreinte_cle`) : la console ne lit pas la clé, réservée à la passerelle ; adresse et empreinte relues par la
  console avant d'en faire un QR code.
- Message d'information du service (`avis`, `docs/protocole-acces.md` § 5) : gardé dans `etat.json` (`avis`),
  montré au menu 4.7 (« Message du service : … »), caractères de commande ôtés, vide = retiré.

### 23.3 Application (0.152.0)

- `pk` lu par le QR code (caméra ou image) ; compte `keyPin`. Connexion : vérification normale d'Android (autorité,
  dates, NOM d'hôte) PUIS clé du certificat = `keyPin` ; sinon refus `keypin` (« Clé de la station DIFFÉRENTE… ;
  rescanne le QR code du menu 4.7 »), jamais d'offre envoyée. Une adresse changée à la main fait oublier la clé ;
  une empreinte de certificat saisie (`fp`) a la priorité (réseau local).
- Android Auto : même connexion que l'écran du téléphone (`RigService`), donc même épinglage, sans VPN.
- Textes en 5 langues ; tests `PairingTest` (exemples partagés, `pk` et `fp` ensemble refusés).

### 23.4 Page web

Un navigateur ne sait pas épingler une clé : par l'accès par Internet, la page s'appuie sur le certificat reconnu
seul. Dit dans `docs/protocole.md` § 12 et la parité page / application.

### 23.5 VPS

- Message d'information réglé dans la console d'administration (tableau de bord, « Message aux stations ») ou par
  `orx-acces-admin message "texte"` (500 caractères, vide = retiré) ; envoyé à l'ouverture de chaque session, et à
  toutes les stations reliées (inscrites ou en attente) 10 s au plus après un changement. Test du relais.

### 23.6 Restent

- Essais réels : QR code du menu 4.7 lu par le S25 (0.152.0), connexion en 4G, Android Auto en 4G ; clé différente
  (station réinscrite) refusée par l'application.
- Débit TURN par station (§ 22.4), plusieurs relais (R6), surveillance Certificate Transparency par la station (R5).

## 24. Message du service dans la page et l'application (étape 669, station 0.516.0, application 0.153.0)

Demande de l'utilisateur du 2027-01-01, après l'essai de l'étape 668 (message reçu par la station, montré au seul
menu 4.7).

- Passerelle : le client du tunnel prévient la passerelle à chaque changement du message `avis` (§ 23) ; celle-ci
  l'envoie aux OPÉRATEURS connectés (message `service_notice`) et le met dans `hello.service_notice`. Un visiteur ne
  reçoit rien (il ne passe jamais par le relais). Un client qui se connecte par la box ou un VPN le voit aussi : le
  message parle du service, pas du chemin.
- Texte BRUT venu du VPS, donc non sûr : 500 caractères au plus, caractères de commande ôtés (station, page et
  application, même règle), affiché en texte, jamais en HTML ni en lien, toujours précédé de « Message du service
  d'accès par Internet (rf-diy.com) » pour qu'il ne passe pas pour un texte de la station.
- Page : bandeau neutre sous la fréquence, fermé d'un toucher ; revient si le texte change ; caché sans liaison.
- Application : même bandeau (téléphone et tablette), fermé d'un toucher. Android Auto : rien.
- Un rappel qui échoue n'arrête ni le tunnel ni le hello (tests `tests/test_service_notice.py`).

## 25. Lot R5 : surveillance Certificate Transparency par la station (étape 670, station 0.517.0)

Demande de l'utilisateur du 2027-01-01 (« on continue sur R5 ») ; principe décidé au § 3 et au § 12.

### 25.1 Source

Cert Spotter de SSLMate (`https://api.certspotter.com/v1/issuances`), sans compte : 100 requêtes par heure et par
adresse (en-tête `X-Ratelimit-Limit` relevé le 2027-01-01), largement assez pour une requête par jour. Paramètres
`domain=<id>.acces.rf-diy.com`, `match_wildcards=true` (un joker `*.acces.rf-diy.com` intercepterait aussi),
`expand=dns_names`, pages suivies par `after`. Seuls les certificats non expirés sont rendus. Champ comparé :
`pubkey_sha256`, SHA-256 de la SubjectPublicKeyInfo DER : c'est l'empreinte `pk` du QR code (§ 23). Aucun certificat
générique légitime n'existe sur le VPS (le bouchon de R0b avait un certificat à son nom) : un joker est suspect.
Ce qui part : le nom de la station (déjà public dans les journaux) et l'adresse IP de la station. Le VPS n'y est pour
rien : la vérification ne doit pas dépendre de lui.

### 25.2 Clés de la station

`remote_access/ct.json` garde les empreintes des clés dont la station a demandé un certificat (retenue avant chaque
CSR) et la clé actuelle. Une clé acceptée par l'opérateur (choix 7) s'y ajoute.

### 25.3 Certificat étranger

- ORT-4611 (critique, alerte ntfy par défaut, priorité 5), avec le nombre, l'empreinte tronquée et la date.
- Tunnel de contrôle fermé net, recopies des clients relayés coupées (leur WebRTC tombe ; sans battements, la
  passerelle remet le poste en réception, comme toute coupure).
- État `bloque_ct` gardé dans `ct.json` : un redémarrage ne rouvre rien (fail-safe).
- Menu 4.7 : alerte, empreintes et dates, conseil (prévenir l'administrateur ; réseau local, box ou VPN restent
  possibles), choix 7 « J'ai vérifié, rouvrir l'accès » seulement pour une ancienne clé de CETTE station. La console
  dépose `remote_access-ct-accepte` ; la passerelle accepte les clés signalées et rouvre.
- La désinscription reste possible pendant le blocage.

### 25.4 Service injoignable

Réponse illisible, limite de requêtes, service en panne, certificat de ce nom sans empreinte lisible : vérification
RATÉE, rien n'est fermé (ce serait une panne du service qui couperait toutes les stations), nouvel essai dans l'heure,
ORT-4612 (avertissement, sans ntfy par défaut) une fois après 3 jours sans vérification réussie.

### 25.5 Réglage et restes

`[remote_access] ct_watch = true` par défaut (expert) ; false : aucune requête. Restent : essais réels de R5 (Wi-Fi
fermé, coupure du VPS pendant une émission sur charge fictive), plusieurs relais (R6).

## 26. Journaux Certificate Transparency vérifiés par le VPS (étape 671, VPS seulement)

Question de l'utilisateur du 2027-01-01 (« Voit-on un message d'erreur … en cas de problème sur les certificats sur
cette console ») ; réponse « Oui, ajoute les deux, la vérification par le VPS d'abord ». Dépôt privé du VPS :
`orx-acces-ct.timer` chaque jour lit tous les certificats non expirés de `acces.rf-diy.com` et de ses sous-noms
(Cert Spotter) et les compare aux clés que le relais a signées (table `cles_signees`, remplie à chaque certificat) et
à la clé du certificat des services. Première lecture : tout est tenu pour connu (VPS sain au déploiement). Tout autre
certificat : alerte `acces-ct` d'orx-veille et bloc rouge du tableau de bord de la console, avec « Vérifié :
accepter » (confirmation exigée) ; 3 jours sans vérification réussie : `acces-ct-vieux`. À la main :
`orx-acces-admin ct`, `ct accepter <empreinte>`.

## 27. La station prévient le relais avant de fermer (étape 672, station 0.518.0)

Seconde partie de la même réponse. Certificat étranger trouvé par la station (§ 25.3) : juste avant de fermer, elle
envoie `{"t":"alerte_ct","nombre":n,"empreintes":[…],"debut":"…"}` sur sa session de contrôle (`docs/protocole-acces.md`
§ 5 ; 5 s au plus ; rien si la session n'est pas ouverte ; un envoi raté ne change rien au blocage). Le relais garde
l'alerte de la station (colonne `ct_alerte`, empreintes vérifiées, 5 au plus), la journalise, la montre en rouge au
tableau de bord et sur la fiche de la station, en comparant chaque clé à celles qu'il a signées (« signée par le
relais » = clé d'un ancien certificat légitime ; « inconnue du relais » = à vérifier). Contrôle `acces-ct-station`
d'orx-veille ; « Alerte lue » (console) ou `orx-acces-admin ct_lue <id>` retire l'alerte, sans rien rouvrir : seul
l'opérateur de la station rouvre son accès (menu 4.7, choix 7).

