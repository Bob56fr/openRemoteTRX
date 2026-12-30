# openRemoteTRX — Cahier des charges du traceur CAT (« traceur Hamlib »)

Version 1 (étape 492, 2026-12-05). Demande de l'utilisateur : voir les échanges entre la station et le poste « un peu
comme Wireshark » (couches du protocole, nom et rôle de chaque commande, anomalies, commandes inconnues, réponses
inattendues), sans noyer l'affichage, avec des filtres qui démarrent ou arrêtent l'enregistrement tout seuls ; puis
une « façade reconstituée » du poste, ancrée ou volante (plusieurs écrans), qui montre ce que la capture a appris de
chaque bouton ; postes à DEUX RÉCEPTEURS et postes qui travaillent sur deux bandes à la fois compris (le FTDX101D
est le minimum à gérer : annexe A).

Maquette validée par l'utilisateur (claude.ai, privée) : traceur (liste, détail par couches, octets, déclencheurs,
traces figées) et façade (1 ou 2 récepteurs, MAIN / COMMUN / SUB, curseur de temps). Elle sert de référence pour les
lots T2 et T3.

## 1. Principes

1. **Lecture seule.** Le traceur n'envoie RIEN au poste : ni « rejouer », ni « envoyer une commande ». Cliquer un
   bouton de la façade montre son détail, jamais une action. Aucun nouveau chemin vers le PTT.
2. **Jamais de gêne pour le PTT.** La capture se fait dans `RigctldClient._command` (point de passage unique) :
   ajout en mémoire seulement, aucune écriture disque, aucune attente ; une erreur du traceur est avalée et comptée,
   jamais remontée. Tampon plein = les plus anciennes entrées tombent, jamais d'attente.
3. **Deux couches.**
   - **Couche A** : passerelle ↔ rigctld (protocole étendu « + »). Toujours capturée, coût négligeable.
   - **Couche B** : rigctld ↔ poste (octets CI-V, CAT ASCII). rigctld est seul maître du port série : on ne la
     voit que (a) dans les commandes brutes que la station envoie elle-même (« w FT; », « W \0xFE… », déjà dans la
     couche A, décodées par les tables du § 4), (b) en MODE DIAGNOSTIC, par le journal le plus bavard de rigctld
     (lot T4, étape 495 : durée bornée, retour automatique, temps mesurés un peu faussés). VÉRIFIÉ le 2026-12-07 sur
     un vrai rigctld Hamlib 5.0.0 : en « -vvvvv -Z » (niveau TRACE), il écrit chaque trame envoyée et reçue
     (« write_block(): TX n bytes », « read_string_generic(): RX n characters », puis le vidage hexadécimal, 16
     octets par ligne) et les bornes de chaque commande d'un client (« rigctl_parse: called », « rigctl_<fonction>
     entered », « return#n RPRT x ») ; en -vvvv (Hamlib 4.7.2) seulement des noms de fonctions. Pas de relais série
     (processus de plus dans le chemin du PTT), pas de port B (indépendant du port A, vérifié).
     Mise en œuvre (§ 9) : la passerelle n'écrit qu'une DEMANDE ; le superviseur relance rigctld.
4. **Aucun code propre à un modèle.** Les noms, rôles et la cible (récepteur ou commun) de chaque commande sont des
   DONNÉES : tables par protocole (`trxstation/cattrace/tables/`) et, pour ce qui varie d'un poste à l'autre, la
   fiche `rigspec` (lot T3).
5. **« Jamais vu » n'est pas « arrêt ».** Une valeur que la capture n'a jamais vue reste inconnue partout (façade,
   export). Une valeur vue sans savoir pour quel récepteur est « récepteur incertain », jamais rangée dans MAIN.
6. **Superviseur hors champ.** Sa sonde reste minimale et n'est pas tracée.

## 2. Une entrée de la trace

