# openRemoteTRX — Cahier des charges du module Journal de trafic

Version 2 (cahier de l'utilisateur du 2026-12-03, étape 478 ; décisions de l'utilisateur du 2026-12-04, étape 479). Aucun code. Le § 16 rassemble l'avis technique de Claude, le § 17 les décisions prises ; les passages changés par ces décisions sont corrigés dans le texte.

## 1. Objet et périmètre

Le module Journal de trafic ajoute à openRemoteTRX un carnet de trafic léger, tenu par la station et piloté depuis le smartphone. Il ne remplace pas les logiciels de log existants (Log4OM, CQRLog, N1MM, DXKeeper, Wavelog…) : il les alimente.

**Contexte.** En France, la décision ARCEP 12-1241 (article 6) impose au titulaire d'une autorisation d'émettre de tenir un journal de bord, sur papier ou informatiquement. Le module doit permettre de remplir cette obligation sans effort, y compris en trafic à distance.

**Dans le périmètre**

- Capture automatique des QSO par la station (fréquence, mode, puissance, heure UTC, passages PTT).
- Page QSO dédiée dans l'application Android et le client web.
- Recherche d'indicatif dans les annuaires en ligne.
- Échanges avec les autres logiciels de log et services en ligne.
- Gestion de deux activités séparées : radioamateur (RA) et CB.
- Configuration complète dans la console de la station.

**Hors périmètre de la première version** : mode concours, satellites, EME (voir le lotissement, section 14).

## 2. Principes directeurs

1. **La station est la source de vérité.** Le journal est stocké et calculé sur la station. Le téléphone et le client web ne font qu'afficher et compléter.
2. **Un seul champ obligatoire : l'indicatif.** Tout le reste est pré-rempli (station, cluster, décodeur, annuaires) ou facultatif.
3. **Un seul journal de référence.** Soit openRemoteTRX, soit le logiciel de log de l'opérateur ; l'autre reçoit une copie. Aucun doublon, aucune perte.
4. **Compatibilité ADIF.** Tout ce qui sort de la station est en ADIF standard ; ce qui n'a pas de champ standard part dans des champs `APP_OPENREMOTETRX_…`, avec une copie lisible en commentaire.
5. **Secrets sur la station uniquement.** Identifiants et clés API vivent dans un fichier à part de la station, `journal.key` (0600, écrit par la console), jamais dans `station.toml` ni sur le téléphone (décision v2).
6. **Responsabilité de l'opérateur.** Le module ne bloque aucune émission et n'impose aucune règle réglementaire (bande, puissance, matériel). Une mention dans la documentation et à l'installation rappelle que l'opérateur est seul responsable du respect de la réglementation de son pays.
7. **Complexité cachée.** Assistants, réglages pré-remplis et onglet « Avancé » replié par défaut.

## 3. Activités RA et CB

Un opérateur peut être à la fois radioamateur et cibiste. Le module introduit une notion d'**activité** au-dessus de tout le reste. Chaque activité a ses propres éléments, jamais mélangés :

| Élément | Radioamateur (RA) | CB |
| --- | --- | --- |
| Indicatifs | F4xxx, F4xxx/P, indicatifs spéciaux (TM…) | Saisie libre sans format imposé, 25 caractères au moins (ex. 14AT123) |
| Journal | Base dédiée, exports dédiés | Base dédiée, exports dédiés |
| Cluster | Clusters DX radioamateur | Clusters 11 m (ex. LOG11DX) |
| Annuaires | HamQTH, QRZ.com, QRZCQ… | Selon services 11 m configurés |
| Services en ligne | QRZ Logbook, Club Log, LoTW, eQSL | eQSL 11 m et services dédiés |
| Champs spécifiques | Références POTA/SOTA/IOTA… | Groupe DX, division |
| Fréquences | Bandes amateur | Toute fréquence hors bandes amateur, sans notion de canal |

**Activation.** L'assistant de la console demande « Pratiquez-vous aussi la CB ? ». Si non, tout ce qui concerne la CB reste invisible. Le mécanisme est générique et pourra accueillir d'autres activités (journal d'écoute SWL).

**Classement par fréquence.** Toute émission hors des bandes amateur relève de l'activité CB (ex. 45 m, 85 m, 26 à 28 MHz). Le module travaille uniquement en fréquence : il ne gère ni canaux ni grilles de 22 ou 40 canaux. Les limites des bandes amateur sont paramétrables dans la console.

**Badge RA / CB.** Affiché seulement si les deux activités sont actives, en haut de l'écran, d'une couleur différente pour chacune. Il indique quel indicatif annoncer, dans quel journal le QSO sera enregistré et quels services sont utilisés.

- Il change automatiquement selon le TRX et la fréquence.
- Un appui bascule manuellement l'activité pour : la saisie manuelle d'un QSO, la consultation du journal, une station équipée d'un TRX et d'un SDR. La station ne pilote qu'UN TRX ; le badge est une indication pour l'opérateur (décision v2).

**Rappel non bloquant.** Si un QSO s'apprête à être enregistré avec un indicatif radioamateur hors des bandes amateur (ou l'inverse), un rappel s'affiche. Il peut être désactivé dans les réglages.

