# Dépanneur interactif : cahier des charges (v1)

Demande de l'utilisateur du 2026-12-02 : « les utilisateurs sont un peu perdus en cas de dysfonctionnement ; peut-on
proposer un guide interactif pour le WordPress avec une arborescence de diagnostic ? » Étape 468, D0 : ce cahier,
l'arbre de la branche « Connexion » et le contrat JSON. Aucun code.

Maquette cliquable de la branche Connexion (privée) : https://claude.ai/artifact/1pZQ1MzQBRiE9Zy2p13UDu

## 1. But

Un opérateur en panne part de **ce qu'il constate** (« l'application dit que la station est injoignable »), répond à
une question à la fois et arrive à une **conduite à tenir** : cause probable, quoi faire, numéro de menu exact, lien vers
le guide et vers la page du code ORT. S'il reste bloqué, une sortie commune le mène au diagnostic, au rapport, à
l'analyseur, à l'écran partagé, puis à Discord ou à un ticket.

Le dépanneur ne remplace ni le guide (partie 8 « Dépannage ») ni les pages des codes ORT : il **y mène**.

## 2. Décisions (2026-12-02)

| Sujet | Décision |
|---|---|
| Forme | Page **statique** publiée sur GitHub Pages (`docs/site/depanneur/`), affichée dans WordPress par un bloc iframe (`docs/wordpress/depanneur-iframe.html`), comme les codes d'erreur et la notice de station.toml. Pas d'extension WordPress native. |
| Langues | Français, puis EN / DE (vouvoyé) / ES depuis le lot D2 (étape 572) : mêmes nœuds, textes seulement. |
| Retour « ça a résolu ? » | **Non** : il faudrait un serveur et une donnée collectée. Renvoi vers Discord à la place. |
| Première branche | **Connexion** (constat de l'utilisateur : PC de la station souvent en Wi-Fi, adresse non fixe). |
| Analyseur des rapports | Il lit **le même arbre** (contrat JSON, § 6) et répond lui-même aux questions dont la réponse est dans le rapport. L'arbre vit dans CE dépôt (testé contre les menus et les codes ORT) ; l'analyseur, dépôt privé `openRemoteTRX-analyseur`, ne fait que le lire. |

## 3. Principes

- **Aucune donnée envoyée** : page statique, aucun compteur de visites, aucun formulaire. Le parcours reste dans le
  navigateur.
- **Une question = une chose que l'opérateur peut vérifier seul**, en disant OÙ regarder (« en-tête d'openRemoteTRX
  Console », « menu 1.3, carte Ordinateur, ligne Démarrage et veille »). Jamais « vérifie ta configuration réseau ».
- **Réponses en boutons**, toujours une réponse « Je ne sais pas » quand elle a un sens (elle mène au cas le plus
  probable ou à la manière de savoir).
- **Pas de recopie** : une conclusion cite les textes qui existent déjà (marches à suivre `host.fix.*` du tableau de
  bord, pages des codes ORT, parties du guide) au lieu de les réécrire. Un texte corrigé à un endroit l'est partout.
- **Mots de l'opérateur** : ceux que l'application et la page affichent réellement (« La station est injoignable
  (réseau, VPN ou adresse incorrecte) »), relevés dans les catalogues de textes.
- **Contenu public** : jamais d'adresse IP (sauf `localhost`), de nom de machine ni de clé (même règle que le guide).
- **Sécurité d'émission** : aucune conclusion ne propose de contourner une sécurité (TOT, bandes, verrou, mise en
  sécurité) ; « mise en sécurité » mène au menu 1.4 APRÈS avoir lu la cause.

## 4. Ce que voit l'utilisateur

1. **Accueil** : « Que se passe-t-il ? » avec les portes d'entrée (§ 7), plus un champ « J'ai un code ORT-NNNN » qui
   mène à la conclusion liée à ce code, ou à sa page publique si l'arbre ne le connaît pas.
2. **Une question à la fois** : titre, « où regarder » (texte court, image facultative), boutons.
3. **Fil d'Ariane** des réponses données, chacune cliquable pour revenir à cette question. Bouton « Recommencer ».
4. **Conclusion** : cause probable, étapes numérotées, menus cités (« openRemoteTRX Console, menu 4.5 »), liens vers le
   guide et les codes ORT, puis « Ça ne marche toujours pas ? » (sortie commune, § 4.1).
5. **Lien partageable** à chaque étape : `…/depanneur/#n=<id du nœud>` ; avec le parcours :
   `#n=<id>&p=<id1>.<id2>…`. Un aidant sur Discord écrit « va là » au lieu de tout réexpliquer.
