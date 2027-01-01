# Protocole client <-> station (version 1)

Référence pour tout client de la passerelle : la page web (`gateway/api/static/client.js`) et l'application Android (`android/`, à venir). Source de vérité : le code de la station (`trxstation/gateway/api/protocol.py`, `session.py`, `server.py`, `webrtc.py`) ; ce document le décrit, les exemples partagés de [`tests/protocol/`](../tests/protocol/) le prouvent (`tests/test_protocol_contract.py`).

## 1. Principes (à respecter par tout client)

- **La station décide, le client affiche.** L'état RX/TX montré est TOUJOURS `state.ptt.state` reçu de la station, jamais un état supposé après un appui.
- **PTT en toggle uniquement** : un appui = une commande `toggle`. Aucun maintien appuyé.
- **Battements** pendant toute émission (§ 5). Sans eux, la station coupe d'elle-même.
- **Toujours RX après une reconnexion** : le client ne reprend jamais une émission tout seul.
- **Rien n'est vérifié par le client seul** : toute règle (bandes, modes d'émission, TOT, opérateur sur place, température) est appliquée par la station ; un client peut prévenir, jamais autoriser.
- **Tolérance** : un client ignore un champ, un type de message ou une fonction qu'il ne connaît pas.

## 2. Connexion

| Étape | Requête | Réponse |
|---|---|---|
| Paramètres | `GET /config` | `{"protocol": 1, "ice_servers": [...], "rig_audio": [...]}` (`rig_audio` : noms des cartes son du poste, à ne pas choisir comme micro ou sortie) |
| Vie | `GET /health` | `{"ok": true}` (n'expose aucun état) |
| État avant connexion | `GET /public-status` | `{"version": "0.388.0", "rig": "on" \| "off" \| "unknown"}`, SANS authentification (écran de connexion de la page, modèle B lot F1) ; rien d'autre (ni indicatif, ni fréquence, ni client, ni émission) ; `rig` = « off » peut vouloir dire muet (Yaesu), jamais une preuve de réception ; 404 `{"error": "disabled"}` quand `[network] public_status = false` |
| Langue (station 0.236.0+) | champ facultatif `"lang"` de `POST /offer` : `fr`, `en`, `de`, `es` ou `pt` (portugais du Brésil, station 0.439.0+, fonction `lang_pt` ; autre valeur ou absent = `fr`) | les TEXTES pour l'humain envoyés à ce client suivent cette langue : `detail` des refus connus (`refus.<code>` du tronc commun), `message` des refus d'accès (403 / 503) et de `bye` (`acces.<motif>`), `detail` de `rig_notice` (catalogue d'erreurs : anglais pour `de` / `es` jusqu'au lot T8) ; depuis la station 0.238.0+ (lot T5) aussi `detail` de `power_progress` et des refus de `power_on`, `rig` du résultat de `power_on`, `detail` de `breizh_event` et des entrées de `breizh_log`, `detail` des séquences et `cause` des pannes de `freedv_event` (et de `state.freedv`), `message` du module `freedv_activity`, `state.presence.suspended.message` et le `message` précis de `bye` / du refus `station_overload` (clés `station.*` du tronc commun, fabriquées PAR CLIENT au moment de l'envoi) ; les CODES (`reason`, `error`, `event`, `kind`, `step`, `status`, `ort`) ne changent jamais, ni `state.presence.suspended.reason` ; restent en français : `detail` technique d'un refus sans code connu, refus renvoyés par les modules (présence, monitoring, SDR, diffusion), entrées du journal de Breizh écrites avant un redémarrage de la station, détails techniques glissés dans un texte (message d'exception, nom de port) ; un client français reçoit exactement les textes d'avant. Depuis la station 0.243.0+, la commande `set_lang` change cette langue en cours de connexion (fonction `set_lang`). MODULES : un module envoie le CODE de son texte et ses variables dans `_texts` (`{"champ": {"key": "station.…", "fields": {…}}}`, à côté du texte français du champ) ; la passerelle fabrique le texte pour chaque client et ne transmet jamais `_texts` |
| Textes (station 0.235.0+) | `GET /i18n/client.<langue>.json` (`fr`, `en`, `de`, `es`, `pt` depuis 0.439.0) | tronc commun des textes des clients : `{"refus.<code>": texte, "coupure.<code>": texte, …}`, champs `{nom}` ; liste fermée, sans authentification (aucun secret) ; l'application en embarque une copie |
| Offre WebRTC | `POST /offer {"client_id", "password", "sdp", "type"}` | `{"sdp", "type"}` ; `400 bad_request`, `401 unauthorized` (même réponse quelle que soit la cause), `503 busy` (4 clients au plus, station sans `[access]`), `500 server_error` ; mot de passe JUSTE mais accès refusé (station 0.71.0+, § 13) : `403` ou `503` avec `{"error": motif, "message": texte à afficher}` ; station 0.247.0+ : `client_id` accepté SANS tenir compte des majuscules (« PC » ouvre le compte « pc ») ; station 0.294.0+ (étape 405) : PAGE DE SECOURS à la place du silence : `503` `{"error": "safe_mode" | "no_account", "code": "ORT-8008" | "ORT-9710", "message": texte dans la langue du navigateur (`Accept-Language`)}` pour TOUTE requête autre que GET (dont `/offer`) quand la station est mise en sécurité (réponse du SUPERVISEUR, passerelle arrêtée) ou n'a aucun compte (réponse de la passerelle sans API) ; `GET /safe-mode.json` (ou `/fallback.json`) rend le même objet, tout autre GET une page HTML en 503 ; aucune commande possible (`trxstation/fallback_page.py`) ; station 0.504.0+ (étape 648) : un `POST` (dont `/offer`) avec `client_id` et `password` d'un compte OPÉRATEUR actif et non expiré (même vérification et même freinage des essais que la passerelle) reçoit en plus `"detail": {"reason": cause relevée par le superviseur (120 caractères au plus, en français), "since": heure de la mise en sécurité en secondes Unix ou null}` et un `message` qui cite la cause juste après le titre ; tout autre appelant (visiteur, compte coupé, mot de passe faux, GET) reçoit seulement l'état et le code |

- HTTPS obligatoire hors de la boucle locale (`docs/acces-distant.md`). Certificat auto-signé : le client l'**épingle** par son empreinte SHA-256, affichée par `trx-setup --empreinte` et openRemoteTRX Console menu 4.1 (format `AB:CD:…`, 32 octets). Jamais de « faire confiance à tout ».
- Freinage des mots de passe faux : par origine (5/min) et par compte (30/15 min).
- Une offre acceptée qui ne se connecte pas en 20 s est abandonnée.
- Rôle du compte (`operator` ou `listener` = visiteur en réception seule) : décidé par la station (`[[clients]] role`), annoncé dans `hello.role` (§ 13).

## 3. Transport WebRTC

- **Audio** : une piste dans chaque sens, Opus 48 kHz mono. Le client envoie toujours sa piste micro ; la station n'en fait passer le son au poste que pour le propriétaire de l'émission, porte ouverte (`state.audio.gate_open`). Traitement du micro : pas de contrôle automatique de gain ; annulation d'écho et réduction de bruit selon le profil choisi par l'utilisateur (pièce calme, pièce bruyante, micro-casque avec ou sans réduction de bruit, personnalisé). La station garde 60 ms de réserve avant de jouer le son d'émission vers le poste (gigue du réseau) ; `state.audio.tx_underruns` compte les trous restants (réseau en retard), `tx_overruns` le son jeté car arrivé trop tard (depuis 0.58.0). Son reçu (depuis 0.227.0) : `state.audio.rx_db` inclut le gain `rx_gain_db` de la station (et peut dépasser 0 dBFS : saturation évitée par le limiteur) ; `rx_limiter` (limiteur du son reçu en service, crête à −1 dBFS) et `rx_limited` (trames baissées par ce limiteur) sont informatifs.
- **Canal `control`** (ouvert par le client, ordonné, fiable) : JSON, un objet par message, dans les deux sens.
- **Canal `spectrum`** (facultatif, ouvert par le client, `ordered: false`, `maxRetransmits: 0`) : balayages du spectre HF en binaire (§ 8).
- Limites : 2 048 octets par commande (sauf `layout_save`, `bug_report`, `net_backlog`, `sdr` et `sstv_upload` (49 000 octets, étape 617), reconnus à leur début `{"cmd":"layout_save"` / `{"cmd":"bug_report"`… : le client doit écrire `cmd` EN PREMIER), 64 ko au plus par message (aiortc), 30 messages/s par client (`error rate_limited` au-delà).

## 4. Versions et fonctions annoncées

- `PROTOCOL_VERSION` = 1, annoncée par `GET /config` et `hello.protocol`.
- **Ajout** (commande, champ, type de message, code, fonction) : la version NE change PAS ; les clients ignorent ce qu'ils ne connaissent pas.
- **Retrait ou changement de sens** : version + 1 ; la station accepte encore l'ancienne pendant au moins une version de l'application. Un client qui ne connaît pas la version annoncée le dit à l'utilisateur et reste en réception.
- **`hello.features`** : liste des fonctions offertes par CETTE station. Un client montre une fonction parce qu'elle y figure, jamais d'après un numéro de version.
  - toujours : `ptt`, `frequency`, `mode`, `squelch`, `functions`, `levels`, `local_release`, `i18n` (station 0.236.0+ : textes dans la langue annoncée par `/offer` `lang`, § 2), `set_lang`, `tx_origin`, `lang_pt` (station 0.439.0+ : langue `pt` acceptée par `/offer` et `set_lang` ; une station sans `lang_pt` refuse `set_lang` `pt` et prend le français pour `/offer` `pt` : l'application lui demande alors l'anglais) ;
  - selon la station : `memories`, `layouts`, `spectrum` (second port CI-V actif), `beeps`, `bug_report`, `selcall` (`[selcall] enabled`, depuis 0.61.0), `selcall_send` (appel manuel et trame de fin, depuis 0.63.0 ; un client n'offre « Envoyer SELCALL » que si la station l'annonce), `selcall_calibrate` (niveau de la trame et réglage automatique, depuis 0.64.0), `presence` (rôles, pseudos et `state.presence`, depuis 0.71.0 : § 13), `host` (santé de la machine `state.host` et synthèse `host_info`, depuis 0.83.0 ; jamais annoncé à un visiteur), `voice_profiles` (profils d'égaliseur de l'opérateur rangés sur la station, depuis 0.86.0 ; jamais annoncé à un visiteur), `swr` (mesure de TOS, depuis 0.90.0, `[swr] enabled` ; jamais annoncé à un visiteur), `replay` (rediffusion d'un enregistrement, depuis 0.91.0 : `hello.replay`), `breizh` (Breizh Audio Box dans la chaîne d'émission, depuis 0.100.0, `[breizh] enabled` ; jamais annoncé à un visiteur : § 14), `sdr` (waterfall du module SDR, depuis 0.140.0, `[sdr] enabled` et module « sdr » ; jamais annoncé à un visiteur : § 18), `sdr_audio` (son du SDR sur une seconde piste, depuis 0.142.0 : seulement si l'offre du client prévoit une seconde réception audio ; § 18), `remote_console` (lien vers openRemoteTRX Console sur le réseau, depuis 0.178.0, `[remote_console] enabled`, opérateurs marqués `admin` seulement : `hello.remote_console`), `diffusion` (diffusion en direct vers un serveur Icecast, depuis 0.189.0, `[diffusion] enabled` et module « diffusion » ; jamais annoncé à un visiteur : § 20), `diffusion_sdr` (diffusion depuis le SDR et arbitre du SDR, depuis 0.371.0, modules « diffusion » et « sdr » ; § 20.1), `analysis` (diffusion avec analyse du signal, depuis 0.378.0, `[diffusion] analysis` ; § 20.2).
- `hello.version` : version du logiciel de la station (affichage seulement).

## 5. Émission : états, battements, coupures

`state.ptt.state` : `RX`, `KEYING` (prise en cours), `TX`, `UNKEYING` (coupure en cours). **KEYING, TX et UNKEYING s'affichent comme une émission.** `owner` = compte qui émet (`null` sinon).

- `toggle` : en RX, demande la prise d'émission (refus possibles § 7) ; dans tout autre état, coupe. Par son propriétaire : fin normale (avec le bip de fin si réglé) ; par un autre client : coupure immédiate.
- `stop` : coupure immédiate, jamais refusée, idempotente, par n'importe quel client.
- **Battements** : `{"cmd":"heartbeat"}` toutes les **400 ms**, dès l'envoi de `toggle` et tant que le client est propriétaire d'une émission. La station attend un battement toutes les 500 ms (`[safety] heartbeat_interval_ms`) et coupe après 2 s sans battement (`heartbeat_timeout_ms`). Aucune réponse n'est envoyée aux battements. Ils partent du composant qui possède la connexion (service Android), jamais d'un écran.
- **TOT** : `tot_remaining_s` (secondes restantes, `null` hors émission), `tot_warning` vrai 10 s avant la coupure.
- **Dernière coupure** `last_cut_reason` : `toggle`, `stop`, `tot`, `heartbeat`, `client_disconnected`, `cat_down`, `rig_silent`, `rig_overheat`, `audio_lost` (carte son du poste perdue pendant l'émission), `frequency_changed`, `mode_changed`, `split_changed`, `tx_side_changed` (côté d'émission MAIN / SUB ou sa fréquence changé, poste à deux récepteurs, depuis 0.287.0) (split mis ou ôté sur le poste pendant l'émission), `xit_changed` (ΔTX changé pendant l'émission), `rptr_changed` (décalage relais DUP+ / DUP- changé pendant l'émission, depuis 0.290.0), `rig_reported_rx`, `ptt_write_failed`, `rig_did_not_key`, `spectrum_port_keyed`, `startup`, `shutdown`.
- **`fault`** : `unkey_failed` = la station n'a pas pu confirmer le retour en réception ; émission refusée jusqu'à intervention sur la station. À afficher en alerte.
- **Opérateur sur place** : `local_remaining_s` (secondes pendant lesquelles le PTT à distance reste refusé, `null` = libre), `local_reason` (`tx`, `frequency`, `mode`), `local_tx` (émission au micro du poste EN COURS) ; dans `result` seulement (instantané complet) : `local_present` (émission locale avec un opérateur PRÉSENT, d'après une action sur le poste : sert au superviseur, à ignorer par les clients). `local_release` (« Reprendre la main ») n'est proposé que si `local_remaining_s` n'est pas `null` ET `local_tx` est faux.
- **Température** : `temp_alert` (`""`, `warn`, `hot` = émission refusée et coupée), `temp_c` (`null` si le poste ne la donne pas).

## 6. Commandes (client -> station)

Forme : `{"cmd": "<nom>", "id": <entier facultatif>, ...}`. `id` est le **numéro de la requête**, repris dans `result` ; l'identifiant d'une mémoire s'appelle `memory_id`. Toutes les commandes sauf `heartbeat`, `net_ping`, `net_pong` et `net_report` reçoivent un `result`.

| Commande | Paramètres | Effet, `result` en cas de succès |
|---|---|---|
| `toggle` | `origin` facultatif (`app`, `auto`, `web`, station 0.411.0+ ; un client ne l'envoie que si `hello.features` contient `tx_origin`, 0.412.0+ : une station plus ancienne refuse un champ inconnu de `cw_arm`) | prise ou coupure (§ 5) ; `ptt` (instantané, § 9) ; `origin` dit d'où vient la prise (application, Android Auto, page web) pour les SEULES statistiques d'usage, jamais pour autoriser ou refuser ; absent = « autre » ; autre valeur : `invalid_params` |
| `stop` | — | coupure ; `ptt` |
| `heartbeat` | — | battement (aucune réponse) |
| `get_state` | — | `state` (même contenu que le message `state`) |
| `local_release` | — | reprendre la main (opérateur sur place) ; `ptt` |
| `set_frequency` | `hz` entier 1 à 10^10 | refusé hors RX confirmé (`tx_active`) |
| `set_mode` | `mode` (`[A-Za-z0-9-]{1,16}`), `passband` entier 0 à 20 000 (0 = largeur par défaut) | refusé hors RX confirmé |
| `set_squelch` | `value` nombre 0 à 1 | squelch du poste |
| `set_function` | `name` parmi `NR NB AIP COMP TUNER ANF MN RIT XIT`, `on` booléen | refusé pendant l'émission ; `XIT` = ΔTX (décale la fréquence d'ÉMISSION) |
| `set_offset` | `name` `RIT` ou `XIT`, `hz` entier (±99 999, resserré au « Max RIT/XIT » du poste : ±9 999 sur l'IC-7300MK2 ; RIT : ±500 Hz au plus depuis 0.81.0, `max_rit_hz` du descripteur) | décalage du clarifieur ; refusé pendant l'émission ; sur l'IC-7300 le RIT et le ΔTX partagent le même décalage |
| `set_level` | `name`, `value` : `RFPOWER` parmi 0.05 0.1 0.25 0.5 0.8 1 ; `AGC` 0-6, `PREAMP` 0-30, `ATT` 0-60 (entiers) ; `NR` 0-1, `NB` 0-10 (nombres) | refusé pendant l'émission ; le squelch passe par `set_squelch` |
| `memory_save` | `name` (1 à 40 caractères imprimables), `hz`, `mode`, `favorite` booléen, `memory_id` facultatif (`[a-z0-9]{1,16}`, remplace) | `memory` ; message `memories` diffusé à TOUS les clients |
| `memory_delete` | `memory_id` | `ok` faux + `unknown_memory` si absente |
| `memory_recall` | `memory_id` | mode puis fréquence ; `memory` |
| `layout_get` | — | `profile`, `source`, `warnings` (mise en page de CE compte) |
| `layout_save` | `profile` objet (`docs/mises-en-page.md`) | `warnings` ; `layout_invalid` + `errors` si refusé |
| `layout_reset` | — | profil par défaut ; comme `layout_get` |
| `spectrum_set` | `name` parmi `mode`, `span`, `ref`, `speed`, `filter`, `filter_widths`, `filter_width` ; `value` : texte (mode, speed), entier (span 1 à 10^6, filter 1 à 3), dB (ref, ±100), `null` (filter_widths), `{filter: 1 à 3, hz: 50 à 10 000}` (filter_width) | `settings` relus ; refusé hors réception ; depuis 0.285.0 (Icom, port B) : `filter_widths` lit les largeurs des TROIS préréglages du mode en cours (le poste passe un instant sur chacun, le préréglage du départ est toujours remis), `filter_width` en écrit une (un palier de `settings.filter_steps`) puis relit les trois ; `settings.filter_widths` = [FIL1, FIL2, FIL3] en Hz et `settings.filter_steps` = paliers du mode, `null` en FM (largeurs fixes) et dès que le mode change |
| `spectrum_watch` | `on` booléen | balayages envoyés à CE client seulement vue HF ouverte (`true` à l'ouverture, `false` à la fermeture) ; `on` |
| `beeps_set` | parmi `roger_enabled`, `link_lost_enabled` (booléens), `roger_tone` (`600` `800` `1000` `1500` `2000` `2500` `duo`), `roger_pattern` (1 à 3) | `settings` ; message `beeps` diffusé à tous |
| `selcall_activate` | `code` (texte de 3 à 8 chiffres) | `status` ; arme le squelch SELCALL de la station (VEILLE : plus aucun son reçu jusqu'à l'appel de ce code) ; message `selcall` diffusé à tous |
| `selcall_rearm` | — | `status` ; OUVERT -> VEILLE (même code) |
| `selcall_deactivate` | — | `status` ; son reçu normal |
| `selcall_options` | `filter_mode` (`mute`, `attenuate`, `chime`), `attenuation_db` (6 à 60) `send_on_tx_end` (booléen : trame émise en fin d'émission à la place du roger bip) et/ou `tx_level_dbfs` (niveau de la trame, -30 à -1, arrondi à 0,5 dB) | `status` |
| `selcall_calibrate` | — | `ptt` ; réglage automatique du niveau de la trame d'après l'ALC : ÉMISSION par ce client (mêmes refus que `toggle`), micro fermé, ton de 1 000 Hz par paliers de 2 dB (1,2 s chacun) depuis -30 dBFS ; arrêt dès que l'ALC décolle de son niveau de départ (+10 %) ou dépasse 50 % ; niveau retenu = dernier palier propre - 2 dB, enregistré ; progression dans `status.sending`, résultat dans `status.calibration` ; annuler = `stop` |
| `selcall_send` | `origin` facultatif (comme `toggle`) | `ptt` ; appel SELCALL manuel : ÉMISSION par ce client (mêmes refus que `toggle`, plus `selcall_not_armed`, `selcall_too_long`), micro du client fermé, trame du code armé `manual_repeat` fois ; progression dans `status.sending` ; annuler = `stop` ; fin : `last_cut_reason` `selcall_sent` (ou `selcall_timeout`, `selcall_failed`). Le client envoie ses battements comme pour toute émission dont il est propriétaire |
| `listener_kick` | `account` (identifiant d'un compte visiteur) | OPÉRATEUR seulement (station 0.73.0+) : déconnecte ce visiteur (`bye kicked`) ; refus `unknown_listener` s'il n'est pas un visiteur connecté. Il peut se reconnecter : pour l'en empêcher, désactiver son compte (openRemoteTRX Console menu 4.2) |
| `host_info` | — | OPÉRATEUR seulement (station 0.83.0+, fonction `host`) : synthèse du matériel de la station ; réponse `sections` = `[{title, rows: [[libellé, valeur], ...]}]` déjà rédigées en français (machine, charge en ce moment, station, son), affichées telles quelles ; depuis 0.264.0, une dernière section « Services en ligne » dans la LANGUE DU CLIENT (relais de la présence et du monitoring, serveur de diffusion, alertes ntfy : dernier échange, temps de réponse, échec en cours avec son code ORT ; seulement les fonctions en service, adresse ntfy jamais montrée) ; ni numéro de série, ni adresse IP ou MAC, ni chemin de port série ; n'agit sur rien |
| `voice_profiles` | — | OPÉRATEUR seulement (station 0.86.0+, fonction `voice_profiles`) : profils d'égaliseur et d'effets de voix du COMPTE ; réponse `profiles` = `[{name, settings}]` dans l'ordre d'enregistrement (`settings` : format de `voice.js` / `docs/egaliseur-voix.md`, sans le champ `format`) ; n'agit sur rien |
| `voice_profile_save` | `name` (1 à 32 caractères imprimables), `settings` (objet) | OPÉRATEUR seulement : crée le profil ou remplace celui du même nom (majuscules ignorées) ; 10 profils au plus par compte (refus `voice_profile_refused` avec `detail`) ; la station borne les réglages comme `voice.js validate` ; message compact sous 2 048 octets ; réponse `profiles` |
| `voice_profile_delete` | `name` | OPÉRATEUR seulement : supprime le profil (`voice_profile_refused` s'il n'existe pas) ; réponse `profiles` |
| `swr_plan` | `low_hz`, `high_hz` (entiers), `points` (2 à 200), `power_pct` (1 à 100, plafonné par `[swr] max_power_pct`) | OPÉRATEUR seulement (station 0.90.0+, fonction `swr`) : plan de la mesure de TOS SANS rien émettre (`docs/tos-cahier-des-charges.md`) ; réponse `plan` (`low_hz`, `high_hz`, `step_hz` lisible, `points` [`{hz, status}`, `status` = `pending` ou `out_of_band`], `amateur_only`, `fm_mode`, `power_pct`, `power_w`, `max_power_pct`, `settle_s`, `calibration_needed`, `estimated_s`) et `choices` (derniers choix du compte) ; refus `swr_bad_range`, `swr_too_many_points`, `swr_out_of_band` |
| `swr_start` | comme `swr_plan` | OPÉRATEUR : lance la mesure ; CHAQUE point est une prise d'émission NORMALE de ce client (mêmes refus que `toggle`, battements exigés, TOT, porte audio FERMÉE) ; mode FM permis par `tx_modes` (`FM`, `PKTFM`, `FM-D`), coupleur coupé, puissance demandée ; étalonnage du temps de lecture au premier usage d'un modèle ; toute coupure (STOP de n'importe quel client, TOT, battement, déconnexion...) arrête la mesure, jamais de reprise ; poste remis en état (relu) ; réponse `plan` puis messages `swr` ; pendant la mesure, les réglages du poste sont refusés à tous (`swr_busy`), STOP reste toujours possible ; refus `swr_busy`, `swr_no_fm_mode`, `swr_unavailable`, `tx_active` |
| `swr_cancel` | — | OPÉRATEUR : arrête la mesure (coupure immédiate, puis remise en état) |
| `swr_last` | — | OPÉRATEUR : dernière mesure rangée sur la station (`last`, résultat comme `swr.result`, ou `null`) et `choices` |
| `listeners_open` | `on` (booléen) | OPÉRATEUR seulement (station 0.74.0+) : commutateur « Écoute des visiteurs », mémorisé sur la station, FERMÉ par défaut ; `false` déconnecte les visiteurs présents (`bye listeners_closed`) ; `true` refusé (`listeners_off`) si `[access] max_listeners` vaut 0 ; réponse `open` |
| `listeners_reopen` | — | OPÉRATEUR seulement (station 0.73.0+) : rouvre l'écoute des visiteurs suspendue par une surcharge ; refus `still_overloaded` (avec `detail`) tant que la station n'est pas nettement revenue sous les seuils |
| `bug_report` | `text` non vide, 30 000 caractères au plus, relu par l'utilisateur, sans mot de passe | `name` du fichier rangé sur la station |
| `breizh_set` | `return_gain_db` (−20 à +6, pas de 0,5) et/ou `bypass` (booléen : « Direct ») ; au moins un | OPÉRATEUR seulement (station 0.100.0+, fonction `breizh`, § 14) : volume retour après Breizh et commutateur « Direct », enregistrés sur la station, pris à la PROCHAINE émission (jamais pendant) ; réponse `breizh` (comme `state.breizh`) ; message `breizh_event` `bypass` / `unbypass` ; refus `breizh_unavailable`, `breizh_storage_error` |
| `breizh_reactivate` | — | OPÉRATEUR : reprendre Breizh après un repli, à la prochaine émission ; réponse `pending` (vrai : attend que Breizh réponde) et `breizh` ; refus `breizh_unavailable` |
| `breizh_log` | — | OPÉRATEUR : journal de la liaison, réponse `entries` = 50 derniers `{t, event, detail}` (`t` : heure UTC ISO 8601) |
| `net_ping` | `seq` (0 à 2^31-1), `t` (horloge monotone du client, ms entières), `w` facultatif (heure Unix du client en ms, toutes les 60 s) | sonde réseau (station 0.106.0+, fonction `netprobe`, § 15) : la station répond aussitôt par le message `net_pong` (aucun `result`) ; admis pour un visiteur |
| `net_pong` | `seq`, `t` (repris du `net_ping` de la station), `tr` (horloge monotone du client à la réception, ms) | écho d'un `net_ping` de la station (aucune réponse) ; admis pour un visiteur |
| `net_report` | `report` : résumé de 10 s du client (§ 15) | aucune réponse ; enregistré pour un opérateur, sert seulement au niveau de l'indicateur pour un visiteur |
| `net_backlog` | `reports` : 90 résumés au plus ; message reconnu à son début (`{"cmd":"net_backlog"`, `cmd` en PREMIER), 60 000 octets au plus | OPÉRATEUR : 10 dernières minutes après une reconnexion ; réponse `count` |
| `net_stats` | `days` (1 à 90, défaut 30), `device` facultatif (identifiant d'appareil ou `""` = tous) | OPÉRATEUR : statistiques de la vue « Qualité du réseau » ; réponse `stats` (§ 15) |
| `net_clear` | — | OPÉRATEUR : « Tout effacer » l'historique réseau (pas les seuils choisis) |
| `net_thresholds` | `net_type` (`lan`, `wifi`, `4g`, `5g`, `mobile`, `unknown`) et `rtt_warn`, `rtt_alert` (20 à 5 000 ms), `loss_warn`, `loss_alert` (0,1 à 100 %), orange < rouge ; ou `reset: true` | OPÉRATEUR : seuils de l'indicateur choisis pour ce type de réseau (priment sur `station.toml`) ou retour aux valeurs de départ ; réponse `thresholds` (tous les seuils choisis) |
| `net_vpn_ignore` | `address` (adresse IP) | OPÉRATEUR : ne plus avertir d'un profil VPN partagé pour cette adresse |
| `net_export` | `part` (0 à 99 ; 0 = fabriquer un nouvel export) | OPÉRATEUR (station 0.109.0+) : export ANONYME des 30 derniers jours (zip : `rapport.html`, `donnees.json`), par morceaux ; réponse `name` (nom de fichier), `part`, `parts`, `size` (octets du zip), `data` (36 000 octets au plus, en base64) ; le client demande `part` = 1, 2… jusqu'à `parts` - 1 et assemble |
| `friends` | `action` (une de `view`, `stats`, `pseudo`, `texts`, `shack_for`, `shack_cancel`, `shack_rules`, `create`, `invite`, `join`, `leave`, `delete`, `exclude`, `role`, `share`, `rename`, `qsy_mark`, `qsy_back`), `args` (objet, 1 500 octets au plus, vérifié par le module) | OPÉRATEUR (station 0.118.0+, fonction `friends`, § 16) : présence de groupe, relayée au module « presence » ; réponse `action`, `data` (résultat de l'action) ; refus : `reason` du module ou `friends_unavailable` |
| `freedv_set` | `on` (booléen) | OPÉRATEUR (station 0.122.0+, fonction `freedv`, § 17) : mode FreeDV de la station en RÉCEPTION (voix décodée vers tous les clients, visiteurs compris) ; n'agit JAMAIS sur le poste ; refusé pendant toute émission (`freedv_tx`) ; réponse `freedv` (état comme `state.freedv`) ; refus : `freedv_unavailable`, `freedv_tx`, `freedv_missing` (décodeur introuvable), `freedv_storage_error` |
| `digital_calibrate` | — | OPÉRATEUR (station 0.455.0+, fonction `digital_calibrate`, § 32) : étalonnage du niveau d'émission numérique ; UNE ÉMISSION de ce client (mêmes refus que `toggle`, battements, TOT), micro FERMÉ, tonalité de 1 500 Hz par paliers ; réponse `plan` ; progression et résultat en messages `digital_calibration` ; refus : `digital_cal_unavailable`, `digital_cal_busy`, `digital_cal_mode`, `digital_cal_too_long`, `tx_active`, `swr_busy` ; annuler = `stop` |
| `digital_check` | — | OPÉRATEUR (station 0.457.0+, fonction `digital_check`, § 32) : contrôle des réglages du poste avant une émission numérique ; LECTURE SEULE, en réception ; refus `digital_uncalibrated`, `digital_settings_changed`, `digital_recalibrate`, `digital_settings_unknown` avec `changed` |
| `digital_mod_level_set` | — | OPÉRATEUR (station 0.466.0+, fonction `digital_mod_level`, § 32) : niveau d'entrée du poste (`hello.digital.mod_level`, USB MOD Level) mis à la valeur conseillée (50 %) sur un bouton EXPRÈS ; en réception seulement ; jamais d'émission ; réponse `label`, `before_pct`, `after_pct`, `changed`, `calibration` ; refus `digital_mod_level_manual` (poste pas qualifié en écriture, `detail` = chemin du menu), `digital_mod_level_failed`, `digital_cal_busy`, `tx_active`, `rig_off`, `cat_error` |
| `ft8_set` | `on` (booléen) | OPÉRATEUR (station 0.449.0+, fonction `ft8`, § 31) : mode FT8 de la station ; en entrant, le poste est mis dans le mode numérique (`hello.ft8.mode`) et, dans une bande radioamateur, sur sa fréquence FT8, par les commandes ordinaires (mêmes refus qu'un changement de mode) ; réponse `ft8` (état comme `state.ft8`) ; refus : `ft8_unavailable`, `ft8_tx`, `ft8_busy`, `ft8_engine` |
| `power_on` | `how` facultatif : `connect` (allumage à la connexion, défaut des clients) ou `button` | OPÉRATEUR (station 0.222.0+, fonction `power`, § 21) : allume le poste après vérification des ports série ; étapes envoyées par des messages `power_progress` ; réponse `result` (`on` ou `already_on`), `seconds`, `rig`, `power` ; refus : `reason`, `ort`, `step`, `detail` (§ 21) ; n'émet jamais |
| `power_off` | `confirm` = `true` (exigé) | OPÉRATEUR (fonction `power`, § 21) : éteint le poste, refusé pendant toute émission et quand le poste est utilisé sur place ; réponse `power` |
| `sqlvox_sample` | `label` = `voice` ou `other` | OPÉRATEUR (station 0.368.0+, fonction `sqlvox_bench`, § 28) : la station garde les 10 dernières secondes REÇUES avec cette étiquette ; réponse `name`, `seconds`, `count`, `max` ; refus `sqlvox_bench_off`, `sqlvox_bench_tx` (émission en cours), `sqlvox_bench_busy` (2 s entre deux), `sqlvox_bench_short` (moins de 3 s reçues), `sqlvox_bench_full`, `sqlvox_bench_disk`, `sqlvox_bench_storage` ; réception seule |
| `wol_probe` | aucun | OPÉRATEUR (station 0.319.0+, fonction `wol`, § 23) : la station sonde chaque équipement de la liste (ping, sinon connexion TCP) ; réponse `states` = {MAC: `on` / `off` / `unknown`}, la station toujours `on`, résultat gardé 3 s ; n'agit jamais sur le poste |
| `host_shutdown` | `confirm` = `true` (exigé) | ADMINISTRATEUR (station 0.319.0+, fonction `host_shutdown`, § 23) : arrêt du PC de la station ; refus `host_not_admin`, `host_wol_unknown` / `host_wol_wifi` / `host_wol_unarmed` (la station ne pourrait pas être rallumée), `tx_active`, `host_rig_on` (TRX allumé sans extinction à distance), refus de `power_off`, `host_request_failed` (ORT-8035) ; réponse `rig` = `off`, `absent` ou `switched_off` (éteint d'abord par la station) ; puis `bye host_poweroff` à tous les terminaux et alerte ORT-8034 ; ne fait que couper |
| `rig_settings_apply` | `ids` : 1 à 16 identifiants reçus dans `rig_settings` (aucune valeur) | OPÉRATEUR (station 0.328.0+, fonction `rig_settings`, § 24) : la station règle ces réglages de menu du poste pour le distant (valeur de la fiche du poste), puis les remet comme avant à la fin ; réponse `switched`, `failed` (identifiants) ; refus `rig_settings_unavailable`, `rig_settings_never` (station réglée sur « jamais »), `rig_settings_nothing` (aucun réglage modifiable par la station), `rig_settings_file`, `tx_active`, `rig_off`, `cat_error` ; jamais pendant une émission |
| `scan_start` | `source` (`memories` par défaut, ou `range`), `favorites_only`, `step_hz` (500 à 100 000, plage avec un pas), `dwell_ms` (100 à 5 000), `hang_s` (0 à 60), `resume` (`resume` ou `stop`), `spectrum` (vrai = scan guidé par le waterfall, avec `source` = `range`, station 0.334.0+, fonction `scan_spectrum`), `acquire_s` (10 à 60, défaut 20) et `present_s` (5 à 60, défaut 10) du cycle guidé (station 0.339.0+) | OPÉRATEUR (station 0.333.0+, fonction `scan`, § 25) : scan RÉCEPTION SEULE piloté par la station dans la plage de la fréquence du poste ; réponse `scan` = plan (plage, canaux, avertissement `sideband`) ; refus `scan_unavailable`, `scan_spectrum`, `scan_busy`, `scan_tx`, `scan_local`, `scan_range`, `scan_step`, `scan_too_many`, `scan_no_channels`, `scan_file`, `scan_tuner`, `rig_off`, `cat_down` |
| `scan_stop` | — | OPÉRATEUR : arrête le scan ; la réponse arrive APRÈS la remise en état (coupleur, CAG relus) |
| `scan_skip` | — | OPÉRATEUR : canal suivant (pendant l'écoute d'un signal) |
| `scan_return` | — | OPÉRATEUR, scan arrêté : retour à la fréquence et au mode du lancement ; réponse `home` ; refus `scan_busy`, `scan_no_home` |
| `wol_wake` | `mac` : adresse MAC d'un équipement de la liste `wol` (sinon `invalid_params`) | OPÉRATEUR (station 0.318.0+, fonction `wol`, § 23) : la station envoie le paquet magique sur son réseau local ; réponse `name`, `sent` (envois réussis) ; refus `wol_unavailable`, `wol_unknown` (MAC absente de la liste), `wol_send_failed` ; n'agit jamais sur le poste |
| `set_lang` | `lang` : `fr`, `en`, `de`, `es` ou `pt` (`pt` : station 0.439.0+, fonction `lang_pt` ; sinon `invalid_params`) | station 0.243.0+, fonction `set_lang` (toujours annoncée) : change la langue des textes que la station envoie à CE client (même rôle que `lang` de `POST /offer`), sans se reconnecter ; admise pour un VISITEUR (sa propre langue) ; n'agit ni sur le poste ni sur les autres clients ; réponse `lang` (langue retenue). Le client ne la refuse pas pendant une émission, mais l'application et la page ne changent pas de langue pendant une émission |
| `cw_arm` | `mode` (`A`, défaut), `wpm` (5 à 40, défaut 20), `tone_hz` (300 à 1200), `delay_ms` (150 à 500, dans les bornes de `[cw]`), `align` (booléen), `interface` (`straight`, `iambic_a`, `iambic_b`, `single_lever`), `net` (`wifi`, `cellular`, `ethernet`, `vpn`, `other`), `origin` (comme `toggle`, station 0.411.0+) ; tout autre champ : `invalid_params` | station 0.301.0+, OPÉRATEUR, fonction `cw` (§ 22) : prise d'émission NORMALE (mêmes refus que `toggle`, battements, TOT), micro FERMÉ ; réponse `cw` (`carrier_hz`, `tone_hz`, `delay_ms`, `mode`…) et `ptt` ; refus `cw_unavailable`, `cw_busy`, `cw_mode`, `cw_carrier_changed`, `out_of_band` (porteuse ou fréquence affichée), `tx_active` et ceux de `toggle` |
| `cw_disarm` | aucun | station 0.301.0+ (§ 22) : fermeture adoucie de la tonalité puis retour en réception ; sans effet si ce client n'a pas armé ; `toggle` du propriétaire armé fait de même ; réponse `ptt` |

## 7. Réponses et erreurs

- `{"type":"result","id":N,"ok":true, ...}` : succès, champs selon la commande.
- `{"type":"result","id":N,"ok":false,"reason":"…","detail":"…"}` : refus. `detail` est un texte pour l'humain, `reason` un code stable :
  - émission : `not_idle`, `unknown_client`, `fault_latched`, `starting`, `tx_disabled` (aucune bande autorisée), `cat_down`, `cat_error`, `local_active`, `local_tx`, `rig_hot`, `audio_missing` (carte son du poste absente : la station la recherche toute seule), `cooldown`, `ptt_unreadable`, `cancelled`, `rig_already_tx`, `mode_not_allowed`, `out_of_band` (vérifié sur la fréquence d'ÉMISSION : en split celle de l'autre VFO, décalée du ΔTX s'il est en service et du décalage relais DUP+ / DUP-), `split_unreadable`, `rptr_unreadable` (décalage relais en service mais illisible, ou écart relu à 0, depuis 0.290.0), `tx_side_unreadable` (poste à deux récepteurs : côté d'émission ou sa fréquence illisible, depuis 0.287.0), `xit_unreadable` (split ou ΔTX déclarés par le poste mais illisibles : en cas de doute, pas d'émission), `ptt_write_failed`, `rig_did_not_key` ;
  - réglages : `tx_active` (pas en RX confirmé), `invalid`, `rig_error`, `cat_down` ;
  - poste éteint ou qui s'allume (station 0.222.0+) : `rig_off`, `power_busy` (émission et réglages) ;
  - fonctions absentes ou en panne : `memories_unavailable`, `unknown_memory`, `storage_error`, `layouts_unavailable`, `layout_invalid`, `layout_storage_error`, `spectrum_unavailable`, `beeps_unavailable`, `beeps_storage_error`, `selcall_unavailable`, `reports_unavailable` (et les motifs de refus d'un rapport), `freedv_unavailable`, `freedv_missing`, `freedv_storage_error`, `freedv_tx` (§ 17) ;
  - visiteur : `forbidden` (toute commande hors `get_state` et `spectrum_watch`, § 13).
- `{"type":"error","code":"…","detail":"…"}` : message illisible, sans `id` : `too_large`, `bad_json`, `bad_message`, `unknown_command`, `invalid_params`, `rate_limited`.
- `ort` (station 0.163.0+, facultatif) : code du catalogue d'erreurs du refus ou de l'erreur (`"ORT-5107"`), joint par la station à tout `result` à `ok: false` et à tout `error` dont le motif a un code ; page publique du code : `https://bob56fr.github.io/openRemoteTRX/erreurs/<code>/`. Un client l'affiche avec son texte (la page : « … [ORT-5107] ») ou l'ignore ; jamais de logique sur sa valeur (le motif `reason` / `code` reste la clé stable).

## 8. Messages (station -> client)

| Type | Quand | Contenu |
|---|---|---|
| `hello` | une fois, à l'ouverture du canal | `protocol`, `client_id` (identifiant du compte tel qu'écrit dans station.toml, même si l'utilisateur l'a tapé avec d'autres majuscules : c'est lui que porte `ptt.owner`), `role` (`operator` ou `listener`, § 13), `pseudo` (nom montré aux autres connectés, `""` si la station n'a pas de contrôle des rôles), `version`, `capabilities` (descripteur du poste : modes, filtres par mode, fonctions et niveaux lisibles, préamplis, atténuateurs, plages ; construit l'interface), `tx_modes` (modes où l'émission est permise, vide = tous), `max_power_w` (0 = inconnue : puissance en %), `memories`, `layouts` (booléen), `spectrum` (`{source, level_max, max_fps}` ou `null`), `beeps` (réglages ou `null`), `selcall` (état comme le message `selcall`, ou `null`), `freedv` (station 0.122.0+ : état comme `state.freedv`, ou `null` sans `[freedv] enabled`, § 17), `ft8` et `digital` (§ 31), `replay` (`{max_s}` : rediffusion d'un enregistrement de l'audio reçu permise, durée maximale = TOT - 5 s ; `null` si la station ne l'a pas accordée (`[safety] allow_replay`, assistant) ou pour un visiteur ; station 0.91.0+), `remote_console` (`{port}` : port HTTPS d'openRemoteTRX Console sur le réseau, lien offert par la page sur la même adresse ; `null` sans `[remote_console] enabled`, pour un opérateur non administrateur et pour un visiteur ; station 0.178.0+ ; en 0.176.0-0.177.0 : `{user, ssh_port, web_port}` d'un raccourci SSH abandonné), `updates` (station 0.283.0+ : `{station, app}` d'après la dernière vérification des mises à jour de la station ; `station` = `{version, page_url}` d'une version PLUS RÉCENTE que celle qui tourne, sinon `null` ; `app` = `{version, code, page_url}` de la dernière APK publiée (`code` = versionCode Android), sinon `null` ; `updates` vaut `null` pour un visiteur ou si la station n'a jamais vérifié ; l'application l'affiche sous « Connecter »), `rig_spec` (station 0.284.0+ : fiche technique du poste, `trxstation/rigspec/` : `{model, name, receivers, verified, timing: {read_delay_s, tuner_delay_s, linked_changes}, filters: {kind, presets, steps, quick, mode_width}, squelch: {source, query, reply, open_value}, transmit: {side_query, side_reply, main_value, sub_value, main_freq_query, sub_freq_query, freq_reply}, digital: {mode, verified}}` ; `model` 0 = fiche générique ; `digital` (depuis 0.450.0) = mode du poste conseillé en numérique (FT8, SSTV, CW de la station : PKTUSB sur les Icom, USB sur les Yaesu), `verified` = essayé en FT8 sur un vrai poste du modèle ; le mode réellement mis est `hello.ft8.mode` (`[digital] mode` de station.toml l'emporte) ; `transmit` (depuis 0.287.0, vide sauf poste à deux récepteurs) = lectures brutes du côté d'émission, faites par la station seule ; `filters.kind` = `unknown`, `presets` (FIL1/2/3), `steps` (paliers imposés : `steps` = {mode Hamlib: [Hz croissants]}, `quick` = liste courte de l'appui bref sur FIL, valable dans un mode dont les paliers la contiennent toute, depuis 0.285.0) ou `none` ; `filters.mode_width` (depuis 0.291.0) = largeur envoyée par la station avec un mode sans largeur choisie : 0 = normale de Hamlib, -1 = inchangée (Yaesu) ; `squelch.source` = `estimate`, `busy` ou `dcd`, avec `busy` la lecture brute du poste faite par la station seule (`query`, ex. « BY; », `reply` à un groupe, `open_value` ; depuis 0.291.0) ; donnée seulement, elle ne permet aucune commande de plus), `squelch_cal` (station 0.299.0+ : étalonnage du squelch, menu 2.10 de la console : `{points, levels_db, source}`, `points` = 10 valeurs du réglage SQL (0 à 1, strictement croissantes) quand le poste affiche 1, 2… 9, 9+10, `levels_db` = ces niveaux en dB par rapport à S9 (-48 … 0, 10), `source` = `station` (`[squelch_cal]` de station.toml, pour ce numéro Hamlib) ou `model` (table de la fiche technique) ; `null` = aucun étalonnage (repère estimé). Les clients interpolent (S0 = -54 dB pour SQL 0, dernière pente au-delà de 9+10, plafond S9+60) pour placer le repère du squelch sur le S-mètre, montré même quand `state.rig.dcd` est lu, et afficher « S5,4 » ; affichage seul), `cw` (étape 413 : `{mode, variant}` = mode du poste exigé par la manipulation CW (`[cw] data_mode`, ex. `PKTUSB` ; vide depuis 0.450.0 = mode numérique de la station, `[digital] mode` sinon fiche du poste) et variante du PTT (`hang` par défaut, `hold`) ; `null` sans `[cw] enabled` et pour un visiteur ; la page CW propose de mettre le poste dans ce mode par une commande `set_mode` ORDINAIRE de l'opérateur, jamais d'elle-même), `wol` (station 0.318.0+ : `{devices}` = équipements à réveiller par Wake-on-LAN, § 23 ; `null` pour un visiteur), `lang` (station 0.236.0+ : langue retenue pour les textes de ce client, `fr` par défaut), `features` ; depuis 0.516.0 `service_notice` (message du service d'accès par Internet, texte brut venu du relais, 500 caractères au plus ; opérateurs seulement, `null` pour un visiteur ou une station sans accès par Internet, `""` = aucun message) |
| `swr` | au client qui a lancé la mesure de TOS, à chaque étape | `state` (`preparing`, `calibrating`, `measuring`, `restoring`, puis `done`, `cut` ou `failed`), `index` (point qui vient d'être mesuré ou `null`), `total`, `points` (`{hz, status, swr, power_w}` ; `status` : `pending`, `measured`, `out_of_band`, `unread`, `reduced` = puissance réduite par le poste), et à la fin `result` (`points`, `best`, `reason`, `detail` (motif de la coupure), `warning` (`swr_unstable`), `saved` (état d'origine), `restored` (état relu), `differences` (écarts à corriger à la main), `power_pct`, `power_w`, `fm_mode`, `at`) |
| `state` | aussitôt après `hello`, puis toutes les 250 ms s'il a changé, au moins chaque seconde | `ptt` (§ 5), `rig` (`connected`, `frequency_hz`, `mode`, `passband_hz`, `strength_db`, `functions` (dont `RIT`, `XIT`), `levels`, `split` (booléen, `null` = inconnu), `tx_frequency_hz` (fréquence d'émission en split, sinon `null`), `offsets` (`RIT`, `XIT` : décalages en Hz), `dcd` (station 0.286.0+ : squelch ouvert d'après le POSTE, lu par `\get_dcd` quand `rig_spec.squelch.source` n'est pas `estimate` ; `true` / `false`, `null` = non lu ou en émission ; affichage seul), `vfo` (VFO actif tel que Hamlib le nomme : `VFOA`, `VFOB`, `MEM`, `Main`, `Sub`... ; `null` = non lisible, cas de l'IC-7300MK2 : `get_vfo` RPRT -11 ; station 0.65.0+, affichage seul)), `audio` (niveaux et compteurs, diagnostic ; `listeners` = abonnés au son reçu, TOUS rôles confondus), `clients` (comptes opérateurs connectés ; `[]` pour un visiteur), `spectrum` (`state` : `waiting`, `starting`, `ok`, `error` ; `code`, `message`, `settings`), `presence` (§ 13, `null` sans contrôle des rôles), `host` (station 0.83.0+ : santé de la machine de la station pour le petit bargraph, recalculée toutes les 2 s : `cpu_pct`, `mem_pct` (mémoire utilisée), `disk_pct`, `temp_c` (processeur ; `null` sous Windows), `throttled` (Raspberry Pi : ralenti EN CE MOMENT, `null` ailleurs), `load` (0 à 1 : la mesure la plus proche de son seuil rouge, rouge à 0,9), `level` (`ok`, `warn`, `bad`), `worst` (`cpu`, `mem`, `disk`, `temp`, `power` ou `""`) ; seuils orange / rouge : processeur 75 / 90 %, mémoire 80 / 90 %, disque 85 / 95 %, température 75 / 85 °C ; `null` pour un VISITEUR), `breizh` (station 0.100.0+ avec `[breizh] enabled`, opérateurs seulement, ABSENT sinon : § 14), `net` (station 0.106.0+ avec la fonction `netprobe` : la liaison de CE client, § 15 ; ABSENT sinon), `freedv` (station 0.122.0+ avec `[freedv] enabled`, TOUTES les connexions : § 17 ; ABSENT sinon) |
| `result`, `error` | réponse à une commande | § 7 |
| `memories` | une mémoire change (n'importe quel client) | `items` : `{id, name, hz, mode, favorite}` |
| `beeps` | réglage des bips changé | `settings` |
| `selcall` | état du SELCALL changé (commande d'un client, appel reçu) | `status` : `state` (`disabled`, `standby`, `open`), `code`, `history` (récent en tête), `filter_mode`, `attenuation_db`, `last_call` (`code`, `delta_hz`, `snr_db`, `at` : heure Unix) ou `null`, `send_on_tx_end`, `sending` (appel manuel ou réglage en cours : « 1/3 », « réglage -20 dBFS : ALC 5 % »…, sinon vide), `tx_level_dbfs`, `calibration` (résultat du dernier réglage automatique) ; le passage `standby` -> `open` = appel reçu (bip discret chez le client) |
| `bye` | juste avant que la station ferme la connexion (station 0.71.0+) | `reason` (`listeners_closed` (0.74.0+), `station_overload` (0.73.0+), `operator_absent`, `listeners_off`, `account_disabled`, `account_expired`, `account_changed`, `kicked`, `too_many_forbidden`, `host_poweroff` / `host_reboot` (0.305.0+ : l'ordinateur de la station s'arrête ou redémarre, openRemoteTRX Console menus 1.5 / 1.6 ; envoyé à TOUS les terminaux, opérateurs compris)), `message` (texte à afficher). Le client affiche le message et NE se reconnecte PAS tout seul |
| `breizh_event` | à chaque opérateur, à chaque événement de la liaison avec Breizh (station 0.100.0+, § 14) | `t`, `event`, `detail` (texte à afficher, dans la langue du client depuis la station 0.238.0) ; `event` : `connected`, `lost` (Breizh perdu hors émission), `fallback` (perdu PENDANT une émission : alerte et bip court du client), `back` (Breizh répond de nouveau), `reactivated`, `refused`, `bad_packets`, `bypass`, `unbypass` |
| `rig_notice` | à l'OPÉRATEUR qui vient de se connecter (station 0.208.0+), poste en réception seulement : le VOX du poste a été relu à l'ouverture de la connexion | `event` : `vox_off` (VOX trouvé en marche, COUPÉ par la station), `vox_unknown` (état illisible : vérifier sur le poste), `vox_still_on` (en marche et impossible à couper : le couper sur le poste), et depuis 0.210.0 si `[rig] tuner` : `tuner_settings` (réglages d'accord automatique du coupleur à revoir, lus par le second port CI-V) ou `tuner_unverified` (non vérifiables : port B absent, modèle sans table), et depuis 0.214.0 `data_mod` (DATA MOD du poste lu par le second port et qui n'est pas sur USB : la voix de la station ne module pas en mode données ; rien si illisible) ; depuis 0.245.0 `rig_tot_off` (TOT du poste, minuterie d'émission interne, lu « à coup sûr » sur OFF par une commande brute de rigctld d'après la table `trxstation/rigtot.py` ; une fois par jour et par compte ; rien si la lecture est incertaine, si le modèle n'est pas qualifié ou si `[safety] rig_tot_warn = false` ; la station ne l'écrit jamais et n'empêche pas d'émettre ; docs/tot-poste-cahier-des-charges.md) ; depuis 0.423.0 `express_reminder` (installation express d'un poste potentiellement compatible : rapport attendu, ORT-9024, ou dernier rappel, ORT-9025 ; une fois par semaine et par compte, 3 mois au plus, jamais pendant une émission ; docs/installation-express-cahier-des-charges.md § 4.2); depuis 0.212.0, PENDANT l'émission et à celui qui émet seulement : `swr_high` (TOS au-dessus de `[safety] swr_alert` plus d'1 s, une fois par émission, champ `swr` en plus ; alerte seule, aucune coupure) ; `ort` (code du catalogue), `detail` (texte français à afficher). Aucun message si le VOX est à l'arrêt ou si le poste n'en a pas. La station ne met JAMAIS le VOX en marche ; un visiteur ne reçoit rien |
| `service_notice` | aux OPÉRATEURS connectés (station 0.516.0+), quand le message du service d'accès par Internet change (message `avis` du relais, `docs/protocole-acces.md`) | `text` : texte brut (500 caractères au plus, sans caractère de commande), `""` = message retiré ; la page et l'application l'affichent en bandeau neutre fermé d'un toucher (revenu si le texte change), JAMAIS interprété (ni HTML ni lien) ; un visiteur ne reçoit rien |
| `express` | à l'OPÉRATEUR (station 0.425.0+), à la connexion et à chaque changement, tant que la liste de fin d'une installation express n'est pas finie (§ 29) ; jamais à un visiteur | `category` (qualifie, compatible), `model`, `name`, `first_tx`, `challenges` {`stop`, `close`, `band`}, `items` [{`id`, `done`}], `suggest` {`hz`, `mode`} ou null, `outside_hz`, `bands`, `finished` |
| `net_ping` | chaque seconde (`[netprobe] heartbeat_interval_s`) à chaque client, station 0.106.0+ avec la fonction `netprobe` | `seq`, `t` (horloge monotone de la station, ms) ; le client répond AUSSITÔT par la commande `net_pong` |
| `net_pong` | réponse immédiate à la commande `net_ping` | `seq`, `t` (repris), `tr` (horloge monotone de la station) |
| `net_event` | aux OPÉRATEURS : coupure close et diagnostiquée, profil VPN probablement partagé | `event` : `outage` (`outage` : `start_ms`, `end_ms` (heure Unix de la station), `duration_ms`, `diagnosis`, `basis`, `agent`, `net_type`, `kind` = `in_session` ou `disconnect`) ou `vpn_shared` (`warning` : `address`, `kind` = `same_time`, `alternate` ou `pattern`, `agents`, `since_ms`, `period_ms`) |
| `sstv_rx` | aux OPÉRATEURS en mode SSTV (station 0.447.0+, § 30) | `event` : `start` (mode reconnu), `rows` (lignes de l'aperçu), `end` (fin de l'image), `state` (état des canaux, 0.479.0+) ; détail au § 30 |
| `freedv_event` | à TOUS les clients, visiteurs compris (station 0.122.0+, § 17) | `kind` : `callsign` (`callsign`, `snr_db` (entier ou `null`), `t` : heure Unix), `sequence` (fin d'une séquence de voix : `start`, `duration_s`, `note` de 1 à 5, `detail` (dans la langue du client), `callsigns`), `fault` (`cause` dans la langue du client : décodeurs abandonnés après leurs relances, son du poste remis) |
| `module` | message d'un module (cluster DX…) | `module`, `data` (format propre au module : `docs/cluster-dx.md`) ; spots (`kind` « spots » : bande du poste ; « recent » : 30 derniers toutes bandes, depuis 0.56.0) seulement vue HF ouverte ; « sdr_spots » (0.156.0+) : même format que « spots », fenêtre du SDR, `scope` « sdr_view » = opérateurs qui affichent la rubrique SDR, rejoués à son ouverture |

Les champs `functions` et `levels` de `state.rig` sont des tables ouvertes (selon le poste) ; ne compter que sur ce qu'annonce `hello.capabilities`.

**Balayages du spectre** (canal `spectrum`, binaire, petit-boutiste) : en-tête de 16 octets `version(1) mode flags réservé | numéro uint32 | bord gauche Hz uint32 | bord droit Hz uint32`, puis un octet par point de 0 à `level_max`. Un numéro plus ancien que le dernier reçu est jeté (compteur remis à zéro à chaque connexion : la station peut avoir redémarré). Détail : `trxstation/spectrum/frame.py` ; exemples partagés : [`tests/protocol/spectrum.json`](../tests/protocol/spectrum.json) (pytest `test_spectrum_frames_match_the_shared_examples`, Kotlin `SpectrumTest`).

## 9. Instantané `ptt` des réponses

`result.ptt` (réponse à `toggle`, `stop`, `local_release`) contient les champs de `state.ptt` plus `event` (dernier évènement : `tot_warning`, `fault`, `fault_cleared`, `local_active`, `local_released`, `temp_alert`… ; indicatif). Le client affiche ensuite le `state` suivant : c'est lui qui fait foi.

## 10. Reconnexion (comportement attendu d'un client)

Premier essai après 400 ms, puis 1,5 s, 3 s, 4,5 s au plus entre deux essais, pendant une fenêtre réglable (300 s au plus) ; un canal qui ne s'ouvre pas en 6 s est abandonné pour réessayer. Identifiants refusés (`401`) ou accès refusé (`403`) : arrêt immédiat ; après un `bye`, aucune reconnexion automatique. Après reconnexion : réception, l'utilisateur doit réarmer. Sons de la page : `lost` (perte), `restored` (rétablie, en réception), `failed` (abandon).

## 11. Modifier le protocole (règle des livraisons)

Toute livraison qui ajoute ou change une commande, un champ ou un message :
1. met à jour `protocol.py` / `session.py` ET ce document ;
2. ajoute ou corrige les exemples de `tests/protocol/` (le test échoue sinon) ;
3. ajoute un mot à `hello.features` si c'est une fonction qu'une station peut ne pas offrir ;
4. note dans la matrice de parité page / application ce qui reste à faire de chaque côté (`docs/android-cahier-des-charges.md` § 8).

## 12. QR code d'appairage

Affiché par openRemoteTRX Console (menu 4.1) et `trx-setup --empreinte` ; lu par l'application (« Scanner le QR code de la station »). Il évite de taper l'empreinte. Il ne contient **JAMAIS de mot de passe** (la station ne les connaît pas en clair).

```
openremotetrx://pair?v=1&n=<nom>&u=<adresse>&id=<identifiant>&fp=<empreinte>
```

| Paramètre | Contenu |
|---|---|
| `v` | version du format : `1` (obligatoire ; une autre valeur est refusée) |
| `n` | nom proposé pour la station (nom de la machine) ; facultatif (défaut : l'hôte) |
| `u` | adresse `https://hôte:port` (obligatoire, HTTPS seulement) |
| `id` | identifiant du compte (`[A-Za-z0-9_-]`, 32 au plus) ; absent = à saisir dans l'application |
| `fp` | empreinte SHA-256 du certificat, 64 chiffres hexadécimaux sans séparateur ; absente = certificat reconnu (proxy) |
| `pk` | (station 0.515.0+, application 0.152.0+) empreinte SHA-256 de la CLÉ PUBLIQUE TLS de la station (SubjectPublicKeyInfo DER), 64 chiffres hexadécimaux : accès par Internet (menu 4.7, adresse `https://<id>.acces.rf-diy.com:443`) ; le certificat doit être reconnu par Android (Let's Encrypt, nom vérifié) ET porter cette clé, qui ne change pas aux renouvellements ; jamais avec `fp` (code refusé) ; ignorée par une application plus ancienne (certificat reconnu seul) |

Valeurs encodées en pourcentage (UTF-8). Un paramètre inconnu est ignoré ; un mot de passe éventuel n'est jamais lu. Le QR est dessiné en caractères pour un terminal sombre (modules clairs = blocs pleins) ; l'application lit aussi les QR inversés. Une page web ouverte dans un navigateur ne peut pas épingler de clé : par l'accès par Internet, elle s'appuie sur le certificat reconnu seul (docs/relais-acces-cahier-des-charges.md § 23). Exemples partagés : [`tests/protocol/pairing.json`](../tests/protocol/pairing.json) (pytest `tests/test_pairing_qr.py`, Kotlin `PairingTest`).

## 13. Visiteurs en réception seule (station 0.71.0+)

Cahier des charges : [`docs/visiteurs-cahier-des-charges.md`](visiteurs-cahier-des-charges.md). Un compte `[[clients]] role = "listener"` écoute et voit l'état, sans RIEN pouvoir changer.

- **Liste blanche** : un visiteur ne peut envoyer que `get_state` et `spectrum_watch`. Toute autre commande (y compris `stop`, et toute commande ajoutée plus tard) reçoit `result ok:false reason:"forbidden"` ; `heartbeat` est ignoré sans réponse ; un message de plus de 2 048 octets est refusé sans analyse. Au-delà de 20 refus en une minute, la station envoie `bye too_many_forbidden`, ferme la connexion et alerte (ntfy). Le client d'un visiteur ne doit envoyer aucune autre commande.
- Un visiteur n'est **jamais** enregistré auprès de la sécurité d'émission : sa connexion ou sa perte n'a aucun effet sur une émission. Son micro éventuel est lu et jeté (jamais vers le poste).
- **Admission** (après le mot de passe, réponse de `POST /offer`) : `403 account_disabled`, `403 account_expired`, `403 listeners_off` (`[access] max_listeners = 0`), `503 listeners_full`, `403 operator_absent` (`listeners_need_operator = true` et aucun opérateur connecté), `503 operators_full` (opérateurs : quota `max_operators`, jamais pris par un visiteur). Accès par Internet (station 0.512.0+, adresse `https://<id>.acces.rf-diy.com/`, `docs/protocole-acces.md`) : `403 tunnel_listener` (compte visiteur : visiteurs seulement par la box ou un VPN) ; par ce chemin, `GET /public-status` et `GET /station-ca.crt` répondent 404, et `GET /config` ajoute un serveur STUN du relais à `ice_servers` si la station n'en donne aucun (le client doit connaître son adresse publique ; la station se sert elle-même du TURN du relais).
- **Présence de l'opérateur** : avec `listeners_need_operator = true`, la perte du dernier opérateur ouvre une attente de `operator_grace_s` (défaut 60 s, `state.presence.grace_remaining_s`) ; un opérateur revenu à temps annule tout ; sinon `bye operator_absent` à chaque visiteur. Pendant l'attente, seul un visiteur déjà présent peut se reconnecter.
- **Son d'un visiteur** : en réception, le son du poste ; pendant une émission de la station, ce qui part vers le poste (voix du propriétaire après la porte, bips et trame SELCALL de fin), avec un fondu de 20 ms à chaque bascule. Un opérateur ne reçoit jamais sa propre voix. Spectre HF : au plus `[access] listener_spectrum_fps` balayages par seconde (5 par défaut).
- **Hors bandes** : `[access] listeners_outside_bands = false` (défaut) : le son reçu par un visiteur est remplacé par du silence quand la fréquence de réception sort des `[[bands]]` de la station (ou est inconnue).
- **Pseudos** : un client ne reçoit jamais l'identifiant d'un AUTRE compte, sauf un opérateur dans `presence.connections`. Pour un visiteur : `state.ptt.owner` = pseudo du compte qui émet, `state.clients` = `[]`, `hello.beeps` = `null`, SELCALL MASQUÉ (`hello.selcall` = `null`, aucun message `selcall`, ni `selcall`, `selcall_send` ou `selcall_calibrate` dans `hello.features` : le code de groupe ne part jamais vers un visiteur ; le squelch s'applique quand même au son qu'il reçoit). Compte sans pseudo : « Opérateur » ou « Visiteur N ».
- **Surcharge** (station 0.73.0+, `gateway/api/overload.py`) : processeur >= `[access] overload_temp_c` (85 °C), charge >= `overload_cpu_pct` (90 %), retard de la passerelle > `overload_lag_ms` (100 ms) ou mémoire libre < `overload_mem_pct` (10 %) pendant 10 s : chaque visiteur reçoit `bye station_overload` (message précis : la cause et la valeur), les nouvelles connexions sont refusées (`403 station_overload`) ; réouverture automatique après 5 minutes NETTEMENT sous les seuils (température - 10 °C, 70 %, retard / 2, mémoire + 5 points) ; après 3 coupures en une heure, réouverture à la main seulement (`listeners_reopen`, openRemoteTRX Console menu 4.2). État : `state.presence.suspended` = `null` ou `{reason, message, since_s, locked, reopen_in_s}`.
- **`state.presence`** : `operators`, `listeners` (connexions ouvertes), `max_listeners`, `open` (commutateur de l'opérateur ET `max_listeners` > 0, station 0.74.0+), `suspended` (ci-dessus), `grace_remaining_s` (`null` hors attente), `people` (`{pseudo, role, since_s, count}` : un pseudo connecté par plusieurs comptes apparaît une fois avec `count`) ; pour un opérateur seulement, `connections` (`{id, pseudo, role, source, since_s}`). Exemples : `tests/protocol/messages.json` (`state`, `state_listener`, `bye`, `offer_refused`).

## 14. Breizh Audio Box dans la chaîne d'émission (station 0.100.0+)

Fonction `breizh` (`[breizh] enabled`, opérateurs seulement). Le micro du propriétaire passe par Breizh Audio Box (autre
PC du réseau local) avant la porte d'émission ; la station garde le PTT, la porte, le TOT, le limiteur final et le repli.
Cahier des charges : [`docs/breizh-cahier-des-charges.md`](breizh-cahier-des-charges.md).

- `state.breizh` : `state` (`connecting`, `ready`, `active` = émission en cours par Breizh, `fallback` = repli, `refused`),
  `route` (`breizh` ou `direct` : route de l'émission EN COURS, sinon de la prochaine ; `direct` si `bypass`), `bypass`,
  `return_gain_db`, `rtt_ms` (aller-retour, `null` avant la première mesure), `late` (blocs remplacés par le son
  d'origine dans l'émission en cours ou la dernière), `lost` (replis de cette émission : 0 ou 1), `peer` (version de
  Breizh), `reactivate_in_s` (secondes avant le retour automatique, `null` hors repli ou si la station attend l'opérateur).
- **Le client coupe égaliseur, chorus et réverbération (limiteur gardé) quand `route` vaut `breizh` au moment d'ouvrir le
  micro**, et ne change rien pendant l'émission. Scrambler d'émission impossible quand `route` vaut `breizh` (exclusifs).
- Route fixée à la prise : seul le passage `breizh` -> `direct` (repli, `breizh_event fallback`) arrive pendant une
  émission ; le repli ne coupe JAMAIS l'émission.
- Exemples : `state_breizh`, `breizh_event`, `breizh_log_result` de [`tests/protocol/messages.json`](../tests/protocol/messages.json).

## 15. Sonde de qualité réseau (station 0.106.0+, fonction `netprobe`)

Cahier des charges : [`docs/netprobe-cahier-des-charges.md`](netprobe-cahier-des-charges.md). La sonde MESURE et AFFICHE : aucun de ces messages n'agit sur le poste, l'émission ou le battement d'émission (`heartbeat`, § 5, inchangé). Calculs identiques dans la station (`trxstation/netprobe/calc.py`), la page (`static/netprobe.js`) et l'application (`logic/NetProbe.kt`), figés par [`tests/protocol/netprobe_vectors.json`](../tests/protocol/netprobe_vectors.json). Un client n'envoie ces commandes que si `hello.features` contient `netprobe`.

- **Appareil** : `POST /offer` accepte deux champs facultatifs, `device` (identifiant tiré au hasard UNE fois par le client, 32 caractères hexadécimaux, sans rien de personnel) et `agent` (« page Windows », « android 0.53.0 », 48 caractères au plus). Une station plus ancienne les ignore. Ils servent à relier une reconnexion à la coupure qui l'a précédée et à repérer un profil VPN partagé.
- **Battement réseau** dans les deux sens, toutes les `heartbeat_interval_s` (1 s) : la station envoie `net_ping`, le client répond `net_pong` ; le client envoie `net_ping`, la station répond `net_pong`. `t`, `tr` : horloges MONOTONES en ms entières de l'émetteur et du répondeur ; l'aller-retour se mesure sur l'horloge de l'émetteur seul. `w` (heure Unix du client, toutes les 60 s) : écart d'horloge estimé par la station pour recaler les résumés du client.
- **Indicateurs** (fenêtres de 10 s et 60 s) : un battement sans écho depuis moins de 5 s est en attente ; sans écho depuis 5 s, ou avec un écho arrivé après 5 s (« tardif »), il est perdu. Perte en % au dixième ; aller-retour moyen, p95 (rang le plus proche), max ; gigue = formule de la RFC 3550 sur les allers-retours successifs ; hors séquence = échos arrivés après un écho de numéro plus grand.
- **Coupure** : `outage_missed_beats` (3) battements envoyés depuis le dernier écho, chacun sans réponse depuis au moins un intervalle ; elle commence à l'envoi du premier et finit au premier écho reçu. Une déconnexion suivie d'une reconnexion du MÊME appareil dans les 30 min est aussi une coupure (`kind` `disconnect`). Le diagnostic attend 15 s les résumés du client.
- **`state.net`** : `level` (`gray` moins de 10 s de mesures, `green`, `orange`, `red`), `loss_pct` (60 s), `loss_pct_10`, `rtt_ms` (p95 sur 60 s), `rtt_mean_ms`, `jitter_ms`, `late`, `out_of_order`, `outage` (coupure en cours), `outage_s`, `last_outage` (`ago_s`, `duration_s`, `diagnosis` ou `null` en attente), `net_type` (dernier résumé du client), `thresholds` en service (`rtt_warn`, `rtt_alert`, `loss_warn`, `loss_alert`), et pour un OPÉRATEUR `vpn` (avertissements de profil partagé, comme `net_event.warning`) et `probes` (station 0.107.0+ : sondes de la station, `lan` = box, `internet` ; chacune `address`, `method` (`icmp`, `tcp` ou `null`), `ok` (dernier essai), `loss_pct`, `rtt_ms` sur 60 s ; `{}` si aucune).
- **Résumé du client** (`net_report.report`, éléments de `net_backlog.reports`) : `t` (heure Unix du client en ms, OBLIGATOIRE), `net_type` (`lan`, `wifi`, `4g`, `5g`, `mobile`, `unknown` ou `null`), `loss_pct`, `rtt_mean_ms`, `rtt_p95_ms`, `jitter_ms` (vus par le client), `health_ok` / `health_fail` (réponses et échecs de `GET /health` pendant les 10 s), `degraded` (trou audible dans le son), `concealed_pct` (% d'échantillons masqués par le décodeur), `rsrp_dbm`, `sinr_db`, `signal_level` (0 à 4), `cell_changed`, `net_switched` (bascule Wi-Fi / mobile ou changement d'adresse), `ice` (état ICE). Tout champ absent vaut `null` ou `false` ; un champ inconnu est ignoré ; une valeur hors bornes refuse le message (`invalid_params`).
- **Diagnostic** (`diagnosis`) : `app_station`, `lan`, `box_internet`, `webrtc`, `phone_radio`, `vpn_shared`, `mobile_or_tunnel`, `unknown` ; `basis` = faits qui l'appuient (`backlog`, `health_ok`, `radio_weak`, `cell_changed`, `network_switched`, `regular_pattern`, sondes de la station).
- **`net_stats.stats`** : `days`, `device`, `now_ms`, `devices` (`device`, `agent`, `last_ms`), `summary` (`outages`, `outage_s`, `longest_s`, `connected_s`, `availability_pct`, `loss_pct`), `per_day` (`date` locale, `outages`, `outage_s`, `by_diagnosis`, `hours` = 24 compteurs de coupures, `loss_pct`, `rtt_p95_ms`), `by_diagnosis`, `by_net_type` (`windows`, `outages`, `loss_pct`), `thresholds` par type de réseau (`in_force`, `chosen`, `rtt_hist` et `loss_hist` = `[fenêtres, dont son dégradé]` par case, `days`, `proposed` : `{rtt, loss}` chacun `{warn, alert}` ou `null`), `edges` (`rtt_ms`, `loss_pct` : limites des cases), `outages_list` (50 dernières).
- Sondes de la station (0.107.0+) : une par seconde vers la box (`[netprobe] lan_target`, `auto` = passerelle par défaut) et vers `internet_target`, en ICMP sans privilège, sinon en TCP toutes les 5 s ; faits `lan_probe_down`, `internet_probe_down` du diagnostic. Export anonyme : `net_export` (station 0.109.0+), aussi `trx-netreport --export`.

## 16. Présence de groupe « Amis » (station 0.118.0+, fonction `friends`)

Cahier des charges : [`docs/presence-cahier-des-charges.md`](presence-cahier-des-charges.md). Le module « presence »
échange avec le relais des états CHIFFRÉS ; il n'a AUCUN droit sur le poste. Annoncée dans `hello.features` (`friends`)
seulement pour un OPÉRATEUR, quand `[presence] enabled` et « presence » est dans `[modules] run`. Un visiteur ne reçoit
ni la commande ni les avis.

- **Commande** `{"cmd": "friends", "id": 7, "action": "…", "args": {…}}` ; réponse `{"type": "result", "id": 7,
  "ok": true, "action": "…", "data": {…}}`, ou `ok: false` avec `reason` : `module_absent` (module arrêté), `timeout`,
  `args`, `unknown_group`, `not_admin`, `not_registered`, `relay_unreachable`, `invitation_expired`,
  `invitation_token_used`, `other_relay`, `already`, `quota`, `pseudo`, `text`, `share`, `name`… et `detail` (texte).
- **Actions** (`args`) : `view` (`g` facultatif : un seul groupe) ; `stats` (`g`, administrateurs) ; `pseudo`
  (`pseudo`) ; `texts` (`texts`, 8 textes prédéfinis) ; `shack_for` (`minutes`, 1 à 1 440) ; `shack_cancel` ;
  `shack_rules` (`rules` : `[{"days": [0..6], "start": "HH:MM", "end": "HH:MM"}]`, 7 au plus, `suspended_until`
  facultatif) ; `create` (`name`) -> `g` ; `invite` (`g`, `days` 1 à 30, défaut 7) -> `url` (contient la clé du
  groupe : à ne montrer qu'à l'opérateur) ; `join` (`url`, `name` facultatif) -> `g` ; `leave`, `delete` (`g`) ;
  `exclude` (`g`, `member`) ; `role` (`g`, `member`, `role` a / c / m) ; `share` (`g`, `level` f / o / x, `text`
  si x, `invisible`, `hide_absence`) ; `rename` (`g`, `name`) ; `qsy_mark` -> `back` (fréquence et mode ACTUELS,
  retenus avant un QSY vers un ami) ; `qsy_back` -> `back` (rendu une fois, puis oublié).
- **Vue** (`view`) : `station`, `pseudo`, `registered`, `problem`, `last_sync`, `texts`, `me` (station 0.228.0+ :
  statut que CETTE station publie : `code` Q / R / S / A, `since`, `su` fin de la plage « Au shack » en cours, `once`
  fin du « Au shack » déclaré à la main s'il est à venir, même quand En QSO / En RX passe devant), `groups` : `g`, `name`,
  `role` (a / c / m), `status` (`member`, `pending`, `removed`), `share`, `members` triés (actifs d'abord) : `id`,
  `pseudo`, `code` (Q En QSO, R En RX, S Au shack, A Absent, O Hors ligne), `age` (s depuis la dernière requête du
  membre), `role` (a / c / m, d'après la liste signée ; station 0.119.0+), `tx_ok` (ajouté par la PASSERELLE quand
  `[safety] enforce_bands` : la fréquence partagée `f` est-elle dans les `[[bands]]` de cette station ? indication
  seulement, l'émission reste jugée à l'instant ; 0.119.0+), et sauf hors ligne : `sd` (début du statut, absent si masqué), `lt` (dernière émission), `su` (fin de la
  plage « Au shack »), `lv` (f / o / x), `f` et `m` (si f), `x` (si x), `updated` (s depuis l'état reçu).
  Vue de plus de 48 ko : `truncated: true`, membres réduits (le client demande chaque groupe avec `g`).
- **Avis** `{"type": "module", "module": "presence", "data": {"kind": "friends_changed", "scope": "operators"}}` :
  la vue a changé ; le client redemande `view` (le message reste petit quel que soit le nombre de membres).
- **Page web** (station 0.119.0+, `friends.js`, rubrique « Amis ») : vue relue à la connexion, sur l'avis et toutes les
  30 s quand la rubrique est là ; affichage au choix (dans les rubriques, en grand, fenêtre détachée Document
  Picture-in-Picture là où elle existe).
- **Application** (0.60.0+, `logic/Friends.kt`, `app/FriendsViews.kt`) : mêmes règles et mêmes textes que la page.
- **QSY vers un ami** (page 0.119.0, application 0.60.0) : confirmation de l'opérateur avec l'âge de l'information ; refusé pendant toute
  émission ; `friends` `qsy_mark`, puis `set_mode` et `set_frequency` habituels ; « Retour » = `qsy_back` puis les
  mêmes commandes. Jamais d'émission.

## 17. FreeDV RADE V1 en réception (station 0.122.0+, fonction `freedv`)

Lot F1 du cahier des charges FreeDV. Fonction annoncée dans `hello.features` (`freedv`) quand `[freedv] enabled = true`.
La station décode elle-même (freedv-ka9q pour la voix et l'indicatif, radae_rx de rade_c pour la synchro et le SNR) ;
les clients ne décodent rien.

- **Mode FreeDV** : `freedv_set {on}` (OPÉRATEURS ; refusé pendant toute émission, de la station ou au micro du poste).
  En mode FreeDV, TOUS les clients, visiteurs compris, entendent la voix décodée à la place du son du poste, et du
  silence hors synchro (la synchro RADE tient lieu de squelch). Le mode n'est pas gardé au redémarrage de la station.
  Il ne change rien au poste (fréquence, mode) : FreeDV se reçoit en BLU supérieure (USB ou PKTUSB).
- **`state.freedv`** (et `hello.freedv`) : `on`, `engine` (`demarrage`, `ecoute`, `relance`, `panne`, `arret`), `sync`
  (`search`, `candidate`, `sync`), `confirmed` (synchro tenue au moins 2 s : n'afficher « voix » que là, les fausses
  synchros du bruit durent environ 1 s), `snr_db` et `foff_hz` (en synchro seulement ; le SNR estimé par RADE est
  2 à 3 dB sous le vrai en évanouissements), `restarts`, `cause` (dernière panne du moteur), `fault` (cause de
  l'abandon : le mode a été quitté tout seul après les relances ; effacée à la prochaine mise en route), `calls` (10
  derniers indicatifs, le plus récent en tête : `callsign`, `snr_db`, `t`), `sequences` (10 dernières séquences de
  voix : `start`, `duration_s`, `note`, `detail`, `callsigns`).
- **Note d'une séquence** (1 à 5) : SNR médian pendant la synchro (5 dès +6 dB, 4 dès +3, 3 dès 0, 2 dès -3), une
  étoile de moins si la synchro tient moins de 80 % du temps (deux sous 50 %) ou se perd plus de 3 fois par minute,
  2 au plus sous 3 s. La station n'enregistre JAMAIS la voix décodée.
- **Pannes** : un décodeur arrêté, gelé ou introuvable est relancé (1, 2, 5, 10 puis 30 s) ; au-delà de 5 relances en
  10 minutes, le mode est quitté (`freedv_event` `fault`, `state.freedv.fault`), jusqu'à une nouvelle demande.
- Exemples : `state_freedv`, `freedv_event`, `freedv_set_result` de [`tests/protocol/messages.json`](../tests/protocol/messages.json).
- **Activité FreeDV** (station 0.125.0+, module `freedv_activity` de `[modules] run`, désactivé par défaut) : la station lit
  FreeDV Reporter (qso.freedv.org) en OBSERVATEUR (rôle « view » : rien n'est envoyé) et publie toutes les 10 s, à TOUS les
  clients (visiteurs compris), un message de module (`type: "module"`, `module: "freedv_activity"`) dont `data` vaut :
  `kind: "freedv_activity"`, `retain: "snapshot"`, `status` (`ok`, `connexion`, `erreur`), `message` (cause lisible de
  l'erreur, dans la langue du client : la passerelle la fabrique d'après `_texts`, retiré avant l'envoi), `total` (stations connectées au service), `locator` (booléen : `[freedv] locator` réglé, donc distances
  présentes), `t` (heure Unix de l'envoi : au-delà de 60 s sans nouveau message, la liste est périmée), `freqs` (20 au
  plus, la plus prometteuse en tête ; activité HF 1,8 à 29,7 MHz par pas de 500 Hz) : `f` (Hz), `note` (chance de
  réception ici, RADE V1 seulement : émetteur en cours 2, récent 1, × 0,4 au-delà de 3 000 km ou distance inconnue ;
  voisin à moins de 1 500 km qui décode à 3 dB ou plus : +2, +3 sous 800 km), `tx` (8 au plus, ceux qui émettent en
  tête : `c` indicatif, `km` ou `null`, `on` émet en ce moment, `min` minutes depuis la dernière émission (15 au plus) ou
  `null`, `m` mode FreeDV, `RADEV1` ou autre), `rx` (6 au plus, les plus proches en tête : `c`, `km`, `snr` en dB, `m`).
  Le QSY d'un OPÉRATEUR vers une ligne est immédiat et passe par les commandes habituelles : `set_mode` `USB` si le
  poste n'est ni en USB ni en PKTUSB, puis `set_frequency` (refusés pendant l'émission). Exemple : `module_freedv_activity`.

## 18. Module SDR (station 0.140.0+, fonction `sdr`)

Cahier des charges : [`docs/sdr-cahier-des-charges.md`](sdr-cahier-des-charges.md) (lot S1a : waterfall du SDR).
Récepteur SDR en parallèle du TRX, RÉCEPTION SEULE. Le module « sdr » n'a AUCUN droit sur le poste. Annoncée dans
`hello.features` (`sdr`) seulement pour un OPÉRATEUR, quand `[sdr] enabled` et « sdr » est dans `[modules] run`. Un
visiteur ne reçoit ni la commande ni les messages (lot S1b : accès des visiteurs à décider dans la console).

- **Commande** `{"cmd": "sdr", "id": 7, "action": "…", "args": {…}}` (`args` : 300 octets au plus) ; réponse
  `{"type": "result", "id": 7, "ok": true, "action": "…", …}`, ou `ok: false` avec `reason` : `sdr_unavailable`,
  `module_absent` (module arrêté), `timeout`, `sdr_invalid` (réglage hors limites, `detail` en français), `sdr_error`.
  - `watch` (`args.on` booléen, traité par la PASSERELLE) : afficher ou masquer la rubrique SDR ; les lignes de
    waterfall ne sont envoyées qu'aux opérateurs qui l'affichent ; à l'ouverture, le dernier état est renvoyé tout de
    suite. Réponse : `on`.
  - `listen` (`args.on` booléen, traité par la PASSERELLE, station 0.142.0+, fonction `sdr_audio`) : écouter le son
    du SDR sur la SECONDE piste audio de la connexion. Le client qui veut ce son ajoute à son offre une seconde
    réception audio (`addTransceiver("audio", {direction: "recvonly"})` APRÈS celle du poste) ; sans elle, `listen`
    est refusé (`sdr_audio_unavailable`). Le module ne démodule que si au moins un opérateur écoute. Le son du SDR est
    COUPÉ par la passerelle pendant TOUTE émission (client, micro du poste, SELCALL, mesure de TOS) : fondu de 50 ms,
    reprise 0,5 s après le retour en réception ; silence aussi quand le squelch du SDR est fermé.
  - `state` : état du SDR (`data`, mêmes champs que `sdr_state` ci-dessous).
  - `calibrate` (station 0.375.0+, OPÉRATEURS, étalonnage pour la diffusion avec analyse du signal, lot AN2 ;
    cahier `docs/analyseur-signal-cahier-des-charges.md` § 17) : `args.test` = `frequency` {carrier_hz} (écart de
    la porteuse et ppm), `levels` {carrier_hz, steps [[entrée, LNA, gR], …] : 1 à 24} (porteuse, bruit, crête en dBFS
    et saturation par cran), `delays` {carrier_hz, steps : deux crans} (délais gain et entrée à l'échantillon près),
    `save` {montage `bascule_b` | `derivation` | `coupleur`, carrier_hz, power_w?} (fiche gardée sur la station par
    numéro de série et montage, d'après les dernières épreuves), `get` {montage} (fiche, ou `null`), `end` (SDR rendu).
    La PASSERELLE prend le SDR pour ce client (motif `etalonnage`, bail de 10 min prolongé à chaque épreuve ; rendu
    sur `end`, à la fermeture de la connexion ou au bail échu) ; SDR utilisé par un autre ou par sa propre diffusion :
    `sdr_busy` (`who`, `what`). Une épreuve dure jusqu'à 25 s (le client attend plus que d'habitude). L'émission de
    référence est faite PAR L'OPÉRATEUR (prise normale, charge fictive) : rien n'agit sur le poste. Refus du module :
    `sdr_calib` (épreuve ou réglage invalide, SDR pas prêt). Station 0.376.0+ (lot AN2c) : `noise` {carrier_hz, steps}
    (bruit du SDR SANS émission, pour le plancher) ; `levels`, `delays`, `frequency` exigent que la station ÉMETTE
    (lu sur l'état du PTT, jamais commandé : refus `sdr_calib_no_tx`), `noise` qu'elle n'émette pas (`sdr_calib_tx`) ;
    `tx_dropped: true` dans `data` si l'émission s'est arrêtée pendant la mesure ; chaque cran porte `carrier_ok`
    (porteuse à 10 dB au moins au-dessus du bruit) et `gain_db` (gain réel du récepteur) ; `levels` donne `missing`
    (crans sans porteuse, ignorés) ; la fiche (format 2) donne `floor_db` (porteuse - bruit sans émission), `tx_noise_dbc`
    (bruit de l'émetteur 5 kHz à côté), `missing`, `quiet` ; isolement extrapolé par `gain_db` quand une entrée sature
    (code ORT-6010 pour ces refus).
  - `capture` (station 0.383.0+, OPÉRATEURS, capture de l'analyse du signal, sous-mode Y, lot AN4a ; cahier § 13,
    § 27) : `args.op` = `start` (enregistre l'IQ du canal, 60 s au plus ; seulement pendant une diffusion avec analyse,
    en réception : sinon `sdr_capture_off` ; traitement de la précédente en cours : `sdr_capture_busy`), `stop`,
    `status` (`data` = l'objet `capture` ci-dessous) ou `part` {part : entier ≥ 0} (`data` = {name, size, parts,
    part, data : 30 ko au plus du fichier `.orxa`, en base64} ; aucun fichier : `sdr_capture_none`). Traitée par le
    MODULE pour tout opérateur, que le SDR soit pris ou non (l'arbitre ne s'applique pas). La capture s'arrête seule à
    60 s, à toute émission de la station, à un changement de fréquence ou de mode du SDR, à la fin de l'analyse ou à
    une relance de sdr-core ; elle est alors traitée par un moteur neuf, puis le fichier `.orxa`
    (`docs/protocole-diffusion.md` § 6) remplace le précédent. Moins de 1 s : abandonnée.
    Station 0.386.0+ (lot AN4c, cahier § 13.5) : `save` {keep : `1d` | `7d` | `30d` | `always`} sauvegarde la
    dernière capture (la même déjà sauvegardée : seule sa durée change ; au-delà de `[sdr] capture_keep_mb` ou de 100
    captures : `sdr_capture_space`, rien n'est effacé), `keep` {id, keep} change la durée, `forget` {id} l'efface,
    `part` {part, id} télécharge une capture sauvegardée (id inconnu : `sdr_capture_unknown`) ; `id` = nom du fichier
    sans `.orxa`. `data` de save / keep / forget = l'objet `capture`. Échéances vérifiées toutes les heures.
    Station 0.388.0+ (lot AN4e, analyse REFAITE) : `upload` {part, parts, size, data : 30 Kio au plus en base64}
    envoie un fichier `.orxa` de l'appareil (16 Mio au plus ; `part` 0 recommence ; un envoi par client, oublié après
    10 min ; `data` = {part, parts, received}) ; c'est le SEUL message `sdr` qui peut dépasser 2 Ko (45 000 octets au
    plus, arguments de 44 000) ; envoyer les morceaux UN à la fois. `reprocess` {source : `last` | `saved` (avec `id`)
    | `upload` (avec `name`), masks : `file` (défaut) | `station` (`[diffusion] analysis_masks`)} refait l'analyse
    par le moteur de cette version : le résultat devient la DERNIÈRE capture (l'original n'est pas modifié), `last`
    porte `redo_from` (nom relu) et `made_t` ; l'état `processing` porte `redo: true`. Refus : fichier illisible ou
    format inconnu `sdr_capture_bad`, capture en cours ou en traitement `sdr_capture_busy`, rien à relire ou envoi
    incomplet `sdr_capture_none`. Une analyse refaite pendant une diffusion avec analyse est envoyée au serveur comme
    une capture neuve (`made_t`).
  - `set` (`center_hz` 1 000 à 2 000 000 000, `lna` 0 à 8 (0 = gain maximal), `gr` 20 à 59 dB, `rate` 1 à 15
    lignes/s, `agc` booléen (AGC matériel de la FI, station 0.141.0+ : le SDR règle lui-même la réduction de gain) ;
    station 0.142.0+ : `dfreq_hz` (fréquence écoutée, dans la largeur du SDR, sinon `sdr_invalid`), `mode` (`AM`,
    `NFM`, `USB`, `LSB`, `CW` ; la largeur habituelle suit si `dbw` est absent), `dbw` (largeur du filtre, 100 à
    15 000 Hz), `sql` (squelch, dB au-dessus du bruit estimé, 0 = ouvert, 40 au plus) ; station 0.407.0+ : `nb` (noise blanker, 0 = arrêt, 1 léger, 2 moyen, 3 fort) ; station 0.154.0+ : `zoom`
    (1, 2, 4, 8 ou 16, et 32 ou 64 depuis la station 0.405.0 : la ligne du waterfall ne couvre plus que `fs / zoom`) et `zoom_off` (centre de la fenêtre
    zoomée moins le centre du SDR, Hz, entier de -5 000 000 à 5 000 000, borné par la station à la largeur du SDR) ;
    `zoom` seul recentre la fenêtre sur la fréquence écoutée, et une fréquence écoutée qui sort de la fenêtre la fait
    suivre ; les lignes `sdr_line` portent alors le centre et la largeur de la fenêtre ; station 0.155.0+ : `fs`
    (largeur en Hz, une de `fs_choices`, 0 = celle de station.toml ; jamais au-delà de station.toml, plafond posé sur
    la station) et `ant` (`A` ou `B`, SDRplay seulement, vide = station.toml) : sdr-core est relancé (une à deux
    secondes sans lignes) ; au moins un) :
    nouveaux réglages du SDR, gardés sur la station (`state_dir/sdr/last.json`, jamais dans station.toml) ; `data` =
    nouvel état. Ne touche JAMAIS au poste ; envoyer une fréquence du SDR au TRX = `set_frequency` habituel (refusé
    pendant l'émission).
- **État** `{"type": "module", "module": "sdr", "data": {"kind": "sdr_state", "retain": "snapshot", "scope":
  "operators", …}}` : `state` (`starting`, `running`, `error`, `suspended` = sdr-core arrêté par la station,
  0.144.0+, `idle` = VEILLE : personne n'affiche la rubrique ni n'écoute depuis 60 s, sdr-core arrêté, réveil à
  l'ouverture de la rubrique, 0.276.0+), `waking` (vrai pendant le `starting` qui suit une veille, 0.276.0+), `driver` (`sdrplay` ou `rtlsdr`, 0.149.0+ ; une clé RTL-SDR n'a ni gain FI ni choix d'antenne), `code`
  et `detail` (cause d'une erreur : `duplicate` = numéro de série en double, 0.149.0+, `absent`,
  `busy`, `service`, `core_missing`, `config`, `exit`, `removed` ; codes ORT-6001 à ORT-6005), `serial`, `fs`
  (largeur en Hz), `center`, `lna`, `gr`, `ant`, `rate`, `bins`, `agc`, `gr_now` (réduction de gain FI réellement
  appliquée, ou `null`) et `gain_db` (gain total selon le SDR, ou `null`) (0.141.0+), `dfreq`, `mode`, `dbw`, `sql`,
  `audio` (le module démodule), `zoom` et `zoom_off` (fenêtre du waterfall, 0.154.0+), `res_hz` (largeur d'une case de la FFT en Hz, ou `null`) et `zfft` (taille de la FFT du zoom, 0 sans zoom, ou `null`) (0.405.0+, sdr-core 1.5), `nb` (réglage du noise blanker), `nb_pct` (part des échantillons effacés sur la dernière seconde, %, ou `null`) et `nb_held` (vrai : NB suspendu par l'analyse du signal) (0.407.0+, sdr-core 1.6), `fs_max` (largeur de station.toml), `fs_choices` (largeurs
  permises depuis un client), `fs_set` (largeur demandée avant bridage) et `ant_choices` (`["A", "B"]`, ou `[]` pour une
  clé RTL-SDR) (0.155.0+), `sql_open`, `chan_db` et `noise_db` (puissance du canal écouté et bruit estimé, dBFS,
  ou `null`) (0.142.0+), `overload` (surcharge du CAN signalée par le SDR), `overloads` (surcharges
  comptées depuis le lancement ; état publié au plus une fois par seconde),
  `drops` et `gaps` (échantillons perdus), `cpu` (% d'un cœur pour sdr-core, ou `null`), `restarts`, `t` ;
  0.144.0+ : `cpu_total` (sdr-core et module, % d'un cœur) et `mem_mb` (Mo), ou `null` hors Linux ; `max_cpu_pct`,
  `max_mem_mb` (plafonds de `[sdr]`) ; `load` (niveau de bridage APPLIQUÉ, 0 à 5 : 1 son du SDR coupé, 2 waterfall à
  la moitié de sa cadence, 3 waterfall à 1 ligne/s, 4 échantillonnage à 2 MHz, 5 module suspendu), `load_gw` (niveau
  décidé par la passerelle), `load_self` (niveau que le module s'impose au-delà de ses plafonds, 4 au plus),
  `load_reason` (cause, texte), `rate_eff` (cadence réellement appliquée) ; `fs` est la largeur APPLIQUÉE et
  `audio` vaut faux dès le niveau 1. Station 0.382.0+ : `narrow` (vrai pendant une analyse du signal en fenêtre
  resserrée, `[diffusion] analysis_narrow` : `fs` = 250 000) et `decim` (décimation du RSP annoncée par sdr-core 1.4).
  Station 0.383.0+ : `capture` {state : `idle` | `recording` | `processing` | `ready` | `error`, `elapsed_s`
  (enregistrement), `progress` (traitement, 0 à 100), `stage`, `end` (cause de fin : `duree`, `arret`, `emission`,
  `reglage`, `analyse`, `sdr`), `short` (capture abandonnée, moins de 1 s), `max_s` (60), `memory_only` (Raspberry Pi :
  jamais écrite sur la carte SD, perdue au redémarrage), `last` {name, size, duration_s, freq_hz, mode, end, t,
  summary {states, pep_max_dbfs}, masks {id : verdict}} (dernier fichier prêt)}. Publié chaque seconde pendant
  l'enregistrement et le traitement. Station 0.386.0+ : `saved` [{id, name, size, duration_s, freq_hz, mode, t,
  saved_t, until (s, null = sans limite)}] (les plus récentes d'abord), `saved_mb`, `saved_max_mb`.
  Station 0.390.0+ (lot AN5a) : `calibrated` [montage…] (montages étalonnés pour CE SDR qui permettent le mode A :
  `bascule_b`, `derivation`, `coupleur`) ; `analysis` gagne `mode` (`A` | `B`), `montage` (mode A) et `tx` (mode A :
  `garde` | `mesure` pendant une émission, `null` en réception) ; `capture.end` peut valoir `fin_emission` (mode A :
  la capture finit avec l'émission).
- **Bridage** (0.144.0+, `trxstation/sdr/load.py`, `gateway/sdr_load.py`, docs/sdr-cahier-des-charges.md § 2.3) :
  la passerelle mesure chaque seconde sa propre santé (température, charge des cœurs, retard de sa boucle, mémoire
  libre, décrochages de la carte son du poste) avec des seuils un cran SOUS ceux de la protection des visiteurs
  (`[access] overload_*`) ; au-delà pendant 10 s, un cran de plus (et un autre toutes les 10 s) ; un cran rendu après
  5 minutes nettement sous les seuils. Le niveau 1 coupe le son du SDR pour tous (passerelle) ; chaque niveau part au
  module par l'action `load` du bus (`args.level` 0 à 5, `args.reason`), réservée à la passerelle : un client qui
  l'envoie reçoit `invalid_params` (liste fermée des actions). Codes ORT-6006 (bridé), ORT-6007 (revenu à la normale),
  ORT-6008 (le module se bride lui-même au-delà de `[sdr] max_cpu_pct` / `max_mem_mb`).
- **Analyse du signal** (station 0.378.0+, lot AN3b, § 20.2) : action `analyse` du bus, réservée à la passerelle
  (liste fermée des actions pour un client) : `{on: true, masks: [id…], snr_min_db: 10..40}` (gabarits connus de
  `trxstation/sdr/gabarits`, sinon `sdr_invalid` ; redite toutes les 5 s sans effet si rien ne change), `{on: false}`,
  `{pause: true|false}` (pendant toute émission ; au retour, crête et états repartent de zéro). Le module écrit `iq 1`
  / `iq 0` à sdr-core, analyse l'IQ (moteur `trxstation/sdr/analyse.py`) et envoie chaque résultat (4 par seconde)
  à la passerelle en UDP sur `[sdr] audio_port` : « ORSX », jeton du son (16 octets), JSON du résultat avec `f` (Hz
  écoutés) et `m` (mode) ; 60 000 octets au plus. La passerelle le relaie tel quel au module « diffusion » (« ORDX »,
  jeton de la diffusion). `snapshot.analysis` : réglages en cours ou `null`. ORT-6011 (erreur de calcul : analyse
  arrêtée), ORT-6012 (analyse interrompue : saturation ou trous). Station 0.390.0+ : `narrow` (fenêtre resserrée)
  enfin relayé par la passerelle (oublié à l'étape 519 : la fenêtre ne s'appliquait pas pendant une vraie diffusion).
  MODE A « Mon émission » (station 0.390.0+, lot AN5a ; cahier § 8.2, § 34) : `{on: true, …, mode: "A", montage}`
  (fiche d'étalonnage de CE SDR avec un cran d'émission utilisable, sinon `analyse_not_calibrated`) ; puis
  `{tx: true|false}` à chaque passage en émission ou en réception publié par la passerelle (aussitôt, sans attente de
  réponse ; redit toutes les 5 s avec `on`). En émission : `agc 0`, entrée et gain du cran d'émission, GARDE de la
  fiche (`guard_ms`, 50 à 2 000 ms) pendant laquelle rien n'est mesuré (résultat d'état `transition`) ; puis mesure
  (crête et états repartent de zéro). En réception : gain, entrée et AGC de réception rendus, résultat d'état
  `attente_tx`, ou `trop_courte` si l'émission a fini pendant la garde ; rien n'est mesuré en réception. Le module
  n'écrit qu'à SON récepteur, jamais au poste ; `pause` reste celle du mode B.
  RÉFÉRENCE DU MODE A (station 0.393.0+, lot AN5b ; cahier § 37) : en mode A, le module ouvre un port UDP local
  (127.0.0.1, port éphémère) publié dans `snapshot.analysis.ref_port` (`null` hors mode A), avec
  `analysis.ref_frames` (trames reçues). Pendant une émission en mode A, la passerelle y copie chaque trame de
  20 ms ÉCRITE vers le poste (après la porte d'émission) : « ORSR », jeton du son du SDR (16 octets), numéro
  (uint32) et instant de l'écriture (float64, horloge monotone de la machine), puis 960 échantillons int16 à
  48 kHz. Envoi sans attente, erreur ignorée : la chaîne d'émission n'attend jamais le module. Paquet d'un autre
  jeton ou mal formé : ignoré et compté. Le résultat de l'analyse gagne `ref` (`docs/protocole-diffusion.md`
  § 3.3).
- Page et application 0.148.0+ (lot S1b-4) : « Priorité TRX » = son du SDR baissé de 12 dB chez le client tant que `state.rig.dcd` vaut `true` (rien de nouveau dans le protocole).
- Application 0.147.0+ (lot S1c-2) : son du SDR (`listen`, seconde réception audio TOUJOURS dans l'offre, comme la page).
- Application 0.146.0+ (lot S1c-1) : waterfall du SDR (`watch`, `set`, lignes et état ci-dessous), mêmes règles que la page. Un refus dont le texte porte `{detail}` est rempli par le `detail` de la réponse (page et application, station 0.486.0+).
- **Ligne** `{"type": "module", "module": "sdr", "data": {"kind": "sdr_line", "scope": "sdr_view", "c": centre Hz,
  "s": largeur Hz, "d": "<base64>", "t": ms, "l": dBFS}}` : `d` = une valeur par case (uint8), de la fréquence la plus basse à la
  plus haute ; niveau en dBFS = -150 + 0,5 × valeur (0 = -150 dBFS, 255 = -22,5 dBFS). Fréquence d'une case
  i sur n : `c - s/2 + (i + 0,5) × s / n`. Station 0.250.0+ : `l` = niveau du canal ÉCOUTÉ (dBFS, après le filtre du
  mode), présent seulement pendant l'écoute du SDR ; la page en tire le S-SDR (≈ dBm = `l` - `gain_db` de l'état,
  S9 = -73 dBm, 6 dB par point S, plus le calage sur le TRX gardé dans le navigateur). Absent = « — ».
- **Canaux de fond** (station 0.478.0+, lot MC2a, `docs/canaux-cahier-des-charges.md` § 17) : champ `channels` de `sdr_state` = liste `{id, freq_hz, mode, bw_hz, agc, state (ouvert, actif, suspendu), reason (hors_plage, charge, source_absente), frames}` ; ouverts par la PASSERELLE seule (action `channel` du module, op `open` / `close` / `list`, refusée à un client) ; sdr-core 1.7 : commandes `chan open ID HZ MODE BW AGC` / `chan close ID`, événement JSON `chan`, trame de type 5 = en-tête `<IIQqd` (id, drapeaux, index, heure à l'antenne en ns, fréquence) puis 960 int16 à 48 kHz ; renvoyée à la passerelle en UDP local : « ORSC », jeton (16 octets), trame `ORS2`. Station 0.480.0+ (lot MC2b) : sdr-core 1.8, canaliseur partagé par FFT ; admission : `open` d'un canal NOUVEAU refusé `sdr_load` au-delà de 80 % de `[sdr] max_cpu_pct` (charge mesurée + 3 % par canal), état du canal `suspendu` / `charge`. Station 0.481.0+ (lot MC2c, cahier des canaux § 19) : `open` porte aussi `usage` (texte court) et `retune` (booléen : la veille peut recaler le centre du SDR quand personne ne l'utilise) ; `sdr_set` refusé `sdr_channels` (`detail` = canaux qui sortiraient de la bande) si le centre ou la largeur demandés font sortir un canal `actif` ; action `use` du module : `{on, reserved}` (`reserved` = SDR pris en exclusivité par l'arbitre) ; SDR réservé (analyse, étalonnage, arbitre) = canaux `suspendu` / `source_reservee`. Chaque entrée de `channels` porte aussi `usage` et `retune` (0.481.0+) ; la page les montre sur le waterfall (0.484.0+, lot MC2d) ; `sstv_rx` : motif `source_reservee` dit par la page et l'application 0.144.0+.
- **Trames de sdr-core** (interne à la station, `trxstation/sdr/frames.py`) : en-tête de 12 octets `ORS1`, type
  (uint32 petit-boutiste : 1 ligne, 2 JSON), longueur ; ligne = centre et largeur (float64), cases (uint16), niveau
  du canal écouté (uint16 : (dBFS + 200) × 10, 0 = pas d'écoute ; « réservé » à 0 avant la station 0.250.0), valeurs ; JSON = `started`, `status`, `event` (`overload`, `refused`), `error` (`absent`, `busy`,
  `service`, `init`, `removed`, `file`), `stopped` ; type 3 (0.142.0+) : son démodulé, 960 int16 à 48 kHz, seulement
  après `audio 1` ; type 4 (sdr-core 1.3, 0.377.0+, analyse du signal, lot AN3) : IQ du canal, 960 échantillons
  complexes float32 (I, Q entrelacés, petit-boutistes, pleine échelle 1,0) à 48 kHz autour de la fréquence écoutée
  (CW : fréquence écoutée moins 700 Hz), pris AVANT le filtre de canal (±24 kHz), seulement après `iq 1` (champ `iq`
  de `status`) ; jamais l'IQ large bande. Option `--driver sdrplay|rtlsdr` (0.149.0+) ; `--list` rend `{"devices": [{"serial", "hw",
  "driver", "product"?}], "api", "error"?}` (SDRplay LIBRES et clés RTL-SDR). Commandes sur son entrée : `freq HZ`, `gain LNA GR`, `rate N`, `agc 0|1`, `demod HZ MODE LARGEUR`,
  `sql DB`, `audio 0|1`, `iq 0|1` (sdr-core 1.3), `quit` ; sdr-core 1.1 (0.374.0+, étalonnage, lot AN2) : `ant A|B` (entrée du RSP2 à la volée ;
  événement `ant`, ou `refused` sur un autre SDR), `meas MS` (10 à 10 000 ms : trames JSON `meas` {at = index du premier
  échantillon, blk = échantillons par bloc, fs, db / ndb / pk = porteuse sur la fréquence écoutée, bruit 5 kHz au-dessus,
  crête, en dBFS} par 20 blocs, puis `meas_end` {foff_hz = écart de fréquence de la porteuse, blocks, overload ; sdr-core 1.2 : gain_db, gr_now}),
  et pour chaque `gain` ou `ant` un événement `mark` {what, at = index du dernier échantillon reçu}. Action `calibrate`
  du module (PASSERELLE seulement : `levels`, `delays`, `frequency`, `save`, `get` ; `trxstation/sdr/calib.py`).
  Son du module vers la passerelle : UDP vers 127.0.0.1:`[sdr] audio_port`, paquets
  `ORSA` + jeton (16 octets, HMAC-SHA256 du secret du module sur « sdr-audio ») + numéro (uint32) + 960 int16. Codes de sortie : 2 réglage refusé, 3 SDR absent ou pris, 4 service du fabricant injoignable, 5 init.
- **Page web** (`sdr.js`, rubrique « SDR ») : waterfall, échelle, réglages (centre, cadence ; curseur « Gain RF » =
  8 - `lna` ; « FI auto » = `agc`, sinon curseur « Gain FI » = 59 - `gr` ; appliqués pendant qu'on fait glisser, un
  envoi toutes les 0,3 s au plus), clic = fréquence lue, « QSY du TRX » par `set_frequency`.
- **Application** : lot S1c (le contrat Android connaît déjà la commande).

## 19. Monitoring inter-stations (station 0.164.0+, fonction `monitoring`)

Cahier des charges : [`docs/cdc-monitoring.md`](cdc-monitoring.md) § 17 ; protocole entre stations :
[`docs/protocole-monlink.md`](protocole-monlink.md). AIDER un opérateur en difficulté, ou ÊTRE AIDÉ. Le module
« monlink » n'a AUCUN droit sur le poste et aucune commande vers une autre station n'existe : la station qui aide ne peut
que lire et DEMANDER. Annoncée dans `hello.features` (`monitoring`) seulement pour un OPÉRATEUR, quand
`[monitor_link] enabled` et « monlink » est dans `[modules] run` ; un visiteur reçoit `forbidden`.

- `{"cmd":"monitoring","id":N,"action":…,"args":{…}}` (args : objet de 1 500 octets au plus, vérifié par le module) ;
  réponse `{"type":"result","id":N,"ok":true,"action":…,"data":…}` ou refus du module (`reason` = son motif, `ort`).
- Actions (les mêmes que le menu 6.5 d'openRemoteTRX Console) : `view` (vue : pseudo, identifiant, liaisons, voir
  `monlink.engine.Engine.view` ; depuis la station 0.499.0, chaque liaison `receiver` porte aussi `worst` = événement le
  plus grave des 24 dernières heures {code, gravite, titre, age_s} ou null, et `assist_left_s` = assistance encore
  accordée, 0 sinon ; champs absents d'une station plus ancienne), `pseudo` {pseudo}, `invite` -> {code, expires}, `join` {code} -> {peer, pseudo,
  fingerprint}, `confirm` {peer, profile?} (profil obligatoire pour la station aidée : `"essentiel"`,
  `"diagnostic"` ou objet {system, rig, freq_mode, events_min, period_s}), `profile` {peer, profile}, `pause` {peer,
  paused}, `end` {peer, purge?}, `request_assist` {peer, duration_s}, `request_report` {peer}, `answer` {peer, accept},
  `received` {peer, limit?} -> derniers événements reçus (du plus récent au plus ancien, répétitions CONSÉCUTIVES de
  même code et même texte regroupées depuis la station 0.256.0 : `{kind, at, content, text, count, first}`, `text` =
  message reçu sans « ALERTE ORT-NNNN », par exemple la cause de la mise en sécurité, `first` = horodatage du plus ancien), `send_report` {peer}, `report_part` {peer, part} -> {name,
  size, parts, part, data} (dernier rapport reçu par morceaux de 30 ko en base64url : le canal de données limite un
  message à 64 ko).
- **Page web** (`monitoring.js`, rubrique « Monitoring ») : liaisons et dernières nouvelles, aider (code), être aidé
  (code, empreinte, profil), demandes et réponses, pause, fin, rapport téléchargé ; depuis la station 0.500.0, tableau
  des stations suivies en tête (`TrxMonitoring.board`, même calcul que `monlink/board.py`) ; application 0.150.0 :
  `Monitoring.board`, même calcul.
- **Application** : à venir (le contrat Android connaît déjà la commande).

## 20. Diffusion en direct (station 0.189.0+, fonction `diffusion`)

Cahier des charges : [`docs/diffusion-cahier-des-charges.md`](diffusion-cahier-des-charges.md) ; protocole entre la
station et le serveur : [`docs/protocole-diffusion.md`](protocole-diffusion.md). Faire entendre le son du TRX à quelques
internautes sans compte sur la station, par un serveur de diffusion. Le module « diffusion » n'a AUCUN droit sur le
poste. Annoncée dans `hello.features` (`diffusion`) seulement pour un OPÉRATEUR, quand `[diffusion] enabled` et
« diffusion » est dans `[modules] run` ; un visiteur reçoit `forbidden`. Tout opérateur peut lancer ou arrêter une
diffusion, y compris celle d'un autre.

- `{"cmd":"diffusion","id":N,"action":…,"args":{…}}` (args : objet de 600 octets au plus) ; réponse
  `{"type":"result","id":N,"ok":true,"action":…,"data":…}` (`data` = état de la diffusion, sauf `listener` et
  `reveal`) ou refus.
- La PASSERELLE fabrique les arguments transmis au module : liste fermée par action, nom de l'opérateur (pseudo ou
  identifiant du compte) ajouté par elle ; un client ne choisit jamais la cause d'un arrêt.
- Actions :
  - `status` : état (mêmes champs que `state.diffusion`) ;
  - `start` {access `prive` (défaut) | `public`, hours 1 à 24 (défaut 1) ou `null` = sans limite, voice (défaut
    false : SILENCE pendant les émissions), meta [champs choisis parmi pseudo, indicatif, frequence_hz, mode, bande,
    tx, s_metre, message ; défaut : pseudo], pseudo, indicatif, message, confirm} ; la PREMIÈRE diffusion de la
    station est refusée (`diffusion_confirm_required`) tant que l'opérateur n'a pas confirmé l'avertissement de
    responsabilité (cahier § 1.1) : le client l'affiche puis renvoie `start` avec `"confirm": true` ; la station
    s'en souvient ;
  - `stop` : arrête la diffusion en cours (cause « opérateur ») ;
  - `listener` {user?, password? | generate: true} -> {listener_user, listener_password} : identifiants des
    auditeurs du montage privé, fixes ensuite ;
  - `reveal` -> {listener_user, listener_password} : le mot de passe, à la demande de l'opérateur (seules réponses
    qui le portent ; jamais dans `state`).
- Refus : ceux du module, préfixés par la passerelle : `diffusion_busy`, `diffusion_disabled`,
  `diffusion_no_secrets`, `diffusion_confirm_required`, `diffusion_malformed`, `diffusion_unknown_action` (code
  ORT-6109), `diffusion_unavailable` (pas de module), `diffusion_error` (ORT-4018) ; plus `module_absent`, `timeout`.
- `state.diffusion` (opérateurs seulement, absent sinon ; exemple `state_diffusion` de `tests/protocol/messages.json`) :
  `enabled`, `active`, `accepted`, `outside_bands` (`[diffusion] outside_bands` : false = silence pour les auditeurs
  hors des `[[bands]]`, appliqué par la passerelle), `codec`, `problem`, `last_stop` {cause, at}, `listen_page` ;
  pendant une diffusion,
  `access`, `voice`, `phase` (`connexion`, `en_direct`, `nouvel_essai`), `listeners` (nombre donné par le serveur,
  donnée non fiable), `operator`, `remaining_s` (null = sans limite), `stream_url`, `listener_user`, `meta_choice`,
  `silence` (depuis 0.191.0 : raison d'un silence voulu pour les auditeurs, `hors_bandes`, `emission` = opérateur en
  émission sans sa voix diffusée, `pas_de_son` = plus de son du poste ; null quand le son passe ; aussi envoyée au
  serveur, `docs/protocole-diffusion.md` § 3.1).
  Causes d'arrêt : `operator`, `duration`, `overload`, `gateway_restart`, `auth`, `disabled`, `station_stop`.
- **Page web** (`diffusion.js`, rubrique « Diffusion en direct », indicateur « DIFFUSION » de l'en-tête, toujours
  visible pendant une diffusion) : lancement (accès, durée, voix, informations diffusées), avertissement au premier
  lancement, arrêt, adresse de la page des auditeurs, identifiant et mot de passe des auditeurs (sur demande, en
  générer un).
- **Application** : à venir (lot D4 ; le contrat Android connaît déjà la commande).

### 20.1 Diffusion depuis le SDR (station 0.371.0+, fonction `diffusion_sdr`, lot AN1)

Cahier : [`docs/analyseur-signal-cahier-des-charges.md`](analyseur-signal-cahier-des-charges.md) (§ 6, § 7). Annoncée
seulement pour un OPÉRATEUR, quand les modules « diffusion » et « sdr » sont en service.

- `start` reçoit en plus `source` (`trx` par défaut | `sdr`) et, pour `sdr`, `sdr` : `{"follow": true}` (défaut :
  le SDR écoute la fréquence et le mode du poste, LUS par la passerelle, son centre décalé de 25 kHz) ou des réglages
  libres du SDR (mêmes champs que la commande `sdr` `set`, § 18 : `dfreq_hz`, `center_hz`, `mode`, `dbw`, `ant`, `lna`,
  `gr`, `agc`… vérifiés par le module ; jamais les deux).
- **Arbitre** : la passerelle sait qui utilise le SDR (rubrique affichée, écoute, prise d'une diffusion). Le lancement
  exige un SDR LIBRE (aucun AUTRE opérateur ne l'utilise) ; la diffusion le prend en EXCLUSIVITÉ jusqu'à sa fin,
  quelle qu'en soit la cause (prise rendue au plus 12 s après, en mémoire seulement). Pendant la prise, toute commande
  `sdr` d'un autre client est refusée (`sdr_busy`, avec `who` et `what`), sauf `state` et `watch` / `listen` à
  `false` ; le propriétaire garde sa rubrique et ne règle le SDR lui-même qu'en réception libre.
- Son : le son démodulé du SDR remplace celui du poste ; COUPÉ pendant toute émission de la station (comme pour les
  opérateurs, § 18) ; AUCUN silence hors bandes (l'opérateur est responsable) ; `voice` ignoré ; métadonnées
  `frequence_hz`, `mode`, `bande` = celles du SDR écouté.
- Refus en plus : `diffusion_sdr_busy` (avec `who`, `what` : `listen`, `view`, `diffusion`), `diffusion_sdr_absent`,
  `diffusion_sdr_no_freq` (fréquence du poste inconnue), `sdr_invalid` (réglage libre refusé par le module),
  `diffusion_malformed` (`sdr` mal formé).
- `state.diffusion` : `source` (`trx` | `sdr`, pendant une diffusion) et `sdr_use` {free, owner {who, purpose, since,
  follow} | null, users [{who, what}]} (exemple `state_diffusion_sdr` de `tests/protocol/messages.json`).
- Page (0.372.0) et application (0.117.0), lot AN1b : choix « Source » (TRX ou SDR de la station), « Suivre le TRX » ou « Réglage libre » (fréquence en kHz, mode), ligne « qui utilise le SDR » (`sdrUse`), refus suivi de « (utilisé par …) » ; sans `diffusion_sdr`, rien ne change.

### 20.2 Diffusion avec analyse du signal (station 0.378.0+, fonction `analysis`, lot AN3b)

Annoncée seulement pour un OPÉRATEUR, avec `diffusion_sdr`, quand `[diffusion] analysis = true` (hors service par
défaut). Cahier : [`docs/analyseur-signal-cahier-des-charges.md`](analyseur-signal-cahier-des-charges.md) § 23.

- `start` reçoit en plus `analysis` : `true` (= mode B, « station reçue ») ou `{"mode": "B"}` ; seulement avec
  `source: "sdr"`. Gabarits et seuil viennent de la station (`[diffusion] analysis_masks`, `analysis_snr_min_db`).
  Station 0.390.0+ (lot AN5a) : `{"mode": "A", "montage": "bascule_b" | "derivation" | "coupleur"}` = « Mon
  émission » : la station OBSERVE ses propres émissions faites par le chemin normal (rien n'émet pour l'analyse) ;
  `voice: true` y est permis (l'émission telle que le SDR la reçoit part dans la diffusion, garde passée).
- Refus en plus : `diffusion_analysis_off` (`[diffusion] analysis = false`), `diffusion_analysis_mode` (mode
  inconnu), `diffusion_analysis_source` (source autre que le SDR), `diffusion_analysis_not_calibrated` (0.390.0+ :
  mode A sans fiche d'étalonnage du montage pour le SDR de la station, ou sans cran d'émission utilisable),
  `diffusion_malformed` (`analysis` mal formé, montage absent ou inconnu en mode A, montage donné en mode B).
- Lecture seule : la passerelle demande au module SDR l'action `analyse` (passerelle seulement, § 18), la met en PAUSE
  pendant toute émission de la station (reprise 0,5 s après le retour en réception) et l'arrête avec la diffusion ;
  jamais d'attente du module pour « T 1 » ni « T 0 ». Résultats envoyés au serveur de diffusion
  (`docs/protocole-diffusion.md` § 3.3) pour la page des auditeurs ; rien n'est envoyé aux clients.
- `state.diffusion.analysis` (pendant une diffusion avec analyse ; 0.390.0+ : `montage` et `guard_ms` en mode A ; `state`
  peut valoir `attente_tx` ou `trop_courte` en mode A, `transition` y signifie « réglage du SDR pour l'émission ») :
  `{mode, masks, snr_min_db, state, cause,
  verdicts {id: dans | hors | voisin | non_mesurable}, sent, refused, page}` (`state` = dernier état du moteur, `null`
  avant la première mesure ; `refused` = le serveur refuse les données, ORT-6111 ; `voisin` et `page`, adresse de la
  page d'analyse du serveur, depuis 0.379.0). Depuis 0.384.0 (lot AN4b), `capture` quand une capture de la diffusion
  part au serveur (`docs/protocole-diffusion.md` § 3.4) : `{name, state: envoi | envoyee | refusee, pct, status}`
  (`status` = statut HTTP du refus) ; absent sinon. Depuis 0.387.0 (lot AN4d), `kept` : captures sauvegardées
  gardées par le serveur (`docs/protocole-diffusion.md` § 3.5) : `{state: envoi | ok | refusee | indisponible, n,
  total, name, pct, status}` (`n` gardées sur `total` sauvegardées ; `name` et `pct` pendant un envoi ; `status` =
  statut HTTP du refus) ; absent avant le premier tour.
- Page (0.378.0) : case « Analyse du signal reçu (mode B) » sous la source SDR, état et gabarits dépassés dans la
  ligne d'état de la rubrique ; 0.379.0 : lien « Page de l'analyse du signal » pendant la diffusion, gabarits dépassés
  par un voisin probable comptés à part. 0.390.0 (lot AN5a) : choix « Station reçue (mode B) » ou « Mon émission
  (mode A) : <montage> » (un par montage de `sdr_state.calibrated`), case de la voix en mode A. Application (0.118.0) :
  case du mode B ; mode A à venir.

## 21. Allumage et extinction du poste (station 0.222.0+, fonction `power`)

Cahier des charges : [`docs/alimentation-poste-cahier-des-charges.md`](alimentation-poste-cahier-des-charges.md).
Annoncée dans `hello.features` (`power`) seulement pour un OPÉRATEUR, quand `[power] enabled` (openRemoteTRX Console, menu 2.8 ;
hors service par défaut) et que le poste déclare « set / get Power Stat » (`hello.capabilities.can_set_power`,
`can_get_power`). Un visiteur reçoit `forbidden`. N'importe quel opérateur connecté peut éteindre.

- `state.rig.power` (tous les clients, visiteurs compris) : `"on"`, `"off"` (éteint OU muet : Hamlib lit « éteint »
  quand un Yaesu ne répond plus) ou `null` (poste qui ne le déclare pas). Poste éteint : fréquence, mode, S-mètre,
  PTT à `null` ; toute prise d'émission et tout réglage sont refusés (`rig_off`), pendant un allumage ou une
  extinction aussi (`power_busy`).
- `state.power` (OPÉRATEURS, station qui offre la fonction ; exemple `state_power`) : `state` (`on`, `off`,
  `starting`, `stopping`, `unknown`), `available`, `by` (compte du dernier allumage ou de la dernière extinction ;
  « extinction automatique »), `how` (`stop_hold`, `connect`, `button`, `idle`), `last` (`on` / `off` : dernier ordre
  réussi), `since` (heure Unix).
- `power_off` {confirm: true} : la station relit le PTT sur le poste (0 exigé), refuse pendant toute émission
  (`tx_active`, `local_tx`) et dans les 2 minutes qui suivent une action sur le poste (`local_active`), puis éteint.
  Refus : `power_disabled`, `power_unsupported` (ORT-2805), `power_busy` (ORT-2807), `rig_off` (déjà éteint,
  ORT-2806), `ptt_unreadable`, `power_off_failed` (ORT-2803), `cat_down`.
- `power_on` {how} : une seule à la fois pour toute la station ; une connexion fermée ne l'interrompt pas. Messages
  `power_progress` (à celui qui l'a demandé ; exemples `power_progress`) : `step` (`ports`, `check_off`, `order`,
  `wait`, `readback`, `done`), `status` (`running`, `ok`, `error`), `detail` (texte pour l'opérateur, dans sa langue), `ort` (en
  erreur), `remaining_s` (pendant `wait`). Réponse : `result` = `on` (avec `seconds`, `rig` : « 7 074,00 kHz USB, en
  réception ») ou `already_on` ; refus avec `reason`, `ort`, `step`, `detail` : `port_missing`, `port_moved`,
  `port_mismatch`, `port_identity` (ORT-2809 : aucun ordre envoyé, le nouveau port est NOMMÉ, jamais ouvert),
  `rig_silent`, `cat_down`, `power_on_failed`, `power_on_timeout` (ORT-2803), `power_on_tx` (ORT-2808 : le poste
  s'est allumé en émission, remis aussitôt en réception), `power_disabled`, `power_unsupported`, `power_busy`.
- Allumage à la connexion (décision de l'utilisateur, 2026-11-19) : après le `hello` et le premier `state`, un client
  d'OPÉRATEUR qui voit `rig.power` = `off` et la fonction `power` envoie `power_on` avec `how: "connect"`, UNE fois par
  connexion qu'il a lui-même demandée (jamais à une reconnexion automatique), et montre les étapes. Extinction : STOP
  maintenu 3 s, choix « Arrêter le TRX à distance », confirmation, puis `power_off`.
- **Page web** (station 0.223.0, lot P2) : `client.js` (`powerOn`, `powerOff`, `powerStepsView`, `powerBannerView`,
  `stopHoldChoices`), `ui.js` : bandeau « POSTE ÉTEINT » (`#power-banner`, bouton « Allumer le poste »), fenêtre
  « Allumage du TRX » (`#power-dialog`), STOP maintenu 3 s = fenêtre `#stophold-dialog` (« Se déconnecter » /
  « Arrêter le TRX à distance » grisé avec sa raison, puis « Confirmer l'arrêt à distance de votre TRX ? » ; Annuler
  par défaut et après 15 s). **Application** (0.69.0, lot P3) : `logic/Power.kt` (mêmes vues et textes que la page),
  `RigSession` (`powerOn`, `powerOff`, `powerHide`, délai de 150 s pour `power_on`), `app/PowerViews.kt` (STOP qui coupe
  dès l'APPUI, maintien 3 s, fenêtres) ; Android Auto et mode conduite : allumage à la connexion sans fenêtre, titre
  « POSTE ÉTEINT », « ALLUMAGE DU POSTE… » ou « POSTE ÉTEINT : erreur », aucun bouton.

## 22. Manipulation CW, mode A (station 0.301.0+, fonction `cw`)

Cahier : [`docs/exp-cw/cahier-des-charges.md`](exp-cw/cahier-des-charges.md). Adoptée à l'étape 413 (station 0.301.0, application 0.96.0) ;
annoncée (`cw`) à un OPÉRATEUR seulement, quand `[cw] enabled` (désactivée par défaut). Client prévu : l'application
Android seule (page CW, ouverte par le mode CW ou CWR) ; la page web ne s'en sert pas.

- `cw_arm` : prise d'émission NORMALE du client, porte du micro fermée. Avant : mode du poste = `[cw] data_mode`
  (jamais changé par la station), porteuse (fréquence d'émission + tonalité en USB, - en LSB) ET fréquence affichée
  dans les bandes ; option `align` = QSY de la station AVANT la prise pour que la porteuse tombe sur la fréquence
  affichée. Après : ce que le PttController a relu doit être ce qui a été vérifié, sinon coupure `cw_carrier_changed`.
- Canal de données `cw` (ouvert par le client, `ordered: false`, `maxRetransmits: 0`, client -> station seulement),
  messages JSON : `{"type":"cw","seq":3,"edges":[[41,1,1532],[42,0,1592]],"lease":1610}` ; `edges` = fronts des
  500 dernières ms (32 au plus) `[id, 1 clé fermée / 0 ouverte, ts]`, `ts` et `lease` en ms depuis le début de la
  séquence (horloge du client), `lease` = heure d'envoi (jamais avant le dernier front). Paquet à chaque front et
  toutes les 20 ms pendant la séquence, toutes les 200 ms en silence armé. Paquet mal formé, d'un autre client ou
  au-delà de 120 par seconde : ignoré. Battements (`heartbeat`) toujours exigés.
- La station rejoue les fronts `delay_ms` plus tard, à l'échantillon près. Station -> client (canal `control`) :
  `cw_state` (`state` `armed` / `playing` / `hang` / `idle`, `seq`, `buffer_ms`, `late`, `lease_cuts`, `carrier_hz`,
  `reason` à la fin), toutes les 200 ms pendant l'armement ; `cw_fault` (`seq`, `reason` : `lease_expired`,
  `keydown_too_long`, `seq_overlap`, `retake_refused` avec `detail` = code du refus, `disarm`…) ; `cw_stats` à chaque fin de séquence (`jitter_p95_ms`, `late`,
  `lease_cuts`, `max_timing_err_ms`, `delay_ms`, `end`).
- Fin d'émission (motif `last_cut_reason`) : `cw_disarm`, `cw_idle` (`[cw] idle_disarm_s` sans manipulation),
  `cw_lease_expired`, `cw_keydown_too_long`, `cw_seq_overlap`, `cw_stalled` (rendu de la station en retard),
  `cw_failed`, `cw_carrier_changed`, `cw_retake_refused`, et toutes les coupures habituelles (STOP, `tot`,
  `heartbeat`, déconnexion...).
- Variante V2 (`[cw] ptt_variant = "hang"`, réglage de la station, DÉFAUT depuis le 2026-11-28 ; V1 = `"hold"`) : après `hang_ms` de silence, la station relâche
  le PTT (`last_cut_reason` = `cw_hang`, aucun son de fin) et envoie `cw_state` `hang` : la CW RESTE armée, le client
  continue d'envoyer ses paquets et ses battements. Au front de fermeture suivant, la station reprend l'émission par le
  même chemin que `cw_arm` (anti-rebond attendu, refus = `cw_fault` `retake_refused` puis `cw_state` `idle`
  `cw_retake_refused`) ; le premier élément repris est retardé d'autant, jamais raccourci. Une coupure venue d'ailleurs
  pendant la pause (STOP, autre client) désarme pour de bon.

## 23. Réveil d'équipements du réseau local, Wake-on-LAN (station 0.318.0+, fonction `wol`)

Étape 428 (demande de l'utilisateur du 2026-11-30). Annoncée à un OPÉRATEUR seulement. La liste vient de `wol.json`
(menu 8.6 d'openRemoteTRX Console) ; la station s'y met d'office (sa carte réseau), en tête, avec `station: true`.

- `hello.wol` = `{"devices": [...]}` ; chaque équipement : `name` (32 caractères au plus), `mac` (« AA:BB:CC:DD:EE:FF »),
  `ip` (dernière adresse connue, `""` si inconnue), `station` (booléen) et, pour la station seulement, `wifi`
  (`true` = carte Wi-Fi : réveil rarement possible ; `null` = inconnu).
- Message `wol_devices` (`devices`, même forme) : envoyé à chaque opérateur connecté dès que la liste change (menu 8.6,
  carte réseau de la station trouvée après le démarrage). Le client REMPLACE sa liste et la garde (application : par
  station, dans le téléphone, pour réveiller la station quand elle est éteinte).
- `wol_wake` {mac} : paquet magique envoyé PAR LA STATION (diffusion générale et sur le /24 de la station et de
  l'équipement, UDP 9), seulement vers une MAC de la liste. Utile depuis la 4G pour un autre équipement ; la station
  ne peut évidemment pas se réveiller elle-même : le client envoie alors le paquet lui-même (Wi-Fi du même réseau) ;
  par le VPN, la diffusion ne passe en général pas (réveil par la box, ex. Freebox).
- Station 0.319.0+ (étape 429) : chaque équipement porte aussi `ping` (`true` répond au ping, `false` le bloque, `null`
  jamais vérifié) ; l'entrée de la station porte `wol_armed` (`true` = Wake-on-LAN armé sur sa carte : `ethtool`
  « Wake-on: g », sinon `/sys/class/net/<carte>/device/power/wakeup` ; Windows `WakeOnMagicPacket` ; `null` = illisible).
  `wol_probe` : état de chaque équipement, redemandé par le client toutes les 5 s tant que la fenêtre est ouverte.
- `host_shutdown` (fonction `host_shutdown`, annoncée aux seuls ADMINISTRATEURS) : la passerelle vérifie (carte filaire
  armée, aucune émission, TRX éteint ou absent de l'USB, sinon éteint par elle si `[power]` est en service puis relu
  éteint) et dépose `host-poweroff-request.json` dans le dossier d'état ; le superviseur la lit (30 s au plus), lance
  l'arrêt du menu 1.5 (`host_power.py --depuis-application`), qui revérifie l'émission. L'application ne propose
  l'arrêt qu'après un réveil réussi depuis ce téléphone (preuve gardée dans le téléphone, décision du 2026-11-30).

## 24. Réglages de menu du poste pour le distant (station 0.328.0+, fonction `rig_settings`)

Cahier `docs/bascule-distant-cahier-des-charges.md`. Annoncée à un OPÉRATEUR seulement, quand la fiche du poste
(`trxstation/rigspec/models/<n°>.toml`, `[remote_settings]`) connaît au moins un réglage. Aucun nom de marque ni de
modèle dans le protocole : le client affiche les libellés reçus, tels quels (texte de l'afficheur du poste).

- Message `rig_settings` (à la connexion de l'opérateur après la lecture, puis à chaque changement) : `mode` de la
  station (`auto` = la station règle et remet seule, `ask` = elle demande à l'opérateur, `never` = lecture seule),
  `items` = `{id, role, label, current, current_class, remote, verified, state}` et `pending_restore` (réglages basculés
  qui restent à remettre). `current` / `remote` : libellés de la valeur lue et de la valeur pour le distant (`null` si
  inconnue ou sans objet) ; `current_class` : `remote_ok`, `local_mic`, `keys_port`, `off`, `other` ou `null` ;
  `verified` : lecture confirmée à l'afficheur par une qualification ; `state` : `ok`, `to_change` (la station peut le
  régler), `switched` (réglé par la station, remis à la fin), `failed`, `unknown` (illisible), `read_only`.
- `rig_settings_apply` {ids} : voir le tableau des commandes. La station choisit les valeurs (jamais le client),
  enregistre les valeurs d'origine sur son disque AVANT d'écrire, relit chaque écriture et remet l'origine si la
  relecture est fausse.
- Remise en état : au départ du dernier opérateur, avant l'extinction du poste à distance, à l'arrêt de la passerelle,
  au démarrage après un plantage ; un réglage changé au poste entre-temps est laissé.
- Refus `rig_mod_mic` de toute prise d'émission (toggle, mesure de TOS, SELCALL, CW) quand la source de modulation est
  lue sur le micro du poste dans le mode d'émission (réglage confirmé à l'afficheur) ; valeur illisible : pas de refus.

## 25. Scan de fréquences (station 0.333.0+, fonction `scan`)

Cahier `docs/scan-cahier-des-charges.md`. Annoncé aux OPÉRATEURS ; les visiteurs reçoivent le message `scan` (bandeau)
mais aucune commande. RÉCEPTION SEULE : la station ne prend jamais l'émission pour un scan.

- Plage : la plus petite plage d'usage (bandes amateur, CB, plages de l'utilisateur) qui contient la fréquence du poste,
  coupée au segment de relais du poste (fiche technique, `[scan] segments_khz`) : jamais de changement de bande.
- Message `scan` (à tous, à chaque changement) : `active`, `owner` (identifiant de l'opérateur), `phase` (`preparing`,
  `searching`, `identifying` (zoom sur une station, scan guidé), `listening`, `pause`, `watching`, `stopped`), `index` / `total`, `hz`, `name` (mémoire), `range` {name, low_hz,
  high_hz}, `source`, `step_hz`, `sideband` (`LSB` / `USB` attendue quand le mode BLU n'est pas celui d'usage, sinon
  `null`), `dwell_ms`, `hang_s`, `resume`, `reason` (fin : `user`, `stop`, `ptt`, `qsy`, `owner_left`, `local`, `rig`,
  `cut`, `tx`, `found`, `error`, `station_stop`, ou un motif de refus) et `differences` (réglages pas remis).
- Scan GUIDÉ PAR LE WATERFALL (station 0.334.0+, fonction `scan_spectrum`, `scan_start` `spectrum` = vrai) : la station
  met le spectre du poste en mode FIXE sur la plage (remis à l'arrêt) et ne visite que les stations qu'il y repère ;
  phase `watching` = bande silencieuse, aucun QSY ; champs `spectrum` (vrai tant que le waterfall guide le scan, faux
  s'il ne répond plus : retour au pas), `candidates` (stations repérées au dernier passage) et `signal_mode`
  (station 0.335.0+ : AM, FM, LSB, USB reconnu dans le zoom, null = ambigu ; le poste est mis dans ce mode) ;
  station 0.339.0+ : CYCLE (décisions de l'utilisateur du 2026-12-02) : acquisition LARGE du waterfall pendant
  `acquire_s` (phase `acquiring`, champs `acquired_s`, `acquire_s`, `window_index` / `windows` : fenêtres de 500 kHz
  au plus), raies repérées, puis pour chacune zoom (`identifying`) et présentation son ouvert pendant `present_s`
  (`listening`, `present_left`) ; « Rester » = `scan_stop`, « Passer » = `scan_skip` ; liste finie = nouvelle
  acquisition ; `resume` = `stop` : arrêt sur la première station validée.
  station 0.337.0+ : REF du spectre réglée par la station (`scope_ref`, remise à l'arrêt) et waterfall
  inutilisable = scan ARRÊTÉ (`reason` = `scan_spectrum`), plus de retour au pas.
  Station 0.335.0+ : arrêt sur le pas (CB = centre du signal sur le canal de 5 kHz ; amateur = kHz de la porteuse
  supprimée, la BLU d'usage de la bande d'abord), zoom du spectre (centré, ± 10 kHz) pour reconnaître le mode, CW et
  numérique étroit jamais retenus, maintien et reprise jugés sur le waterfall seul (plus de squelch). Outil de DÉTECTION, pas
  un affichage pour l'opérateur.
- ZONES (station 0.347.0+, fonction `scan_zone`, demande de l'utilisateur du 2026-12-02) : `hello.scan_zones` =
  liste `{id, range, range_low_hz, range_high_hz, low_hz, high_hz}` (aujourd'hui `dx` : CB, 27 400 à 27 800 kHz) ; le
  client propose la zone quand le poste est entre `range_low_hz` et `range_high_hz` ; `scan_start` `zone` = `id`
  restreint la plage (mémoires et pas, scan guidé compris) ; zone inconnue pour la plage = refus `scan_range` ;
  champ `zone` repris dans le résultat et le message `scan`.
- STATIONS ENTENDUES (station 0.349.0+, demande de l'utilisateur du 2026-12-02) : champ `heard` du message `scan`
  (scan guidé) : stations présentées pendant CE scan, 30 au plus, `{hz, mode, s_db, seen, stars, fresh}` : `hz` =
  fréquence du poste (après recalage), `s_db` = S-mètre le plus fort de la présentation (dB / S9, null sans mesure),
  `seen` = acquisitions où la raie a été vue, `stars` 0 à 3 (vue dans 2 / 4 / 6 acquisitions), `fresh` = vue à la
  dernière acquisition de sa fenêtre ; ordre : `fresh` d'abord, la plus récemment présentée en tête. Le client
  l'affiche à la place des mémoires ; toucher une ligne = `set_mode` / `set_frequency` ordinaires (le scan s'arrête).
- FRÉQUENCES SAUTÉES (station 0.350.0+, fonction `scan_exclude`, demande de l'utilisateur du 2026-12-02 : porteuse
  pure de 27,430 MHz présentée souvent) : liste gardée par la station (`<state_dir>/scan-sauts.json`, 200 au plus),
  commune à tous les clients : `hello.scan_excludes` = `[{hz, mode}]`, champ `excludes` du message `scan` à chaque
  changement ; `scan_exclude_add` / `scan_exclude_remove` {`hz`, `mode`} (opérateurs ; résultat `excludes`) ; une
  station du scan guidé à moins de 1 kHz et du même mode n'est jamais présentée.
- MODÈLES DE SCAN (station 0.351.0+, fonction `scan_template`, demande de l'utilisateur du 2026-12-02) : modèles
  nommés gardés par la station (`<state_dir>/scan-modeles.json`, 50 au plus) : `{name, low_hz, high_hz, modes, acquire_s,
  present_s, resume, silence}` (plage facultative = toute la bande ; `modes` parmi USB, LSB, AM, FM) ; `hello.scan_templates`,
  champ `templates` du message `scan` à chaque changement ; `scan_template_save` (mêmes champs + `replace` : vrai =
  « Mettre à jour », faux = « Enregistrer sous », refus `scan_template_exists` si le nom existe), `scan_template_delete`
  {`name`} ; résultat `templates`. Un modèle ne lance rien : le client remplit sa fenêtre puis envoie `scan_start` avec
  `low_hz` / `high_hz` (plage DANS une seule plage d'usage et un seul segment de relais, 5 kHz au moins, sinon refus
  `scan_range`) et `modes` (stations d'un autre mode jamais présentées).
- Silence pendant la recherche : fait par le CLIENT (son coupé tant que `phase` = `searching`), bandeau toujours visible.
  Page (étape 639, station 0.496.0, lot SC5) : `scan.js`, mêmes règles et mêmes commandes que l'application.
- Pendant le scan, la station coupe le coupleur et passe le CAG en FAST ; valeurs d'origine écrites sur son disque
  AVANT d'écrire, remises et relues à tout arrêt (et au démarrage après un plantage).
- Arrêts : `scan_stop`, STOP, toute coupure, `toggle` de N'IMPORTE QUEL opérateur (réponse `scan_stopped` : AUCUNE
  émission sur cet appui, un second appui émet normalement), fréquence, mode ou réglage changé par un opérateur
  (commande exécutée après l'arrêt), connexion du propriétaire perdue, action sur le poste, poste éteint.
- Coupleur d'origine pas relu remis : toute prise d'émission est refusée (`scan_tuner`) jusqu'à sa remise.

## 26. Journal de trafic (station 0.356.0+, fonction `journal`)

Contrat complet : `docs/protocole-journal.md` ; cahier `docs/journal-trafic-cahier-des-charges.md`. Annoncé aux
OPÉRATEURS seulement quand `[journal] enabled` et le module « journal » tourne ; un visiteur ne reçoit ni la fonction
ni aucun message du journal. Le module n'a AUCUN droit sur le poste.

- Commande `journal` {`action`, `args`} (args : objet JSON de 8 000 octets au plus, vérifié par le module), actions :
  `info` (activités tenues, seuils des QSO probables, indicatifs et locator de la station, fréquence, mode et activité
  du poste), `list` {`activity`, `status` (draft / valid / deleted), `call`, `before_ms`, `limit` ≤ 100} -> `qsos`,
  `more`, `get` {`activity`, `id`} -> `qso`, `revisions`, `save` {`activity`, `id` (absent = saisie manuelle :
  heure, fréquence, mode et station remplis par la station), `revision`, `fields`, `validate`}, `validate`, `delete`,
  `restore` {`activity`, `id`, `revision`}, `mark` {`activity` facultatif} (« Marquer QSO » : brouillon à l'heure, la
  fréquence et le mode du poste), `history` {`activity`, `call`} -> `count`, `last`, `qsos` (10), `note`, `equipment`, `suggest` {`activity`,
  `text`} -> `text`, `calls` (8 indicatifs validés qui contiennent le texte, ceux qui commencent par lui d'abord),
  `country`, `continent` (RA, d'après le cty.dat du Cluster DX, `null` sans lui) (grand clavier, station 0.357.0),
  `lookup` {`activity`, `call`, `refresh`} -> fiche annuaire HamQTH / QRZ.com depuis le cache (`found`, `fields`,
  `sources`, `pending`, `problems`), la suite par le message du module `kind` = `lookup` (station 0.358.0,
  `docs/protocole-journal.md` § 7),
  `note` {`activity`, `call`, `note`}, `settings` {`probable`: seuils} -> `probable`, `export` {`activity`, `from_ms`,
  `to_ms`, `part`} -> ADIF par morceaux de 48 000 octets (`part`, `parts`, `size`, `name`, `data` en base64 ; partie 0
  = nouvel export, gardé 120 s). Réponse : `result` avec `action` et `data`.
- Champs d'un QSO (`fields`, liste fermée) : contrat § 3. L'opérateur enregistré est le pseudo du compte, fabriqué par
  la passerelle. Une `revision` qui n'est plus la dernière = refus `journal_conflict`.
- Refus : `journal_unavailable` (module absent), `journal_error`, `journal_off`, `journal_activity`, `journal_cb_off` (poste hors bandes radioamateur, journal CB pas activé), `journal_unknown`,
  `journal_conflict`, `journal_call`, `journal_field`, `journal_status`, `journal_rig`, `journal_args`.
- Message du module (type `module`, module `journal`, opérateurs seulement) à chaque changement : `kind` = `journal`,
  `activity`, `drafts` (brouillons en attente : `id`, `origin`, `call`, `time_on_ms`, `freq_hz`, `mode`, `revision`),
  `changed` (id du QSO changé ou null).
- Événement `ptt` du bus des modules : champs `owner` (compte qui émet, null = micro du poste) et `reason` (motif de
  la dernière coupure) ajoutés (0.356.0+).

## 27. Traceur CAT (station 0.364.0+, fonction `cattrace`)

Cahier : `docs/trace-cat-cahier-des-charges.md`. Annoncé aux seuls opérateurs ADMINISTRATEURS (`admin = true` dans
`[[clients]]`) quand `[cattrace] enabled` ; jamais à un visiteur. LECTURE SEULE : aucune action ne parle au poste.

- Commande `cattrace` {`action`, `args`}, actions :
  `info` -> résumé (`entries`, `capacity`, `seq`, `span_s`, `rate` échanges/s sur 10 s, `anomalies`, `errors`,
  `pending`, `receivers`, `triggers`, `commands`, `ort_codes`, `pre_s`, `post_s`) ;
  `view` {`show` : all | anomalies | errors | ptt | main | sub, `collapse` (booléen, défaut true : lectures inchangées
  regroupées, champ `repeat`), `limit` 1 à 200 (défaut 100, les plus récents), `since` (numéro : seulement après)}
  -> `entries` (champs du cahier § 2 : `seq`, `t`, `ms`, `layer`, `origin`, `cmd`, `name`, `op`, `arg`, `vfo`, `rx`,
  `reply`, `rprt`, `error`, `cat`, `state`, `anomalies`, `events`, `changed`, `expected`, `repeat`, `last_t`) et
  `summary` ;
  `freeze` -> `started` (false : trace déjà en cours ou trop récente) ;
  `files` -> `files` (`name`, `size`, `mtime`, la plus récente d'abord) ;
  `file` {`name` (trace-AAAAMMJJ-HHMMSS-motif.jsonl), `offset`} -> `name`, `total`, `offset`, `lines` (400 lignes
  JSON au plus ; la première ligne du fichier est l'en-tête) ;
  `panel` (station 0.365.0+, lot T3) {} -> `panel` = façade reconstituée en direct ; {`name`, `upto` (numéro
  d'échange, facultatif, seulement avec `name`)} -> façade d'une trace figée à cet échange : `name`, `panel`, `upto`,
  `range` {`first_seq`, `last_seq`, `first_t`, `last_t`, `trigger_seq`, `initial` (état d'avant la fenêtre connu :
  en-tête `panel_initial`, traces de la 0.365.0+)}, `marks` [{`seq`, `t`, `bad`}] (anomalies et événements, 300 au
  plus). Une façade : `receivers`, `seq`, `t`, `vfo`, `columns` {`main`, `common`, et `sub` pour deux récepteurs} =
  [{`id` (groupe : display, rx, mode, tx, meters, rig, raw), `controls` [{`id`, `label`, `key`, `fmt`, `state` (on,
  off, val, never = jamais vu, uncertain = vu sans savoir pour quel récepteur, refused = refusé par le poste),
  `display`, et selon le cas `value`, `n`, `errors`, `refused`, `last_t`, `last_seq`, `cmd`, `origin`, `local` (changé
  sur le poste) et `local_t`, `via` (vfo, active, unknown, cat), `src` (read, write), `uncertain` {`n`, `display`,
  `last_t`}, `name` (trame brute)}]}], `unknown` [{`id`, `n`, `value`, `last_t`, `last_seq`, `cmd`, `errors`}]
  (inconnues de nos tables). Disposition : `trxstation/cattrace/tables/panel.toml`. Chaque échange de `view` porte
  aussi `key` (« freq », « level AF », « func NB »…). Réponse : `result` avec `action` et `data`.
  COUCHE B (station 0.366.0+, lot T4) : `diag_start` {`minutes` 1 à 30, défaut 5} -> `diag` {`requested`, `until`,
  `minutes`} : DEMANDE du mode diagnostic (la passerelle écrit la demande, le SUPERVISEUR relance rigctld en
  « -vvvvv -Z », en réception confirmée seulement, puis le remet en mode normal à l'échéance) ; `diag_stop` {} ->
  `diag` {`requested` : false, `stopped`}. `info` et `summary` portent alors `layer_b` (entrées de la couche B reçues)
  et `diag` {`requested`, `until`, `minutes`, `by`, `active` (rigctld applique CETTE demande), `applied` (rigctld en
  mode diagnostic), `since`, `blocks`, `frames`, `commands`, `no_bytes` (rigctld en diagnostic, commandes vues, aucun
  octet : ce Hamlib ne les écrit pas), `errors`} (null si la passerelle n'a pas de lecteur). `view` accepte aussi
  `show` = `layer_a` | `layer_b`. Une entrée de la couche B (`layer` « B ») : `name` (fonction de Hamlib, « hamlib »
  pour ses propres interrogations, `origin` « hamlib »), `cmd` (trame envoyée : « FA; » ou « FE FE 94 E0 03 FD » ;
  « — » sans trame), `ms`, `rprt`, `protocol` (icom_civ, yaesu_newcat, bytes), `frames` [{`dir` (tx, rx), `ms` (depuis
  le début du bloc), `hex`, `echo` (écho du bus CI-V), `dec` [trames décodées : comme `cat` (`code` / `cmd`, `sub`,
  `params` / `data`, `name`, `rx`, `known`, `role`) plus `value` (fréquence, mode, niveau… lus d'après la table) et
  `vfo_switch`]}], `a_seq` (échange de la couche A rattaché), `cache` (≈ : réponse donnée par rigctld SANS octet vers
  le poste), `swap` (⇄ : Hamlib a changé de VFO ou de récepteur au milieu de la commande), `truncated`. L'échange de
  la couche A rattaché reçoit `b_seq`, `cache`, `swap` ; une commande de la façade, `cache`, `cache_t`, `swap`,
  `swap_t`.
  RELANCE PRÉVUE (station 0.369.0+, étape 498) : une perte de liaison (`error` link ou timeout) dans les 30 s qui
  suivent une relance de rigctld voulue par le mode diagnostic (marqueur `diag-restart.json` écrit par le superviseur
  juste avant) prend `state` « planned » et l'événement `diag_restart` : ni anomalie, ni erreur dans `summary`, aucune
  trace figée. La page demande chaque vue (`show`) à la station, sur toute sa mémoire, et non plus sur sa propre copie.
- Refus : `cattrace_unavailable` (pas administrateur, ou traceur coupé, ou mode diagnostic indisponible),
  `cattrace_file` (nom refusé, trace absente),
  `cattrace_error`.

## 28. Banc du SQLvox (station 0.368.0+, fonction `sqlvox_bench`)

Lot SV1 du SQLvox ([`docs/scan-cahier-des-charges.md`](scan-cahier-des-charges.md) § 26). Annoncée dans
`hello.features` (`sqlvox_bench`) seulement pour un OPÉRATEUR, quand `[sqlvox] bench = true`. Le client montre deux
boutons « Voix » / « Pas voix » sous le squelch ; chacun envoie `sqlvox_sample` (`label` = `voice` ou `other`). La
station écrit les 10 dernières secondes du son REÇU (après gain et limiteur, avant FreeDV et SELCALL), en WAV mono
48 kHz 16 bits, avec un JSON (étiquette, heure UTC, fréquence, mode, largeur, S-mètre, squelch, `dcd`, CAG, version),
dans `state_dir/sqlvox-banc/`. L'anneau du son reçu est vidé pendant une émission : un extrait ne contient jamais de
son émis. Rien n'est effacé d'office : au-delà de `[sqlvox] bench_max`, refus `sqlvox_bench_full`. Réception seule :
aucune commande vers le poste.

## 29. Installation express : première émission et liste de fin (station 0.425.0+, lot E3)

Cahier : `docs/installation-express-cahier-des-charges.md` § 6.4, § 6.5. Seulement pour une station installée par
l'installation express (fichier `express-installation.json` du dossier d'état) tant que sa liste n'est pas finie ;
jamais à un visiteur. Rien n'agit sur le poste : la fréquence proposée passe par `set_mode` puis `set_frequency`,
l'émission par le `toggle` habituel.

- Message `express` (voir § 8) : `first_tx` (une émission à distance a été CONFIRMÉE), `challenges` = les trois défis
  de sécurité, notés par la STATION quand ils arrivent vraiment, jamais cochés par le client : `stop` (STOP pendant
  SA propre émission), `close` (connexion fermée pendant SA propre émission), `band` (`toggle` refusé
  `out_of_band`) ; `items` dans l'ordre de la liste : `bands`, `compatible` (poste potentiellement compatible
  seulement), `callsign` (fait aussi si `[journal] callsign` est réglé), `rig_tot`, `challenges` (fait quand les
  trois défis le sont), `alerts` (fait aussi si les alertes du téléphone sont réglées), `app`, `remote` ; `suggest` =
  fréquence permise par la liste des bandes (28,5, 14,25, 7,15, 3,7 MHz ou 145,5 MHz, la première permise) et mode
  (premier de `[rig] tx_modes`, sinon USB, FM au-dessus de 100 MHz) ; `outside_hz` = fréquence HORS de la liste
  pour le défi `band` (10, 5, 15 ou 20 MHz, la première refusée ; null si toutes sont permises).
- Commande `express` {`action`} : `view` -> `result` avec `express` (le message, ou null) ; `ack` {`item` : bands,
  compatible, callsign, rig_tot, alerts, app, remote} : point lu, puis le message à jour. Liste finie : plus aucun
  message.
- Refus : `express_unavailable` (pas d'installation express, ou point absent de la liste).

## 30. Réception SSTV (station 0.447.0+, fonction `sstv`)

Cahier : `docs/sstv-cahier-des-charges.md` § 5 et § 10 (lot SS1b). OPÉRATEURS seulement, jamais un visiteur.
RÉCEPTION SEULE : rien n'agit sur le poste ni sur le PTT (émission : § 30.1). Le décodeur tourne
SUR LA STATION, sur le son du poste à pleine qualité (bus de canaux), jamais sur le téléphone.

- Commande `sstv` {`action`, `args`}, actions :
  - `set` {`on` : true / false} : entrée et sortie du mode SSTV de CE client. Tant qu'au moins un opérateur est en
    mode SSTV, la station décode ; le dernier qui sort (ou dont la connexion se ferme) laisse finir l'image en cours,
    puis le décodage s'arrête, sauf veille `[sstv] rx_watch = true`. Réponse : `sstv` = `watch`, `source` (`rig`,
    `sdr`, `both`), `viewers`, `channels` [{`source`, `state` (`actif`, `en_attente`, `suspendu`), `reason` (`hors_plage` : `sdr_freq` hors de la bande du SDR, `source_absente` : SDR arrêté ou en veille, `charge`, ou vide), `freq_hz` (fréquence demandée au SDR, null pour `rig`)} (`reason` et `freq_hz` : 0.479.0+)], `decoding` [{`source`, `mode`, `label`, `lines`,
    `height`, `freq_hz`, `utc_ms`}] (image en cours), `gallery` (nombre d'images).
  - `gallery` : `images` (plus récente en tête) [{`id`, `utc_ms` (début de l'image, heure à l'antenne),
    `freq_hz` (ou null), `mode`, `label`, `source`, `status` (`complete`, `incomplete`), `lines`, `height`, `width`,
    `keep`}], `max` (`[sstv] gallery_max`).
  - `image` {`image`, `part` (0 à 99, défaut 0)} : l'image PNG par morceaux de 36 000 octets, en base64 : `image`,
    `part`, `parts`, `size`, `data`. Demander `part` = 0, 1… jusqu'à `parts` - 1.
  - `keep` {`image`, `keep`} : marque « garder » (jamais effacée d'office quand la galerie est pleine).
  - `delete` {`image`} : efface l'image de la station.
  - Identifiant d'une image : `AAAAMMJJ-HHMMSS-<mode>` (UTC), suivi de `-2`, `-3`… si deux images ont la même seconde.
- Message `sstv_rx` (à chaque opérateur en mode SSTV) :
  - `start` : `source`, `mode`, `label`, `width`, `height`, `freq_hz`, `utc_ms` ;
  - `rows` : `source`, `mode`, `first` (première ligne), `count`, `width`, `rgb` (base64 de `count` × `width` × 3
    octets, rouge-vert-bleu) ; aperçu qui se remplit, l'image finale est rendue de nouveau à la fin ;
  - `end` : `source`, `mode`, `label`, `status` (`complete`, `incomplete`, `discarded`), `reason` (`signal_perdu`,
    `nouvelle_image`, `trou`, `emission` : image qui chevauche une émission du poste, `trop_courte` : arrêtée avant
    `[sstv] partial_min_pct` avec `discard_partial`), `lines`, `height`, `freq_hz`, `utc_ms`, `image` (identifiant
    dans la galerie, null pour une image jetée) ;
  - `state` (0.479.0+, lot SS6) : `sstv` = même contenu que la réponse de `set`, envoyé quand l'état d'un canal déjà
    ouvert change (SDR hors de sa bande, arrêté, station chargée, puis repris).
- À la reconnexion, le client relit `gallery` et télécharge ce qui lui manque (l'application range les images
  complètes dans Photos, lot SS1c).
- Refus : `sstv_unavailable` (fonction absente, visiteur), `sstv_image` (image inconnue ou illisible), `invalid`
  (morceau au-delà de `parts`).

### 30.1 Émission SSTV (station 0.472.0+, fonction `sstv_tx`, lot SS2a)

Cahier : `docs/sstv-cahier-des-charges.md` § 6 (lot SS2a). `[sstv] tx_enabled = true` sur la station (désactivé par
défaut) ; OPÉRATEURS en mode SSTV seulement (`sstv` `set` {`on`: true}), jamais un visiteur, ni depuis Android Auto
ni le mode conduite. Le son est fabriqué PAR LA STATION ; le micro du client reste fermé du début à la fin.

- Réponse de `sstv` `set` {`on`: true} : champ `tx` en plus (fonction `sstv_tx`) = {`enabled`, `modes` [{`name`,
  `label`, `seconds` (durée, en-tête VIS compris), `width`, `height`, `tot_s` (TOT réservé : durée + `[sstv]
  tot_margin_s`, arrondi à la seconde du dessus), `allowed` (sous le plafond `[safety] tot_ceiling_s`),
  `needs_ack` (au-delà du TOT de l'opérateur)}], `user_tot_s`, `ceiling_s`, `needed_s` (TOT réservé du plus long
  mode permis, s'il dépasse le TOT de l'opérateur ; 0 sinon), `ack`, `image` (mode de l'image prête, ou null),
  `sending` (null, ou {`owner`, `mode`, `label`, `seconds`, `tot_s`, `elapsed_s`}), `reason` (dernière fin)}. Le
  même `tx` revient dans les résultats des commandes ci-dessous. Sortir du mode SSTV (`set` {`on`: false}) ou fermer
  la connexion oublie l'autorisation et l'image, et coupe une image en cours (`sstv_off`).
- `sstv_upload` {`mode`, `part` (0 à 11), `parts` (1 à 12), `data` (base64, 48 000 caractères au plus)} : l'image
  PNG par morceaux, à la taille EXACTE du mode (320 × 240 pour Robot 36, 320 × 256 pour les autres) ; n'émet RIEN.
  Réponse : `mode`, `received`, `parts`, `ready` ; au dernier morceau, image vérifiée (PNG seulement, taille lue
  avant décompression) et gardée (la dernière seulement), `tx`. Refus `sstv_upload` (taille, format, morceau
  illisible), `sstv_tx_mode` (mode non proposé à l'émission), `sstv_not_on`.
- `sstv_tot_ack` : l'opérateur autorise le TOT réservé (fenêtre UNE fois au passage en mode SSTV, si `needed_s` > 0) ;
  autorisation EN MÉMOIRE, pour cette connexion et ce passage en mode SSTV ; le réglage du TOT n'est jamais changé.
- `sstv_send` {`mode`, `origin` (facultatif, comme `toggle`)} : UNE image, prise d'émission NORMALE (mêmes refus que
  `toggle`, verrou mono-client, battements 500 ms / 2 s, opérateur sur place, porteuse et haut du signal, 1100 à
  2300 Hz, dans les bandes), poste déjà dans son mode numérique (`hello.digital.mode`, sinon refus `sstv_mode` :
  la station ne change jamais le mode), réglages conformes à l'étalonnage numérique (refus du § 32 :
  `digital_uncalibrated`, `digital_changed`…). TOT réservé à cette prise (`tot_s` du mode). Refus `sstv_tx_off`,
  `sstv_not_on`, `sstv_no_image` (pas d'image de ce mode), `sstv_tot_ack` (au-delà du TOT de l'opérateur sans
  autorisation), `sstv_tot_ceiling` (au-delà du plafond), `sstv_busy` (image en cours, CW ou FT8 armés),
  `sstv_tx_mode`. Accepté : `tx` (`sending` rempli).
- `sstv_stop` : image coupée net, puis « T 0 » (`sstv_stop`). STOP, battement perdu, déconnexion, sortie du mode
  SSTV, fréquence changée au poste (`sstv_qsy`), TOT, opérateur sur place, toute coupure : son coupé net.
- Message `sstv_tx` (au seul propriétaire) : `start` {`mode`, `label`, `seconds`, `tot_s`} ; `progress` toutes les
  2 s {`mode`, `elapsed_s`, `seconds`, `left_s`} ; `alert` {`alert`, `alc`, `trimmed`} (ALC au-dessus de zéro :
  alerte seule, niveau de la station baissé de 1 dB après deux émissions, jamais une coupure) ; `end` {`status`
  (`sent` : image finie, `cut`), `reason` (`sstv_sent`, `sstv_stop`, `sstv_off`, `sstv_qsy`, `sstv_timeout`,
  `sstv_failed`, `heartbeat`, `tot`, `client_disconnected`, toute raison de coupure)}.
- Page 0.494.0+ (lot SS7, `sstvtx.js` et `client.js`) : mêmes commandes ; « Émission autorisée » exigée pour
  `sstv_send` (`origin` = `web`, réponse attendue 20 s au plus) ; `sstv_stop` envoyé quand la page est masquée, la
  case décochée, la rubrique fermée (avant `set` {`on`: false}) ou `sstv_send` sans réponse.
- Exemples : `sstv_tx_status`, `sstv_upload_result`, `sstv_tx_start`, `sstv_tx_progress`, `sstv_tx_alert`,
  `sstv_tx_end` de `messages.json` ; commandes `sstv_upload`, `sstv_tot_ack`, `sstv_send`, `sstv_stop` de
  `commands.json`.

### 30.2 Gabarits SSTV (station 0.475.0+, lot SS3 ; `hello.features` « sstv_templates » depuis 0.476.0)

Cahier : `docs/sstv-cahier-des-charges.md` § 8, § 19. Actions de la commande `sstv` (fonction `sstv`), OPÉRATEURS
seulement, sans entrer en mode SSTV ; rien n'agit sur le poste. Un gabarit = PNG avec transparence, 320 × 256 ou
320 × 240, rangé sur la station (`state_dir/sstv/gabarits/`, `[sstv] templates_max`, 50 par défaut).

- `templates` : `templates` [{`id` (12 chiffres hexadécimaux), `name`, `width`, `height`, `owner` (compte qui l'a
  envoyé), `created_ms`, `size`, `zones` (station 0.477.0+, lot SS5)}], `max`.
- `template` {`template`, `part`} : le PNG par morceaux (36 000 octets, base64), comme `image` : `part`, `parts`,
  `size`, `data`.
- `template_upload` {`name` (1 à 40 caractères), `part`, `parts` (1 à 9), `data` (base64, 48 000 caractères au
  plus)} : un morceau à la fois, dans l'ordre (`part` 0 recommence) ; seule action de `sstv` dont le message peut
  dépasser 2 048 octets (49 000 au plus, reconnu au début `{"cmd":"sstv"`). Réponse `received`, `parts`, `ready` ;
  au dernier morceau, PNG vérifié (300 ko au plus, dimensions lues avant le décodage, transparence exigée) puis
  RÉÉCRIT par la station : `template`, `templates`. Refus `sstv_template_format`, `sstv_template_size`,
  `sstv_template_dims`, `sstv_template_opaque`, `sstv_template_full`, `sstv_template_name`, `sstv_template_upload`
  (morceau hors d'ordre, connexion fermée entre-temps).
- `template_rename` {`template`, `name`}, `template_delete` {`template`} : le compte qui l'a envoyé, ou un
  administrateur (`admin = true` dans `[[clients]]`), sinon refus `sstv_template_owner` ; `sstv_template` = inconnu.
- `template_zones` {`template`, `zones`} (station 0.477.0+, lot SS5, cahier SSTV § 21) : remplace les zones de texte du
  gabarit (8 au plus ; message jusqu'à 6 000 octets d'arguments) ; mêmes droits que `template_rename`. Zone = {`x`,
  `y`, `w`, `h` (points, dans l'image, 8 au moins), `text` (1 à 60 caractères ; champs `{CALL}`, `{TO}`, `{RST}`,
  `{DATE}`, `{TIME}`, `{FREQ}`, `{MODE}`, `{LOC}`, tout autre refusé), `size` (8 à 64, 20 par défaut), `color`
  (`#rrggbb`, blanc par défaut), `align` (`left`, `center` par défaut, `right`), `bold`, `outline` (true par
  défaut)}. Réponse `template`, `templates` ; refus `sstv_template_zones` (`detail` dit quelle zone). La station ne
  dessine rien : le client remplit les champs et dessine (texte réduit d'un point à la fois jusqu'à tenir dans la
  largeur moins 4 points, jamais plus haut que la zone ; contour noir de max(2, taille / 6) points).
- Réponse `tx` de `sstv` `set` (station 0.477.0+) : `callsign` (`[journal] callsign`, lettres, chiffres et « / ») et
  `locator` (6 caractères au plus), pour `{CALL}` et `{LOC}`.
- Exemples : `sstv_templates_result`, `sstv_template_upload_result` de `messages.json` ; actions de l'entrée `sstv`
  de `commands.json`.

## 31. Mode FT8, réception (station 0.449.0+, fonction `ft8`)

Page 0.491.0+ (lot W5a, `ft8.js`) : mêmes messages et commande que l'application (rien de nouveau dans le protocole).

Cahier : `docs/ft8-cahier-des-charges.md` § 4, § 5, § 8 et § 11 (lot W1b). Le décodage tourne SUR LA STATION, sur le
son du poste à pleine qualité (canal `rig` du bus de canaux) ; le téléphone ne reçoit que du texte. Aucune émission
FT8 dans ce lot (W2).

- `hello.digital` (station 0.451.0+, opérateurs ; null pour un visiteur) : `{mode}` = mode du poste en numérique
  (`[digital] mode`, sinon la fiche du poste) : le bouton SSTV de l'application y met le poste par une commande
  `set_mode` ORDINAIRE avant `sstv set` {`on`: true} (cahier FT8 § 19) ; même mode que `hello.ft8.mode`.
- `hello.ft8` (opérateurs ; null sinon) : `mode` (mode numérique du poste, `[digital] mode`, PKTUSB par défaut),
  `frequencies` (Hz, `[ft8] frequencies`), `tx` (émission permise, § 33), `callsign_ok` (`[journal] callsign`
  rempli), `available` (décodeur ft8_lib trouvé), `callsign` et `locator` (station 0.462.0+ : indicatif et locator
  à 4 caractères sous lesquels la station émet en FT8, pour les messages proposés par l'application ; vides sans
  émission FT8 permise, § 33, ou sans indicatif standard). Fonction `ft8` dans `hello.features` : bouton FT8 de la rangée des
  modes (opérateurs seulement).
- Commande `ft8_set` {`on`} : mode de la STATION (un seul pour tous les clients). En entrant : mode numérique, puis
  fréquence FT8 de la bande si le poste est dans une bande radioamateur qui en a une dans la liste (hors des bandes
  amateurs, CB comprise, la fréquence ne change pas). En sortant (`on` false) : décodage arrêté, poste inchangé (le
  client envoie ensuite le mode de phonie choisi par l'opérateur).
- Le mode FT8 est quitté de lui-même quand le poste n'est plus dans le mode numérique (autre mode choisi par un
  client, face avant) : `state.ft8.on` false, `reason` = `mode_left`. Un changement de fréquence ne le quitte pas.
- Pendant le mode FT8, le PTT de PHONIE est refusé par la station, quelle que soit sa source (`toggle`,
  `selcall_send`) : refus `ft8_on` (pendant le mode SSTV d'un opérateur, `sstv set` {on} : refus `sstv_on`, Q11, étape 595) ; `cw_arm` et `freedv_set` {on} : refus `ft8_busy` (modes de la station
  exclusifs). Une coupure (STOP, `toggle` pendant une émission) n'est jamais refusée.
- `state.ft8` (TOUTES les connexions, visiteurs compris) : `on`, `reason` (dernière sortie : `operator`,
  `mode_left`), `mode`, `engine` (`ok`, `absent`, `panne`), `second_pass` {`state` (`on`, `off`, `absent`,
  `panne`), `depth` (profondeur de jt9, 1 à 3)}, `cycle` {`start_ms` (début UTC du créneau en cours), `parity`
  (0 pair, 1 impair)}, `clock` {`offset_s` (médiane du DT des messages des 4 derniers créneaux, null sous 5
  messages), `level` (`green` jusqu'à 0,5 s, `orange`, `red` au-delà de `max_s`, `unknown` ; `orange` au mieux quand
  l'ordinateur de la station se dit NON synchronisé), `max_s`, `system` (station 0.450.0+ : synchronisation de l'heure
  du système, relue chaque minute, LECTURE seule : {`synced` (true, false, null = inconnu), `offset_s` (écart annoncé
  par chronyc, positif = en avance, sinon null), `tool` (`chronyc`, `timedatectl`, `w32tm`, "")})}, `count`
  (messages du dernier créneau), `source` (`trx`), `channel` (état de l'abonnement au canal, null hors du mode),
  `counts` (créneaux vus, sautés pendant une émission ou faute de son, secondes passes abandonnées), `tx` (§ 33).
- Message `ft8_decodes` (tous les clients, visiteurs compris ; les derniers créneaux sont renvoyés à un client qui
  arrive pendant le mode FT8) : `source`, `cycle` {`start_ms`, `parity`, `freq_hz` (fréquence affichée du poste)},
  `pass` (1 : liste du créneau par ft8_lib ; 2 : AJOUTS de la seconde passe par jt9, s'il est installé), `items`
  [{`db` (SNR dans 2 500 Hz ; estimé par la station en passe 1), `dt` (s, convention de WSJT-X), `hz` (fréquence
  audio), `msg`, `calls`, `from` (émetteur), `to` (destinataire, "" pour un CQ), `grid`, `cq` (null : pas un appel
  général ; "" : CQ ; sinon son modificateur : DX, POTA…), `report`, `to_me` (contient `[journal] callsign`),
  `country` (cty.dat), `km`, `az` (depuis `[journal] locator`), `new` (station 0.471.0+, lot W3c, d'après les QSO VALIDÉS du journal de trafic de l'activité de la fréquence : `"country"` pays jamais contacté, `"call"` indicatif jamais contacté, `false` déjà contacté, null inconnu : journal absent ou illisible, message sans émetteur, notre indicatif, premier créneau après l'entrée en FT8 ; CB : indicatifs seulement), `decoder`, `pass`}] ;
  en passe 2, `updates` [{`msg`, `db`}] : SNR de jt9 pour un message déjà listé.
- Un créneau n'est pas décodé pendant une émission du poste (et 1 s après) ni s'il manque plus de 10 % de son.
- Exemples : `hello_ft8`, `state_ft8`, `ft8_decodes`, `ft8_set_result` de
  [`tests/protocol/messages.json`](../tests/protocol/messages.json) ; commande `ft8_set` de `commands.json`.

## 32. Étalonnage du niveau d'émission numérique (station 0.455.0+, fonction `digital_calibrate`)

Cahier : `docs/numerique-etalonnage-cahier-des-charges.md` § 5 (lot N2). Fonction `digital_calibrate` dans
`hello.features` (opérateurs, station dont le poste a un mode numérique).

- `hello.digital.calibration` : `{state, running, level_dbfs, knee_dbfs, date, advice, power_pct, trim_db}` ; `state`
  = `none` (à faire), `ok` ou `recalibrate` (0.457.0+ : le dernier contrôle `digital_check` a trouvé un réglage
  différent ; champ `changed` comme ci-dessous) ; `trim_db` (0.457.0+) = baisses de la station pour l'ALC (0 ou
  négatif) ; `running` = compte qui
  étalonne en ce moment ou null ; `advice` = "" , `mod_level_high` (coude très tôt : niveau d'entrée du poste trop
  fort) ou `mod_level_low` (trop faible). Une entrée par poste, carte son d'émission et mode numérique (pas par bande).
- Commande `digital_calibrate` {} : refusée si le poste n'est pas dans le mode numérique (`digital_cal_mode`), pendant
  une émission (`tx_active`), une mesure de TOS (`swr_busy`) ou un autre étalonnage (`digital_cal_busy`). Sinon :
  puissance d'origine relue, puissance mise à 50 % et relue, PUIS prise d'émission NORMALE (tous les refus de
  `toggle` : bandes, opérateur sur place, poste éteint…), micro du client FERMÉ, tonalité de 1 500 Hz de -30 à
  -1 dBFS par paliers de 1 dB (0,5 s) ; arrêt au coude. Le client envoie ses battements pendant l'émission comme pour
  `toggle` ; `stop` (ou toute coupure) l'arrête net. Retour en réception confirmé, puis puissance d'origine remise et
  relue.
- Pendant l'étalonnage, les AUTRES clients sont refusés à la prise (`digital_cal_busy`) ; STOP reste toujours permis.
- Message `digital_calibration` (au seul client qui a lancé l'étalonnage) : `state` (`preparing`, `ramp`,
  `restoring`, `done`, `cut`, `failed`), `power_pct`, `max_power_w`, `steps` [{`dbfs`, `po` (0 à 1), `alc` (0 à 1)}],
  `step` (palier en cours) ; au dernier message : `reason` ("" si enregistré ; sinon `cut`, `cal_unreadable`,
  `cal_no_power`, `cal_incoherent`, `cal_no_knee`, `cal_too_strong`, `cal_settings_unknown`, `cal_power_unknown`,
  `cal_power_not_restored`, `digital_cal_failed`, `digital_cal_storage` ou un refus de prise), `detail`, `result`
  ({`ok`, `reason`, `knee_dbfs`, `level_dbfs` (= coude - 3 dB), `po_knee`, `advice`} ou null après une coupure),
  `mod_level` ({`label`, `raw`, `pct`} lu au poste, ou null), `mod_level_path` (où le régler au poste),
  `mod_level_advised` (valeur conseillée si l'opérateur ne sait pas le régler : 50), `calibration` (nouvel état).
- Le niveau du poste (USB MOD Level) n'est JAMAIS écrit pendant l'étalonnage (avis seul, QN1).
- `hello.digital.mod_level` (station 0.466.0+) : `{label, path, advised_pct, writable}` (niveau d'entrée du poste lu
  par la station ; `writable` = écriture prouvée à l'afficheur) ou null. Commande `digital_mod_level_set` {} (fonction
  `digital_mod_level`, étape 609, cahier § 5.3 point 7) : bouton EXPRÈS de l'opérateur (« Mettre USB MOD Level à
  50 % »), en réception confirmée seulement (verrou de l'émission), à la SEULE valeur conseillée ; valeur d'origine
  relue deux fois et notée au journal, écriture relue ; pas de remise automatique ; un étalonnage fait à un autre
  niveau est EFFACÉ (`calibration.state` = `none` : à refaire). Exemples `digital_mod_level_set_result`,
  `digital_mod_level_set_refused`.
- Commande `digital_check` {} (station 0.457.0+, fonction `digital_check`, lot N3, cahier § 6) : contrôle des réglages
  avant une émission numérique, LECTURE SEULE (jamais de PTT), en réception seulement (`tx_active`), jamais pendant un
  étalonnage (`digital_cal_busy`). La station relit la signature (rigctld sans cache) et la compare à l'étalonnage.
  Refus : `digital_uncalibrated` (aucun étalonnage), `digital_settings_changed` (réglage du poste à remettre),
  `digital_recalibrate` (réglage de la station changé, ou réglage apparu ou disparu de la fiche : étalonnage à refaire),
  `digital_settings_unknown` (réglage illisible ou cache de rigctld actif : en cas de doute, ne pas émettre ; le client
  propose d'envoyer un rapport au développeur). Le refus porte `changed` [{`role`, `label` (libellé de l'afficheur),
  `value`, `expected`, `kind` (`rig` ou `station`)}] et `calibration` (nouvel état). Accepté : `level_dbfs` (niveau
  en service = étalonnage + `trim_db`), `trim_db`, `power_pct` (puissance réglée, ou null), `warnings` (textes dans la
  langue du client : puissance plus forte qu'à l'étalonnage) et `calibration`. Le MÊME contrôle est fait par la
  station avant chaque prise numérique (émission FT8 W2, SSTV SS2) ; pendant ces émissions, l'ALC de chaque créneau
  est suivie : alerte à celui qui émet, puis niveau de la station baissé de 1 dB après deux créneaux de suite
  (jamais de hausse automatique, jamais de coupure ; ORT-5053, ORT-5054).
- Page 0.493.0+ (lot N4a, `digitalcal.js` et `client.js`) : mêmes commandes ; « Émission autorisée » exigée pour
  `digital_calibrate` ; `stop` envoyé quand la page est masquée ou la case décochée pendant l'étalonnage.
- Exemples : `hello_digital_calibration`, `digital_calibrate_result`, `digital_calibration`, `digital_check_result`,
  `digital_check_refused` de [`tests/protocol/messages.json`](../tests/protocol/messages.json) ; commandes
  `digital_calibrate`, `digital_check` de `commands.json`.

## 33. Émission FT8 manuelle (station 0.461.0+, fonction `ft8_tx`)

Cahier : `docs/ft8-cahier-des-charges.md` § 6, § 7 et § 13 (lot W2). Station (W2a, 0.461.0) et onglet FT8 de
l'application (W2b, application 0.131.0 : messages proposés d'après `hello.ft8.callsign` / `locator`, § 31). OPÉRATEURS
seulement ; `[ft8] tx_enabled` (false par défaut) ; refus `ft8_tx_off` sinon. L'application n'arme qu'avec
« Émission autorisée » et désarme (`ft8_stop`) en quittant l'onglet ou en retirant « Émission autorisée ».

- `hello.ft8.tx` : true quand la station permet l'émission FT8 ; fonction `ft8_tx` dans `hello.features`.
- Commande `ft8_arm` {`tx_hz` (fréquence audio du ton 0, 200 à 2 900 Hz, 1 500 par défaut), `origin`} : N'ÉMET RIEN.
  Vérifie et réserve le FT8 pour CE client. Refus : `ft8_tx_off`, `ft8_not_on` (mode FT8 pas choisi), `ft8_armed`
  (déjà armé par un autre), `ft8_busy` (CW armée), `tx_active`, `ft8_engine`, `ft8_clock` (écart mesuré au-delà de
  `[ft8] clock_max_s`), `ft8_callsign` (`[journal] callsign` vide ou non standard), `ft8_offset`, `ft8_too_long`
  (TOT plus court qu'une émission), `ft8_mode` (poste pas dans son mode numérique ; la station ne le change jamais
  d'elle-même), `cat_error`, `out_of_band` (porteuse, haut du signal ou fréquence affichée hors des bandes), puis le
  contrôle de l'étalonnage (`digital_check`, § 32 : `digital_uncalibrated`, `digital_settings_changed`,
  `digital_recalibrate`, `digital_settings_unknown`, avec `changed` et `calibration`). Accepté : `tx` (état, ci-dessous).
- Commande `ft8_send` {`message` (texte, 40 caractères au plus avant normalisation), `parity` (0 : créneaux :00 / :30,
  1 : :15 / :45 ; sinon le créneau qui suit)} : UNE émission au prochain créneau de cette parité ; remplace le message
  en attente (jamais celui en cours d'émission). Refus `ft8_not_armed` (pas armé par ce client), `ft8_message`
  (message impossible en FT8 : message standard dont l'émetteur n'est pas `[journal] callsign`, texte libre de plus de
  13 caractères ou hors de « 0-9 A-Z espace + - . / ? », indicatif non standard). Accepté : `tx`.
- Chaque émission est une prise d'émission NORMALE du client (mêmes refus que `toggle`, verrou mono-client, TOT compté
  par prise, opérateur sur place), précédée des MÊMES vérifications que `ft8_arm` ; micro du client FERMÉ ; son de
  12,64 s au niveau de l'étalonnage, 0,5 s après le début du créneau (moins `[ft8] tx_latency_ms`) ; PTT relâché à la
  fin (motif `ft8_sent`). Son pas parti à +1 s du créneau : créneau SAUTÉ (message gardé pour le suivant de même
  parité ; trois de suite : désarmé, `ft8_late`).
- Le client envoie ses battements (`heartbeat`, 500 ms) pendant TOUT l'armement, aussi entre deux émissions :
  absents 2 s = désarmé (`heartbeat`).
- Commandes `ft8_stop` {} (désarmé tout de suite, émission en cours coupée net, motif `ft8_stop`) et `ft8_stop_after`
  {} (l'émission en cours va à son terme, puis désarmé : `ft8_stop_after`). `stop` et toute coupure désarment aussi.
- Désarmé de lui-même : `heartbeat`, `client_disconnected`, `stop` ou toute coupure du PTT (jamais de reprise après
  elle), `ft8_off` / `ft8_mode_left` (mode FT8 quitté), `ft8_qsy` (fréquence changée au poste), `ft8_engine`,
  `ft8_idle` (`[ft8] idle_disarm_s` sans activité), `ft8_retake_refused` (vérification refusée avant un créneau),
  `ft8_late`, `ft8_failed`.
- `state.ft8.tx` (null sans `[ft8] tx_enabled`) : {`armed`, `owner`, `tx_hz`, `next` ({`message`, `parity`} ou null),
  `sending` ({`message`, `start_ms`} ou null), `stop_after`, `sent`, `skipped`, `level_dbfs` (niveau en service),
  `reason` (dernier désarmement)}.
- Messages au seul client armé : `ft8_tx_sent` {`message`, `start_ms`}, `ft8_tx_skipped` {`message`, `why`
  (`late`, `late_key`)}, `ft8_tx_refused` {`reason`, `detail`, `changed`} (vérification refusée avant un créneau),
  `ft8_tx_alert` {`alert` (texte dans la langue du client), `alc`, `trimmed`} (ALC : alerte seule, niveau baissé de
  1 dB après deux créneaux de suite), `ft8_tx_state` {`armed`: false, `reason`}.
- Page 0.492.0+ (lot W5b, `ft8.js` et `client.js`) : mêmes commandes, `origin` = `web` ; « Émission autorisée »
  exigée ; `ft8_stop` envoyé quand la rubrique FT8 se ferme, que la page est masquée ou que la case est décochée.
- Exemples : `ft8_tx_status`, `ft8_arm_result`, `ft8_arm_refused`, `ft8_tx_sent`, `ft8_tx_skipped`,
  `ft8_tx_refused`, `ft8_tx_alert`, `ft8_tx_state` de [`tests/protocol/messages.json`](../tests/protocol/messages.json) ;
  commandes `ft8_arm`, `ft8_send`, `ft8_stop`, `ft8_stop_after` de `commands.json`.

### 33.1 Enchaînement d'UN QSO (station 0.468.0+, fonction `ft8_qso`, lot W3a)

Cahier : `docs/ft8-cahier-des-charges.md` § 7, § 22. FT8 déjà armé par ce client.

- Commande `ft8_qso` {`cq` (texte : "" pour « CQ », ou modificateur de 4 lettres au plus / 3 chiffres : `DX`,
  `POTA`…), `parity` (facultatif)} ou {`reply_to`: {`start_ms` (début du créneau), `msg` (texte décodé)}} : UN QSO.
  La station retrouve elle-même le message dans les derniers créneaux décodés SUR LE POSTE (source `trx` ; jamais un
  message du SDR, jamais un texte du client) ; émission sur la parité opposée à celle du correspondant. N'émet rien
  par elle-même : chaque émission reste celle du § 33 (prise normale, vérifications refaites). Refus `ft8_not_armed`,
  `ft8_qso_busy` (QSO déjà en cours), `ft8_qso_unknown` (message introuvable), `ft8_qso_call` (indicatif du
  correspondant illisible, haché ou non standard, ou celui de la station), `ft8_callsign`, `ft8_message`. Accepté : `tx`.
- Déroulé : CQ (`CQ [DX] MOI LOC`) jusqu'à `[ft8] cq_max` fois ; la PREMIÈRE station qui répond (locator ou report
  pour moi) devient le correspondant, les autres vont dans `qso.others` (montrées, jamais prises) ; réponse
  (`LUI MOI LOC`) ; ensuite locator reçu -> report, report -> R-report, R-report -> `RR73` (dernier message),
  `RRR` / `RR73` -> `73` (dernier message), `73` reçu après les reports -> fin. Même message au plus `[ft8] retries`
  fois sans avancer, `[ft8] max_tx` émissions en tout (plafond 20). Fin = DÉSARMÉ : jamais de CQ relancé ni de QSO
  suivant. Un `ft8_send` pendant le QSO l'arrête (`ft8_qso_manual`) et émet le message choisi.
- Calage : vérifications de l'émission faites 2 s avant notre créneau, pendant que celui du correspondant se décode ;
  message choisi quand ce créneau est décodé, au plus tard 0,15 s avant la prise. Un créneau sauté rechoisit le message.
- `state.ft8.tx.qso` (null sans QSO) : {`kind` (`cq`, `reply`), `call`, `grid`, `rst_sent`, `rst_rcvd`, `next`,
  `tx_count`, `cq_count`, `repeats`, `others`, `done`, `reason`, `complete`, `limits` {`cq_max`, `retries`,
  `max_tx`}} ; après la fin, la vue du dernier QSO reste jusqu'au prochain armement.
- Message `ft8_qso` au seul propriétaire, à la fin : {`state` (`done` : QSO complet ; `stopped`), `reason`
  (`ft8_qso_done`, `ft8_no_answer`, `ft8_max_tx`, `ft8_qso_manual`, `ft8_stop`, `heartbeat`, toute coupure),
  `qso`, `record`} ; `record` (QSO complet : reports échangés) = {`call`, `mode` FT8, `freq_hz` (porteuse : fréquence
  affichée + fréquence audio), `rst_sent`, `rst_rcvd`, `time_on_ms`, `time_off_ms`, `gridsquare`, `operator`}, sinon
  null ; la même fiche part au module « journal » (événement `ft8_qso` du bus) : QSO VALIDÉ d'origine `decoded`,
  envoyé aux destinations du journal ; pendant le QSO, le journal ne fait pas de « QSO probable » (doublon).
- Exemples : `ft8_qso_result`, `ft8_qso_done` de `messages.json` ; commande `ft8_qso` de `commands.json`.