## 4. Capture automatique côté station

La station connaît déjà l'essentiel d'un QSO. Elle crée les entrées du journal elle-même ; l'opérateur ne fait que confirmer.

**QSO probables (phonie, CW)**

- Fonction avec un interrupteur marche / arrêt (décision v2).
- Une séquence de passages PTT sur une même fréquence crée un brouillon « QSO probable » ; seuils par défaut (nombre de passages, écart de fréquence, durée sans émission qui ferme le brouillon) réglés après essais réels, modifiables par l'opérateur.
- Le brouillon contient : heure UTC de début (premier PTT) et de fin (dernier PTT), fréquence (et fréquence de réception en split), mode, puissance, profil de station, opérateur connecté.
- Le brouillon reste en attente jusqu'à saisie de l'indicatif ou suppression d'un geste.

**Modes numériques**

- Les modems (FT8, FT4, RTTY, PSK…) feront l'objet d'un PROJET SUIVANT (décision v2) : la station n'en a aucun aujourd'hui. Le journal les PRÉVOIT dès la V1 (modes, sous-modes, reports en dB, champs remplis par un décodeur, entrée « décodée » au protocole), sans source de QSO numériques tant que les modems n'existent pas.
- Les QSO décodés par les modems de la station sont alors enregistrés automatiquement, indicatif et report compris.
- Les informations transmises dans les macros (nom, QTH, station) sont extraites quand c'est possible.

**Cluster DX**

- Un appui sur un spot pré-remplit l'indicatif du QSO suivant sur cette fréquence.
- Les spots d'un pays, d'une bande ou d'un mode manquants (non contactés ou non confirmés) sont mis en couleur sur le waterfall (version 2).

**Journal technique des émissions**

- Tous les passages PTT sont conservés à part, même sans QSO (un appel CQ sans réponse, un essai).
- Ce journal sert de preuve d'activité et d'aide au diagnostic.

**Bouton « Marquer QSO »**

- Disponible partout, y compris sur Android Auto : il fige l'instant (heure, fréquence, mode) dans un brouillon à compléter plus tard.

## 5. Page QSO de l'application Android

Une page dédiée réunit la saisie, l'historique du correspondant et sa fiche annuaire. On peut y rester pendant tout le QSO : un mini-bandeau PTT et fréquence reste visible en bas, et l'écran est maintenu allumé.

**Structure de haut en bas**

1. **Indicatif** : grand champ sans correction automatique (majuscules automatiques en RA ; saisie libre d'au moins 25 caractères en CB), pré-rempli depuis le cluster ou le décodeur. Option grand clavier (section 6).
2. **Ligne automatique** : heure UTC, fréquence, mode, puissance, profil de station.
3. **Informations instantanées** (sans Internet, dès les premiers caractères) : pays et drapeau d'après le préfixe, zone CQ, distance et azimut depuis la station.
4. **Historique avec ce correspondant** (B).
5. **Panneau Correspondant en accordéons** (section 7), dont la fiche annuaire (C).
6. **Notes de l'opérateur** (A).
7. **Bouton « Valider le QSO ».**

**B) Historique**

- Bandeau de synthèse : « 3 QSO, dernier le 12/09/2026 sur 20 m SSB », ou badge vert Nouveau pays / Nouvelle bande / Nouveau mode.
- La **note permanente** sur l'opérateur, bien visible.
- Liste des QSO précédents, dépliable d'un geste. Sources : journal de la station et, si configuré, journal de référence externe (import ADIF, API Wavelog).
- Contrôle des doublons à la saisie.

**C) Fiche annuaire** : voir section 8.

**A) Notes de l'opérateur**

- Report envoyé et reçu réglables avec + et − (valeur par défaut selon le mode).
- Nom et QTH pré-remplis depuis la fiche, modifiables.
- Pastilles rapides : QSL bureau / direct / LoTW / eQSL, « à rappeler », « QSO intéressant ».
- Deux zones de texte distinctes : **note de ce QSO** et **note permanente sur l'opérateur** (réaffichée au QSO suivant).
- Dictée vocale Android sur les zones de texte.
- Enregistrement automatique en brouillon jusqu'à validation.