6. **Imprimable** : une conclusion s'imprime proprement (sans boutons).
7. Thème sombre et largeur téléphone, comme les autres pages publiques ; hauteur envoyée au bloc iframe
   (`postMessage`, `allow-same-origin` dans le `sandbox` : piège de l'étape 391).

### 4.1 Sortie commune « Ça ne marche toujours pas ? »

Dans cet ordre, chaque ligne avec son menu :
1. Diagnostic complet : menu **6.1** (sur l'ordinateur de la station).
2. Rapport de dépannage : menu **6.3**, puis le déposer dans l'analyseur (menu **6.6**, ou la page de l'analyseur sur
   rf-diy.com) : « il répondra à une partie des questions à ta place ».
3. Être aidé en direct : écran partagé, menu **6.7** (« Je suis AIDÉ »), ou monitoring entre stations, menu **6.5**.
4. Discord openRemoteTRX (lien), puis ticket GitHub (formulaire en français) en joignant le rapport.

Quand la station elle-même est injoignable de partout, les menus se font **sur l'ordinateur de la station** (clavier et
écran, ou SSH) : la conclusion le dit.

## 5. Modèle de l'arbre (source)

Source : `docs/depanneur/arbre.fr.toml` (puis `arbre.en.toml`… au lot D2, mêmes nœuds). Trois sortes de nœuds.

```toml
format = 1

[[entree]]                      # portes d'entrée de l'accueil, dans l'ordre
id = "connexion"
titre = "Je n'arrive pas à me connecter"
vers = "cx-quoi"

[[noeud]]
id = "cx-bind"                  # identifiant STABLE (liens partagés, analyseur) : jamais renommé ni réutilisé
type = "question"
titre = "Le tableau de bord signale-t-il une adresse absente ?"
ou = "openRemoteTRX Console, menu 1.3, carte « Ordinateur », ligne « Démarrage et veille »."
image = ""                      # facultatif, dans docs/depanneur/images/
  [[noeud.reponse]]
  texte = "Oui : « adresse … absente de l'ordinateur »"
  vers = "c-bind"
  [[noeud.reponse]]
  texte = "Non"
  vers = "cx-adresse"
  [[noeud.indice]]              # pour l'analyseur (§ 6.2) : d'où lire la réponse dans un rapport
  source = "constat"
  id = "bind_missing"
  present = "c-bind"            # réponse si le constat est présent
  absent = "cx-adresse"

[[noeud]]
id = "c-bind"
type = "conclusion"
titre = "La station écoute sur une adresse que l'ordinateur n'a plus"
cause = "La box a donné une autre adresse à l'ordinateur ; la passerelle attend toujours l'ancienne."
faire = [
  "openRemoteTRX Console, menu 4.5 : choisir « toutes les adresses » ou la nouvelle adresse.",
  "Puis réserver l'adresse dans la box (voir « Adresse non fixe »).",
]
textes_station = ["host.fix.bind_missing"]   # marches à suivre existantes, citées telles quelles
menus = ["4.5"]
codes = []                      # codes ORT liés (le champ « J'ai un code » y mène)
guide = ["04-utilisation-sur-le-lan.md#41-une-adresse-fixe-pour-la-station"]
voir_aussi = ["c-ip-changee"]   # autres conclusions proches

[[noeud]]
id = "x-renvoi"
type = "renvoi"                 # saut vers une autre branche (ex. « coupures » -> « VPN partagé »)
vers = "v-partage"
```

Règles vérifiées par les tests (lot D1) :
- chaque `vers` existe ; aucune question sans réponse ; aucun nœud injoignable depuis une entrée ; aucune boucle sans
  issue (un parcours finit toujours sur une conclusion) ;
- chaque numéro de menu cité (champ `menus` ET texte libre « menu N.M ») existe dans `MENU_THEMES`
  (comme `test_every_menu_number_quoted_to_the_operator_exists`) ;
- chaque code ORT cité existe dans le catalogue et n'est pas `deprecated` ;
- chaque clé de `textes_station` existe dans les catalogues de la station ;
- chaque lien du guide mène à un fichier et à un titre qui existent ;
- aucune adresse IP ni « @ » (règle du guide) ;
- les identifiants de nœuds publiés ne disparaissent jamais (liste `docs/depanneur/ids.txt`, comme les codes ORT : un
  nœud abandonné reste en `renvoi` vers son remplaçant, pour ne pas casser un lien déjà partagé).

## 6. Contrat JSON (publié, lu par la page et l'analyseur)

### 6.1 Fichier publié (tel que fabriqué au D1)

