# Protocole de l'accès par Internet (station ↔ relais d'accès)

Version 1 (étape 662, 2026-12-31 ; demande d'accès ajoutée au § 10 par le lot R2a, étape 665). Contrat entre la station (`trxstation/remoteaccess/`, lot R1b) et le relais
d'accès du VPS (`orx-acces`, dépôt privé `openRemoteTRX-vps`, lot R1a). Cahier :
`docs/relais-acces-cahier-des-charges.md`. Vecteurs : `tests/protocol/acces_vectors.json` (les deux côtés les
relisent dans leurs tests). Ce document fait foi ; un ajout s'y écrit, rien ne s'y renomme.

## 1. Transport

- La station joint `tunnel.acces.rf-diy.com:443` en TLS (certificat du relais **vérifié**, TLS 1.2 au moins).
  HAProxy termine ce TLS-là (et seulement celui-là : jamais celui des clients) et le remet à `orx-acces` avec
  l'adresse de la station (PROXY v2), pour le freinage par adresse.
- Messages : un objet JSON par ligne (UTF-8, `\n`), 8 Kio au plus par ligne ; champ `t` = type. Un champ inconnu est
  ignoré (compatibilité), un type inconnu aussi.
- Encodages : clés, signatures, jetons et données binaires en **base64url sans remplissage** (`b64u`).
- Deux sortes de connexions : **contrôle** (une par relais, permanente) et **données** (une par client relayé).

## 2. Identité de la station

- Paire **Ed25519** créée par la station à la première inscription, clé privée dans son dossier d'état (jamais dans
  `station.toml`, jamais envoyée). La clé publique (32 octets, `pub`) identifie la station auprès du relais.
- Identifiant `id` : 26 caractères `[a-z2-7]`, tiré au hasard par le relais à l'inscription (jamais l'indicatif).
  Adresse de la station : `https://<id>.acces.rf-diy.com/`.

## 3. Connexion de contrôle

```
station -> {"t":"hello","v":1,"pub":"<b64u>","version":"0.512.0","lang":"fr"}
relais  -> {"t":"defi","nonce":"<b64u 32 octets>","relais":"server-23"}
station -> {"t":"preuve","sig":"<b64u>"}
relais  -> {"t":"etat", ...}                         (§ 4)
```

- `sig` = signature Ed25519 du texte ASCII `orx-acces/1|defi|<nonce>|<relais>` (nonce en b64u, tel que reçu).
- Signature fausse, `v` non pris en charge ou ligne illisible : `{"t":"erreur","code":"refus"}` puis fermeture
  (même réponse quelle que soit la cause).

## 4. États

```
{"t":"etat","etat":"inscrit","id":"<id>","jeton":"<b64u>","inscription":"ouvert"}
{"t":"etat","etat":"attente"}                         demande reçue, en attente de l'administrateur
{"t":"etat","etat":"inconnu","inscription":"ouvert"|"validation"|"complet"}
{"t":"etat","etat":"suspendu"}                        suspendue par l'administrateur (puis fermeture)
{"t":"etat","etat":"valide"}                          demande validée pendant l'attente (puis fermeture)
{"t":"etat","etat":"refuse","motif":"…","inscription":…}  demande refusée par l'administrateur (§ 10)
```