## 6. Grand clavier (indicatif et locator)

Option on/off dans les réglages de l'application. Activée, un appui sur le champ indicatif ouvre un clavier plein écran intégré à l'application (pas un clavier système Android à installer).

**Disposition**

- Indicatif saisi affiché en très grand en haut.
- Grille de 39 touches : 26 lettres, 10 chiffres, `/`, effacer, valider (environ 1,5 cm par touche en portrait).
- Pas de mot de l'alphabet phonétique sous les lettres (décision v2 ; la maquette 2 le montre encore).
- Trois claviers au choix dans le menu de l'application : ABCD (alphabétique), AZERTY, QWERTY.
- Retour haptique, aucun appui long.
- Mode paysage et option gaucher (valider et effacer à gauche).

**Aide à la saisie**

- Mise en avant (sans blocage) des touches probables selon la structure préfixe + chiffre + suffixe.
- Touches rapides : `/P`, `/M`, `/MM`, `/QRP`.
- Suggestions en gros boutons dès 2 ou 3 caractères : spots du cluster sur la fréquence, journal de l'opérateur, fichier Super Check Partial de Club Log.
- Pays et drapeau affichés pendant la frappe.

**Analyse de l'indicatif désactivable**

- En RA, l'analyse de l'indicatif (structure préfixe + chiffre + suffixe, touches mises en avant, pays déduit du préfixe, contrôle de format) se coupe d'un appui sur l'interrupteur « Indicatif spécial » de la page QSO. Usage : expéditions, radio-clubs, indicatifs d'expérimentation ou de manifestation.
- Le réglage peut être mémorisé par profil de station (ex. profil « Indicatif spécial »).
- Analyse coupée : saisie libre, aucune touche atténuée, aucun blocage ; les suggestions du cluster et du journal restent proposées.
- **En CB**, l'analyse est toujours coupée : saisie libre sans format imposé, au moins 25 caractères (lettres, chiffres, `/`, `-`, espace).

**Gestes** : glisser vers le bas pour fermer, vers la gauche pour effacer. Le mini-bandeau PTT reste accessible.

**Mode locator** : même clavier avec un masque AA00aa qui propose les bonnes touches au bon moment. Réutilisable plus tard pour le report.

**Android Auto** : jamais de grand clavier ni de saisie.

## 7. Panneau Correspondant et champs selon le mode

Le panneau est organisé en accordéons : une seule section ouverte à la fois, les autres repliées sur une ligne de résumé (ex. « IC-7300 · 500 W · Yagi 3 él. »).

**1. Essentiel** (toujours ouvert)

- Nom et QTH, pré-remplis par l'annuaire.
- Locator saisi au grand clavier (masque AA00aa) ; distance et azimut recalculés aussitôt.

**2. Station du correspondant**

- **TRX** : marque puis modèle dans la liste Hamlib présente sur la station. Si le modèle n'y figure pas, saisie manuelle libre de la marque et du modèle, conservée et reproposée aux QSO suivants.
- **Ampli** : oui/non, puissance (W), marque et modèle en option.
- **Puissance d'émission** (W).
- **Antenne** : type (yagi, dipôle, verticale, boucle…) puis modèle dans la liste de référence ; champ libre sinon ; hauteur en option.
- **Mémoire de l'équipement** : rattaché au QSO et au profil du correspondant. Au QSO suivant, l'équipement connu est affiché avec un bouton « Inchangé ».

**3. Références et activités** (replié par défaut) : POTA, SOTA, WWFF, IOTA, châteaux et moulins (DFCF…), échange de concours.

**4. QSL** : via (bureau, direct, LoTW, eQSL), manager, envoyée / reçue.

**5. Champs personnalisés** : définis dans la console (nom, type texte / nombre / liste / oui-non, modes concernés, portée par QSO ou par opérateur). 10 au maximum.

**Listes de référence**

- **Antennes** : la station télécharge régulièrement le fichier de référence publié sur GitHub par le projet dédié (JSON versionné, vérifié avant prise en compte). Les saisies manuelles sont conservées à part et pourront être proposées comme ajouts.
- **TRX** : liste des modèles Hamlib déjà installée sur la station.
- Dans toutes les listes : choix récents et favoris en tête, recherche par les premières lettres au grand clavier.

**Champs selon le mode**