`https://bob56fr.github.io/openRemoteTRX/depanneur/arbre.fr.json` (puis `.en`, `.de`, `.es` au D2), fabriqué par
`scripts/build_depanneur.py` depuis `docs/depanneur/arbre.fr.toml`, textes de la station (`textes_station`) et titres
du guide **résolus** :

```json
{
  "format": 1, "langue": "fr", "titre": "…", "intro": "…", "depart": "accueil",
  "codes": {"ORT-8008": "c-secu"},
  "erreurs": "https://bob56fr.github.io/openRemoteTRX/erreurs/",
  "sortie": [{"titre": "Diagnostic complet", "texte": "menu 6.1, …"}],
  "noeuds": {
    "cx-bind": {"type": "question", "titre": "…", "ou": "…",
                "reponses": [{"texte": "…", "vers": "c-bind"}],
                "indices": [{"source": "constat", "id": "bind_missing", "present": "c-bind", "absent": "cx-adresse"}]},
    "c-bind": {"type": "conclusion", "titre": "…", "cause": "…", "faire": ["…"], "securite": false,
               "textes_station": [{"cle": "host.fix.bind_missing", "texte": "…{address}…"}],
               "menus": ["4.5"], "codes": [{"code": "ORT-…", "lien": "https://…"}],
               "guide": [{"id": "p-04-41-…", "titre": "4.1 Une adresse fixe pour la station", "lien": "https://…"}],
               "voir_aussi": ["c-ip-changee"]},
    "x-ancien": {"type": "renvoi", "vers": "c-bind"}
  }
}
```

- **Ce format est figé** comme celui du rapport : une évolution AJOUTE des champs ; un changement incompatible augmente
  `format`. L'analyseur ignore ce qu'il ne connaît pas.
- Les portes d'entrée sont les réponses du nœud `depart` (pas de liste `entrees` à part).
- Une variable d'un texte de la station (`{address}`, `{iface}`, `{minutes}`) reste entre accolades dans le JSON ;
  l'analyseur la remplit avec la valeur du rapport, la page l'écrit « (adresse de ta station) ».
- **Pas de numéro de version ni de date** dans le fichier, **pas de copie par version** (décision du D1) : le fichier ne
  change qu'avec l'arbre ou ce qu'il cite, et un changement de version de la station n'oblige pas à le refabriquer.
  Les identifiants de nœuds sont stables (`docs/depanneur/ids.txt`), ce qui suffit à l'analyseur.

### 6.2 Indices pour l'analyseur

Chaque question peut porter des `indices` : d'où lire sa réponse dans un rapport. Sources prévues :

| `source` | Lu dans | Exemple |
|---|---|---|
| `constat` | **`constats.json`** du rapport (FAIT, lot D4, station 0.438.0 ; format dans `docs/rapport-format.md`) : identifiants des constats de `hostcheck` (`dhcp`, `wifi_powersave`, `bind_missing`, `public_network`, `sleep_possible`, `greeter_suspend`, `not_at_boot`, `no_autologon`…) | adresse absente -> `c-bind` |
| `toml` | `station.toml` du rapport (déjà présent) : chemin d'un champ et valeur comparée | `network.gateway_bind` = `127.0.0.1` -> « écoute sur la machine seule » |
| `systeme` | système de la station (`systeme.txt`, ou `constats.json` au lot D4) | Windows -> question du réseau « Public » |
| `fichier` | présence d'un fichier du rapport | `reseau/donnees.json` absent = sonde réseau jamais lancée |

Aujourd'hui les constats ne sont dans le rapport qu'en **texte traduit** (`diagnostic.txt`, rubrique « Démarrage et
veille ») : illisible de façon sûre par une machine. D'où le lot D4 : `constats.json` (format figé, écrit dans
`docs/rapport-format.md`), seule modification de la station prévue par ce cahier.

L'analyseur montre : « D'après ton rapport : PC en Wi-Fi, adresse donnée par la box » puis ouvre le parcours au bon
nœud, en laissant l'opérateur corriger une réponse. Une question sans indice reste posée.

## 7. Portes d'entrée (toutes branches)

Dans l'ordre de l'accueil ; seule **Connexion** est écrite au D0, les autres aux lots D1 et suivants, d'après les
pannes réellement rencontrées (historique, pièges, Discord).

1. **Je n'arrive pas à me connecter** (page, application, console web) — D0.
2. Je suis connecté mais je n'entends rien.
3. L'émission est refusée ou coupée (textes de refus `refus.*` / `coupure.*` des clients).
4. Le poste ne répond pas (CAT, poste éteint, câble).
5. J'ai reçu une alerte ou un code ORT (raccourci du champ de code).
6. L'installation ou la mise à jour échoue.
7. Spectre, waterfall ou SDR.
8. C'est lent, ou ça coupe (se raccroche à la branche Connexion pour la partie réseau).