- `inconnu` : clé jamais inscrite. La station peut alors demander l'inscription :
  `station -> {"t":"inscription","contact":"<adresse électronique facultative, 254 car. au plus, ou vide>"}` ;
  réponse : `etat` `inscrit`, `attente` ou `inconnu` avec `inscription: "complet"` (plafond atteint : la station
  affiche le message cordial du cahier § 8 dans sa langue ; le relais n'envoie aucun texte).
- `jeton` : secret de session (32 octets) des connexions de données, valable tant que CETTE connexion de contrôle
  vit. `attente`, `suspendu`, `inconnu` : aucune connexion de données acceptée.
- Le relais ne garde qu'UNE connexion de contrôle par station : une nouvelle remplace l'ancienne.
- `attente` : la connexion de contrôle RESTE ouverte (pings) ; quand l'administrateur décide, le relais envoie
  `{"t":"etat","etat":"valide"}` (la station rouvre AUSSITÔT une connexion de contrôle, qui reçoit `inscrit`),
  `inconnu` (demande refusée) ou `suspendu`, puis ferme.
- Mode `validation` (§ 10) : `inscription` seule est refusée sans rien créer :
  `{"t":"etat","etat":"inconnu","inscription":"validation","demande":"requise"}` (station 0.512 / 0.513 : à mettre
  à jour), puis fermeture.
- `suspendu` (ou `inconnu` : station supprimée) en cours de session : le relais l'envoie puis ferme ; la station
  retente toutes les 6 h.

## 5. Messages après `inscrit`

| Sens | Message | Rôle |
|---|---|---|
| relais -> station | `{"t":"ping"}` (toutes les 25 s) | la station répond `{"t":"pong"}` ; sans rien reçu pendant 90 s, la station ferme et se reconnecte |
| station -> relais | `{"t":"csr","der":"<b64u>"}` | demande de certificat pour `<id>.acces.rf-diy.com` (§ 7) |
| relais -> station | `{"t":"certificat","pem":"<chaîne PEM>"}` | certificat signé (Let's Encrypt), chaîne complète |
| station -> relais | `{"t":"turn"}` | identifiants TURN (§ 8) |
| relais -> station | `{"t":"turn","urls":[...],"username":"…","credential":"…","ttl":86400}` | |
| relais -> station | `{"t":"open","n":123}` | un client attend et aucune connexion de données n'est en réserve : en ouvrir une pour `n` |
| station -> relais | `{"t":"desinscription"}` | supprime la station du relais, puis fermeture |
| relais -> station | `{"t":"erreur","code":"…"}` | `cert_quota` (réessayer plus tard), `cert_refus` (CSR invalide), `cert_echec`, `trop_vite` |
| relais -> station | `{"t":"avis","texte":"…"}` | message de l'administrateur (texte brut, 500 car. au plus) ; envoyé à l'ouverture de la session et à chaque changement, aussi pendant l'attente d'une décision ; vide = message retiré (relais R4, station 0.515.0 : montré au menu 4.7, caractères de commande ôtés) |
| station -> relais | `{"t":"alerte_ct","nombre":1,"empreintes":["<64 hex>"],"debut":"…"}` | la station a trouvé dans les journaux Certificate Transparency un certificat de SON nom portant une clé qui n'est pas à elle ; envoyé juste avant de fermer le tunnel (5 s au plus, rien si la session n'est pas ouverte) ; `empreintes` : 5 au plus, SHA-256 de la clé publique en hexadécimal ; le relais le garde et le montre à l'administrateur (relais de l'étape 672, station 0.518.0) |

## 6. Connexions de données

- La station ouvre d'avance une **réserve** (2 par défaut) :
  `station -> {"t":"reserve","id":"<id>","jeton":"<jeton>"}` (rien en réponse ; le relais la garde au plus 10 min,
  ping TCP compris).
- Quand un client arrive : le relais prend une connexion de la réserve et y écrit `{"t":"client","ip":"<adresse>"}`
  puis les octets du client TELS QUELS (premier message TLS compris), et recopie dans les deux sens. Réserve vide :
  `open` sur le contrôle ; la station répond par une connexion `{"t":"data","id":"<id>","n":123,"jeton":"<jeton>"}`,
  suivie aussitôt de `{"t":"client","ip":…}` du relais puis des octets.