| Mode | Report par défaut | Affiché en plus | Masqué ou replié |
| --- | --- | --- | --- |
| Phonie BLU / AM | 59 | Station complète, notes | — |
| FM / relais | 59 | Relais utilisé, CTCSS | Ampli, antenne (repliés) |
| CW | 599 | Vitesse (WPM), type de manipulateur | — |
| FT8 / FT4 | −24 à +20 dB | Champs remplis par le décodeur (lecture seule) | Station, nom |
| RTTY / PSK | 599 | Infos extraites des macros reçues | — |
| FreeDV | SNR (dB) | Mode FreeDV, version | — |
| CB (toutes modulations) | Selon modulation | Fréquence exacte, groupe DX, division | Références RA, LoTW |

Un champ masqué n'est jamais effacé. Un lien « Afficher tous les champs » reste disponible.

## 8. Recherche d'indicatif (annuaires)

C'est la station qui interroge les annuaires, dès que l'indicatif a un format valide et que la frappe s'arrête environ 0,5 s. Les identifiants restent dans `journal.key` sur la station.

**Sources, par ordre de priorité configurable**

| Source | Accès | Remarque |
| --- | --- | --- |
| Journal local et journal de référence | — | Toujours en premier |
| HamQTH | Gratuit, compte requis | Source par défaut |
| QRZ.com (XML) | Compte ; fiche complète avec abonnement XML | Champs limités sans abonnement |
| QRZCQ et autres | Selon service | En option |
| Services 11 m | Selon service | Activité CB uniquement |

**Affichage**

- Fiche fusionnée : nom, QTH, locator, heure locale du correspondant, gestion des QSL (LoTW, eQSL, bureau, manager). Chaque information indique discrètement sa source.
- En cas de réponses contradictoires, la source la plus prioritaire l'emporte ; les autres restent consultables.

**Cache**

- Fiches conservées sur la station quelques semaines (durée configurable) : affichage instantané au QSO suivant, même sans Internet.
- Limitation du nombre de requêtes pour respecter les quotas des services.

**Données personnelles** : seules les informations utiles au trafic sont conservées. Rien n'est visible des visiteurs en réception seule.

## 9. Interaction avec les autres logiciels de log et services

**Journal de référence (par activité)**

- **Mode A — openRemoteTRX fait référence** : la station enregistre puis pousse chaque QSO vers les destinations configurées.
- **Mode B — le logiciel de l'opérateur fait référence** : la station garde une file d'attente et transmet.
- Chaque QSO porte un identifiant unique. Les doublons (même indicatif, bande et mode à quelques minutes près) sont écartés avant envoi.

**Envoi en temps réel vers les logiciels d'un PC (réseau local ou VPN WireGuard)**

| Format | Logiciels cibles | Port usuel |
| --- | --- | --- |
| ADIF par UDP | Log4OM (connexion ADIF\_MESSAGE), HRD et compatibles | Configurable |
| Diffusion N1MM (XML contactinfo) | N1MM, DXKeeper (passerelle), DXLog, Log4OM | 12060 |
| Protocole WSJT-X (« QSO logged ») | CQRLog, GridTracker, JTAlert | 2237 |

Si le PC est éteint, les QSO restent en file d'attente et partent au retour du PC.

**Services en ligne (depuis la station)**

| Service | Mécanisme | Remarque |
| --- | --- | --- |
| Wavelog / Cloudlog | API HTTP avec clé lecture + écriture | Contrôle de doublons côté Wavelog ; lecture possible pour l'historique |
| QRZ Logbook | API avec clé de journal | — |
| Club Log | Envoi en temps réel | Fichier SCP pour les suggestions d'indicatif |
| eQSL | API | — |
| LoTW | Signature TQSL sur la station | Le certificat reste sur la station |

**Récupération**

- Import d'un fichier ADIF ou lecture via l'API Wavelog, pour l'historique, les doublons et les pays confirmés.
- Aucune écriture directe dans les bases d'autres logiciels : uniquement des échanges ADIF.

**Partage du CAT**

- Les logiciels de log n'ouvrent jamais le port série du TRX et ne se connectent JAMAIS à rigctld (aucune authentification, émission possible : interdit, décision v2). C'est pourquoi le journal est intégré à la station.
- La station publie fréquence et mode en continu, en LECTURE SEULE (N1MM « RadioInfo », API radio de Wavelog).

**Aucun logiciel à installer côté PC** : il suffit d'activer la réception dans le logiciel de log. Un agent Windows d'auto-configuration est envisageable plus tard.

## 10. Configuration dans la console

La configuration passe par un assistant, pas par un menu exhaustif. Les sections concernées (indicatifs, journal, cluster, annuaires, destinations) ont deux onglets **Radioamateur | CB** si les deux activités sont actives.

**Assistant (quelques questions)**