## 8. Branche « Connexion » (D0)

`ou` = où regarder ; ➜ = mène à. Les conclusions (préfixe `c-`) sont au § 8.2.

### 8.1 Questions

**cx-quoi** — Que se passe-t-il quand tu te connectes ?
- « La station est injoignable » / la page ne s'ouvre pas du tout ➜ cx-ou
- Le navigateur avertit (« connexion non privée ») ou l'application affiche « TLS : … » ➜ k-installe
- « Identifiant ou mot de passe refusé » ➜ m-quoi
- Une page « Station mise en sécurité » ou « Console Web désactivée » s'affiche ➜ s-quelle
- Ça se connecte, puis ça coupe souvent ➜ w-wifi
- Je suis visiteur : « écoute refusée », « l'opérateur n'est pas connecté » ➜ c-visiteur

**cx-ou** — Où es-tu en ce moment ?
- À la maison, sur le même réseau que la station ➜ cx-allume
- Dehors (4G / 5G, autre Wi-Fi) ➜ v-vpn

**cx-allume** — L'ordinateur de la station est-il allumé, et pas en veille ?
ou : écran, voyants, ventilateur ; une station en veille ne répond plus et ne se réveille pas seule.
- Oui, allumé ➜ cx-entete
- Éteint ou en veille ➜ c-veille
- Je ne peux pas le voir ➜ c-veille
indices : constats `sleep_possible`, `sleep_after`, `gnome_autosuspend`, `greeter_suspend`, `lid_suspend` présents ➜
c-veille.

**cx-entete** — Sur l'ordinateur de la station, ouvre openRemoteTRX Console. Que dit l'en-tête ?
ou : raccourci « openRemoteTRX » (Windows) ou « openRemoteTRX Console » (Debian), ou `trx-console` dans un terminal.
- « Station arrêtée » ➜ c-arretee
- « Mise en sécurité » (cadre rouge) ➜ c-secu
- « Station en marche » ➜ cx-bind
indices : constats `not_at_boot`, `no_autologon` présents ➜ c-arretee (cause probable après un redémarrage).

**cx-bind** — Le tableau de bord signale-t-il une adresse absente ?
ou : menu 1.3, carte « Ordinateur », ligne « Démarrage et veille » (ou diagnostic, menu 6.1).
- Oui : « adresse … de la station absente de l'ordinateur » ➜ c-bind
- Non ➜ cx-adresse
indices : constat `bind_missing` ➜ c-bind / sinon cx-adresse.

**cx-adresse** — L'adresse « Application Web : https://… » de l'en-tête est-elle exactement celle que tu utilises ?
ou : en-tête de la console ; dans l'application : écran de connexion, champ « Adresse » de la station choisie.
- Oui, identique ➜ cx-windows
- Non, elle a changé ➜ c-ip-changee
- Je ne sais pas où voir celle que j'utilise ➜ c-ip-changee

**cx-windows** — L'ordinateur de la station est-il sous Windows ?
- Oui ➜ cx-public
- Non (Debian, Raspberry Pi) ➜ cx-localhost
indices : système de la station.

**cx-public** — La ligne « Démarrage et veille » dit-elle « réseau Windows « Public » » ?
ou : menu 1.3, carte « Ordinateur ».
- Oui ➜ c-public
- Non ➜ cx-localhost
indices : constat `public_network`.

**cx-localhost** — Sur l'ordinateur de la station lui-même, la page https://localhost:8443 s'ouvre-t-elle ?
ou : navigateur de l'ordinateur de la station (un avertissement de sécurité est normal ici : continuer).
- Oui ➜ cx-ecoute
- Non ➜ c-passerelle

**cx-ecoute** — Dans le menu 4.5 (accès réseau), sur quelle adresse la station écoute-t-elle ?
ou : menu 4.5, première ligne ; la console ne change rien tant que tu ne choisis pas.
- « Machine seule » / localhost ➜ c-ecoute-locale
- Toutes les adresses, ou l'adresse de la station ➜ c-reseau-local
indices : `toml` `network.gateway_bind` commence par `127.` ➜ c-ecoute-locale.

**v-vpn** — As-tu un VPN (WireGuard ou autre) qui relie ton téléphone ou ton PC à la maison ?
- Non ➜ c-pas-de-vpn
- Oui ➜ v-maison
- Je ne sais pas ➜ c-pas-de-vpn