| Champ | Sens |
|---|---|
| `seq` | numéro croissant depuis le démarrage de la passerelle |
| `t`, `mono` | heure murale (affichage, export) et horloge monotone (fenêtres, durées) |
| `ms` | durée de l'échange (envoi jusqu'à RPRT) |
| `layer` | « A » (rigctld) ; « B » (octets, mode diagnostic, lot T4) |
| `origin` | module à l'origine : `relecture` (CatLink), `ptt` (toute commande « T », seul `PttController` l'écrit), `commande` (par défaut : client, menu, scan…) ; d'autres noms par `cattrace.origin("…")` |
| `cmd` | la ligne envoyée, telle quelle (« l STRENGTH », « w FT; ») |
| `name`, `op` | nom Hamlib (`get_freq`) et nature : `read`, `write`, `raw`, `meta` (réglage de rigctld, jamais le poste) |
| `arg` | nom du niveau ou de la fonction (`STRENGTH`, `NB`) |
| `vfo` | jeton de VFO passé dans la commande (`Main`, `Sub`, `VFOA`, `MainB`…), sinon absent |
| `rx` | `main`, `sub`, `common` (réglage commun au poste) ou `?` (récepteur incertain) |
| `reply` | lignes reçues (8 au plus, 200 caractères chacune) |
| `rprt` | code RPRT (0, négatif) ; absent si l'échange n'a pas abouti |
| `error` | `timeout`, `link` (connexion perdue ou fermée), `protocol` (réponse au format inattendu) |
| `cat` | commande CAT ASCII ou CI-V décodée : code, nom, récepteur, paramètres, réponse |
| `state` | `ok`, `slow`, `error`, `refused` (le poste ou Hamlib ne gère pas : RPRT -4 / -11), `anomaly`, `unknown` |
| `anomalies` | liste de codes du § 3 |

## 3. Anomalies détectées (couche A)