1. Pratiquez-vous aussi la CB ?
2. Où tenez-vous votre log aujourd'hui ? Nulle part / papier, un logiciel sur un PC, un journal en ligne, plusieurs.
3. Lequel ? Liste : Log4OM, N1MM, CQRLog, DXKeeper, HRD, Wavelog, QRZ, Club Log…
4. Qui fait référence ? Réponse proposée par défaut selon les choix précédents.
5. Adresse IP du PC ou clé API, selon le cas.

**Réglages tout faits par logiciel**

- Choisir un logiciel règle d'office le format et le port.
- La console affiche le réglage exact à faire de l'autre côté (ex. « Dans Log4OM : Paramètres → Connexions → UDP entrant → ADIF\_MESSAGE »).
- Formats, ports et options restent dans un onglet « Avancé » replié.

**Destinations sous forme de fiches**

- Une fiche par destination : nom, pastille d'état, boutons « Tester » et « Désactiver ».
- « + Ajouter une destination » relance l'assistant pour un seul logiciel.

**Tests intégrés**

- « Tester » envoie un QSO factice (indicatif TEST) à supprimer ensuite dans le logiciel cible.
- Les clés des services web sont validées immédiatement, avec un message clair (ex. « clé en lecture seule, il faut lecture + écriture »).

**Autres réglages**

- Profils de station, indicatifs, opérateurs.
- Sources d'annuaire et ordre de priorité, durée du cache.
- Champs personnalisés.
- Sauvegardes (fréquence, destinations, test de restauration).
- Secrets enregistrés dans `journal.key` (0600), jamais dans `station.toml`.

**Sans configuration**, le journal fonctionne quand même : stockage sur la station et bouton « Exporter ADIF ».

## 11. Fonctions transverses

- **Heure UTC fiable** : synchronisation NTP de la station vérifiée en permanence ; alerte si l'écart dépasse 1 s (nécessaire pour LoTW et FT8).
- **Profils de station** : indicatif utilisé (F4xxx, F4xxx/P, indicatif spécial), locator, TRX, antenne, puissance. Exemples : « Domicile », « Portable », « Indicatif spécial ».
- **Opérateur distinct de la station** : chaque QSO enregistre qui opérait (compte connecté), indispensable pour un radio-club.
- **Sauvegardes automatiques** : copie quotidienne, versionnée, hors de la station (clé USB, PC, cloud) ; restauration testable depuis la console.
- **Corrections tracées** : toute modification ou suppression d'un QSO conserve un historique consultable.
- **Saisie manuelle** d'un QSO fait sans openRemoteTRX (portatif, autre station) : date, heure, fréquence et mode modifiables.
- **Export PDF imprimable** du journal, par période et par activité, pour un éventuel contrôle.
- **Recherche et filtres** (indicatif, bande, mode, période, pays, statut QSL) et fusion des doublons (version 2).
- **Édition simultanée** web / Android : verrouillage d'un QSO pendant sa modification (version 2).
- **Visiteurs en réception seule** : aucun accès au journal.

## 12. Données, stockage et format ADIF

**Stockage**

- Base SQLite sur la station, une par activité (RA, CB).
- Tables principales : QSO, brouillons, profils de correspondants (notes permanentes, équipement connu), journal technique des émissions, cache annuaire, historique des modifications, file d'attente d'envoi par destination.
- Dimensionnement : au moins 100 000 QSO sans ralentissement perceptible sur la page QSO.

**Correspondance ADIF (extraits)**

| Donnée | Champ ADIF |
| --- | --- |
| Indicatif, date, heures | CALL, QSO\_DATE, TIME\_ON, TIME\_OFF |
| Fréquence, fréquence RX (split) | FREQ, FREQ\_RX |
| Bande, mode, sous-mode | BAND, MODE, SUBMODE |
| Reports | RST\_SENT, RST\_RCVD |
| Nom, QTH, locator | NAME, QTH, GRIDSQUARE |
| TRX du correspondant | RIG |
| Puissance du correspondant | RX\_PWR |
| Ma station | STATION\_CALLSIGN, OPERATOR, MY\_GRIDSQUARE, MY\_RIG, MY\_ANTENNA, TX\_PWR |
| Références | SIG, SIG\_INFO, POTA\_REF, SOTA\_REF, IOTA, WWFF\_REF |
| QSL | QSL\_VIA, QSL\_SENT, QSL\_RCVD, LOTW\_*, EQSL\_* |
| Notes | COMMENT (note du QSO), NOTES |
| Ampli, antenne du correspondant, champs personnalisés, activité | APP\_OPENREMOTETRX\_\* (copie lisible dans COMMENT) |

**Exports** : ADIF 3.x complet ou par période, PDF imprimable ; Cabrillo en version 3 (mode concours).

## 13. Client web et Android Auto

**Client web**