**v-maison** — À la maison, sur le Wi-Fi, la connexion marche-t-elle ?
- Non plus ➜ cx-allume (le problème n'est pas le VPN : on reprend le parcours « maison »)
- Oui, seulement dehors ça ne marche pas ➜ v-actif

**v-actif** — Le VPN est-il activé sur cet appareil, et indique-t-il une « poignée de main » récente ?
ou : application WireGuard : interrupteur, « Dernière poignée de main » de moins de 2 min.
- Non, ou poignée de main ancienne ➜ c-vpn-tunnel
- Oui ➜ v-partage

**v-partage** — Ce profil VPN sert-il aussi à un autre appareil (PC, tablette) en même temps ?
- Oui, ou je ne sais pas ➜ c-vpn-partage
- Non, un profil par appareil ➜ c-vpn-adresse

**k-installe** — As-tu installé l'autorité de la station sur cet appareil ?
ou : guide, partie 4.2 « Installer l'autorité de la station (une fois par appareil) ».
- Non ➜ c-cert-installer
- Oui ➜ k-change

**k-change** — L'adresse de la station a-t-elle changé, ou le certificat a-t-il été refait (menu 4.4) depuis ?
- Oui ➜ c-cert-refait
- Non / je ne sais pas ➜ k-appli

**k-appli** — Le message vient-il de l'application Android (« TLS : … ») ?
- Oui ➜ c-empreinte
- Non, du navigateur ➜ c-cert-installer

**m-quoi** — Où le mot de passe est-il refusé ?
- Page web ou application ➜ m-essais
- Console web (port 8444) ➜ c-console-compte

**m-essais** — As-tu fait plusieurs essais ratés de suite ?
- Oui ➜ c-attendre
- Non ➜ c-compte

**s-quelle** — Quelle page s'affiche ?
- « Station mise en sécurité » ➜ c-secu
- « Console Web désactivée » ➜ c-console-off

**w-wifi** — L'ordinateur de la station est-il relié à la box en Wi-Fi (et non par un câble) ?
- Oui ➜ c-wifi
- Non, câble ➜ w-ou
- Je ne sais pas ➜ c-wifi
indices : constat `wifi_powersave` présent, ou interface Wi-Fi active dans `reseau.txt` ➜ c-wifi.

**w-ou** — Ça coupe aussi à la maison, ou seulement dehors ?
- Aussi à la maison ➜ c-coupures-lan
- Seulement dehors (4G, VPN) ➜ v-partage

### 8.2 Conclusions

| id | Titre | Ce qu'on fait (résumé) | Menus, textes cités |
|---|---|---|---|
| c-veille | L'ordinateur de la station dort ou est éteint | Le rallumer ; couper la veille (marche à suivre selon le constat) ; de loin : réveil par l'application (« Réveiller… », Wake-on-LAN) si une preuve de réveil existe, sinon quelqu'un sur place | 8.6 ; `host.fix.sleep_possible`, `sleep_after`, `gnome_autosuspend`, `greeter_suspend`, `lid_suspend` |
| c-arretee | La station est arrêtée | Menu 1.1 ; si elle ne démarre pas : journal 6.2, diagnostic 6.1 ; après un redémarrage : démarrage automatique | 1.1, 6.2, 6.1 ; `host.fix.not_at_boot`, `no_autologon` |
| c-secu | Station mise en sécurité | LIRE la cause (cadre rouge, alerte ORT-8008 au téléphone, page du code) ; corriger ; puis menu 1.4 | 1.4 ; ORT-8008 |
| c-bind | La station écoute sur une adresse que l'ordinateur n'a plus | Menu 4.5 : toutes les adresses ou la nouvelle ; puis réserver l'adresse dans la box | 4.5 ; `host.fix.bind_missing` |
| c-ip-changee | L'adresse de la station a changé (adresse non fixe) | 1) Réserver l'adresse dans la box (bail statique) ; 2) nouvelle adresse dans le champ « Adresse » de l'application, ou QR code du menu 4.1 scanné de nouveau ; 3) certificat refait pour cette adresse si le navigateur avertit | 4.1, 4.4 ; `host.fix.dhcp` ; guide 4.1 |
| c-public | Réseau Windows « Public » : le pare-feu bloque | Profil réseau en « Privé » | `host.fix.public_network` |
| c-ecoute-locale | La station n'écoute que sur elle-même | Menu 4.5 : écouter sur le réseau (HTTPS exigé) | 4.5, 4.4 |
| c-reseau-local | La station répond, mais pas sur ton réseau | Appareil sur le Wi-Fi « invités » ou isolé de la box, répéteur, autre box ; vérifier l'adresse tapée ; essayer depuis un autre appareil | 6.4 |
| c-passerelle | La passerelle ne répond pas même sur la station | Journal 6.2 (derniers codes ORT), redémarrer la station (1.2 puis 1.1), diagnostic 6.1, rapport 6.3 | 6.2, 1.2, 1.1, 6.1, 6.3 |
| c-pas-de-vpn | Pas de chemin entre toi et la maison | Accès distant : VPN conseillé (guide partie 5, docs/acces-distant.md) ; un profil par appareil | guide 5 |
| c-vpn-tunnel | Le VPN n'est pas établi | Activer ; poignée de main ; box : port WireGuard ouvert ; adresse publique de la maison changée (DNS dynamique) | guide 5 |
| c-vpn-partage | Un même profil VPN sur deux appareils | Un profil par appareil (deux appareils sur un même profil se volent le tunnel : pertes, connexion jamais ouverte) | guide 5 ; 6.4 (« profil VPN partagé ? ») |
| c-vpn-adresse | Le VPN marche mais la station ne répond pas par lui | Adresses autorisées du profil (réseau de la maison inclus) ; adresse utilisée = celle du réseau local ; menu 4.5 (écoute) | 4.5 |
| c-cert-installer | Le certificat de la station n'est pas reconnu | Installer l'autorité de la station (guide 4.2) ; Windows : magasin « Autorités de certification racines de confiance », PAS « Personnel » | 4.4 ; guide 4.2 |
| c-cert-refait | Certificat à refaire pour la nouvelle adresse | Menu 4.4 ; réinstaller l'autorité si elle a changé ; nouvel appairage de l'application | 4.4, 4.1 |
| c-empreinte | L'application ne reconnaît plus le certificat | Scanner de nouveau le QR code du menu 4.1 (« empreinte du certificat MISE À JOUR ») : le certificat a changé | 4.1 |
| c-console-compte | Console web : compte refusé | Compte opérateur marqué administrateur (menu 4.6) ; 5 échecs = adresse bloquée 15 min | 4.6, 4.3 ; ORT-4023 |
| c-attendre | Trop d'essais | Attendre quelques minutes, puis un seul essai soigné | — |
| c-compte | Identifiant ou mot de passe faux | Un compte par appareil (menu 4.3) ; majuscules indifférentes pour l'identifiant, pas pour le mot de passe ; compte désactivé ? nouveau mot de passe | 4.3 |
| c-console-off | Console web désactivée | Menu 4.6 sur l'ordinateur de la station | 4.6 |
| c-wifi | Ordinateur de la station en Wi-Fi | Câble réseau (conseillé) ; sinon couper l'économie d'énergie du Wi-Fi ; puis réserver l'adresse | `host.fix.wifi_powersave`, `host.fix.dhcp` ; 6.4 |
| c-coupures-lan | Coupures sur le réseau de la maison | Rubrique « Qualité du réseau » / menu 6.4 : quel tronçon coupe (box, Wi-Fi, téléphone) ; câble, box | 6.4 |
| c-visiteur | Écoute des visiteurs refusée | Normal sans opérateur connecté ou écoute fermée : demander à l'opérateur d'ouvrir l'écoute ; textes `acces.*` | 4.2 |