- `ip` = adresse réelle du client (IPv4 ou IPv6), vue par HAProxy (PROXY v2) : sert au freinage des essais de la
  station (sans elle, tous les clients auraient la même adresse et un seul pourrait bloquer l'opérateur).
- La station déchiffre ces octets avec SON certificat ; le relais ne voit jamais le contenu.
- Après chaque `client`, la station rouvre une connexion de réserve.

## 7. Certificat

- CSR DER : un seul nom `<id>.acces.rf-diy.com` (sujet et subjectAltName), clé EC P-256 (ou RSA 2048 et plus).
- Le relais obtient le certificat par DNS-01 dans sa zone, sans jamais voir la clé privée.
- Limites : une demande par station toutes les 20 heures, sauf certificat absent ou qui expire dans moins de 30 jours
  (`trop_vite` sinon) ; quota global hebdomadaire du relais (`cert_quota` : la station réessaie toutes les 6 h).
- La station demande un nouveau certificat à 30 jours de l'échéance.

## 8. Identifiants TURN

- `username` = `<expiration en secondes Unix>:<id>` ; `credential` = b64 STANDARD (avec remplissage) de
  HMAC-SHA1(secret du relais, `username`) : mécanisme « REST API » de coturn. `ttl` = durée de validité (s).
- `urls` : `turn:turn.acces.rf-diy.com:3478?transport=udp`, `turn:turn.acces.rf-diy.com:3478?transport=tcp`,
  `turns:turn.acces.rf-diy.com:443?transport=tcp`.
- La station les ajoute à ses propres serveurs ICE et les donne aux clients arrivés par le tunnel (`/config`) ;
  elle en redemande avant l'expiration.

## 9. Limites du relais

- Freinage par adresse avant toute vérification : connexions de stations et de clients.
- Une connexion qui n'envoie pas sa première ligne en 10 s est fermée.
- Le relais ne journalise jamais d'adresse IP complète ni de jeton.

## 10. Demande d'accès (lot R2a)

Le relais est en mode `validation` : une station n'entre qu'avec une adresse électronique VÉRIFIÉE et l'accord de
l'administrateur. Tout se passe sur la connexion de contrôle d'une station `inconnu` (ou `refuse`), qui reste ouverte
1 h au plus (le relais répond `{"t":"pong"}` à un `{"t":"ping"}` de la station).

```
station -> {"t":"demande","contact":"op@exemple.org","indicatif":"F4XYZ","locator":"IN88gb",
            "modele":"IC-7300","commentaire":"texte libre"}
relais  -> {"t":"code_envoye","expire":900}           code à 6 chiffres envoyé à l'adresse (15 min)
station -> {"t":"code","code":"123456"}
relais  -> {"t":"etat","etat":"attente"}              adresse vérifiée ; suite du § 4 (attente, valide, refuse)
```

- Champs : `contact` obligatoire (254 car.) ; `indicatif` obligatoire, 2 à 20 car. `[A-Z0-9/-]` (mis en majuscules) ;
  `locator` facultatif (Maidenhead, 4, 6 ou 8 car.) ; `modele` 60 car. ; `commentaire` 500 car. (retours à la ligne
  permis). Le relais retire les caractères de contrôle. La langue des courriels est le `lang` du `hello`.
- Erreurs : `{"t":"erreur","code":"demande_refus","champ":"contact"|"indicatif"|"locator"}` ; `trop_vite` (3 codes
  par heure et par station, 5 par jour et par adresse, ou moins de 24 h après un refus) ; `courriel_indisponible`
  (messagerie du relais non réglée) ; `courriel_echec` (envoi raté, demande annulée) ; `code_faux` avec `reste`
  (essais restants, 5 en tout) ; `code_expire` (code périmé ou essais épuisés : refaire la demande) ;
  `demande_absente`. Plafond atteint : `{"t":"etat","etat":"inconnu","inscription":"complet"}`.
- Code juste : le relais crée la fiche (`attente` ; `inscrit` directement en mode `ouvert`) et écrit à
  l'administrateur, demandeur en copie et en Reply-To. Il ne garde que l'empreinte du code.
- Décision : `valide` (§ 4) ou `{"t":"etat","etat":"refuse","motif":"…"}` sur la connexion d'attente, puis
  fermeture ; dans les deux cas un courriel part au demandeur. Une station refusée reçoit `refuse` (avec le motif) à
  chaque connexion et peut refaire une `demande` 24 h après le refus (même identifiant) ou se désinscrire
  (`desinscription`, sa fiche est effacée).
- Purge (décision 10) : station inscrite sans connexion depuis 60 jours : courriel d'avis ; 90 jours : supprimée.
  Une demande refusée est effacée 90 jours après la décision.