- Même page QSO que sur Android, mise en page sur deux colonnes (saisie et notes à gauche, historique et fiche annuaire à droite).
- Saisie au clavier physique : le grand clavier n'est pas proposé par défaut.
- Consultation, recherche et exports du journal.

**Android Auto**

- Bouton « Marquer QSO » uniquement ; le brouillon se complète plus tard sur le téléphone.
- Affichage du nom et du pays du correspondant quand ils sont connus (spot ou décodage), sans aucune saisie.
- Badge RA / CB affiché si les deux activités sont actives.

**iOS** : mêmes écrans que l'application Android lors du portage.

## 13 bis. Maquettes d'écran Android

Ces maquettes fixent la disposition et la hiérarchie de l'information, pas le style graphique final. Les données affichées (indicatifs, fréquences, équipements) sont des exemples. Chaque maquette montre l'écran à gauche et ses éléments clés annotés à droite.

### Maquette 1 — Page QSO en phonie

![Maquette 1 · page QSO en phonie BLU](journal-trafic/maquette-1-qso-phonie.png)

L'opérateur tape l'indicatif ; tout le reste vient de la station, de l'historique et de l'annuaire.

### Maquette 2 — Grand clavier

![Maquette 2 · grand clavier plein écran](journal-trafic/maquette-2-grand-clavier.png)

Après « F4AB », un appui sur la première suggestion suffit souvent à terminer la saisie. Les mots phonétiques sous les lettres sont abandonnés (§ 6, décision v2).

### Maquette 3 — Accordéon Station du correspondant

![Maquette 3 · accordéon Station du correspondant ouvert](journal-trafic/maquette-3-station-correspondant.png)

Au deuxième QSO avec un même correspondant, l'équipement se reprend d'un seul appui.

### Maquette 4 — Page QSO en FT8

![Maquette 4 · page QSO en FT8, opérateur RA et CB](journal-trafic/maquette-4-qso-ft8.png)

En FT8, l'opérateur n'a rien à saisir : la page sert à vérifier l'enregistrement et les envois. Écran prévu pour le projet des modems (décision v2).

## 14. Découpage en versions

Le module journal de trafic est livré juste après le module cluster DX, dont il réutilise les spots.

| Version | Contenu |
| --- | --- |
| V1 — indispensable | Capture automatique (QSO probables, numérique PRÉVU sans modem, journal des émissions, « Marquer QSO ») ; page QSO Android et web ; grand clavier ; panneau Correspondant et champs selon le mode ; recherche HamQTH et QRZ avec cache ; activités RA / CB ; NTP ; profils de station ; opérateur ; sauvegardes ; corrections tracées ; saisie manuelle ; export ADIF et PDF ; envoi ADIF par UDP ; Wavelog ; assistant de configuration |
| V2 — très utile | Diffusion N1MM et protocole WSJT-X ; QRZ Logbook, Club Log, eQSL ; statistiques et diplômes (DXCC, DDFM) ; spots manquants en couleur ; gestion des QSL papier ; trafic en split ; recherche et filtres ; verrouillage d'édition simultanée |
| V3 — plus tard | LoTW ; mode concours et Cabrillo ; journal d'écoute SWL ; propagation enregistrée avec chaque QSO ; enregistrement audio du QSO (option, consentement du correspondant) ; satellites et EME ; agent Windows d'auto-configuration |

## 15. Points ouverts et critères d'acceptation

**Points ouverts**

- [ ] Format exact du fichier de référence des antennes publié sur GitHub (schéma JSON, signature).
- [ ] Services 11 m à prendre en charge (clusters, annuaires, eQSL) et leurs API.
- [ ] Légalité de l'émission CB à distance par Internet en France (information pour la documentation, sans blocage).
- [ ] Durée par défaut du cache annuaire et quotas des services.
- [ ] Destination par défaut des sauvegardes hors station.
- [ ] Tester Log4OM sur le PC Windows pendant une soirée avant validation finale des écrans.

**Critères d'acceptation (V1)**

1. Un QSO en phonie se journalise avec la seule saisie de l'indicatif.
2. Un QSO FT8 se journalise sans aucune action de l'opérateur (reporté au projet des modems ; en V1 : une entrée FT8 de test passe par le même chemin que celle d'un décodeur).
3. La fiche annuaire s'affiche en moins de 2 s avec Internet, en moins de 300 ms depuis le cache (à confirmer).
4. Un QSO envoyé à Log4OM (ADIF UDP) et à Wavelog apparaît une seule fois dans chacun, même si le PC était éteint au moment du QSO puis rallumé.
5. Un QSO CB n'apparaît jamais dans le journal RA ni dans un service radioamateur, et inversement.
6. Après restauration d'une sauvegarde, le journal et son historique de corrections sont identiques.
7. L'export ADIF se réimporte sans perte dans openRemoteTRX (champs APP\_ compris) et sans perte des champs standard dans Log4OM et Wavelog.
8. L'indicatif spécial TM2026XYZ/P (analyse coupée) et l'identifiant CB « 14 ALFA TANGO 123 OPERATEUR » (plus de 25 caractères) s'enregistrent sans erreur ni troncature, et se retrouvent intacts dans l'export ADIF.