Chaque conclusion se termine par la sortie commune (§ 4.1).

## 8 bis. Branches « Son » et « Émission refusée ou coupée » (D0, 2026-12-02)

Écrites dans la maquette (§ 11), qui fait foi pour leurs textes jusqu'au D1 ; une page d'accueil `accueil` propose les
trois portes. Les réponses reprennent mot pour mot les refus et coupures des clients (`refus.*`, `coupure.*` de
`trxstation/i18n/client.fr.json`).

**Son** (`son-quoi`) : rien du tout ➜ Muet / volume ➜ appareil ➜ sortie choisie de la page ➜ « Carte son du poste
absente » (ORT-3012) ➜ ligne « Niveau reçu » du menu 1.3 ➜ poste lui-même (squelch fermé, poste qui ne reçoit rien,
sortie USB du poste) ; souffle sans station ➜ poste ; trop faible / fort ➜ menu 2.9 ; haché ➜ branche Connexion
(Wi-Fi) ou charge / ports USB (1.3, 2.4) ; voyant FDV ➜ mode FreeDV ; visiteur ➜ silence voulu ; son du SDR ➜ veille
du SDR, rechargement, coupure pendant l'émission. 14 conclusions `c-son-*`.

**Émission** (`tx-quoi`) : message de refus (bandes 3.2 ; poste utilisé sur place 3.4 ; mode données ou micro du
poste ouvert ORT-5119 / ORT-5040, menu 2.11 ; réglage illisible ; poste ou carte son absents ; défaut verrouillé
ORT-5020 / 5042 ; attendre ; poste trop chaud 3.1 ; scan ; autre = champ du code) ; coupure (TOT 3.3 et TOT du poste ;
poste touché pendant l'émission ; signal de vie perdu = réseau ; liaison ou carte son perdues ; mise en sécurité) ;
pas de puissance ou pas entendu (PTT 2.5 / 2.2, puissance 3.3, volume Windows de la carte du poste, niveau USB,
micro) ; bouton absent ou grisé (visiteur, mode conduite, aucune bande, poste éteint). 18 conclusions `c-tx-*`.

Une conclusion peut proposer des « voir aussi » (champ `voir_aussi` du § 5) vers une autre branche.

## 8 ter. Branches « Le poste ne répond pas », « Installation ou mise à jour », « Spectre, waterfall ou SDR » (étape 470)

Écrites directement dans `docs/depanneur/arbre.fr.toml` (nœuds `pm-*`, `in-*`, `sp-*`, `sdr-*` et leurs conclusions `c-pm-*`, `c-in-*`, `c-sp-*`, `c-sdr-*`), qui fait foi ; chaque conclusion cite le code ORT que la station affiche dans ce cas, et le champ « J'ai un code » y mène (table `raccourcis`).

## 8 quater. Écran « Ta station » (étape 471)

Décisions du 2026-12-02 : six groupes (`[[profil]]` de l'arbre : ordinateur, liaison à la box, outils utilisés, d'où l'on se connecte, marque du poste parmi quatre, compte), écran proposé à CHAQUE visite, prérempli avec les choix précédents du navigateur ; aucun panneau d'explication des déductions (jugé brouillon) : seule trace, « d'après ta station » dans le parcours.

- Indice `{ source = "profil", groupe = "…", valeurs = { choix = "nœud" } }` : la question est sautée quand UN SEUL choix coché du groupe y figure ; un groupe gris ne déduit rien.
- Condition `si = { groupe = [valeurs] }` sur une réponse ou une étape : montrée si le groupe est gris ou si un choix correspond.
- JSON en **format 2** : champ `profil`, `si` des réponses, `faire` en objets `{texte, si}` (aucun lecteur du format 1 n'existait).
- Lien partageable : `#n=<nœud>&p=<étapes, ~ = déduite>&s=os:win,cli:and+web`.

### Ouvrir le dépanneur depuis la station avec ses paramètres (lot D3) : FAIT pour la console web (étape 474)

Fait : `trxstation/depanneur_link.py`, lien « Dépanneur » en haut à gauche de la console web ; `cli` non envoyé (la station ne sait pas avec quel outil l'opérateur a un problème). Restent : la console texte, la page de secours, l'application et la page de pilotage.

Proposition d'origine :

Demande de l'utilisateur du 2026-12-02 : un lien depuis la console vers la page WordPress du dépanneur, avec la version, le système et les derniers codes ORT. Proposition : paramètres dans le FRAGMENT (`#v=0.358.0&os=deb&s=…&ort=5256.5884`, jamais `?…`), car le fragment ne part pas vers le serveur du site (ni journaux du serveur, ni statistiques) ; le bloc WordPress le recopie dans l'iframe. Le profil est rempli par la station (`os`, `net` par hostcheck, `rig` par le modèle Hamlib, outils en service) ; les codes ORT récents (24 h, gravité avertissement et plus, 10 au plus) et les constats de hostcheck alimentent les indices `constat` et proposent les conclusions liées. Jamais de texte de journal, d'adresse, de nom de machine ni de numéro de série.

## 8 quinquies. Navigateur et test guidé (étape 472)

- Nœud `type = "navigateur"` : contrôles LOCAUX (`ancien`, `webrtc`, `sortie`), `echecs` vers une conclusion, `vers` sinon ; toujours précédé de « Le problème est-il sur l'appareil où tu lis cette page ? » (l'aide est souvent lue sur un autre appareil).
- Champ `test = { port = 8443 | 8444 }` d'une question : l'opérateur tape l'adresse de sa station (gardée dans son navigateur, jamais dans le lien partagé) et ouvre https://<adresse>:<port>/health dans un onglet ; ses réponses distinguent « répond », « certificat non reconnu », « page de secours », « injoignable ». Aucun test automatique depuis la page publique (autorisation d'accès au réseau local de Chrome, erreur qui ne distingue pas certificat et station injoignable).
- Sortie commune : `si` possible sur une entrée (« Essayer un autre navigateur » seulement pour l'Application Web et la Console Web).
- Adresse WordPress définitive : https://rf-diy.com/assistance-depannage-pour-openremotetrxwan/ (lien de la console au lot D3).

## 9. Lots

| Lot | Contenu |
|---|---|
| **D0** (étape 468) | Ce cahier, branche Connexion, contrat JSON, maquette cliquable. FAIT. |
| **D1** (étape 469, station 0.353.0) | FAIT : `docs/depanneur/arbre.fr.toml` (Connexion, Son, Émission), `scripts/build_depanneur.py`, page et JSON dans `docs/site/depanneur/`, `docs/wordpress/depanneur-iframe.html`, `tests/test_depanneur.py`, tuile « Guides » de la console web, partie 8.1 du guide (4 langues). |
| ~~D1~~ | `docs/depanneur/arbre.fr.toml` (branche Connexion), `scripts/build_depanneur.py`, page `docs/site/depanneur/` (HTML + JS sans dépendance, CSP stricte), JSON publié, bloc `docs/wordpress/depanneur-iframe.html`, tests (§ 5), lien depuis la partie 8 du guide et la tuile « Guides » de la console web. |
| D1b | Branches 2 à 8, une ou deux à la fois, d'après les pannes réelles. |
| **D2** (étape 572, station 0.435.0) | FAIT : `docs/depanneur/arbre.<en, de, es>.toml` = TEXTES seulement, rangés par nœud (structure toujours celle du français ; `python scripts/build_depanneur.py --squelette <langue>` remet un fichier à jour du français, textes nouveaux en français) ; refus d'une traduction qui manque, en trop, vide ou dont les nombres (menus, ports, versions) diffèrent ; interface de la page dans `docs/depanneur/interface.toml` (4 langues, mêmes clés et mêmes champs) ; pages `depanneur/`, `depanneur/en/`, `de/`, `es/`, JSON `arbre.<langue>.json` (champs ajoutés : `ui`, `langues`, `guide_frequents`) ; liens du guide dans la langue (guides des 4 langues : mêmes titres dans le même ordre) ; textes de la station de `monitor.<langue>.json` ; barre des langues qui garde l'étape ; paramètre `l=` (en, de, es) du lien de la station : la page française passe à la page de cette langue (bloc WordPress inchangé) ; console web et page d'installation l'envoient. Traductions à faire relire par des locuteurs natifs. |
| **D3a** (étape 573, station 0.436.0) | FAIT : table `[station]` de l'arbre (refus, coupures, constats, page de secours, connexion -> nœud), vérifiée et fabriquée en `trxstation/depanneur_nodes.json` et `depanneur.js` de la page ; « Que faire ? » après un refus, une coupure ou un échec de connexion dans la page de pilotage, lien de l'écran de connexion ; page de secours (sans version ni système) ; fin du menu 6.1 (premier constat grave, constats dans `c=`). |
| **D3b** (étape 574, application 0.121.0) | FAIT : table copiée dans `:logic` à la compilation, `logic/Depanneur.kt`, « Que faire ? » sous les refus et échecs de connexion du journal, à côté de la dernière coupure (jamais en mode conduite), lien « Connexion impossible ? » de l'écran de connexion ; textes dans le catalogue commun. |
| ~~D3~~ | Liens contextuels : page de secours (`#n=c-secu`), console web, page de pilotage et application sur échec de connexion (`#n=cx-quoi`), fin du diagnostic 6.1 (premier constat grave -> son nœud), refus et coupures (code -> nœud). |
| **D4** (étape 575, station 0.438.0) | Partie station FAITE : `constats.json` dans le rapport de dépannage (`report.constats_output`, format 1 figé dans `docs/rapport-format.md` : profil, constats de l'ordinateur et des essais de déploiement par identifiant avec leur nœud, codes ORT récents et leur raccourci, lien rempli) ; raccourcis des codes dans `depanneur_nodes.json`. RESTE : l'analyseur lit `constats.json` et l'arbre (dépôt `openRemoteTRX-analyseur`, autre conversation). |

## 10. Questions tranchées (2026-12-02)

1. **Pas d'images** « où regarder » : texte seul (les captures vieilliraient à chaque changement d'écran).
2. **Dès le D1**, le dépanneur figure dans la tuile « Guides » de la console web (`console_web/docs.py`, `GROUPS`), en
   plus du lien depuis la partie 8 du guide. Le champ `image` du modèle (§ 5) reste prévu mais vide.
3. **Ordre des branches** après Connexion : « Je n'entends rien » (son), puis « L'émission est refusée ou coupée » ;
   les autres ensuite.

## 11. Maquette

Maquette cliquable des branches Connexion, Son et Émission (artefact privé, textes des § 8 et 8 bis) : https://claude.ai/artifact/1pZQ1MzQBRiE9Zy2p13UDu
Elle sert à essayer le parcours et à corriger les questions avant le D1 ; ce n'est pas le code du D1.