| Code | Règle |
|---|---|
| `rprt` | RPRT négatif autre que « non géré » (-4, -11) |
| `timeout` | pas de réponse dans le délai de la liaison |
| `link` | connexion à rigctld fermée ou perdue pendant l'échange |
| `protocol` | réponse terminée mais illisible (champ manquant) |
| `slow` | échange plus long que 500 ms (poste lent : FTDX10, piège de l'étape 285) |
| `freq_jump` | fréquence lue = précédente × 10ⁿ (n ≠ 0, à 2 % près) sans changement de fréquence commandé entre les deux : réponse décalée (incident `async=1` sous Windows) |
| `ptt_mismatch` | PTT relu, dans les 2 s qui suivent un « T x » accepté, différent de la valeur commandée |
| `reply_mismatch` | commande CAT ASCII brute dont la réponse porte un autre code (« FT; » → « FA… ») |
| `unknown_cmd` | commande, niveau, fonction ou code CAT absents des tables : gardée et montrée telle quelle |

Valeur du cache de rigctld : invisible en couche A (la station coupe le cache, étape 176) ; repérée en couche B
(lot T4) : une lecture (`get_…`) acceptée (RPRT 0) SANS aucune trame vers le poste est marquée ≈.

## 4. Récepteurs, VFO, bandes

**Modèle commun.** Un poste a 1 ou 2 récepteurs (`rigspec.receivers`), chacun avec ses VFO (A / B) et sa bande. Les
postes VHF / UHF / SHF bibandes (IC-9700, IC-9100, TS-2000) suivent le MÊME modèle :
« MAIN » et « SUB » portent alors chacun une bande (ex. 144 et 430 MHz), avec en plus, par récepteur : tonalité
(CTCSS / DCS), décalage relais, duplex ; et en mode satellite le couple émission sur l'un, réception sur l'autre.
Quatre VFO possibles (IC-7610 / IC-9700 : Main A et B, Sub A et B).

**Attribution d'une commande à un récepteur**, par ordre de confiance :
1. Jeton de VFO dans la commande (rigctld lancé en mode VFO, `--vfo`) : `Main*` → main, `Sub*` → sub ; `VFOA` /
   `VFOB` → récepteur du VFO actif (Hamlib les mappe selon le poste) ;
2. paramètre MAIN / SUB d'une commande CAT ASCII brute (table, annexe A) ou octet de sélection d'une commande CI-V
   (25 / 26 : 00 = sélectionné, 01 = l'autre ; 07 D0 / D1) ;
3. commande sans VFO sur un poste à deux récepteurs : récepteur du dernier VFO actif LU (`v`) s'il est récent et
   qu'aucun changement de VFO n'a eu lieu depuis ; sinon `?` (récepteur incertain).
   Un poste à un récepteur : tout est `main`, sauf les réglages communs.
4. Basculements de VFO faits par Hamlib (V Sub, commande, V Main) quand le poste ne permet pas de viser un
   récepteur : visibles en couche B seulement, regroupés en une ligne marquée ⇄ (lot T4).

**Commun ou par récepteur** : la table rigctld donne une valeur par défaut (`target = "rx"` ou `"common"`) ; une
fiche de poste peut la corriger (lot T3 : `[trace] common = [...]`, `per_receiver = [...]`), car elle varie
(FTDX101D : squelch et niveau du NB communs, mais NB, NR, préampli, ATT, AGC, AF, RF par récepteur ; IC-9700 :
puissance par bande).

## 5. Tampon, regroupement, débit

- Tampon circulaire en mémoire : 20 000 entrées (≈ 8 min à 40 échanges/s), réglable au lot T2.
- **Regroupement** des lectures périodiques dont la réponse n'a pas changé (« f ×240 inchangée ») : propriété de la
  VUE (le tampon garde tout) ; supprime l'essentiel du bruit.
- **Deux filtres** comme Wireshark : filtre de capture (ce qu'on garde : lot T2) et filtre d'affichage (ce qu'on
  montre). Vues rapides : tout, anomalies et changements, erreurs et lenteurs, PTT et sécurité, couche A, couche B,
  MAIN, SUB.
- Le navigateur ne reçoit qu'une page de la vue (pagination, 20 lignes/s au plus en direct, compteur « N non
  affichées »), jamais le flux.

## 6. Figer une trace (déclencheurs, arrêt automatique)

Principe de l'oscilloscope : la capture tourne toujours ; un déclencheur fige une COPIE de la fenêtre [T − 30 s,
T + 10 s] dans un fichier JSONL (`<state_dir>/traces/trace-AAAAMMJJ-HHMMSS-<motif>.jsonl`, une ligne d'en-tête puis
une entrée par ligne), écrit hors de la boucle de la passerelle.
- Déclencheurs du lot T1 (fixes) : `rprt`, `timeout`, `link`, `freq_jump`, `ptt_mismatch`, `reply_mismatch`, et
  « figer maintenant » (appel `freeze("manual")`).
- Lot T2 (réglables dans `station.toml` et la page) : latence au-dessus d'un seuil, changement d'état du PTT,
  coupure de sécurité (TOT, `rig_reported_rx`, « T 0 » du superviseur), code ORT choisi, fréquence changée sans
  commande de la station, commande précise ; fenêtre avant / après.
- Garde-fous : une trace figée au plus par minute (une rafale d'erreurs ne fait qu'un fichier), 20 fichiers au plus
  (les plus anciens supprimés), arrêt automatique par durée, nombre d'entrées ou taille (lot T2).
- Rapport de dépannage : les traces figées y sont jointes (lot T2, ajout écrit dans `docs/rapport-format.md`).
- Export pcapng et petit décodeur Lua pour ouvrir une trace dans le vrai Wireshark : lot T5, facultatif.

## 7. Affichage

- **Traceur** (lot T2, page web réservée à l'administrateur ; plus tard console web) : liste (n°, heure, Δt, couche,
  récepteur, origine, commande, rôle en clair, réponse, latence, état), détail décodé en arbre (transport, protocole
  rigctld, fonction Hamlib, trame CI-V ou CAT champ par champ), octets, déclencheurs, traces figées.
- **Façade reconstituée** (lot T3, étape 494 ; ≈ et ⇄ depuis le lot T4, étape 495, en mode diagnostic ; une
  commande que le poste refuse est « refusé par le poste » ; état d'avant la fenêtre d'une trace figée = façade
  retardée de `pre_s` copiée au déclenchement) : construite d'après la table `panel.toml` et la fiche du poste ; colonnes
  MAIN / COMMUN / SUB pour deux récepteurs ; afficheur par récepteur (VFO A / B, mode, filtre, RIT, mesures) ; états :
  marche, arrêt, valeur, jamais vu, récepteur incertain, inconnu de nos tables ; marques ◆ (changé sur le poste),
  ≈ (cache), ⇄ (basculement de VFO) ; curseur de temps dans une trace figée ; ancrée dans la page ou détachée dans
  une autre fenêtre (synchronisée par `BroadcastChannel`).
- Tous les textes affichés en 4 langues (rôles des commandes compris : les tables portent `fr` et `en` au lot T1,
  `de` et `es` au lot T2).

## 8. Lots

| Lot | Contenu |
|---|---|
| **T1** (étape 492) | capture de la couche A dans la passerelle, tampon, décodage (rigctld, CAT ASCII Yaesu, en-tête CI-V), récepteur, détection des anomalies, traces figées en JSONL ; tables rigctld, Yaesu (FTDX101D, annexe A), CI-V ; tests. Rien d'affiché. |
| **T2** (étape 493) | `[cattrace]` dans station.toml, commande `cattrace` réservée aux administrateurs (docs/protocole.md § 27), rubrique « Traceur CAT » de la page (`cattrace.js`), déclencheurs réglables (`freq_change`, `ptt_change`, commandes surveillées, coupure de sécurité, codes ORT), taille des traces, rapport de dépannage (`traces-cat/`), tables en 4 langues |
| **T3** (étape 494) | façade reconstituée (`cattrace/panel.py`, disposition `tables/panel.toml`, action `panel`) ancrée dans la rubrique ou détachée dans une autre fenêtre (`facade.html`, BroadcastChannel) ; `[trace]` des fiches de poste (`vfo_a`, `vfo_b`, `common`, `per_receiver` ; FTDX101D / MP : VFOA = MAIN, VFOB = SUB, SQL et niveau du NB communs) ; état connu au début d'une trace figée (`panel_initial`) et curseur de temps ; filtre de la capture sur un bouton |
| **T4** (étape 495) | couche B en mode diagnostic (§ 9 : demande de la page, relance de rigctld par le superviseur en réception confirmée, journal filtré `cattrace/rigctld-b.log`, lecteur de la passerelle `layerb.py`, décodeur `hamlog.py`) ; table CI-V complétée (sous-commandes 14 / 15 / 16 / 1A / 1C / 21, valeurs lues : fréquence, mode, niveaux, PTT…) ; marques ≈ (réponse sans interroger le poste) et ⇄ (basculement de VFO par Hamlib) dans la liste et sur la façade ; vues « Couche A » / « Couche B » |
| **T4 bis** (étape 498) | vues filtrées par la station sur toute sa mémoire (plus seulement la copie de la page), compteurs « anomalies · erreurs » cliquables, perte de liaison pendant une relance voulue par le mode diagnostic = « Relance prévue » (état `planned`, marqueur `diag-restart.json` du superviseur), ni erreur ni trace figée |
| T5 | export pcapng + décodeur Lua, CAT Kenwood |

## 9. Couche B : le mode diagnostic (lot T4, étape 495)

- **Demande** : un administrateur choisit une durée (1, 5, 10 ou 30 min, 30 au plus) dans la rubrique « Traceur
  CAT » et confirme ; la passerelle écrit `<state_dir>/cattrace/diag-request.json` (identifiant, échéance, compte).
  « Arrêter » efface la demande.
- **Relance** : le SUPERVISEUR compare la demande (pas échue) à ce que rigctld applique (`diag-applied.json`, écrit
  par `trx-rigctld` ou par le superviseur Windows à CHAQUE lancement) et relance rigctld quand ils diffèrent,
  SEULEMENT en réception confirmée (PTT relu à 0, passerelle sans émission), sans aucun problème ni reprise en
  cours ; deux essais au plus par cible, 30 s d'écart (rigctld lancé à part : la page reste « demandée »). Même
  chose à l'échéance ou à l'arrêt : retour au mode normal, même si la passerelle est arrêtée. Coupure de 2 à 3 s,
  comme une relance de l'échelle de reprise (la passerelle remet le poste en réception à la reconnexion).
- **Journal** : rigctld reçoit « -vvvvv -Z » ; sa sortie d'erreur passe par une tuyau vidée par `diag.Pump` : un
  fil ne fait QUE lire (file en mémoire bornée, les plus anciennes lignes tombent : rigctld n'est JAMAIS bloqué sur
  son journal, sinon « T 0 » le serait aussi), un autre écrit les seules lignes utiles (≈ 15 %) dans
  `rigctld-b.log` (20 Mo, puis renommé en `.1`) ; écriture coupée 2 min après l'échéance même sans relance.
- **Lecture** : la passerelle lit le fichier hors de sa boucle (0,5 s), le découpe en blocs (une commande d'un
  client, ou une interrogation de Hamlib lui-même) et rattache chaque bloc à l'échange de la couche A de même
  fonction dont la fenêtre le contient (le plus proche si plusieurs). Le traceur reste en lecture seule.
- **Limites** : les interrogations de Hamlib lui-même (fil d'interrogation périodique) peuvent se glisser dans une
  commande d'un client (le journal ne dit pas de quel fil vient une ligne) ; un Hamlib qui n'écrit pas les octets
  est signalé (« no_bytes ») ; journaux d'essai : `tests/data/cattrace/` (vrai rigctld 5.0.0, faux poste).

## 10. Essai sous Windows (étape 647, station 0.503.0, 2026-12-30)

- Sur la tour radio (Windows 11), dans un dossier d'état à part, sans toucher à la station d'essai du FTDX10 : VRAI
  rigctld Hamlib 4.7.2 pour Windows (64 bits), poste factice (modèle 1), port libre ; mode diagnostic lancé par
  `diag.start_logged` comme le superviseur Windows (groupe de processus à part, sans fenêtre, sortie standard dans un
  journal), arrêt par CTRL_BREAK ; dix commandes de la passerelle cinq fois.
- RÉSULTAT : le journal de Hamlib 4.7.2 a le même format que celui de 5.0.0 ; la pompe filtre (154 lignes gardées,
  aucune erreur) ; la couche B donne les 50 commandes du client, chacune avec son code de retour ; « no_bytes » comme
  prévu (le poste factice n'échange aucun octet ; les trames d'un vrai poste restent à voir). Journal gardé dans
  `tests/data/cattrace/rigctld472-windows-dummy.log` (chemin de rigctld rendu générique).
- DÉFAUT TROUVÉ ET CORRIGÉ : Windows refuse de renommer `rigctld-b.log` en `.1` (rotation à 20 Mo) pendant que la
  passerelle le lit (WinError 32). La pompe avait déjà fermé son fichier et ne le rouvrait plus : le journal du mode
  diagnostic s'arrêtait sans bruit. Désormais : même fichier rouvert, renommage réessayé au lot suivant
  (`Pump.rotate_failed`).
- Tests : `tests/test_cattrace_layerb.py` (journal de Hamlib 4.7.2, renommage refusé).
- Reste : un vrai poste sous Windows (trames, « no_bytes » ou non selon la version de Hamlib), essai de l'étape 498.

## Annexe A. FTDX101D : ce que dit la notice CAT (Yaesu « FTDX101D CAT Operation Reference Manual » 1904-A)

Relevé des 101 commandes de la notice. Une commande est de deux lettres, paramètres de longueur fixe, fin « ; ».

**Par récepteur (P1 = 0 MAIN, 1 SUB)** : AG (volume AF), AN (antenne), BC (notch auto), BP (notch manuel), BY
(occupé : deux chiffres, MAIN puis SUB, dans la réponse), CN / CT (CTCSS / DCS), CO (contour, APF), GT (AGC), IS
(décalage FI), MD (mode), NA (étroit), NB (noise blanker), NR (réduction de bruit), RL (niveau NR), OS (décalage
relais), PA (préampli / IPO), RA (atténuateur), RF (filtre de toit), RG (gain HF), SH (largeur), SM (S-mètre), VT
(présélecteur VC).
**Fréquence par récepteur, sans paramètre** : FA (MAIN), FB (SUB) ; IF (informations du MAIN), OI (du SUB).
**Combinés** (un chiffre code MAIN et SUB) : LK (verrouillage des molettes), FS (pas rapide).
**Communs** : AC (tuner), BI (break-in), KP / KR / KS / SD (manipulateur), MG (micro), ML (moniteur), MS (choix
des galvanomètres), PC (puissance), PL / PR (processeur, égaliseur), RT (clarifieur RX), XT (clarifieur TX), SQ
(squelch : P1 fixé à 0), NL (niveau du NB : P1 fixé à 0), ST (split), SY (synchronisation MAIN / SUB), VD / VG / VX
(VOX), TX / MX (émission), FT (côté d'émission : 0 MAIN, 1 SUB), VS (récepteur actif : 0 MAIN, 1 SUB), PS
(alimentation), EX (menus), RM (mesures : 1 S du MAIN, 2 S du SUB, 3 COMP … 9 TEMP).
**Échanges entre récepteurs** : AB (MAIN → SUB), BA (SUB → MAIN), SV (échange), AM / BM / MA / MB (mémoires).

Conséquences retenues : la table `yaesu_newcat.toml` porte, pour chaque code, la façon de lire le récepteur (`p1`,
`fixed_main`, `fixed_sub`, `common`, `combined`) ; squelch et niveau du NB sont COMMUNS sur ce poste alors que NB est
par récepteur (exemple type de ce que la fiche du poste doit pouvoir dire au lot T3).