## 16. Avis technique de Claude et points à trancher (étape 478)

Relecture du cahier face à ce qu'est la station aujourd'hui (station 0.354.0). Rien n'est décidé tant que l'utilisateur n'a pas répondu.

### 16.1 Contradictions avec l'existant (à corriger dans le cahier)

1. **Modems numériques (§ 4, § 7, maquette 4, critère 2).** La station ne décode AUCUN mode numérique (ni FT8, FT4, RTTY, PSK) : seule la réception FreeDV existe. « Un QSO FT8 se journalise sans aucune action » suppose donc soit un décodeur FT8 à écrire (gros chantier, émission FT8 comprise, hors du journal), soit l'écoute des messages UDP « QSO logged » d'un WSJT-X qui tourne AILLEURS (mais WSJT-X n'a pas accès au poste distant sans partage du CAT et du son). Proposition : retirer le numérique de la V1 ; critère 2 reporté.
2. **rigctld partagé (§ 9 « Partage du CAT »).** Interdit par les règles de sécurité : rigctld n'écoute qu'en 127.0.0.1, sans authentification, et ne doit jamais être exposé (un logiciel de log pourrait mettre le poste en émission par « T 1 »). Si un logiciel de log doit lire fréquence et mode, ce sera par une diffusion en LECTURE SEULE publiée par la station (N1MM RadioInfo, API radio de Wavelog), jamais par rigctld.
3. **Secrets dans `station.toml` (§ 2.5, § 10).** La passerelle ne peut pas écrire `station.toml` (choix de sécurité). Les clés et mots de passe des services iront dans un fichier séparé en 0600, comme `diffusion.key` ou `breizh.key` (`journal.key`), écrit par la console (sudo) ; `station.toml` ne garde que les réglages.
4. **Module du bus, sans droit sur le poste.** Comme la présence et la diffusion : le journal lit les événements `ptt` et `freq_mode` (et `get_state()` à la connexion) et ne commande JAMAIS le poste. Le principe 6 (« ne bloque aucune émission ») est donc acquis par construction : aucune règle de sécurité d'émission ne change.
5. **« Livré juste après le module cluster DX » (§ 14).** Le Cluster DX existe déjà ; le journal réutilise ses spots, sa table des préfixes (`cluster/cty.py`) et son plan de bandes.
6. **Langues.** Tout texte nouveau s'écrit en FR, EN, DE (vouvoyé), ES (page, application, console, catalogue d'erreurs) ; le cahier ne le dit pas, c'est une règle du projet.

### 16.2 Points techniques à signaler

- **QSO probable par passages PTT (§ 4).** Heuristique fragile : un CQ sans réponse, un essai, un relais. Proposition : brouillon créé seulement après au moins 2 passages PTT séparés par de la réception sur la même fréquence (± 500 Hz), fermé après N minutes sans émission ; jamais d'entrée « validée » sans indicatif. Réglages à fixer après essais réels.
- **Station à deux TRX (§ 3).** La station ne pilote aujourd'hui qu'UN poste : la bascule manuelle du badge pour deux TRX est sans objet pour l'instant.
- **Données personnelles (§ 5 note permanente, § 8 cache).** Notes sur des personnes et fiches d'annuaire = données personnelles (RGPD) : jamais dans le rapport de dépannage, le monitoring ni les visiteurs ; effacement d'un correspondant possible ; durée du cache bornée. Les conditions des annuaires (QRZ.com notamment) interdisent souvent de redistribuer leurs fiches : le cache reste sur la station, jamais exporté.
- **Annuaires sans compte.** HamQTH et QRZ exigent un compte de l'opérateur : sans compte, seules les informations du préfixe (pays, zone, distance) s'affichent. Le critère 3 (« < 2 s ») dépend du service, pas de la station.
- **Sauvegardes hors station (§ 11).** Une clé USB ou un PC éteint ne sont pas garantis ; proposition V1 : copie quotidienne sur la station (versions gardées) + bouton de téléchargement dans la console web ; destination distante en V2.
- **Export PDF.** La station n'a pas de moteur PDF : la page produit une version imprimable (impression du navigateur en PDF), sans dépendance nouvelle.
- **Taille de la V1.** La V1 du § 14 représente environ 15 à 20 étapes (station, protocole, page, application, console, 4 langues, tests). Proposition de découpage plus fin, chaque lot validé avant le suivant :
  - J0 : décisions (ce paragraphe), contrat du protocole et du format ADIF, vecteurs de test.
  - J1 : module « journal » de la station : base SQLite par activité, brouillons par passages PTT, journal des émissions, corrections tracées, export ADIF, commande client, tests (dont 100 000 QSO).
  - J2 : page QSO de l'application (saisie, historique, préfixe, notes, « Marquer QSO », Android Auto).
  - J3 : grand clavier. FAIT (étape 484, station 0.357.0, application 0.113.0) ; restent le drapeau du pays et le fichier Super Check Partial de Club Log (avec les annuaires, J4), le réglage « Indicatif spécial » par profil de station.
  - J4 : annuaires HamQTH / QRZ avec cache. FAIT (étape 485, station 0.358.0, application 0.114.0 : `journal.key` écrit par le menu 5.7 de la console, cache borné, recherche en tâche de fond) ; restent QRZCQ et services 11 m, Super Check Partial.
  - J5 : page web. FAIT (étape 488, station 0.359.0 : rubrique « Journal de trafic » de la page, `journal.js`, fiche sur deux colonnes, recherche, export ADIF ; textes communs déplacés dans `shared.<langue>.json`) ; grand clavier non proposé sur la page (clavier physique, cahier § 13).
  - J6 : console (assistant, destinations, menu en 4 langues) + envoi ADIF UDP (Log4OM) + Wavelog. FAIT (étape 490, station 0.361.0 : `journal/destinations.py`, menu 5.7 choix 7, file `outbox`, `docs/protocole-journal.md` § 8 bis) ; Wavelog et Cloudlog par la même API ; restent la diffusion N1MM, le protocole WSJT-X, QRZ Logbook, Club Log, eQSL, LoTW, la lecture de l'API Wavelog pour l'historique et la publication fréquence / mode (API radio de Wavelog).
  - J7 : panneau Correspondant complet, champs par mode, champs personnalisés, PDF.
- **Liste des antennes sur GitHub.** Projet qui n'existe pas encore : V1 sans liste (saisie libre mémorisée), liste en V2.

### 16.3 Questions à l'utilisateur

1. Numérique : retiré de la V1 (oui / non) ? Sinon, quelle source des QSO FT8 ?
2. Accord pour une diffusion fréquence / mode en lecture seule à la place du partage de rigctld ?
3. Secrets dans un fichier séparé (`journal.key`) plutôt que dans `station.toml` ?
4. Ordre des lots ci-dessus (application d'abord, page ensuite, comme le scan) ?
5. Maquettes : fournir les quatre images (non reçues avec le texte).

## 17. Décisions de l'utilisateur (2026-12-04, étape 479)

Réponses au § 16, appliquées dans le texte ci-dessus.

1. **Modes numériques** : réalisés dans un PROJET SUIVANT ; le journal les prévoit dès la V1 (champs, modes, entrée « décodée »), critère 2 reporté.
2. **rigctld** : jamais partagé ; c'est la raison d'intégrer le journal à la station. Fréquence et mode publiés en lecture seule.
3. **Secrets** : fichier `journal.key` (0600, écrit par la console), pas dans `station.toml`.
4. **Ordre** : application d'abord, page web ensuite ; découpage J1 à J7 du § 16.2 accepté.
5. **QSO probables** : interrupteur marche / arrêt ; seuils par défaut réglés après essais réels et modifiables par l'opérateur.
6. **TRX** : un seul TRX, un SDR possible ; le badge RA / CB est une indication pour l'opérateur.
7. **Données personnelles, export PDF, taille de la V1** : propositions du § 16.2 acceptées.
8. **Grand clavier** : pas de mot phonétique sous les lettres ; trois claviers au choix dans le menu : ABCD, AZERTY, QWERTY.
9. **Maquettes** : fournies, rangées dans `docs/journal-trafic/` (la maquette 2 montre encore les mots phonétiques, abandonnés).
10. **Accès dans l'application** (2026-12-04, pendant le lot J0) : nouvel ONGLET « Log » en bas, entre « Mémoires » et « Amis » ; masquable dans les Réglages pour qui ne s'en sert pas.

Lot J0 FAIT (étape 480, station 0.355.0) : contrat `docs/protocole-journal.md`, calculs `trxstation/journal/`, vecteurs `tests/protocol/journal_vectors.json`. Prochain lot : J1 (module « journal » de la station).
