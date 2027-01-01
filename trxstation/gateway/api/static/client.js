// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
/* Client web de référence de la station TRX.
 *
 * Il parle exactement le protocole de la passerelle (voir gateway/api/protocol.py) et sert de
 * référence pour l'application Android :
 *   GET config -> serveurs ICE ; POST offer {client_id, password, sdp, type} -> réponse SDP ;
 *   canal de données « control » (JSON) ;
 *   commandes toggle / stop / heartbeat / set_frequency / set_mode / get_state ;
 *   messages hello / state / result / error.
 *
 * Deux couches : TrxClient (logique pure, testée sous Node avec un faux navigateur) et, en bas,
 * l'interface DOM (utilisée seulement dans un vrai navigateur).
 *
 * Sécurité côté client : le micro n'est activé que pendant TX confirmé ET propriétaire ; l'émission
 * doit être « autorisée » avant chaque prise (et se désarme à la fin) ; la page masquée coupe l'émission ;
 * un heartbeat est envoyé tant que l'émission est active (sans lui, la passerelle coupe en ~2 s).
 */
(function (root) {
  "use strict";   // i18n-ok

  const HEARTBEAT_TICK_MS = 400;
  const PING_EVERY_MS = 2000;
  const COMMAND_TIMEOUT_MS = 5000;
  const POWER_ON_TIMEOUT_MS = 150000;   // allumage du poste : ports, ordre (20 s), attente (120 s au plus), relecture
  const STALE_MS = 5000;                // plus aucun message de la station depuis ce délai : liaison perdue
  const HELLO_TIMEOUT_MS = 15000;       // le canal de contrôle doit s'ouvrir dans ce délai après la réponse de la station
  const NUDGE_FLUSH_MS = 120;           // les crans de fréquence rapprochés sont regroupés en UNE commande
  const PENDING_MAX_MS = 2500;          // fréquence demandée affichée en attendant la confirmation du poste
  const RECONNECT_TICK_MS = 500;        // cadence de la boucle de reconnexion automatique
  const RECONNECT_FIRST_DELAY_MS = 400; // premier essai quasi immédiat (sous la cadence de la boucle : une minuterie en avance ne le repousse pas) : une micro-coupure 4G se rétablit en une ou deux secondes
  const RECONNECT_RETRY_MS = 1500;      // attente avant le prochain essai : 1,5 s, puis 3 s, puis 4,5 s au plus
  const RECONNECT_HELLO_MS = 6000;      // en reconnexion, un canal qui ne s'ouvre pas en 6 s est abandonné pour réessayer
  const MAX_RECONNECT_WINDOW_S = 300;
  const BAND_STABLE_MS = 1500;          // fréquence stable avant d'être mémorisée pour sa bande
  const HEARTBEAT_GRACE_MS = 3000;       // heartbeats dès la demande de prise d'émission
  const DCAL = root.TrxDigitalCal || (typeof require === "function" ? require("./digitalcal.js") : null);   // lot N4a
  const SSTVTX = root.TrxSstvTx || (typeof require === "function" ? require("./sstvtx.js") : null);   // lot SS7
  const SCAN = root.TrxScan || (typeof require === "function" ? require("./scan.js") : null);   // scan de fréquences (lot SC5)
  const SSTV_SEND_TIMEOUT_MS = 20000;   // sstv_send : la station fabrique le son de l'image AVANT la prise
  const FT8_TX_MESSAGES = ["ft8_tx_sent", "ft8_tx_skipped", "ft8_tx_refused", "ft8_tx_alert", "ft8_tx_state", "ft8_qso"];
  const LINK_ALERT_REPEAT_MS = 3000;     // son « liaison perdue » répété tant que la reconnexion dure
  const TX_SILENCE_MS = 1500;            // pendant SON émission, plus rien de la station depuis ce délai : alerte tout de suite
  const ACTIVE_STATES = ["KEYING", "TX", "UNKEYING"];
  // Sonde de qualité réseau (docs/netprobe-cahier-des-charges.md) : mesure et affiche, n'agit jamais sur l'émission
  const NET_PING_EVERY_MS = 1000;        // battement réseau vers la station
  const NET_REPORT_EVERY_MS = 10000;     // résumé de 10 s envoyé à la station
  const NET_CLOCK_EVERY_MS = 60000;      // heure du client jointe au battement (recalage des résumés)
  const NET_KEEP_BEATS_MS = 70000;
  const NET_KEEP_REPORTS = 60;           // 10 minutes de résumés gardés en mémoire (remis après une coupure)
  const NET_BACKLOG_BEFORE_MS = 30000;   // résumés remis : ceux des 30 s avant la perte et ceux jamais partis
  const NET_EVENTS_MAX = 20;
  const NET_HEALTH_EVERY_MS = 5000;      // GET /health : second chemin, en TCP, hors WebRTC (aussi pendant une reconnexion)
  const NET_DEGRADED_PCT = 1;            // plus de 1 % d'échantillons masqués par le décodeur : son dégradé
  const NP = root.TrxNetProbe || (typeof require === "function" ? require("./netprobe.js") : null);

  // Refus et coupures : TRONC COMMUN des textes (trxstation/i18n/client.<langue>.json, clés « refus.<code> » et
  // « coupure.<code> »), lu aussi par la station et l'application Android.
  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  // Visiteurs (docs/visiteurs-cahier-des-charges.md) : seules commandes qu'un compte visiteur envoie ; tout le reste est
  // refusé ICI, avant d'atteindre la station (qui le refuserait aussi).
  const LISTENER_COMMANDS = ["get_state", "spectrum_watch", "net_ping", "net_pong", "net_report"];

  function loadDevice(storage, env) {
    /* Identifiant d'appareil tiré au hasard UNE fois (128 bits), sans rien de personnel : relie une reconnexion à la
       coupure qui l'a précédée et repère un profil VPN partagé (sonde réseau). */
    let id = null;
    try { id = storage.get("trx.device"); } catch (e) { /* stockage indisponible */ }
    if (typeof id === "string" && /^[0-9a-f]{32}$/.test(id)) return id;
    const bytes = env.randomBytes ? env.randomBytes(16) : Array.from({ length: 16 }, () => Math.floor(Math.random() * 256));
    id = Array.from(bytes, (b) => (b & 255).toString(16).padStart(2, "0")).join("");
    try { storage.set("trx.device", id); } catch (e) { /* identifiant de session : la page marche sans */ }
    return id;
  }

  function durationText(seconds) {
    const s = Math.max(0, Math.round(Number(seconds) || 0));
    if (s < 60) return s + " s";
    if (s < 3600) return Math.floor(s / 60) + " min";
    return Math.floor(s / 3600) + " h " + String(Math.floor((s % 3600) / 60)).padStart(2, "0");
  }

  function presenceView(presence, role) {
    /* state.presence -> pictogramme, liste, bandeaux. Rien de la station = rien à afficher. */
    if (!presence || typeof presence !== "object") return null;
    const listeners = Number(presence.listeners) || 0;
    const people = (Array.isArray(presence.people) ? presence.people : []).map((p) => ({
      text: String(p.pseudo || "?").slice(0, 32) + (Number(p.count) > 1 ? " ×" + Number(p.count) : ""),
      role: p.role === "listener" ? I18N.t("presenceui.role_listener") : I18N.t("presenceui.role_operator"), since: durationText(p.since_s) }));
    const operator = role !== "listener";
    const kick = operator && Array.isArray(presence.connections)
      ? presence.connections.filter((c) => c && c.role === "listener").map((c) => ({
        account: String(c.id || ""), text: String(c.pseudo || c.id || "?").slice(0, 32),
        detail: String(c.id || "") + " · " + String(c.source || "?") + " · " + durationText(c.since_s) }))
      : [];
    const suspended = presence.suspended && typeof presence.suspended === "object" ? presence.suspended : null;
    const grace = presence.grace_remaining_s;
    return {
      count: listeners, label: listeners > 0 ? "🎧 " + listeners : "", people: people, kick: kick,
      grace: grace === null || grace === undefined ? ""
        : I18N.t("presenceui.grace", { seconds: Math.max(0, Math.round(grace)) }),
      suspended: suspended ? String(suspended.message || I18N.t("presenceui.suspended")).slice(0, 300) : "",
      canReopen: operator && !!suspended,
      // commutateur de l'opérateur (fin de la rubrique Connexion) ; station 0.74.0+ (champ « open »)
      switchShown: operator && typeof presence.open === "boolean",
      switchOn: presence.open === true,
      switchAvailable: (Number(presence.max_listeners) || 0) > 0,
      switchNote: (Number(presence.max_listeners) || 0) <= 0
        ? I18N.t("presenceui.closed_station")
        : presence.open === true ? I18N.t("presenceui.open", { listeners: listeners, max: Number(presence.max_listeners) })
          : I18N.t("presenceui.closed"),
    };
  }

  function pttLabels() {
    return { RX: I18N.t("texts.ptt_rx"), KEYING: I18N.t("texts.ptt_keying"), TX: I18N.t("texts.ptt_tx"), UNKEYING: I18N.t("texts.ptt_unkeying") };
  }

  // ------------------------------------------------------------------ fonctions pures

  function formatFrequency(hz) {
    if (hz === null || hz === undefined || !isFinite(hz)) return "—";
    return String(Math.round(hz)).replace(/\B(?=(\d{3})+(?!\d))/g, " ") + " Hz";
  }

  function sMeterText(db) {            // dB relatifs à S9 (S9 = 0 ; un point S = 6 dB)
    if (db === null || db === undefined) return "—";
    if (db >= 0) return db === 0 ? "S9" : "S9+" + Math.round(db) + " dB";
    return "S" + Math.max(0, Math.round(9 + db / 6));
  }

  function levelFraction(db, low) {    // 0..1 entre `low` dB et 0 dB
    if (db === null || db === undefined) return 0;
    const floor = low === undefined ? -60 : low;
    return Math.min(1, Math.max(0, (db - floor) / -floor));
  }

  function sMeterFraction(db) {        // S0 (-54 dB) .. S9+60
    if (db === null || db === undefined) return 0;
    return Math.min(1, Math.max(0, (db + 54) / 114));
  }

  // `ort` : code du catalogue d'erreurs joint par la station à ses refus (étape 215), affiché entre crochets ; la page
  // publique du code se trouve en cherchant ce code sur le site des codes d'erreur du projet.
  function refusalOnly(code, detail) {
    /* Texte connu d'un code de refus, sinon null ; {detail} rempli par le détail de la station (étape 629). */
    const fields = typeof detail === "string" && detail ? { detail: detail } : undefined;
    return typeof code === "string" && code && I18N.has("refus." + code) ? I18N.t("refus." + code, fields) : null;
  }

  // Dépanneur (lot D3, étape 573) : refus (« refus.<code> »), coupure (« coupure.<code> ») ou échec de connexion
  // (« connexion.web ») -> lien vers la conclusion qui l'explique (table [station] de l'arbre, fabriquée par
  // scripts/build_depanneur.py dans depanneur.js) ; "" quand le dépanneur n'en dit rien.
  function helpLink(key, data, lang) {
    const d = data || (typeof window !== "undefined" ? window.DEPANNEUR : null);
    const node = d && d.liens && typeof key === "string" && Object.prototype.hasOwnProperty.call(d.liens, key) ? d.liens[key] : "";
    if (!node) return "";
    const l = lang || I18N.lang;
    // langue pas encore traduite dans le dépanneur (pt, étape 576) : l'anglais plutôt que le français
    return d.url + "#s=cli:web&n=" + node + (["en", "de", "es", "pt"].includes(l) ? "&l=" + l : I18N.LANGS.includes(l) && l !== "fr" ? "&l=en" : "");
  }

  function reasonText(code, detail, ort) {
    const text = refusalOnly(code, detail) !== null ? refusalOnly(code, detail)
      : I18N.t(detail ? "refus._inconnu_detail" : "refus._inconnu", { code: code, detail: detail });
    return typeof ort === "string" && /^ORT-\d{4}$/.test(ort) ? text + " [" + ort + "]" : text;
  }

  /* Allumage et extinction du poste à distance (fonction « power », docs/protocole.md § 21 ; lot P2). */
  function powerStepsShown() {
    return [
      ["ports", I18N.t("power.step_ports")],
      ["check_off", I18N.t("power.step_check_off")],
      ["order", I18N.t("power.step_order")],
      ["wait", I18N.t("power.step_wait")],
      ["readback", I18N.t("power.step_readback")],
    ];
  }

  function powerStepsView(run) {
    /* Fenêtre « Allumage du TRX » : une ligne par étape (attente, en cours, faite, en erreur), message final. */
    if (!run) return { visible: false };
    const steps = run.steps || {};
    const lines = powerStepsShown().map(([key, label]) => {
      const s = steps[key] || {};
      const status = s.status === "ok" ? "ok" : s.status === "error" ? "error" : s.status === "running" ? "running" : "pending";
      let detail = typeof s.detail === "string" ? s.detail.slice(0, 300) : "";
      if (key === "wait" && status === "running" && Number.isFinite(s.remaining_s)) {
        detail = I18N.t("power.wait_left", { seconds: Math.max(0, Math.ceil(s.remaining_s)) });
      }
      if (status === "error" && typeof s.ort === "string" && /^ORT-\d{4}$/.test(s.ort)) detail += " [" + s.ort + "]";
      return { key: key, label: label, status: status, detail: detail };
    });
    const status = run.status || "running";
    const error = run.error || null;
    return {
      visible: !run.hidden, status: status, title: I18N.t("power.dialog_title"), lines: lines,
      text: status === "done" ? run.done || I18N.t("power.done")
        : status === "error" ? (error && error.text) || I18N.t("power.error")
          : I18N.t("power.running"),
      canRetry: status === "error", canContinue: status === "error", canHide: status === "running",
      autoCloseMs: status === "done" ? 3000 : 0,
    };
  }

  function serviceNoticeText(raw) {
    /* Message du service d'accès par Internet (hello.service_notice, message « service_notice », étape 669) :
       texte brut venu du relais, 500 caractères au plus, sans caractère de commande ; "" = aucun message. */
    if (typeof raw !== "string") return "";
    return raw.slice(0, 500).replace(/[\u0000-\u0009\u000b-\u001f\u007f-\u009f]/g, "").trim();
  }

  function powerBannerView(rig, features, role, running) {
    /* Bandeau « POSTE ÉTEINT » (state.rig.power, visiteurs compris) et bouton « Allumer le poste ». */
    if (!rig || rig.power !== "off") return { shown: false };
    if (role === "listener") return { shown: true, text: I18N.t("power.banner_listener"), canPowerOn: false };
    if (!(Array.isArray(features) && features.includes("power"))) {
      return { shown: true, text: I18N.t("power.banner_disabled"), canPowerOn: false };
    }
    return { shown: true, text: running ? I18N.t("power.banner_running") : I18N.t("power.banner_off"), canPowerOn: !running };
  }

  const RIG_SETTING_STATES = ["ok", "to_change", "switched", "failed", "unknown", "read_only"];
  const RIG_SETTING_MODES = ["auto", "ask", "never"];

  function rigSettingsView(msg, asked) {
    // Message rig_settings (station 0.328.0+, docs/protocole.md § 24) -> fenêtre « Régler le poste pour le distant » et
    // ligne d'état. Aucune marque ni aucun modèle ici : libellés de l'afficheur reçus de la station, tels quels.
    // Fenêtre (une fois par connexion, `asked`) : station en « demander » avec des réglages à changer, ou source de
    // modulation LUE sur le micro du poste (l'émission sera refusée), quel que soit le mode.
    if (!msg || typeof msg !== "object" || !Array.isArray(msg.items)) return null;
    const text = (v) => (v === null || v === undefined ? null : String(v).slice(0, 40));
    const items = msg.items.filter((it) => it && typeof it.id === "string" && RIG_SETTING_STATES.includes(it.state))
      .slice(0, 16).map((it) => ({ id: it.id.slice(0, 32), role: String(it.role || "").slice(0, 32), label: text(it.label) || it.id,
        current: text(it.current), remote: text(it.remote), currentClass: text(it.current_class),
        verified: it.verified === true, state: it.state }));
    const mode = RIG_SETTING_MODES.includes(msg.mode) ? msg.mode : "never";
    const toChange = items.filter((i) => i.state === "to_change");
    const micBlocked = items.filter((i) => i.verified && i.currentClass === "local_mic" && i.state !== "switched");
    const shown = toChange.concat(micBlocked.filter((i) => !toChange.includes(i)));
    const lines = shown.map((i) => ({ id: i.id, changeable: i.state === "to_change",
      text: I18N.t("rigsettings.line", { label: i.label, current: i.current || I18N.t("rigsettings.unknown"), remote: i.remote || "?" }),
      why: I18N.t("rigsettings.role_" + (RIG_SETTING_ROLES.includes(i.role) ? i.role : "other")),
      note: i.state === "to_change" ? "" : I18N.t("rigsettings.read_only_note") }));
    const switched = items.filter((i) => i.state === "switched").length;
    const pending = msg.pending_restore === true;
    return { mode, items, lines, toChange: toChange.map((i) => i.id), micBlocked: micBlocked.length > 0,
      dialog: !asked && lines.length > 0 && ((mode === "ask" && toChange.length > 0) || micBlocked.length > 0),
      canApply: mode !== "never" && toChange.length > 0,
      failed: items.filter((i) => i.state === "failed").length, switched, pending,
      statusText: switched ? I18N.t("rigsettings.status_switched", { n: switched }) : pending ? I18N.t("rigsettings.status_pending") : "" };
  }
  const RIG_SETTING_ROLES = ["modulation_source", "tuner_auto", "tuner_ptt_start", "rig_tot", "auto_power_off", "ptt_line_on_port"];

  function stopHoldChoices(hello, rig) {
    /* Fenêtre de STOP maintenu 3 s : « Se déconnecter » toujours ; « Arrêter le TRX à distance » grisé avec sa raison. */
    const features = hello && Array.isArray(hello.features) ? hello.features : [];
    const caps = hello && hello.capabilities ? hello.capabilities : {};
    let reason = "";
    if (hello && hello.role === "listener") reason = I18N.t("power.reason_listener");
    else if (!features.includes("power")) {
      reason = caps.can_set_power === false ? I18N.t("power.reason_unsupported")
        : I18N.t("power.reason_disabled");
    } else if (rig && rig.power === "off") reason = I18N.t("power.reason_already_off");
    return { disconnect: true, powerOff: !reason, powerReason: reason };
  }

  function cutText(code) {
    return code ? (I18N.has("coupure." + code) ? I18N.t("coupure." + code) : code) : "";
  }

  // ---- état des flux du Cluster DX (message « cluster_status » du module, toutes les 15 s)
  function clusterTitles() {
    return { green: I18N.t("clusterstatus.title_green"), orange: I18N.t("clusterstatus.title_orange"),
             red: I18N.t("clusterstatus.title_red"), off: I18N.t("clusterstatus.title_off") };
  }
  function clusterTypes() {
    return { rbn: I18N.t("clusterstatus.type_rbn"), telnet: I18N.t("clusterstatus.type_telnet"), web: I18N.t("clusterstatus.type_web") };
  }
  function clusterVerdicts() {
    return { ok: ["green", I18N.t("clusterstatus.verdict_ok")], calme: ["orange", I18N.t("clusterstatus.verdict_calme")],
             reserve: ["", I18N.t("clusterstatus.verdict_reserve")], echec: ["red", I18N.t("clusterstatus.verdict_echec")],
             attente: ["orange", I18N.t("clusterstatus.verdict_attente")] };
  }
  const CLUSTER_STALE_S = 45;          // plus de nouvelles du module depuis ce délai : il est peut-être arrêté

  function shortAge(seconds) {
    if (seconds === null || seconds === undefined || !isFinite(seconds)) return null;
    const s = Math.max(0, Math.round(seconds));
    if (s < 90) return s + " s";
    if (s < 5400) return Math.round(s / 60) + " min";
    return Math.round(s / 3600) + " h";
  }

  function clusterStatusView(data, elapsedS) {
    /* Ce que la station reçoit des clusters, RBN et page CB. `elapsedS` : secondes depuis la réception du message
       (les âges s'y ajoutent). Débit sur 10 minutes : en spots par minute pour un flux rapide, en nombre sinon. */
    const d = data && typeof data === "object" ? data : {};
    const elapsed = Number.isFinite(elapsedS) ? Math.max(0, elapsedS) : 0;
    const health = ["green", "orange", "red", "off"].includes(d.health) ? d.health : "red";
    const verdicts = clusterVerdicts(), types = clusterTypes();
    const lines = (Array.isArray(d.sources) ? d.sources : []).slice(0, 12).map((s) => {
      const [dot, word] = verdicts[s.verdict] || ["", String(s.verdict || "?")];
      const n = Number.isFinite(s.last_10min) ? s.last_10min : 0;
      const rate = n >= 10 ? I18N.t("clusterstatus.rate_per_min", { n: Math.round(n / 10) }) : I18N.plural("clusterstatus.rate_10min", n);
      const age = shortAge(s.last_spot_age_s === null || s.last_spot_age_s === undefined ? null : s.last_spot_age_s + elapsed);
      const parts = [word];
      if (s.verdict === "ok" || s.verdict === "calme") parts.push(rate, age ? I18N.t("clusterstatus.last_ago", { age: age }) : I18N.t("clusterstatus.no_spot"));
      if (s.verdict === "attente" && Number.isFinite(s.retry_in_s) && s.retry_in_s > 0) parts.push(I18N.t("clusterstatus.retry_in", { age: shortAge(s.retry_in_s) }));
      if (s.verdict === "echec" && s.code) parts.push(I18N.t("clusterstatus.failed_code", { code: String(s.code).slice(0, 40) }));
      return { dot: dot, text: I18N.t("clusterstatus.line", { name: String(s.name || "?").slice(0, 40),
                                                              type: types[s.type] || I18N.t("clusterstatus.type_other"), parts: parts.join(" · ") }) };
    });
    return { health: health, title: clusterTitles()[health], lines: lines, stale: elapsed > CLUSTER_STALE_S,
             staleText: elapsed > CLUSTER_STALE_S ? I18N.t("clusterstatus.stale", { age: shortAge(elapsed) }) : "" };
  }

  // Pastille des boutons de bande : nombre de spots actifs (« 20m » du cluster -> bouton « 20 ») ; couleur du gris au rouge.
  const BAND_DOT_STEPS = [[15, 3], [5, 2], [1, 1]];   // >= 15 spots : rouge ; >= 5 : orange ; >= 1 : gris ; 0 : rien

  function bandSpotLevels(bands) {
    const out = {};
    if (!bands || typeof bands !== "object") return out;
    for (const band of BANDS) {
      const count = bands[band.key + "m"];
      if (!Number.isFinite(count) || count < 1) continue;
      const n = Math.min(Math.round(count), 999);
      out[band.key] = { count: n, level: BAND_DOT_STEPS.find(([min]) => n >= min)[1] };
    }
    return out;
  }

  // même limite que la station (protocol.MAX_BUG_REPORT_CHARS)
  const MAX_REPORT_CHARS = 30000;

  function formatProblemReport(d) {
    /* Rapport « Signaler un problème » : texte lisible, montré à l'utilisateur AVANT tout envoi. Aucun secret :
       ni mot de passe, ni jeton (la page n'en garde pas). */
    const fmt = d.formatTime || ((t) => I18N.dateTime(t));
    const lines = [I18N.t("problemreport.header"), I18N.t("problemreport.date", { date: fmt(d.now) }), "",
                   I18N.t("problemreport.what_happened"), (String(d.description || "").trim() || I18N.t("problemreport.not_described")).slice(0, 2000), "",
                   I18N.t("problemreport.station", { version: d.version ? "v" + d.version : I18N.t("problemreport.version_unknown") }) +
                   (d.protocol ? I18N.t("problemreport.protocol", { protocol: d.protocol }) : "") +
                   (d.account ? I18N.t("problemreport.account", { account: d.account }) : "") +
                   (d.connected ? I18N.t("problemreport.connected") : I18N.t("problemreport.not_connected")),
                   I18N.t("problemreport.device", { device: d.userAgent || "?" }), I18N.t("problemreport.screen", { screen: d.screen || "?" }) +
                   (d.layout ? I18N.t("client.report_layout", { layout: d.layout }) : "") +
                   (d.theme ? I18N.t("client.report_theme", { theme: d.theme }) : "")];
    if (d.rig) lines.push(I18N.t("problemreport.rig", { rig: d.rig }));
    if (d.spectrum) lines.push(I18N.t("problemreport.spectrum", { spectrum: d.spectrum }));
    if (d.rtt !== null && d.rtt !== undefined) lines.push(I18N.t("problemreport.rtt", { rtt: d.rtt }));
    const losses = Array.isArray(d.losses) ? d.losses.slice(0, 3) : [];
    lines.push("", losses.length ? I18N.t("client.report_losses") + " " : I18N.t("client.report_losses_none"));
    for (const entry of losses) lines.push(describeLoss(entry, fmt), "");
    const errors = Array.isArray(d.errors) ? d.errors : [];
    lines.push(errors.length ? I18N.t("client.report_errors") + " " : I18N.t("client.report_errors_none"));
    for (const e of errors) lines.push("  " + fmt(e.t) + "  " + e.text);
    const logs = Array.isArray(d.logs) ? d.logs : [];
    lines.push("", I18N.t("client.report_log_header"));
    for (const l of logs) lines.push("  " + fmt(l.t).split(" ").pop() + "  " + l.text);
    return lines.join("\n").slice(0, MAX_REPORT_CHARS);
  }

  function versionLabel(version) {
    /* Version de la station (hello.version), affichée à droite de l'indicateur de connexion ; "" si absente ou étrange. */
    return typeof version === "string" && /^\d{1,3}\.\d{1,3}\.\d{1,3}([.+-][0-9A-Za-z.]{1,20})?$/.test(version) ? "v" + version : "";
  }

  function localReasons() {
    return { tx: I18N.t("pttview.local_tx"), frequency: I18N.t("pttview.local_frequency"), mode: I18N.t("pttview.local_mode") };
  }

  function localView(ptt) {
    /* « Poste utilisé sur place » (voir gateway/safety/local.py) : bandeau, durée restante, reprise possible ou non. */
    const left = ptt && Number.isFinite(ptt.local_remaining_s) ? ptt.local_remaining_s : null;
    if (left === null) return { active: false, transmitting: false, text: "" };
    const transmitting = !!ptt.local_tx;
    const s = Math.max(0, Math.ceil(left));
    const when = transmitting ? I18N.t("pttview.during_local_tx")
      : I18N.t("pttview.time_left", { time: Math.floor(s / 60) + ":" + String(s % 60).padStart(2, "0") });
    return { active: true, transmitting: transmitting,
             text: I18N.t("pttview.local_banner", { cause: localReasons()[ptt.local_reason] || I18N.t("pttview.local_other"), time: when }) };
  }

  function tempView(ptt) {
    /* Température du poste (gateway/safety/thermal.py) : "warn" = avertissement, "hot" = émission coupée et refusée. */
    const level = ptt ? ptt.temp_alert : "";
    if (level !== "warn" && level !== "hot") return { level: "", text: "" };
    const temp = Number.isFinite(ptt.temp_c) ? Math.round(ptt.temp_c) + " °C" : "?";
    return { level: level, text: level === "hot" ? I18N.t("client.temp_hot", { temp: temp }) : I18N.t("client.temp_warm", { temp: temp }) };
  }

  // Modes « données » : le nom dépend de la version de Hamlib (4.7 : FM-D et AM-D au lieu de PKTFM, PKTAM).
  const DATA_MODES = { USB: ["PKTUSB"], LSB: ["PKTLSB"], FM: ["PKTFM", "FM-D"], AM: ["PKTAM", "AM-D"] };
  function modeLabels() {
    const data = (name) => I18N.t("client.mode_data", { mode: name });
    return { PKTUSB: data("USB-D"), PKTLSB: data("LSB-D"), PKTFM: data("FM-D"), PKTAM: data("AM-D"),
             "FM-D": data("FM-D"), "AM-D": data("AM-D") };
  }

  function dataModeFor(mode, available) {
    /* Mode données de `mode` parmi `available` (null si aucun) ; sans liste connue, le nom habituel. */
    const names = DATA_MODES[mode] || [];
    if (!Array.isArray(available) || available.length === 0) return names[0] || null;
    return names.find((n) => available.includes(n)) || null;
  }

  function modeLabel(mode) {
    return modeLabels()[mode] || mode || "—";
  }

  function txModeHint(mode, txModes, modes) {
    /* La station peut limiter l'émission à certains modes (tx_modes) : message bloquant, avec le mode à choisir. */
    if (!Array.isArray(txModes) || txModes.length === 0 || !mode || txModes.includes(mode)) return "";
    const available = txModes.filter((m) => !Array.isArray(modes) || modes.length === 0 || modes.includes(m));
    const wanted = dataModeFor(mode, available);
    const suggestion = wanted && available.includes(wanted) ? wanted : available[0] || txModes[0];
    return I18N.t("client.tx_mode_hint", { mode: modeLabel(mode), allowed: txModes.map(modeLabel).join(", "), suggestion: modeLabel(suggestion) });
  }

  function matchesRigDevice(label, names) {
    /* Le périphérique est-il celui du poste ? (« Par défaut - Micro (USB Audio Device) » correspond à « Micro (USB Audio Device) »)
       Un micro qui serait la sortie audio du poste renverrait la réception dans l'émission ; une sortie qui serait
       son entrée audio injecterait le son reçu dans l'émetteur. */
    if (!label || !Array.isArray(names)) return false;
    const clean = String(label).toLowerCase().replace(/^(par défaut|default|communications)\s*-\s*/, "").trim();
    return names.some((name) => {
      const wanted = String(name).toLowerCase().trim();
      return wanted.length > 0 && (clean.includes(wanted) || (clean.length >= 6 && wanted.includes(clean)));
    });
  }

  function dataModeHint(mode, modes) {
    const target = Array.isArray(modes) && modes.length ? dataModeFor(mode, modes) : null;
    if (!target) return "";
    return I18N.t("client.data_mode_hint", { mode: mode, target: modeLabel(target) });
  }

  function formatIcomFrequency(hz) {
    /* 3 822 500 Hz -> « 3.822.50 » : MHz.kHz.10 Hz, comme l'afficheur d'un poste. */
    if (hz === null || hz === undefined || !isFinite(hz)) return "—";
    const whole = Math.round(hz);
    const mhz = Math.floor(whole / 1000000), rest = whole % 1000000;
    const khz = Math.floor(rest / 1000), tens = Math.floor((rest % 1000) / 10);
    return mhz + "." + String(khz).padStart(3, "0") + "." + String(tens).padStart(2, "0");
  }

  const SHORT_MODES = { PKTUSB: "USB-D", PKTLSB: "LSB-D", PKTFM: "FM-D", PKTAM: "AM-D" };   // FM-D et AM-D s'affichent tels quels

  function shortMode(mode) {
    return mode ? (SHORT_MODES[mode] || mode) : "—";
  }

  function pillModeTarget(mode, modes) {
    /* Appui sur le mode en haut à gauche : USB-D <-> LSB-D ; USB -> USB-D ; LSB -> LSB-D ; tout autre mode -> USB-D.
       Noms Hamlib du poste (dataModeFor) ; null si le poste n'a pas le mode voulu. */
    const usbD = dataModeFor("USB", modes), lsbD = dataModeFor("LSB", modes);
    if ((mode && mode === usbD) || mode === "LSB") return lsbD;      // USB-D -> LSB-D, LSB -> LSB-D
    return usbD;                                                      // LSB-D, USB et tout autre mode -> USB-D
  }

  function orderModes(list) {
    /* Boutons de mode : USB-D, LSB-D, FM-D, AM-D d'abord (quel que soit leur nom Hamlib), puis les autres dans l'ordre du poste. */
    if (!Array.isArray(list)) return [];
    const first = [];
    for (const base of ["USB", "LSB", "FM", "AM"]) {
      const name = (DATA_MODES[base] || []).find((n) => list.includes(n));
      if (name) first.push(name);
    }
    return first.concat(list.filter((m) => !first.includes(m)));
  }

  const AGC_LABELS = { 0: "AGC-OFF", 1: "AGC-SF", 2: "AGC-F", 3: "AGC-S", 4: "AGC-U", 5: "AGC-M", 6: "AGC-A" };

  function sortMemories(list) {
    /* Favorites d'abord, puis par fréquence croissante (même règle que la station). */
    if (!Array.isArray(list)) return [];
    return list.filter((m) => m && typeof m === "object" && typeof m.id === "string" && typeof m.name === "string" && Number.isFinite(m.hz))
      .sort((a, b) => (!!a.favorite === !!b.favorite ? 0 : a.favorite ? -1 : 1) || a.hz - b.hz || a.name.localeCompare(b.name));
  }

  function chooseLayout(preference, isLandscape, width) {
    if (preference === "portrait" || preference === "landscape") return preference;
    return isLandscape && width >= 640 ? "landscape" : "portrait";   // « auto » : paysage seulement si l'écran est assez large
  }

  const RIT_LIMIT_HZ = 500;   // décision de l'utilisateur (étape 97) ; la station refuse aussi au-delà

  function clarifierView(fn, rig, caps) {
    /* Curseur du clarifieur : ΔTX (XIT) en service, sinon RIT en service ; null si aucun. Décalage commun aux deux sur l'IC-7300. */
    const name = fn && fn.XIT ? "XIT" : fn && fn.RIT ? "RIT" : null;
    if (!name) return null;
    const declared = caps && (name === "XIT" ? caps.max_xit_hz : caps.max_rit_hz);
    const known = Number.isInteger(declared) && declared > 0 ? declared : 9999;
    const max = name === "RIT" ? Math.min(known, RIT_LIMIT_HZ) : known;     // RIT à ±500 Hz au plus (étape 97)
    const offsets = rig && rig.offsets && typeof rig.offsets === "object" ? rig.offsets : {};
    const hz = Number.isFinite(offsets[name]) ? Math.max(-max, Math.min(max, Math.round(offsets[name]))) : 0;
    return { name: name, label: name === "XIT" ? "ΔTX" : "RIT", hz: hz, max: max };
  }

  function preampNumber(level, preamps) {
    /* Numéro du préampli : rang dans la liste du poste (10 dB -> 1, 20 dB -> 2), ou la valeur lue si c'est déjà 1 ou 2. */
    const v = Math.round(level);
    const i = Array.isArray(preamps) ? preamps.indexOf(v) : -1;
    return i >= 0 ? i + 1 : v;
  }

  // ALC en surcharge pendant une émission (quel que soit l'usage : PTT, SELCALL, poste utilisé sur place) : voyant
  // « OVERLOAD ALC ». Même seuil que le réglage automatique de la station (selcall/calibrate.py) et l'application.
  const ALC_OVERLOAD = 0.5;

  function vfoLabel(vfo) {
    /* VFO actif tel que Hamlib le nomme -> texte du voyant ; rien si absent ou sans signification (currVFO). */
    if (typeof vfo !== "string" || !/^[A-Za-z][A-Za-z0-9_]{0,11}$/.test(vfo) || /^(currVFO|None)$/i.test(vfo)) return "";
    const names = { VFOA: "VFO A", VFOB: "VFO B", VFOC: "VFO C", MEM: "MEM", MAIN: "MAIN", SUB: "SUB" };
    return names[vfo.toUpperCase()] || vfo.toUpperCase();
  }

  function indicatorsView(fn, lv, rig, caps) {
    /* Voyants de l'afficheur (comme l'application) : VFO actif (postes qui le disent : Yaesu FTDX10/101...) ; ATT ou
       P.AMP n ou rien ; RIT ; ΔTX ; SPLIT ; NOTCH ; NB ; NR. Seuls ceux dont la station publie l'état ; allumé = actif. */
    fn = fn || {}; lv = lv || {}; rig = rig || {};
    const out = [];
    const vfo = vfoLabel(rig.vfo);
    if (vfo) out.push({ label: vfo, on: true });
    if (lv.ATT > 0) out.push({ label: "ATT", on: true });
    else if (lv.PREAMP > 0) out.push({ label: "P.AMP " + preampNumber(lv.PREAMP, caps && caps.preamps), on: true });
    if ("RIT" in fn) out.push({ label: "RIT", on: !!fn.RIT });
    if ("XIT" in fn) out.push({ label: "ΔTX", on: !!fn.XIT });
    if (typeof rig.split === "boolean") out.push({ label: "SPLIT", on: rig.split });
    if ("ANF" in fn || "MN" in fn) out.push({ label: "NOTCH", on: !!fn.ANF || !!fn.MN });
    if ("NB" in fn) out.push({ label: "NB", on: !!fn.NB });
    if ("NR" in fn) out.push({ label: "NR", on: !!fn.NR });
    if (typeof lv.ALC === "number" && lv.ALC >= ALC_OVERLOAD) out.push({ label: "OVERLOAD ALC", on: true, alert: true });   // i18n-ok (voyant)
    return out;
  }

  const HOST_LEVELS = ["ok", "warn", "bad"];

  function hostView(host) {
    /* Santé de la machine de la station (state.host, opérateurs seulement, station 0.83.0+) : petit bargraph à côté
       du son ; null = rien à afficher (visiteur, station plus ancienne). Rouge à 90 % de la barre (hostinfo.py). */
    if (!host || typeof host !== "object" || !Number.isFinite(host.load)) return null;
    const parts = [];
    if (Number.isFinite(host.cpu_pct)) parts.push(I18N.t("hosthealth.cpu", { pct: host.cpu_pct }));
    if (Number.isFinite(host.mem_pct)) parts.push(I18N.t("hosthealth.mem", { pct: host.mem_pct }));
    if (Number.isFinite(host.disk_pct)) parts.push(I18N.t("hosthealth.disk", { pct: host.disk_pct }));
    if (Number.isFinite(host.temp_c)) parts.push(host.temp_c + " °C");
    if (host.throttled === true) parts.push(I18N.t("hosthealth.throttled"));
    return { fraction: Math.min(1, Math.max(0, host.load)), level: HOST_LEVELS.includes(host.level) ? host.level : "ok",
             title: I18N.t("client.host_title", { parts: parts.join(", ") || I18N.t("hosthealth.unavailable") }) };
  }

  // Sonde de qualité réseau (docs/netprobe-cahier-des-charges.md § 9, § 10) : textes communs à la page et à l'application.
  function netDiagnoses() {
    return {
      app_station: I18N.t("netui.diag_app_station"), lan: I18N.t("netui.diag_lan"),
      box_internet: I18N.t("netui.diag_box_internet"), webrtc: I18N.t("netui.diag_webrtc"), phone_radio: I18N.t("netui.diag_phone_radio"),
      vpn_shared: I18N.t("netui.diag_vpn_shared"), mobile_or_tunnel: I18N.t("netui.diag_mobile_or_tunnel"),
      unknown: I18N.t("netui.diag_unknown"),
    };
  }
  function netTypes() {
    return { lan: I18N.t("netui.type_lan"), wifi: "Wi-Fi", "4g": "4G", "5g": "5G", mobile: I18N.t("netui.type_mobile"), unknown: I18N.t("netui.type_unknown") };
  }
  function netLevels() {
    return { gray: I18N.t("netui.level_gray"), green: I18N.t("netui.level_green"), orange: I18N.t("netui.level_orange"), red: I18N.t("netui.level_red") };
  }
  const NET_BARS = { gray: 0, red: 1, orange: 2, green: 3 };
  function netBasis() {
    return { backlog: I18N.t("netui.basis_backlog"), health_ok: I18N.t("netui.basis_health_ok"), radio_weak: I18N.t("netui.basis_radio_weak"),
             cell_changed: I18N.t("netui.basis_cell_changed"), network_switched: I18N.t("netui.basis_network_switched"),
             regular_pattern: I18N.t("netui.basis_regular_pattern"), lan_probe_down: I18N.t("netui.basis_lan_probe_down"),
             internet_probe_down: I18N.t("netui.basis_internet_probe_down") };
  }
  function netProbes() { return { lan: I18N.t("netui.probe_lan"), internet: I18N.t("netui.probe_internet") }; }

  function netDuration(s) {
    if (!Number.isFinite(s)) return "—";
    if (s < 60) return Math.round(s) + " s";
    if (s < 3600) return Math.floor(s / 60) + " min " + String(Math.round(s % 60)).padStart(2, "0") + " s";
    return Math.floor(s / 3600) + " h " + String(Math.floor((s % 3600) / 60)).padStart(2, "0");
  }

  function decodeBase64(text) {
    if (typeof atob === "function") return Uint8Array.from(atob(text), (c) => c.charCodeAt(0));
    return new Uint8Array(Buffer.from(text, "base64"));                // Node (tests)
  }

  /* Mode du poste en numérique (Ft8.rigMode de l'application) : `hello.digital`, sinon celui de FT8, de la CW, de la
   * fiche du poste ; "" inconnu. */
  function digitalModeOf(hello) {
    const pick = (o) => (o && typeof o === "object" && typeof o.mode === "string" && /^[A-Z0-9-]{1,12}$/.test(o.mode) ? o.mode : "");
    if (!hello || typeof hello !== "object") return "";
    return pick(hello.digital) || pick(hello.ft8) || pick(hello.cw) || pick(hello.rig_spec && hello.rig_spec.digital) || "";
  }

  function encodeBase64(bytes) {
    if (typeof btoa !== "function") return Buffer.from(bytes).toString("base64");   // Node (tests)
    let bin = "";
    for (let i = 0; i < bytes.length; i += 8192) bin += String.fromCharCode.apply(null, bytes.subarray(i, i + 8192));
    return btoa(bin);
  }

  const CAPTURE_PART = 30 * 1024;      // octets bruts par morceau d'un fichier .orxa (comme la station)
  const CAPTURE_MAX_BYTES = 16 * 1024 * 1024;

  function netNumber(v, unit) { return Number.isFinite(v) ? I18N.decimal(v) + " " + unit : "—"; }

  function vpnText(w) {
    const agents = Array.isArray(w.agents) ? w.agents.map(String).join(" / ") : "";
    if (w.kind === "pattern") {
      return I18N.t("netui.vpn_pattern", { period: Math.round((w.period_ms || 0) / 1000), agents: agents });
    }
    return w.kind === "same_time" ? I18N.t("netui.vpn_same_time", { agents: agents, address: w.address })
      : I18N.t("netui.vpn_minutes_apart", { agents: agents, address: w.address });
  }

  function netView(net) {
    /* state.net (station 0.106.0+) -> indicateur de l'en-tête et détail ; null = station sans sonde. */
    const levels = netLevels();
    if (!net || typeof net !== "object" || !levels[net.level]) return null;
    const rows = [
      [I18N.t("netui.row_loss"), netNumber(net.loss_pct, "%") + " / " + netNumber(net.loss_pct_10, "%")],
      [I18N.t("netui.row_rtt"), netNumber(net.rtt_ms, "ms") + " / " + netNumber(net.rtt_mean_ms, "ms")],
      [I18N.t("netui.row_jitter"), netNumber(net.jitter_ms, "ms")],
      [I18N.t("netui.row_client_net"), netTypes()[net.net_type] || I18N.t("netui.type_unknown")],
    ];
    if (net.outage) rows.unshift([I18N.t("netui.row_outage_now"), Number.isFinite(net.outage_s) ? I18N.t("netui.since", { duration: netDuration(net.outage_s) }) : ""]);
    const last = net.last_outage;
    if (last && typeof last === "object") {
      rows.push([I18N.t("netui.row_last_outage"), I18N.t("netui.last_outage", { duration: netDuration(last.duration_s), ago: netDuration(last.ago_s),
        diagnosis: last.diagnosis ? I18N.t("netui.probable_segment", { diagnosis: netDiagnoses()[last.diagnosis] || last.diagnosis })
          : I18N.t("netui.diagnosis_pending") })]);
    }
    const probes = [], probeNames = netProbes();
    for (const [name, p] of Object.entries(net.probes && typeof net.probes === "object" ? net.probes : {})) {
      if (!p || !probeNames[name]) continue;
      probes.push([probeNames[name] + " (" + (p.method === "tcp" ? "TCP" : "ping") + ")",
                   I18N.t("netui.probe_line", { answer: p.ok === false ? I18N.t("netui.probe_no_answer") : p.ok ? I18N.t("netui.probe_answers") : "—",
                                                loss: netNumber(p.loss_pct, "%"), rtt: netNumber(p.rtt_ms, "ms") })]);
    }
    const th = net.thresholds || {};
    const vpn = (Array.isArray(net.vpn) ? net.vpn : []).filter((w) => w && typeof w.address === "string")
      .map((w) => ({ address: w.address, kind: w.kind, text: vpnText(w) }));
    return {
      level: net.level, bars: NET_BARS[net.level], outage: !!net.outage, rows: rows, probes: probes, vpn: vpn,
      weak: net.level === "red",                                              // « Liaison faible » (conduite, Android Auto)
      title: I18N.t("netui.title", { level: levels[net.level] }) + (net.outage ? I18N.t("netui.title_outage") : "") +
        (Number.isFinite(net.rtt_ms) ? I18N.t("netui.title_rtt", { rtt: net.rtt_ms + " ms" }) : "") +
        (Number.isFinite(net.loss_pct) ? I18N.t("netui.title_loss", { loss: I18N.decimal(net.loss_pct) + " %" }) : "") +
        I18N.t("netviews.title_suffix"),
      thresholds: Number.isFinite(th.rtt_warn) ? I18N.t("netui.thresholds", { rtt_warn: th.rtt_warn + " ms", loss_warn: netNumber(th.loss_warn, "%"),
                                                                             rtt_alert: th.rtt_alert + " ms", loss_alert: netNumber(th.loss_alert, "%") }) : "",
    };
  }

  function netStatsModel(stats) {
    /* Réponse de net_stats -> vue « Qualité du réseau » (page) ; null si la réponse est inutilisable. */
    if (!stats || typeof stats !== "object" || !stats.summary) return null;
    const s = stats.summary, days = Array.isArray(stats.per_day) ? stats.per_day : [];
    const maxDay = Math.max(1, ...days.map((d) => d.outages || 0));
    const maxCell = Math.max(1, ...days.flatMap((d) => (Array.isArray(d.hours) ? d.hours : [])));
    const diag = Object.entries(stats.by_diagnosis || {}).sort((a, b) => b[1] - a[1]);
    const totalDiag = diag.reduce((t, [, n]) => t + n, 0) || 1;
    const outages = Array.isArray(stats.outages_list) ? stats.outages_list : [];
    const diagnoses = netDiagnoses(), types = netTypes(), basis = netBasis();
    return {
      summary: [
        [I18N.t("netui.sum_outages"), String(s.outages || 0)], [I18N.t("netui.sum_total"), netDuration(s.outage_s)],
        [I18N.t("netui.sum_longest"), netDuration(s.longest_s)], [I18N.t("netui.sum_connected"), netDuration(s.connected_s)],
        [I18N.t("netui.sum_availability"), netNumber(s.availability_pct, "%")], [I18N.t("netui.sum_loss"), netNumber(s.loss_pct, "%")],
      ],
      days: days.map((d) => ({ date: d.date, outages: d.outages || 0, fraction: (d.outages || 0) / maxDay,
                               short: (d.outages || 0) + " · " + netDuration(d.outage_s),
                               detail: I18N.t("netui.day_detail", { duration: netDuration(d.outage_s), loss: netNumber(d.loss_pct, "%"), rtt: netNumber(d.rtt_p95_ms, "ms") }),
                               hours: (Array.isArray(d.hours) ? d.hours : []).map((n) => ({ n: n, fraction: n / maxCell })) })),
      diagnoses: diag.map(([code, n]) => ({ code: code, label: diagnoses[code] || code, count: n, fraction: n / totalDiag })),
      types: Object.entries(stats.by_net_type || {}).map(([k, v]) => [types[k] || k,
        I18N.t("netui.type_line", { duration: netDuration((v.windows || 0) * 10), outages: v.outages || 0, loss: netNumber(v.loss_pct, "%") })]),
      outages: outages.map((o) => ({ when: o.start_ms, duration: netDuration((o.duration_ms || 0) / 1000),
        diagnosis: diagnoses[o.diagnosis] || I18N.t("netui.diag_unknown"), agent: o.agent || "",
        basis: (Array.isArray(o.basis) ? o.basis : []).map((b) => basis[b] || b).join(", "),
        kind: o.kind === "disconnect" ? I18N.t("netui.kind_disconnect") : I18N.t("netui.kind_open"), net: types[o.net_type] || "" })),
      devices: Array.isArray(stats.devices) ? stats.devices : [],
      thresholds: Object.entries(stats.thresholds || {}).map(([k, t]) => ({ netType: k, label: types[k] || k,
        inForce: t.in_force || {}, chosen: !!t.chosen, days: t.days || 0, proposed: t.proposed || {},
        rttHist: (t.rtt_hist || []).map((c) => ({ n: c[0], degraded: c[1] })),
        lossHist: (t.loss_hist || []).map((c) => ({ n: c[0], degraded: c[1] })) })),
      edges: stats.edges || { rtt_ms: [], loss_pct: [] },
    };
  }

  // Breizh Audio Box dans la chaîne d'émission (docs/breizh-cahier-des-charges.md, station 0.100.0+) : textes communs
  // à la page et à l'application ; voyant BZH vert (prêt, émission par Breizh), orange (repli), gris (autre, « Direct »).
  function breizhStates() {
    return {
      connecting: I18N.t("breizh.state_connecting"),
      ready: I18N.t("breizh.state_ready"),
      active: I18N.t("breizh.state_active"),
      fallback: I18N.t("breizh.state_fallback"),
      refused: I18N.t("breizh.state_refused"),
    };
  }
  const BREIZH_EVENTS_MAX = 50;

  function breizhView(b) {
    /* state.breizh (opérateurs, station avec [breizh] enabled) ; null = rien à afficher. */
    if (!b || typeof b !== "object" || typeof b.state !== "string") return null;
    const states = breizhStates();
    const bypass = b.bypass === true, state = states[b.state] ? b.state : "connecting";
    const level = bypass ? "off" : state === "ready" || state === "active" ? "ok" : state === "fallback" ? "warn" : "off";
    const gain = Number.isFinite(b.return_gain_db) ? b.return_gain_db : 0;
    const details = [];
    if (b.peer) details.push(String(b.peer).slice(0, 64));
    if (Number.isFinite(b.rtt_ms)) details.push(I18N.t("breizh.rtt", { rtt: b.rtt_ms }));
    if (Number.isFinite(b.late) && b.late > 0) details.push(I18N.t("breizh.late", { late: b.late }));
    if (Number.isFinite(b.reactivate_in_s)) details.push(I18N.t("breizh.reactivate_in", { seconds: b.reactivate_in_s }));
    return {
      state: state, route: b.route === "breizh" ? "breizh" : "direct", bypass: bypass, level: level,
      text: bypass ? I18N.t("breizh.bypass", { state: states[state] }) : states[state],
      details: details.join(" · "), returnGainDb: gain,
      returnGainText: (gain > 0 ? "+" : gain < 0 ? "−" : "") + I18N.decimal(Math.abs(gain)) + " dB",
      canReactivate: !bypass && (state === "fallback" || state === "refused"),
      effectsOff: b.route === "breizh",           // égaliseur, chorus, réverbération coupés ; limiteur gardé ; scrambler exclu
    };
  }

  // FreeDV RADE V1 en réception (station 0.122.0+, fonction « freedv », docs/protocole.md § 17) : textes communs à la
  // page et à l'application. Voyant FDV : vert = voix (synchro tenue 2 s), orange = recherche d'un signal ou relance des
  // décodeurs, rouge = abandon après panne, gris = son du poste. La station décode ; le client n'affiche que son état.
  function freedvEngine() {
    return {
      demarrage: I18N.t("freedv.engine_demarrage"),
      ecoute: I18N.t("freedv.engine_ecoute"),
      relance: I18N.t("freedv.engine_relance"),
      panne: I18N.t("freedv.engine_panne"),
      arret: I18N.t("freedv.engine_arret"),
    };
  }

  function freedvStars(note) {
    const n = Math.max(0, Math.min(5, Math.round(Number(note) || 0)));
    return "★".repeat(n) + "☆".repeat(5 - n);
  }

  function freedvDb(v) {
    return (v > 0 ? "+" : v < 0 ? "−" : "") + I18N.decimal(Math.abs(v), 1) + " dB";
  }

  function freedvView(f, nowS) {
    /* state.freedv -> voyant, rubrique, listes ; null = station sans FreeDV. nowS : heure Unix (secondes). */
    if (!f || typeof f !== "object" || typeof f.on !== "boolean") return null;
    const on = f.on, confirmed = on && f.confirmed === true;
    const snr = on && Number.isFinite(f.snr_db) ? f.snr_db : null;
    const engines = freedvEngine();
    const engine = engines[f.engine] ? f.engine : "arret";
    const ago = (t) => Number.isFinite(t) && Number.isFinite(nowS) ? I18N.t("freedv.ago", { duration: durationText(nowS - t) }) : "";
    let level, text;
    if (!on) {
      level = f.fault ? "bad" : "off";
      text = f.fault ? I18N.t("freedv.abandoned", { fault: String(f.fault).slice(0, 200) }) : I18N.t("freedv.rig_audio");
    } else if (engine === "demarrage" || engine === "relance" || engine === "panne") {
      level = "warn";
      text = I18N.t("freedv.engine_text", { state: engines[engine] });
    } else if (confirmed) {
      level = "ok";
      text = I18N.t("freedv.voice") + (snr !== null ? " · SNR " + freedvDb(snr) : "");
    } else {
      level = "warn";
      text = I18N.t("freedv.searching");
    }
    const calls = (Array.isArray(f.calls) ? f.calls : []).filter((c) => c && typeof c.callsign === "string").slice(0, 10)
      .map((c) => ({ callsign: c.callsign.slice(0, 12), snrText: Number.isFinite(c.snr_db) ? c.snr_db + " dB" : "", when: ago(c.t) }));
    const sequences = (Array.isArray(f.sequences) ? f.sequences : []).filter((s) => s && Number.isFinite(s.note)).slice(0, 10)
      .map((s) => ({ note: Math.max(1, Math.min(5, Math.round(s.note))), stars: freedvStars(s.note),
        duration: durationText(s.duration_s), detail: String(s.detail || "").slice(0, 200),
        callsigns: (Array.isArray(s.callsigns) ? s.callsigns : []).map((c) => String(c).slice(0, 12)).join(", "),
        when: ago(Number(s.start) + (Number(s.duration_s) || 0)) }));
    return {
      on: on, level: level, text: text, confirmed: confirmed, snrText: snr === null ? "" : freedvDb(snr),
      engine: engine, restarts: Number.isInteger(f.restarts) ? f.restarts : 0,
      cause: on && f.cause ? String(f.cause).slice(0, 200) : "", fault: f.fault ? String(f.fault).slice(0, 200) : "",
      calls: calls, lastCall: calls.length ? calls[0] : null, sequences: sequences,
    };
  }

  // Activité FreeDV (module « freedv_activity », station 0.125.0+) : stations FreeDV actives par fréquence, d'après
  // FreeDV Reporter lu par la station en observateur. Un clic d'un OPÉRATEUR = QSY immédiat (client.freedvQsy) ;
  // un visiteur voit la liste sans pouvoir changer de fréquence.
  const FREEDV_ACTIVITY_STALE_S = 60;

  function freedvFreqText(hz) {
    return I18N.decimal(Math.round(hz / 100) / 10, 1) + " kHz";
  }

  function freedvActivityView(a, rigHz, nowS) {
    /* message « freedv_activity » -> { status, text, rows } ; null sans message (module absent). */
    if (!a || typeof a !== "object" || a.kind !== "freedv_activity") return null;
    const stale = Number.isFinite(a.t) && Number.isFinite(nowS) && nowS - a.t > FREEDV_ACTIVITY_STALE_S;
    const status = stale ? "erreur" : (a.status === "ok" || a.status === "connexion" || a.status === "erreur" ? a.status : "erreur");
    const total = Number.isInteger(a.total) ? a.total : 0;
    let text;
    if (stale) text = I18N.t("freedvactivity.stale");
    else if (status === "connexion") text = I18N.t("freedvactivity.connecting");
    else if (status === "erreur") text = String(a.message || I18N.t("freedvactivity.unreachable")).slice(0, 200);
    else text = I18N.plural("freedvactivity.connected", total) + (a.locator ? "" : I18N.t("freedvactivity.no_locator"));
    const km = (k) => Number.isInteger(k) ? " " + k + " km" : "";
    const other = (m) => m && m !== "RADEV1" ? String(m).slice(0, 12) : "";
    const rows = (stale || !Array.isArray(a.freqs) ? [] : a.freqs).filter((g) => g && Number.isInteger(g.f) && g.f > 0).slice(0, 20).map((g) => {
      const tx = (Array.isArray(g.tx) ? g.tx : []).slice(0, 8).map((t) => {
        const m = other(t.m);
        const who = String(t.c || "?").slice(0, 12) + km(t.km);
        return { text: t.on ? I18N.t("freedvactivity.tx_on", { who: who, mode: m ? " " + m : "" })
          : I18N.t("freedvactivity.tx_off", { who: who, min: Number.isInteger(t.min) ? t.min : "?", mode: m ? ", " + m : "" }), on: t.on === true };
      });
      const rx = (Array.isArray(g.rx) ? g.rx : []).slice(0, 6).map((r) => String(r.c || "?").slice(0, 12) + km(r.km)
        + (Number.isFinite(r.snr) ? " " + r.snr + " dB" : "") + (other(r.m) ? " (" + other(r.m) + ")" : ""));
      return { hz: g.f, freqText: freedvFreqText(g.f), note: Number.isFinite(g.note) ? g.note : 0,
        here: Number.isFinite(rigHz) && Math.abs(g.f - rigHz) <= 1500, tx: tx, rx: rx };
    });
    return { status: status, text: text, rows: rows };
  }

  function freedvQsyMode(rigMode) {
    /* FreeDV se reçoit en BLU supérieure : le mode du poste est gardé s'il est USB ou PKTUSB, sinon USB. */
    return rigMode === "USB" || rigMode === "PKTUSB" ? null : "USB";
  }

  function favoriteBands(saved) {
    /* Bandes affichées (réglage du navigateur, « 11,20,40 ») dans l'ordre du plan ; aucune valide = toutes. */
    const keys = String(saved || "").split(",").map((k) => k.trim()).filter(Boolean);
    const bands = BANDS.filter((b) => keys.includes(b.key));
    return bands.length ? bands : BANDS.slice();
  }

  // Traitements du micro par le navigateur, selon l'environnement (demande de l'utilisateur, 2026-10-29 : coupures en
  // émission). Le contrôle automatique de gain reste TOUJOURS coupé (il fausserait le niveau d'émission).
  function micProfiles() {
    return {
      quiet: { label: I18N.t("micprofiles.quiet"), echo: true, noise: false },
      noisy: { label: I18N.t("micprofiles.noisy"), echo: true, noise: true },
      headset_nr: { label: I18N.t("micprofiles.headset_nr"), echo: false, noise: false },
      headset: { label: I18N.t("micprofiles.headset"), echo: false, noise: true },
      custom: { label: I18N.t("micprofiles.custom"), echo: null, noise: null },
    };
  }

  function micConstraints(profile, custom) {
    /* {echoCancellation, noiseSuppression, autoGainControl} pour getUserMedia ; profil inconnu = pièce calme. */
    const profiles = micProfiles();
    const p = profiles[profile] || profiles.quiet;
    const c = custom || {};
    return { echoCancellation: p.echo === null ? c.echo !== false : p.echo,
             noiseSuppression: p.noise === null ? c.noise === true : p.noise, autoGainControl: false };
  }

  function micErrorText(err) {
    /* Refus de getUserMedia expliqué (Windows surtout). Micro USB sur le pilote Intel de déchargement audio USB
       (AT2020USB-XP, relevé dans Breizh Audio Box) : un logiciel qui l'ouvre en WASAPI exclusif le laisse bloqué
       jusqu'au débranchement, et tout autre logiciel, navigateur compris, reçoit alors NotReadableError. */
    const name = err && err.name ? err.name : String(err);
    const why = {
      NotReadableError: () => I18N.t("client.mic_err_notreadable"),
      AbortError: () => I18N.t("client.mic_err_abort"),
      NotAllowedError: () => I18N.t("client.mic_err_notallowed"),
      SecurityError: () => I18N.t("client.mic_err_security"),
      NotFoundError: () => I18N.t("client.mic_err_notfound"),
      OverconstrainedError: () => I18N.t("client.mic_err_overconstrained"),
    }[name];
    return why ? I18N.t("client.mic_refused_why", { name: name, why: why() }) : I18N.t("client.mic_refused", { name: name });
  }

  function clarifierText(hz) {
    return (hz >= 0 ? "+" : "") + Math.round(hz / 10) * 10 + " Hz";
  }

  // ---- étalonnage du squelch (étape 411, hello.squelch_cal) : 10 valeurs SQL quand le poste affiche 1… 9, 9+10 ;
  // même calcul que trxstation/squelchcal.py (to_db) et Radio.kt (vecteurs de tests/js et RadioTest)
  const SQUELCH_LEVELS_DB = [-48, -42, -36, -30, -24, -18, -12, -6, 0, 10];

  function squelchCal(raw) {
    /* hello.squelch_cal -> tableau de 10 valeurs strictement croissantes de 0 à 1, sinon null. */
    const pts = raw && Array.isArray(raw.points) ? raw.points : null;
    if (!pts || pts.length !== SQUELCH_LEVELS_DB.length) return null;
    for (let i = 0; i < pts.length; i++) {
      if (typeof pts[i] !== "number" || !(pts[i] >= 0 && pts[i] <= 1) || (i > 0 && !(pts[i] > pts[i - 1]))) return null;
    }
    return pts.slice();
  }

  function squelchCalDb(sql, points) {
    /* Niveau (dB / S9) du repère : interpolation entre les points (S0 = -54 dB pour SQL = 0), dernière pente au-delà de
       9+10, plafond S9+60. null si le squelch est ouvert. */
    if (sql === null || sql === undefined || !(sql > 0) || !points) return null;
    const pts = [0].concat(points), lv = [-54].concat(SQUELCH_LEVELS_DB);
    for (let i = 1; i < pts.length; i++) {
      if (sql <= pts[i]) return lv[i - 1] + (sql - pts[i - 1]) * (lv[i] - lv[i - 1]) / (pts[i] - pts[i - 1]);
    }
    const n = pts.length - 1, slope = (lv[n] - lv[n - 1]) / (pts[n] - pts[n - 1]);
    return Math.min(60, lv[n] + (sql - pts[n]) * slope);
  }

  function squelchSText(sql, points) {
    /* « S5,4 » (décimale de la langue) ou « S9+6 » ; null si ouvert ou sans étalonnage. */
    const db = squelchCalDb(sql, points);
    if (db === null) return null;
    return db <= 0 ? "S" + I18N.decimal(Math.max(0, 9 + db / 6), 1) : "S9+" + Math.round(db);
  }

  function squelchMarkerFraction(sql, points) {
    /* Position du repère de squelch sur l'échelle du S-mètre. Avec un étalonnage (étape 411) : interpolation sur les 10
       points. Sans : le squelch (0 à 1) correspond à l'échelle 0-255 du poste, qui est aussi celle du S-mètre (120 = S9,
       241 = S9+60 dB), repère INDICATIF. 0 = squelch ouvert : pas de repère. */
    if (sql === null || sql === undefined || !(sql > 0)) return null;
    if (points) return sMeterFraction(squelchCalDb(sql, points));
    const raw = Math.min(1, sql) * 255;
    return sMeterFraction(raw <= 120 ? -54 + raw * 54 / 120 : (raw - 120) * 60 / 121);
  }

  function formatWidth(hz) {
    return hz >= 1000 ? (hz / 1000).toFixed(hz % 1000 === 0 ? 0 : 1) + "k" : String(Math.round(hz));
  }

  function nearestIndex(values, target) {
    let best = -1, gap = Infinity;
    values.forEach((v, i) => { const d = Math.abs(v - target); if (d < gap) { gap = d; best = i; } });
    return best;
  }

  function filterLabel(widths, passband) {
    /* « FIL 2.4k » : largeur du filtre de réception en cours (celle de la liste la plus proche, sinon la largeur lue). */
    const i = nearestIndex(widths, passband);
    const close = i >= 0 && Math.abs(widths[i] - passband) <= Math.max(50, widths[i] * 0.15);
    return "FIL " + formatWidth(close ? widths[i] : passband);
  }

  // ---- largeur du filtre d'après la fiche technique du poste (hello.rig_spec, étape 395) ; même logique que Filters.kt
  function filterSteps(spec, mode) {
    /* Paliers permis du mode (poste à paliers imposés, ex. Yaesu FTDX10) ; null si inconnus. */
    const f = spec && spec.filters;
    const steps = f && f.kind === "steps" && f.steps && mode ? f.steps[mode] : null;
    return Array.isArray(steps) && steps.length > 1 ? steps : null;
  }

  function quickWidths(spec, mode) {
    /* Liste courte de l'appui bref sur FIL (1.8 à 4.0 k) ; null si le mode n'a pas tous ces paliers. */
    const steps = filterSteps(spec, mode), quick = spec && spec.filters ? spec.filters.quick : null;
    return steps && Array.isArray(quick) && quick.length > 1 && quick.every((w) => steps.includes(w)) ? quick : null;
  }

  function nextWidth(list, passband) {
    /* Largeur suivante de la liste après la largeur relue (en boucle) ; largeur inconnue : la première. */
    if (!(passband > 0)) return list[0];
    const next = list.find((w) => w > passband + 1);
    return next === undefined ? list[0] : next;
  }

  function nearestStep(steps, hz) {
    return steps[nearestIndex(steps, hz)];
  }

  const AGC_CYCLE = [2, 5, 3];          // FAST, MEDIUM, SLOW

  // ---- puissance d'émission : 5, 10, 25, 50, 80, 100 % de la puissance maximale (en watts si la station connaît le maximum)
  const POWER_STEPS = [0.05, 0.1, 0.25, 0.5, 0.8, 1];

  const POWER_TOLERANCE = 0.015;        // le poste relit une valeur arrondie (5 % -> 5,1 %) : on la rattache au palier le plus proche

  function powerStepIndex(fraction) {
    return POWER_STEPS.findIndex((step) => Math.abs(step - fraction) <= POWER_TOLERANCE);
  }

  function powerLabel(fraction, maxWatts) {
    if (!(fraction >= 0)) return "PWR";
    const snapped = powerStepIndex(fraction);
    if (snapped >= 0) fraction = POWER_STEPS[snapped];
    if (maxWatts > 0) {
      const watts = fraction * maxWatts;
      return "PWR " + (Math.abs(watts - Math.round(watts)) < 0.05 ? Math.round(watts) : watts.toFixed(1)) + "W";
    }
    return "PWR " + Math.round(fraction * 100) + "%";
  }

  function nextPower(fraction) {
    /* La puissance SUPÉRIEURE de la liste, puis retour au début en bouclant. Puissance inconnue : on commence par la plus faible. */
    if (!(fraction >= 0)) return POWER_STEPS[0];
    const at = powerStepIndex(fraction);
    if (at >= 0) return POWER_STEPS[(at + 1) % POWER_STEPS.length];
    const next = POWER_STEPS.find((step) => step > fraction);
    return next === undefined ? POWER_STEPS[0] : next;
  }

  // ---- fréquence : saisie, chiffres glissables, bandes
  const MIN_HZ = 1000, MAX_HZ = 6000000000;

  function parseFrequencyEntry(text) {
    /* « 7074 » ou « 7 074,5 » = kHz ; « 14.205 » ou « 7,074 » = MHz (moins de 1000) ; « 7.074.00 » = format du poste. null si invalide. */
    const raw = String(text === null || text === undefined ? "" : text).replace(/\s/g, "").replace(/,/g, ".");
    if (!raw) return null;
    let hz;
    const icom = /^(\d{1,4})\.(\d{3})\.(\d{1,2})$/.exec(raw);
    if (icom) hz = Number(icom[1]) * 1e6 + Number(icom[2]) * 1e3 + Number(icom[3].padEnd(2, "0")) * 10;
    else if (/^\d*\.?\d*$/.test(raw) && /\d/.test(raw)) { const n = parseFloat(raw); hz = n < 1000 ? n * 1e6 : n * 1e3; }
    else return null;
    hz = Math.round(hz);
    return hz >= MIN_HZ && hz <= MAX_HZ ? hz : null;
  }

  function frequencyDigits(hz) {
    /* Les caractères de l'afficheur « M.kkk.hh » avec le poids en Hz de chaque chiffre (null pour un point). */
    const text = formatIcomFrequency(hz);
    if (text === "—") return [];
    const [mhz, khz, tens] = text.split(".");
    const out = [];
    Array.from(mhz).forEach((c, i) => out.push({ char: c, weight: Math.pow(10, 6 + mhz.length - 1 - i) }));
    out.push({ char: ".", weight: null });
    Array.from(khz).forEach((c, i) => out.push({ char: c, weight: [100000, 10000, 1000][i] }));
    out.push({ char: ".", weight: null });
    Array.from(tens).forEach((c, i) => out.push({ char: c, weight: [100, 10][i] }));
    return out;
  }

  function nudgedFrequency(hz, weight, steps) {
    return Math.min(MAX_HZ, Math.max(MIN_HZ, Math.round(hz + weight * steps)));
  }

  const STEPS_HZ = [10, 100, 500, 1000, 5000, 9000, 10000, 12500, 25000];

  const BANDS = [
    { key: "160", label: "160", lo: 1800000, hi: 2000000, start: 1850000, mode: "LSB" },
    { key: "85", label: "85", lo: 3300000, hi: 3499999, start: 3450000, mode: "PKTLSB" },    // demandé par l'utilisateur : 3,450 MHz en LSB-D (écoute)
    { key: "80", label: "80", lo: 3500000, hi: 4000000, start: 3700000, mode: "LSB" },
    { key: "60", label: "60", lo: 5250000, hi: 5450000, start: 5358500, mode: "USB" },
    { key: "45", label: "45", lo: 6500000, hi: 6999999, start: 6660000, mode: "PKTLSB" },    // demandé par l'utilisateur : 6,660 MHz en LSB-D (écoute)
    { key: "40", label: "40", lo: 7000000, hi: 7300000, start: 7100000, mode: "LSB" },
    { key: "30", label: "30", lo: 10100000, hi: 10150000, start: 10130000, mode: "USB" },
    { key: "20", label: "20", lo: 14000000, hi: 14350000, start: 14200000, mode: "USB" },
    { key: "17", label: "17", lo: 18068000, hi: 18168000, start: 18130000, mode: "USB" },
    { key: "15", label: "15", lo: 21000000, hi: 21450000, start: 21300000, mode: "USB" },
    { key: "12", label: "12", lo: 24890000, hi: 24990000, start: 24950000, mode: "USB" },
    { key: "11", label: "11", lo: 25615000, hi: 27995000, start: 27430000, mode: "USB" },    // mêmes bornes que le plan du cluster (cluster/bandplan.py)
    { key: "10", label: "10", lo: 28000000, hi: 29700000, start: 28400000, mode: "USB" },
    { key: "6", label: "6", lo: 50000000, hi: 54000000, start: 50150000, mode: "USB" },
  ];

  function bandOf(hz) {
    return Number.isFinite(hz) ? BANDS.find((b) => hz >= b.lo && hz <= b.hi) || null : null;
  }

  function adaptMode(mode, txModes, modes) {
    /* Mode à utiliser pour un rappel : respecte les modes d'émission autorisés (USB -> USB-D) ; null si le poste ne l'a pas. */
    let chosen = mode;
    if (Array.isArray(txModes) && txModes.length && !txModes.includes(chosen)) {
      const data = dataModeFor(chosen, txModes);
      if (data && txModes.includes(data)) chosen = data;
    }
    if (Array.isArray(modes) && modes.length && !modes.includes(chosen)) return null;
    return chosen;
  }

  function loadBandMemory(storage) {
    try {
      const data = JSON.parse(storage.get("trx.bands") || "{}");
      const clean = {};
      for (const b of BANDS) {
        const v = data && data[b.key];
        if (v && Number.isFinite(v.hz) && v.hz >= b.lo && v.hz <= b.hi && typeof v.mode === "string" && /^[A-Za-z0-9-]{1,16}$/.test(v.mode)) clean[b.key] = { hz: v.hz, mode: v.mode };
      }
      return clean;
    } catch (e) { return {}; }
  }

  function rememberBand(memory, hz, mode) {
    const band = bandOf(hz);
    if (!band || !mode) return null;
    const current = memory[band.key];
    if (current && current.hz === hz && current.mode === mode) return null;
    return Object.assign({}, memory, { [band.key]: { hz: hz, mode: mode } });
  }

  function bandTarget(memory, key, txModes, modes) {
    /* Dernière fréquence et dernier mode utilisés sur cette bande, sinon un point de départ usuel. */
    const band = BANDS.find((b) => b.key === key);
    if (!band) return null;
    const saved = memory && memory[key];
    const base = saved ? { hz: saved.hz, mode: saved.mode } : { hz: band.start, mode: band.mode };
    return { hz: base.hz, mode: adaptMode(base.mode, txModes, modes) };
  }

  // ---- journal des pertes de connexion
  const MAX_LOSSES = 10;

  function lossReasons() {
    return {
      datachannel_closed: { kind: "lost", title: I18N.t("texts.loss_datachannel_closed"),
        explain: I18N.t("client.loss_datachannel_closed_explain"), hint: I18N.t("client.loss_datachannel_closed_hint") },
      connection_failed: { kind: "lost", title: I18N.t("texts.loss_connection_failed"),
        explain: I18N.t("client.loss_connection_failed_explain"), hint: I18N.t("client.loss_connection_failed_hint") },
      connection_closed: { kind: "lost", title: I18N.t("texts.loss_connection_closed"),
        explain: I18N.t("client.loss_connection_closed_explain"), hint: I18N.t("client.loss_connection_closed_hint") },
      ice_failed: { kind: "lost", title: I18N.t("texts.loss_ice_failed"),
        explain: I18N.t("client.loss_ice_failed_explain"), hint: I18N.t("client.loss_ice_failed_hint") },
      silence: { kind: "lost", title: I18N.t("texts.loss_silence"),
        explain: I18N.t("client.loss_silence_explain"), hint: I18N.t("client.loss_silence_hint") },
      no_hello: { kind: "failed", title: I18N.t("client.loss_no_hello_title"),
        explain: I18N.t("client.loss_no_hello_explain"), hint: I18N.t("client.loss_no_hello_hint") },
      network: { kind: "failed", title: I18N.t("texts.loss_network"),
        explain: I18N.t("client.loss_network_explain"), hint: I18N.t("client.loss_network_hint") },
      auth: { kind: "failed", title: I18N.t("client.loss_auth_title"),
        explain: I18N.t("client.loss_auth_explain"), hint: I18N.t("client.loss_auth_hint") },
      busy: { kind: "failed", title: I18N.t("client.loss_busy_title"),
        explain: I18N.t("client.loss_busy_explain"), hint: I18N.t("client.loss_busy_hint") },
      refused: { kind: "failed", title: I18N.t("client.loss_refused_title"),
        explain: I18N.t("client.loss_refused_explain"), hint: I18N.t("client.loss_refused_hint") },
      http: { kind: "failed", title: I18N.t("texts.loss_http"),
        explain: I18N.t("client.loss_http_explain"), hint: I18N.t("client.loss_http_hint") },
      client_error: { kind: "failed", title: I18N.t("client.loss_client_error_title"),
        explain: I18N.t("client.loss_client_error_explain"), hint: I18N.t("client.loss_client_error_hint") },
    };
  }

  function describeLoss(entry, formatTime) {
    const fmt = formatTime || ((t) => I18N.dateTime(t));
    const d = entry.details || {};
    const info = [];
    if (d.sessionS !== null && d.sessionS !== undefined) info.push(I18N.t("client.loss_session", { duration: d.sessionS >= 60 ? Math.floor(d.sessionS / 60) + " min " + (d.sessionS % 60) + " s" : d.sessionS + " s" }));
    if (d.lastMsgAgoS !== null && d.lastMsgAgoS !== undefined) info.push(I18N.t("client.loss_last_msg", { seconds: d.lastMsgAgoS }));
    if (d.lastRttMs !== null && d.lastRttMs !== undefined) info.push(I18N.t("client.loss_last_rtt", { ms: d.lastRttMs }));
    if (d.pingFailures) info.push(I18N.t("client.loss_ping_failures", { n: d.pingFailures }));
    if (d.ptt) info.push("PTT " + d.ptt + (d.txMine ? " " + I18N.t("client.loss_tx_mine") : ""));
    if (d.online === false) info.push(I18N.t("client.loss_offline"));
    else if (d.online === true) info.push(I18N.t("client.loss_online"));
    if (d.visible === false) info.push(I18N.t("client.loss_hidden"));
    if (d.connectionState) info.push(I18N.t("client.loss_connection_state", { state: d.connectionState }));
    if (d.iceState) info.push("ICE : " + d.iceState);
    if (d.dcState) info.push(I18N.t("client.loss_dc_state", { state: d.dcState }));
    if (d.reconnect) {
      const outcome = { ok: () => I18N.t("client.reconnect_ok"), timeout: () => I18N.t("client.reconnect_timeout"),
                        auth: () => I18N.t("client.reconnect_auth"), refused: () => I18N.t("client.reconnect_refused"),
                        cancelled: () => I18N.t("client.reconnect_cancelled") }[d.reconnect.outcome];
      info.push(I18N.t("client.loss_reconnect", { outcome: outcome ? outcome() : d.reconnect.outcome, seconds: d.reconnect.seconds, attempts: d.reconnect.attempts }));
    }
    if (d.detail) info.push(d.detail);
    const lines = [entry.kind === "failed" ? I18N.t("client.loss_head_failed", { time: fmt(entry.t) }) : I18N.t("client.loss_head_lost", { time: fmt(entry.t) }),
                   I18N.t("client.loss_reason", { title: entry.title }), I18N.t("client.loss_explain", { explain: entry.explain }),
                   I18N.t("client.loss_hint", { hint: entry.hint }), I18N.t("client.loss_details", { details: info.join(" · ") || I18N.t("client.loss_no_details") })];
    if (Array.isArray(entry.logs) && entry.logs.length) {
      lines.push(I18N.t("client.loss_logs"));
      for (const l of entry.logs) lines.push("  " + fmt(l.t).split(" ").pop() + "  " + l.text);
    }
    return lines.join("\n");
  }

  function lossSummary(entry, formatTime) {
    const fmt = formatTime || ((t) => I18N.dateTime(t));
    const back = entry.details && entry.details.reconnect && entry.details.reconnect.outcome === "ok"
      ? " · " + I18N.t("client.loss_reconnected_in", { seconds: entry.details.reconnect.seconds }) : "";
    return fmt(entry.t) + " · " + entry.title + (entry.kind === "failed" ? " " + I18N.t("client.loss_failed_suffix") : "") + back;
  }

  function loadLosses(storage) {
    try {
      const list = JSON.parse(storage.get("trx.losses") || "[]");
      return Array.isArray(list) ? list.filter((e) => e && typeof e.title === "string" && Number.isFinite(e.t)).slice(0, MAX_LOSSES) : [];
    } catch (e) { return []; }
  }

  function preampText(level) {
    return level > 0 ? "P.AMP " + Math.round(level) : "P.AMP";
  }

  function parseKilohertz(text) {      // « 14 200,5 » -> 14200500 Hz ; null si invalide
    const value = parseFloat(String(text).replace(/\s/g, "").replace(",", "."));
    if (!isFinite(value)) return null;
    const hz = Math.round(value * 1000);
    return hz >= 1 && hz <= 10000000000 ? hz : null;
  }

  // ------------------------------------------------------------------ sons d'alerte de la liaison

  /* Trois sons bien distincts entre eux et des bips d'émission : notes [fréquence Hz, durée ms, silence après ms].
   * lost : deux notes DESCENDANTES (répétées pendant la reconnexion) ; restored : deux notes MONTANTES ;
   * failed : trois notes graves et longues. Vibrations (Android) dans le même rythme. */
  const LINK_ALERTS = {
    lost: { notes: [[880, 160, 60], [587, 260, 0]], vibrate: [200, 100, 300] },
    restored: { notes: [[587, 140, 50], [880, 220, 0]], vibrate: [80, 60, 80] },
    failed: { notes: [[330, 420, 140], [330, 420, 140], [247, 700, 0]], vibrate: [400, 150, 400, 150, 700] },
  };
  const ALERT_VOLUMES = { off: 0, low: 0.08, normal: 0.2, high: 0.45 };

  function alertVolume(name) { return Object.prototype.hasOwnProperty.call(ALERT_VOLUMES, name) ? ALERT_VOLUMES[name] : ALERT_VOLUMES.normal; }

  function alertDurationMs(kind) {
    const alert = LINK_ALERTS[kind];
    return alert ? alert.notes.reduce((total, [, ms, gap]) => total + ms + gap, 0) : 0;
  }

  // ------------------------------------------------------------------ logique du client

  class TrxClient {
    /* env : RTCPeerConnection, getConfig() -> {ice_servers}, waitIceComplete(pc, ms), postOffer(body) -> {status, body},
     *       getUserMedia(constraints), isSecureContext, now(), setInterval/clearInterval, collectStats(pc)
     *       facultatif : voiceChain(stream) -> {track, stream, setTx(bool), close()} = égaliseur et effets (voice.js)
     * ui  : status(text, kind), state(view), log(text, level), remoteStream(stream, track), stats(text),
     *       rtt(ms), modes(list), armed(bool), connected(bool) ; facultatif : linkAlert(kind) = son « lost » | « restored » | « failed » */
    constructor(env, ui) {
      this.env = env;
      this.ui = ui;
      this.pc = null; this.dc = null; this.sc = null; this.micTrack = null; this.rawMic = null; this.voice = null;
      this.spectrumFrame = null; this._spectrumSeq = -1;   // dernier balayage du spectre HF reçu (canal « spectrum »)
      this.clientId = ""; this.connected = false; this.closed = true;
      this.armed = false; this.hello = null; this.state = null;
      this.pending = new Map(); this.nextId = 1;
      this.hbUntil = 0; this.lastPing = 0; this.lastStats = 0; this.timer = null;
      this._wasActive = false;
      this.sstvTx = new SSTVTX.TxState(); this.sstvTxOffered = false; this.sstvOn = false; this.digitalMode = "";   // émission SSTV (lot SS7)
      this._scanReset();                                                 // scan de fréquences (lot SC5, § 25)
      this.wakeLock = null; this.keepAwake = true; this._wakeLogged = false; this._wakeWarned = false;
      this.memories = [];
      this.pendingHz = null; this.pendingSince = 0; this._nudgeTimer = null;
      this.storage = env.storage || { get() { return null; }, set() {} };
      this.bandMemory = loadBandMemory(this.storage); this._bandSeen = ""; this._bandSince = 0;
      this.losses = loadLosses(this.storage);
      this.device = loadDevice(this.storage, env);
      this.net = null; this.netReports = []; this.netEvents = []; this.netLostAt = 0;   // sonde réseau (fonction « netprobe »)
      this.netOffered = false; this.netHealth = { ok: 0, fail: 0, busy: false, nextAt: 0 };
      this.netConceal = { concealed: 0, total: 0, last: null }; this.netOffline = null;
      this.connectedAt = 0; this.lastMessageAt = 0; this.lastRttMs = null; this.pingFailures = 0; this._helloTimer = null;
      this.autoWindowS = 0; this._credentials = null; this.reconnecting = null; this._reconnectTimer = null; this._token = null;
      this.recentLogs = [];
      this.pageErrors = [];                                            // erreurs JavaScript de la page (pour « Signaler un problème »)
      this._txSilenceAlerted = false;
      const rawLog = ui.log.bind(ui);                                  // le journal de l'écran alimente aussi le rapport de perte de connexion
      ui.log = (text, level) => { this.recentLogs.push({ t: this._epoch(), text: String(text).slice(0, 200) }); if (this.recentLogs.length > 20) this.recentLogs.shift(); rawLog(text, level); };
    }

    _epoch() { return this.env.epoch ? this.env.epoch() : Date.now(); }

    _linkAlert(kind) {                   // l'interface joue le son ; une erreur de son ne doit jamais gêner la liaison
      try { if (this.ui.linkAlert) this.ui.linkAlert(kind); } catch (e) { /* son indisponible */ }
    }

    // ---- connexion

    async connect(opts, auto) {
      if (!auto) this._finishReconnect("cancelled");                 // l'utilisateur reprend la main : plus de reconnexion automatique
      // Allumage du poste à la connexion (décision de l'utilisateur, 2026-11-19) : seulement une connexion DEMANDÉE par
      // l'opérateur, jamais une reconnexion automatique ; décidé au premier « state » (rig.power = off)
      this._powerOnConnect = !auto;
      this.disconnect(true);
      const token = {};
      this._token = token;
      if (!auto) {
        this._credentials = Object.assign({}, opts);                  // gardés EN MÉMOIRE seulement (jamais dans le stockage) pour la reconnexion automatique
        this.autoWindowS = Math.max(0, Math.min(MAX_RECONNECT_WINDOW_S, Math.round(Number(opts.reconnectWindowS)) || 0));
        if (this.ui.reconnecting) this.ui.reconnecting({ active: false, outcome: "none" });
      }
      this.closed = false;
      this.keepAwake = opts.keepAwake !== false;
      this.clientId = opts.clientId;
      this.ui.status(auto ? I18N.t("client.status_reconnecting") : I18N.t("rigparts.connecting"), "busy");
      let iceServers = [];                                              // la station indique ses serveurs STUN (vide : réseau local/VPN)
      this.rigAudio = [];
      try {
        const config = await this.env.getConfig();
        iceServers = (config.ice_servers || []).map((url) => ({ urls: url }));
        this.rigAudio = Array.isArray(config.rig_audio) ? config.rig_audio : [];
      } catch (err) {
        this.ui.log(I18N.t("client.no_stun"), "warn");
      }
      let pc;
      try {
        pc = new this.env.RTCPeerConnection({ iceServers: iceServers });
        this.pc = pc;
        pc.ontrack = (ev) => {
          const stream = ev.streams && ev.streams[0] ? ev.streams[0] : null;
          if (this.sdrTransceiver && ev.transceiver === this.sdrTransceiver) {   // son du SDR : sa propre lecture
            if (this.ui.sdrStream) this.ui.sdrStream(stream, ev.track);
            return;
          }
          this.ui.remoteStream(stream, ev.track);
        };
        let mic = false;
        if (opts.useMic) {
          if (!this.env.isSecureContext || !this.env.getUserMedia) {
            this.ui.log(I18N.t("client.mic_needs_https"), "warn");
          } else {
            try {
              const processing = opts.audioProcessing !== false;
              const audio = Object.assign(opts.micProfile ? micConstraints(opts.micProfile, opts.micCustom)
                : { echoCancellation: processing, noiseSuppression: processing, autoGainControl: false }, { channelCount: 1 });
              if (opts.micDeviceId) audio.deviceId = { exact: opts.micDeviceId };
              const stream = await this.env.getUserMedia({ audio: audio });
              const track = stream.getAudioTracks()[0];
              const label = track.label || I18N.t("client.mic_unnamed");
              if (!opts.ignoreRigWarning && matchesRigDevice(label, this.rigAudio)) {
                track.stop();
                this.ui.log(I18N.t("client.mic_is_rig", { label: label }), "bad");
              } else {
                // Égaliseur et effets (voice.js) : la piste envoyée sort de la chaîne ; en cas d'échec, le micro tel quel
                let sent = track, sentStream = stream;
                if (this.env.voiceChain) {
                  try {
                    const voice = this.env.voiceChain(stream);
                    if (voice && voice.track) { this.voice = voice; sent = voice.track; sentStream = voice.stream || stream; }
                  } catch (err) {
                    this.ui.log(I18N.t("client.eq_unavailable", { error: err && err.message ? err.message : err }), "warn");
                  }
                }
                this.rawMic = track;
                this.micTrack = sent;
                this.micTrack.enabled = false;                         // fermé tant que l'émission n'est pas confirmée (i18n-ok)
                pc.addTrack(this.micTrack, sentStream);
                mic = true;
                this.ui.log(I18N.t("client.mic_used", { label: label }), "");
              }
            } catch (err) {
              this.ui.log(micErrorText(err), "warn");
            }
          }
        }
        if (!mic) pc.addTransceiver("audio", { direction: "recvonly" });
        // Seconde réception audio : le son du SDR (station 0.142.0+, fonction « sdr_audio ») ; sans effet ailleurs
        this.sdrTransceiver = null;
        try { this.sdrTransceiver = pc.addTransceiver("audio", { direction: "recvonly" }); } catch (e) { this.sdrTransceiver = null; }

        const dc = pc.createDataChannel("control");
        this.dc = dc;
        dc.onmessage = (ev) => this._onMessage(ev.data);
        dc.onclose = () => this._onClosed("datachannel_closed");
        try {                                                          // spectre HF : non ordonné, sans renvoi (un balayage perdu est remplacé)
          const sc = pc.createDataChannel("spectrum", { ordered: false, maxRetransmits: 0 });
          sc.binaryType = "arraybuffer";
          sc.onmessage = (ev) => this._onSpectrum(ev.data);
          this.sc = sc;
        } catch (e) { this.sc = null; }                                // navigateur sans cette option : pas de spectre, le reste fonctionne
        pc.onconnectionstatechange = () => {
          if (pc.connectionState === "failed") this._onClosed("connection_failed");
          else if (pc.connectionState === "closed") this._onClosed("connection_closed");
          else if (pc.connectionState === "disconnected") this.ui.log(I18N.t("client.link_unstable"), "warn");
        };
        pc.oniceconnectionstatechange = () => { if (pc.iceConnectionState === "failed") this._onClosed("ice_failed"); };

        await pc.setLocalDescription(await pc.createOffer());
        await this.env.waitIceComplete(pc, 3000);                      // la passerelle attend un SDP complet
        let res;
        try {
          res = await this.env.postOffer({
            client_id: opts.clientId, password: opts.password,
            sdp: pc.localDescription.sdp, type: pc.localDescription.type,
            device: this.device, agent: this.env.agent || "page",
            lang: I18N.lang });                                        // textes de la station dans cette langue (lot T1)
        } catch (netErr) {
          throw Object.assign(new Error(I18N.t("client.err_network")), { code: "network", detail: String(netErr && netErr.message || netErr) });
        }
        if (res.status === 401) throw Object.assign(new Error(I18N.t("client.err_auth")), { code: "auth" });
        const said = res.body && typeof res.body.message === "string" ? res.body.message.slice(0, 600) : "";   // refus d'accès (visiteurs), mise en sécurité détaillée (étape 648)
        if (res.status === 403) throw Object.assign(new Error(said || I18N.t("client.err_refused")), { code: "refused", detail: said });
        if (res.status === 503) throw Object.assign(new Error(said || I18N.t("client.err_busy")), { code: "busy", detail: said });
        if (res.status !== 200) throw Object.assign(new Error(I18N.t("client.err_http", { status: res.status })), { code: "http", detail: "HTTP " + res.status });
        if (this._token !== token) throw Object.assign(new Error(I18N.t("client.err_cancelled")), { code: "cancelled" });
        await pc.setRemoteDescription(res.body);
        this._helloTimer = this.env.setTimeout(() => {                  // la liaison WebRTC doit s'ouvrir : sinon l'UDP est bloqué (i18n-ok)
          this._helloTimer = null;
          if (!this.connected && !this.closed) this._failAttempt("no_hello");
        }, auto ? RECONNECT_HELLO_MS : HELLO_TIMEOUT_MS);
      } catch (err) {
        if (this._token !== token) throw err;                           // une autre connexion ou une déconnexion a pris le relais
        if (this.reconnecting) { this.disconnect(true); throw err; }    // l'échec est traité par la boucle de reconnexion
        const entry = this._buildEntry(err.code || "client_error", Object.assign({}, err.detail ? { detail: err.detail } : (err.code ? {} : { detail: String(err && err.message || err) })));
        this.disconnect(true);
        this._credentials = null;
        this.ui.status(I18N.t("client.status_error"), "bad");
        this._recordLoss(entry);
        throw err;
      }
    }

    disconnect(silent) {
      this._token = null;
      if (this.timer !== null) { this.env.clearInterval(this.timer); this.timer = null; }
      if (this._helloTimer !== null) { this.env.clearTimeout(this._helloTimer); this._helloTimer = null; }
      if (this._nudgeTimer !== null) { this.env.clearTimeout(this._nudgeTimer); this._nudgeTimer = null; }
      this.pendingHz = null;
      if (this.net) { this.net = null; this.netLostAt = this._epoch(); }   // les résumés restent : remis à la reconnexion
      for (const entry of this.pending.values()) { entry.reject(new Error(I18N.t("client.err_disconnected"))); }
      this.pending.clear();
      this._releaseWakeLock();
      if (this.micTrack) { try { this.micTrack.enabled = false; this.micTrack.stop(); } catch (e) { /* déjà arrêtée */ } this.micTrack = null; }
      if (this.voice) { try { this.voice.close(); } catch (e) { /* déjà fermée */ } this.voice = null; }
      if (this.rawMic) { try { this.rawMic.stop(); } catch (e) { /* déjà arrêtée */ } this.rawMic = null; }
      if (this.dc) { this.dc.onclose = null; try { this.dc.close(); } catch (e) { /* déjà fermé */ } this.dc = null; }
      if (this.sc) { this.sc.onmessage = null; try { this.sc.close(); } catch (e) { /* déjà fermé */ } this.sc = null; }
      this.spectrumFrame = null; this._spectrumSeq = -1; this._spectrumWatch = false;   // la station oublie l'abonnement avec la connexion
      if (this.pc) { this.pc.onconnectionstatechange = null; this.pc.oniceconnectionstatechange = null; try { this.pc.close(); } catch (e) { /* déjà fermée */ } this.pc = null; }
      const wasConnected = this.connected;
      this.connected = false; this.closed = true; this.armed = false; this._wasActive = false; this._txSilenceAlerted = false;
      this.ft8Arming = false;
      this.digitalCal = null; this.digitalCheckResult = null; this.modLevelSetResult = null; this.digitalCalState = null;
      this.sstvTx.left(); this.sstvOn = false;                          // la station oublie le mode SSTV et l'image avec la connexion
      this._scanReset(); this._scanRender();                            // scan : bandeau effacé, état relu à la connexion
      this.state = null; this.hello = null; this.memories = []; this._spectrumKey = undefined;
      this.ui.connected(false); this.ui.armed(false); this.ui.memories([]);
      if (!silent) {                                                    // déconnexion voulue : jamais de reconnexion automatique, mot de passe oublié
        if (this.reconnecting) this._finishReconnect("cancelled");
        this._credentials = null;
        this.ui.status(I18N.t("rigparts.disconnected"), ""); if (wasConnected) this.ui.log(I18N.t("rigsession.disconnected"), "");
      }
    }

    _buildEntry(code, extra) {
      /* Rapport de la perte : raison, contexte (réseau, page, temps de réponse, PTT) et dernières lignes du journal. */
      const reasons = lossReasons();
      const reason = reasons[code] || reasons.client_error;
      const now = this.env.now();
      const p = this._ptt();
      const dcState = this.dc ? this.dc.readyState : null;
      const wasConnected = this.connected;
      return {
        t: this._epoch(), kind: wasConnected ? "lost" : "failed", code: code in reasons ? code : "client_error",
        title: reason.title, explain: reason.explain, hint: reason.hint,
        details: Object.assign({
          sessionS: wasConnected && this.connectedAt ? Math.round((now - this.connectedAt) / 1000) : null,
          lastMsgAgoS: this.lastMessageAt ? Math.round((now - this.lastMessageAt) / 1000) : null,
          lastRttMs: this.lastRttMs, pingFailures: this.pingFailures,
          ptt: p ? p.state : null, txMine: this._mineActive(),
          online: this.env.isOnline ? this.env.isOnline() : null, visible: this.env.isVisible ? this.env.isVisible() : null,
          connectionState: this.pc ? this.pc.connectionState || null : null, iceState: this.pc ? this.pc.iceConnectionState || null : null, dcState: dcState,
        }, extra || {}),
        logs: this.recentLogs.slice(-8),
      };
    }

    _saveLosses() {
      try { this.storage.set("trx.losses", JSON.stringify(this.losses)); } catch (e) { /* stockage plein ou indisponible : l'historique reste en mémoire */ }
    }

    _recordLoss(entry) {
      this.losses = [entry].concat(this.losses).slice(0, MAX_LOSSES);
      this._saveLosses();
      if (this.ui.lossRecorded) this.ui.lossRecorded(entry);
      if (this.ui.losses) this.ui.losses(this.losses);
    }

    _failAttempt(code) {
      const entry = this._buildEntry(code);
      this.disconnect(true);
      if (this.reconnecting) { this._attemptEnded(code); return; }
      this._credentials = null;
      this.ui.status(I18N.t("client.status_error"), "bad");
      this.ui.log(entry.title + " : " + entry.explain, "bad");
      this._recordLoss(entry);
    }

    _onClosed(code) {
      if (this.closed) return;
      const wasConnected = this.connected;
      if (this.reconnecting && !wasConnected) { this.disconnect(true); this._attemptEnded(code); return; }   // un essai de reconnexion qui échoue
      const entry = this._buildEntry(code);
      this.disconnect(true);
      if (wasConnected && this._credentials && this.autoWindowS > 0) {                        // micro-coupure : on retente sans redemander le mot de passe
        this.ui.log(I18N.t("rigsession.lost_reconnect", { cause: entry.title, seconds: this.autoWindowS }), "bad");
        this._recordLoss(entry);
        this._startReconnect(entry);
        return;
      }
      this._credentials = null;
      this.ui.status(I18N.t("rigparts.disconnected"), "bad");
      this.ui.log(wasConnected ? I18N.t("rigsession.lost", { cause: entry.title }) : I18N.t("client.connect_impossible", { cause: entry.title }), wasConnected ? "bad" : "warn",
                  helpLink("connexion.web"));
      this._recordLoss(entry);
      if (wasConnected) this._linkAlert("failed");                   // sans reconnexion automatique : la liaison est perdue pour de bon
    }

    // ---- reconnexion automatique (micro-coupures du réseau mobile) : mêmes identifiants, gardés en mémoire seulement

    _startReconnect(entry) {
      const now = this.env.now();
      this.reconnecting = { entry: entry, startedAt: now, deadline: now + this.autoWindowS * 1000, attempts: 0,
                            nextAt: now + RECONNECT_FIRST_DELAY_MS, busy: false, lastTitle: entry.title, alertAt: now };
      this.ui.status(I18N.t("client.status_reconnecting"), "busy");
      this._linkAlert("lost");
      this._reconnectUi();
      this._reconnectTimer = this.env.setInterval(() => this._reconnectTick(), RECONNECT_TICK_MS);
    }

    _reconnectUi() {
      const r = this.reconnecting;
      if (r && this.ui.reconnecting) {
        this.ui.reconnecting({ active: true, remainingS: Math.max(0, Math.ceil((r.deadline - this.env.now()) / 1000)),
                               attempt: r.attempts, windowS: this.autoWindowS, lastError: r.attempts ? r.lastTitle : "" });
      }
    }

    _reconnectTick() {
      const r = this.reconnecting;
      if (!r) return;
      const now = this.env.now();
      if (now >= r.deadline) { this._giveUp("timeout"); return; }
      this._netOfflineTick(now);
      if (now - r.alertAt >= LINK_ALERT_REPEAT_MS) { r.alertAt = now; this._linkAlert("lost"); }   // rappel : la liaison n'est toujours pas revenue
      this._reconnectUi();
      if (r.busy || now < r.nextAt) return;
      if (this.env.isOnline && this.env.isOnline() === false) return;                 // pas de réseau : inutile d'essayer, on attend son retour
      this._attempt();
    }

    async _attempt() {
      const r = this.reconnecting;
      r.busy = true; r.attempts += 1;
      this._reconnectUi();
      try { await this.connect(this._credentials, true); }
      catch (err) { if (this.reconnecting === r && err.code !== "cancelled") this._attemptEnded(err.code || "client_error"); }
    }

    _attemptEnded(code) {
      const r = this.reconnecting;
      if (!r) return;
      r.busy = false;
      const reasons = lossReasons();
      r.lastTitle = (reasons[code] || reasons.client_error).title;
      if (code === "auth" || code === "refused") { this._giveUp(code); return; }                           // identifiants refusés : on n'insiste jamais (la station bloque après 5 essais)
      r.nextAt = this.env.now() + RECONNECT_RETRY_MS * Math.min(r.attempts, 3);
      this._reconnectUi();
    }

    _reconnected() {
      const r = this.reconnecting;
      const seconds = Math.round((this.env.now() - r.startedAt) / 1000), attempts = r.attempts;
      this._finishReconnect("ok");
      this.ui.log(I18N.plural("client.reconnected", attempts, { seconds: seconds }), "");
      this._linkAlert("restored");                                     // la station est en RÉCEPTION : rien ne reprend tout seul
    }

    _giveUp(outcome) {
      const r = this.reconnecting;
      if (!r) return;
      this.disconnect(true);                                                          // coupe aussi un essai en cours
      this._credentials = null;
      this._finishReconnect(outcome);
      const why = { timeout: () => I18N.t("rigsession.giveup_timeout", { seconds: this.autoWindowS }),
                    auth: () => I18N.t("rigsession.giveup_auth"),
                    refused: () => I18N.t("client.giveup_refused_why") }[outcome];
      const text = why ? I18N.t("rigsession.giveup", { why: why() }) : "";
      if (text) { this.ui.status(I18N.t("rigparts.disconnected"), "bad"); this.ui.log(text, "bad"); this._linkAlert("failed"); } else this.ui.status(I18N.t("rigparts.disconnected"), "");
    }

    _finishReconnect(outcome) {
      if (this._reconnectTimer !== null) { this.env.clearInterval(this._reconnectTimer); this._reconnectTimer = null; }
      const r = this.reconnecting;
      if (!r) return;
      this.reconnecting = null;
      const seconds = Math.round((this.env.now() - r.startedAt) / 1000);
      r.entry.details.reconnect = { outcome: outcome, attempts: r.attempts, seconds: seconds };
      this._saveLosses();
      if (this.ui.reconnecting) this.ui.reconnecting({ active: false, outcome: outcome, seconds: seconds, attempts: r.attempts });
      if (this.ui.losses) this.ui.losses(this.losses);
    }

    cancelReconnect() {
      if (this.reconnecting) this._giveUp("cancelled");
    }

    onNetworkOnline() {                                                               // le réseau revient : on retente tout de suite
      if (this.reconnecting && !this.reconnecting.busy) this.reconnecting.nextAt = this.env.now();
    }

    clearLosses() {
      this.losses = [];
      try { this.storage.set("trx.losses", "[]"); } catch (e) { /* ignoré */ }
      if (this.ui.losses) this.ui.losses(this.losses);
    }

    // ---- messages

    isListener() { return !!this.hello && this.hello.role === "listener"; }

    _sendRaw(obj) {
      if (this.isListener() && !LISTENER_COMMANDS.includes(obj.cmd)) return;        // visiteur : rien d'autre ne part
      if (this.dc && this.dc.readyState === "open") this.dc.send(JSON.stringify(obj));
    }

    send(cmd, params, timeoutMs) {
      return new Promise((resolve, reject) => {
        if (!this.dc || this.dc.readyState !== "open") { reject(new Error(I18N.t("client.err_not_connected"))); return; }
        if (this.isListener() && !LISTENER_COMMANDS.includes(cmd)) {                  // visiteur : aucune requête vers la station
          resolve({ type: "result", ok: false, reason: "forbidden", detail: I18N.t("client.listener_account") });
          return;
        }
        const id = this.nextId++;
        const timeout = this.env.setTimeout(() => { this.pending.delete(id); reject(new Error(I18N.t("client.no_reply"))); }, timeoutMs || COMMAND_TIMEOUT_MS);
        this.pending.set(id, { resolve: (m) => { this.env.clearTimeout(timeout); resolve(m); },
                               reject: (e) => { this.env.clearTimeout(timeout); reject(e); } });
        this._sendRaw(Object.assign({ cmd: cmd, id: id }, params || {}));
      });
    }

    _onMessage(raw) {
      let msg;
      try { msg = JSON.parse(raw); } catch (e) { return; }
      this.lastMessageAt = this.env.now();
      if (this._txSilenceAlerted) {                                     // la station répond de nouveau (silence bref pendant l'émission)
        this._txSilenceAlerted = false;
        this.ui.log(I18N.t("rigsession.station_back"), "");
        this._linkAlert("restored");
      }
      if (msg.type === "hello") {
        if (this._helloTimer !== null) { this.env.clearTimeout(this._helloTimer); this._helloTimer = null; }
        this.hello = msg;
        this._setServiceNotice(msg.service_notice);                  // message du service d'accès par Internet
        // identifiant du compte tel que la station le connaît (tapé sans tenir compte des majuscules, station 0.247.0+) :
        // c'est lui que porte `ptt.owner`
        if (typeof msg.client_id === "string" && msg.client_id) this.clientId = msg.client_id;
        this.connected = true;
        this.connectedAt = this.env.now(); this.pingFailures = 0; this.lastRttMs = null;
        if (this.timer !== null) this.env.clearInterval(this.timer);                // un second « hello » ne doit pas doubler la minuterie
        this.timer = this.env.setInterval(() => this._tick(), HEARTBEAT_TICK_MS);
        this.ui.status(I18N.t("rigparts.connected"), "ok");
        this.ui.connected(true);
        const caps = msg.capabilities;
        this.ui.modes(caps && Array.isArray(caps.modes) ? caps.modes : []);
        this.memories = sortMemories(msg.memories);
        this.ui.memories(this.memories);
        this.beeps = msg.beeps && typeof msg.beeps === "object" ? msg.beeps : null;     // null : station sans bips de fin
        if (this.ui.beeps) this.ui.beeps(this.beeps);
        this.selcall = msg.selcall && typeof msg.selcall === "object" ? msg.selcall : null;   // null : station sans SELCALL
        if (this.ui.selcall) this.ui.selcall(this.selcall, false);
        this.breizhEvents = [];                                          // journal de Breizh : relu sur la station à l'ouverture
        this._netStart(msg);
        this._friendsStart(msg);
        this._journalStart(msg);
        this._scanStart(msg);
        this.express = null;                                             // installation express : message « express » à suivre
        if (this.ui.express) this.ui.express(null);
        this.cattraceOffered = !!(Array.isArray(msg.features) && msg.features.includes("cattrace") && msg.role !== "listener");
        if (this.ui.cattrace) this.ui.cattrace("reset");                 // traceur CAT : administrateurs (lot T2)
        this.sstvOffered = !!(Array.isArray(msg.features) && msg.features.includes("sstv") && msg.role !== "listener");
        this.sstvTxOffered = this.sstvOffered && msg.features.includes("sstv_tx");   // émission SSTV (lot SS7, § 30.1)
        this.sstvOn = false;
        this.sstvTx.reset(this.sstvTxOffered);
        this._sstvTxRender("reset");
        if (this.ui.sstv) this.ui.sstv("reset");                         // réception SSTV : opérateurs (lot SS1b)
        // Mode FT8 (lot W5a) : bouton des OPÉRATEURS ; liste et état pour tous (visiteurs : lecture seule)
        this.ft8Offered = !!(Array.isArray(msg.features) && msg.features.includes("ft8") && msg.role !== "listener"
                             && msg.ft8 && typeof msg.ft8 === "object");
        this.ft8Hello = this.ft8Offered ? msg.ft8 : null;
        // Émission FT8 (lot W5b, § 33) : fonction `ft8_tx` et `hello.ft8.tx` ; QSO enchaîné : fonction `ft8_qso`
        this.ft8TxOffered = this.ft8Offered && msg.features.includes("ft8_tx") && msg.ft8.tx === true;
        this.ft8QsoOffered = this.ft8TxOffered && msg.features.includes("ft8_qso");
        this.ft8Arming = false;
        if (this.ui.ft8) { try { this.ui.ft8("reset"); } catch (e) { /* affichage seulement */ } }
        // Étalonnage de l'émission numérique (lot N4a, § 32) : opérateurs ; contrôle et niveau du poste si annoncés
        const op = Array.isArray(msg.features) && msg.role !== "listener";
        const dig = msg.digital && typeof msg.digital === "object" ? msg.digital : {};
        this.digitalMode = digitalModeOf(msg);
        this.digitalCalOffered = op && msg.features.includes("digital_calibrate");
        this.digitalCheckOffered = op && msg.features.includes("digital_check");
        this.modLevelOffered = op && msg.features.includes("digital_mod_level");
        this.digitalCalState = this.digitalCalOffered ? DCAL.calState(dig.calibration) : null;
        this.digitalModLevel = this.digitalCalOffered && dig.mod_level && typeof dig.mod_level === "object" ? dig.mod_level : null;
        this.digitalCal = null; this.digitalCheckResult = null; this.modLevelSetResult = null;
        this._digitalRender();
        this._monitoringStart(msg);
        this.diffusionOffered = !!(Array.isArray(msg.features) && msg.features.includes("diffusion")
                                   && msg.role !== "listener");
        this.diffusionSdrOffered = this.diffusionOffered && msg.features.includes("diffusion_sdr");   // lot AN1b
        this.powerOffered = !!(Array.isArray(msg.features) && msg.features.includes("power") && msg.role !== "listener");
        this.rigSettingsOffered = !!(Array.isArray(msg.features) && msg.features.includes("rig_settings") && msg.role !== "listener");
        this.rigSettings = null;
        this._rigSettingsAsked = false;                                 // fenêtre des réglages du poste : une fois par connexion
        this._sdrStart(msg);
        this.ui.log(I18N.t("client.connected_protocol", { protocol: msg.protocol }), "");
        this._acquireWakeLock();
        if (this.reconnecting) this._reconnected();
      } else if (msg.type === "memories") {
        this.memories = sortMemories(msg.items);
        this.ui.memories(this.memories);
      } else if (msg.type === "state") {
        this.state = msg;
        this._afterState();
      } else if (msg.type === "result") {
        const entry = this.pending.get(msg.id);
        if (entry) { this.pending.delete(msg.id); entry.resolve(msg); }
      } else if (msg.type === "error") {
        this.ui.log(msg.detail ? I18N.t("rigsession.station_error_detail", { code: msg.code, detail: msg.detail })
          : I18N.t("rigsession.station_error", { code: msg.code }), "warn");
      } else if (msg.type === "bye") {                                  // la station ferme la connexion : pas de reconnexion automatique
        this._credentials = null;
        this.ui.log(I18N.t("rigsession.closed_by_station", { reason: String(msg.message || msg.reason || "").slice(0, 200) }), "bad");
      } else if (msg.type === "module") {
        this._onModule(msg);
      } else if (msg.type === "beeps") {                                // réglé depuis un autre appareil
        if (msg.settings && typeof msg.settings === "object") { this.beeps = msg.settings; if (this.ui.beeps) this.ui.beeps(this.beeps); }
      } else if (msg.type === "selcall") {                              // armé ailleurs, ou appel reçu
        if (msg.status && typeof msg.status === "object") this._setSelcall(msg.status);
      } else if (msg.type === "rig_notice") {                           // VOX du poste coupé à la connexion, ou illisible
        const level = (msg.event === "vox_still_on" || msg.event === "vox_unknown") ? "bad" : "warn";
        const text = String(msg.detail || msg.event || "").slice(0, 300) + (msg.ort ? " [" + String(msg.ort).slice(0, 12) + "]" : "");
        this.ui.log(text, level);
        if (this.ui.rigNotice) this.ui.rigNotice(String(msg.event || ""), text, level);   // bandeau (et bip pour le TOS)
      } else if (msg.type === "service_notice") {                       // message du service changé (étape 669)
        this._setServiceNotice(msg.text);
      } else if (msg.type === "express") {                              // installation express : première émission, liste de fin
        this.express = msg.finished ? null : msg;
        if (this.ui.express) { try { this.ui.express(this.express); } catch (e) { /* un affichage fautif ne touche pas la liaison */ } }
      } else if (msg.type === "ft8_decodes") {                          // messages FT8 décodés par la station (lot W5a)
        if (this.ui.ft8) { try { this.ui.ft8("decodes", msg); } catch (e) { /* un affichage fautif ne touche pas la liaison */ } }
      } else if (msg.type === "digital_calibration") {                  // étalonnage lancé par cette page (lot N4a)
        if (this.digitalCalOffered) {
          const prog = DCAL.progress(msg);
          this.digitalCal = prog;
          if (prog.calibration) this.digitalCalState = prog.calibration;
          if (DCAL.finished(prog)) this.hbUntil = 0;
          if (prog.state === "done") this.digitalCheckResult = null;   // nouvel étalonnage : ancien contrôle caduc
          if (DCAL.finished(prog) && prog.state !== "done") this.ui.log(DCAL.stateText(prog, (c, d) => this.refusalText(c, d)), "warn");
          this._digitalRender();
        }
      } else if (FT8_TX_MESSAGES.includes(msg.type)) {                  // émission FT8 de cette page (lot W5b, § 33)
        if (msg.type === "ft8_tx_state" && msg.armed === false) { this.ft8Arming = false; this.hbUntil = 0; }
        if (this.ui.ft8) { try { this.ui.ft8("tx", msg); } catch (e) { /* un affichage fautif ne touche pas la liaison */ } }
      } else if (msg.type === "scan") {                                 // scan de fréquences : bandeau pour tous (lot SC5, § 25)
        this._onScan(msg);
      } else if (msg.type === "sstv_tx") {                              // émission SSTV de cette page (lot SS7, § 30.1)
        this._onSstvTx(msg);
      } else if (msg.type === "sstv_rx") {                              // réception SSTV : début, lignes, fin d'une image
        if (this.ui.sstv) { try { this.ui.sstv("rx", msg); } catch (e) { /* un affichage fautif ne touche pas la liaison */ } }
      } else if (msg.type === "rig_settings") {                         // réglages de menu du poste (opérateurs)
        this._onRigSettings(msg);
      } else if (msg.type === "breizh_event") {                         // liaison avec Breizh Audio Box (opérateurs)
        this._onBreizhEvent(msg);
      } else if (msg.type === "freedv_event") {                         // FreeDV : indicatif, fin de séquence, abandon
        this._onFreedvEvent(msg);
      } else if (msg.type === "net_ping") {                             // sonde réseau : écho immédiat, sans file d'attente
        if (Number.isInteger(msg.seq) && Number.isInteger(msg.t)) this._sendRaw({ cmd: "net_pong", seq: msg.seq, t: msg.t, tr: Math.round(this.env.now()) });
      } else if (msg.type === "net_pong") {
        this._netPong(msg);
      } else if (msg.type === "net_event") {                            // coupure diagnostiquée, profil VPN partagé (opérateurs)
        this.netEvents = this.netEvents.concat([msg]).slice(-NET_EVENTS_MAX);
        if (this.ui.netEvent) { try { this.ui.netEvent(msg); } catch (e) { /* un affichage fautif ne touche pas la liaison */ } }
      } else if (msg.type === "power_progress") {                       // étapes de MON allumage du poste
        this._powerProgress(msg);
      } else if (msg.type === "swr") {                                  // progression de MA mesure de TOS
        this.swr = msg;
        if (this.ui.swr) { try { this.ui.swr(msg); } catch (e) { /* un affichage fautif ne touche pas la liaison */ } }
      }
    }

    _onModule(msg) {
      /* Message d'un module complémentaire (cluster DX...) : jamais d'effet sur le poste ; une erreur reste ici. */
      const data = msg.data && typeof msg.data === "object" ? msg.data : {};
      const name = typeof msg.module === "string" ? msg.module.slice(0, 32) : "module";
      try {
        if (data.kind === "spots") {
          if (this.ui.spots) this.ui.spots(data);
          return;
        }
        if (data.kind === "recent") {                                  // 30 derniers spots toutes bandes (« Tout afficher »)
          this.recentSpots = data;
          if (this.ui.recentSpots) this.ui.recentSpots(data);
          return;
        }
        if (data.kind === "freedv_activity") {                         // activité FreeDV par fréquence (toutes les 10 s)
          this.freedvActivity = data;
          if (this.ui.freedvActivity) this.ui.freedvActivity(data);
          return;
        }
        if (data.kind === "sdr_spots") {                                // spots du Cluster DX dans la fenêtre du SDR
          if (this.ui.sdrSpots) this.ui.sdrSpots(data);
          return;
        }
        if (data.kind === "sdr_line") {                                 // ligne du waterfall du SDR (rubrique ouverte)
          if (this.ui.sdrLine) this.ui.sdrLine(data);
          return;
        }
        if (data.kind === "sdr_state") {                                // état du module SDR (opérateurs)
          this.sdrState = data;
          if (this.ui.sdrState) this.ui.sdrState(data);
          return;
        }
        if (data.kind === "journal" && name === "journal") {           // journal de trafic : brouillons d'une activité
          this._journalDrafts(data);
          return;
        }
        if (data.kind === "lookup" && name === "journal") {            // journal de trafic : recherche dans les annuaires finie
          if (this.journalOffered && this.ui.journal) this.ui.journal("lookup", data.card);
          return;
        }
        if (data.kind === "friends_changed") {                         // présence de groupe : la vue a changé, on la relit
          if (this.friendsOffered) this.friendsRefresh().catch(() => {});
          return;
        }
        if (data.kind === "cluster_status") {                          // état des flux : affiché, jamais au journal (toutes les 15 s)
          this.clusterStatus = { data: data, at: this.env.now() };
          if (this.ui.clusterStatus) this.ui.clusterStatus(data);
          if (name === "cluster" && typeof data.health === "string" && this.ui.clusterHealth) this.ui.clusterHealth(data.health);
          return;
        }
        if (name === "cluster" && typeof data.health === "string" && this.ui.clusterHealth) this.ui.clusterHealth(data.health);
        if (typeof data.text === "string" && data.text) this.ui.log("[" + name + "] " + data.text.slice(0, 200), "");
      } catch (e) { /* affichage seulement */ }
    }

    // ---- scan de fréquences (lot SC5, docs/protocole.md § 25) : piloté par la STATION, réception seule ; mêmes règles
    // que l'application (RigSession.scanStart et suivantes). Les visiteurs voient le bandeau, sans aucune commande.

    _scanReset() {
      this.scanOffered = false; this.scanFeats = { spectrum: false, zone: false, exclude: false, template: false };
      this.scanMsg = null; this.scanNotice = ""; this.scanSilence = true;
      this.scanZones = []; this.scanExcludes = []; this.scanTemplates = [];
      this.scanHeard = []; this.scanHeardSince = null;
    }

    _scanStart(msg) {
      this._scanReset();
      const f = Array.isArray(msg.features) ? msg.features : [];
      this.scanOffered = f.includes("scan") && msg.role !== "listener";
      const on = (name) => this.scanOffered && f.includes(name);
      this.scanFeats = { spectrum: on("scan_spectrum"), zone: on("scan_zone"), exclude: on("scan_exclude"), template: on("scan_template") };
      const list = (v) => (Array.isArray(v) ? v.filter((x) => x && typeof x === "object") : []);
      if (this.scanOffered) {
        this.scanZones = list(msg.scan_zones); this.scanExcludes = list(msg.scan_excludes); this.scanTemplates = this._scanSorted(msg.scan_templates);
      }
      this._scanRender("reset");
    }

    _scanSorted(v) {
      return (Array.isArray(v) ? v.filter((t) => t && typeof t.name === "string") : [])
        .sort((a, b) => a.name.toLowerCase().localeCompare(b.name.toLowerCase()));
    }

    _onScan(msg) {
      this.scanMsg = msg;
      if (Array.isArray(msg.excludes)) this.scanExcludes = msg.excludes.filter((x) => x && typeof x === "object");
      if (Array.isArray(msg.templates)) this.scanTemplates = this._scanSorted(msg.templates);
      if (msg.active && msg.phase === "preparing") { this.scanHeard = []; this.scanHeardSince = null; }   // nouveau scan
      if (Array.isArray(msg.heard) && msg.heard.length) {              // liste gardée après l'arrêt ou un QSY
        this.scanHeard = msg.heard.filter((h) => h && Number.isFinite(h.hz));
        if (this.scanHeardSince === null) this.scanHeardSince = this.env.now();
      }
      this._scanRender("scan");
    }

    _scanRender(kind) {
      if (this.ui.scan) { try { this.ui.scan(kind || ""); } catch (e) { /* un affichage fautif ne touche pas la liaison */ } }
    }

    scanFeatures() { return this.scanFeats; }

    // Son de réception coupé pendant la recherche du scan (« Silence pendant la recherche » : choix de cette page au
    // lancement, vrai sinon), visiteurs compris, comme l'application (RigService.applyMute).
    scanMuted() {
      if (!SCAN || !this.connected) return false;
      const v = SCAN.view(this.scanMsg, this.clientId, this.scanSilence, (c) => this.refusalText(c, ""));
      return !!(v && v.active && v.mute);
    }

    async scanStart(params, silence) {
      if (!this.connected || !this.scanOffered || this.isListener()) return { ok: false, reason: "scan_unavailable" };
      this.scanSilence = silence !== false;
      this.scanNotice = "";
      return this._scanAsk("scan_start", params);
    }

    async _scanAsk(cmd, params) {
      let res;
      try { res = await this.send(cmd, params || {}); } catch (e) { res = { ok: false, reason: "no_reply", detail: e.message }; }
      if (cmd === "scan_start" || cmd === "scan_return") {
        this.scanNotice = res.ok ? "" : I18N.t("scan.refused", { detail: this.refusalText(res.reason, res.detail) });
        if (!res.ok) this.ui.log(this.scanNotice, "warn");
      } else if (!res.ok) {
        this.ui.log(this.refusalText(res.reason, res.detail), "warn");
      }
      if (res.ok && Array.isArray(res.excludes)) this.scanExcludes = res.excludes.filter((x) => x && typeof x === "object");
      if (res.ok && Array.isArray(res.templates)) this.scanTemplates = this._scanSorted(res.templates);
      this._scanRender("result");
      return res;
    }

    scanStop() { return this.connected && this.scanOffered ? this._scanAsk("scan_stop") : Promise.resolve({ ok: false }); }
    scanSkip() { return this.connected && this.scanOffered ? this._scanAsk("scan_skip") : Promise.resolve({ ok: false }); }
    scanReturn() { return this.connected && this.scanOffered ? this._scanAsk("scan_return") : Promise.resolve({ ok: false }); }

    /* Ne plus présenter cette station (liste de la station) ; pendant sa présentation, passer aussi à la suivante. */
    async scanExclude(hz, mode, skip) {
      if (!this.connected || this.isListener() || !this.scanFeats.exclude || !Number.isFinite(hz) || !mode) return { ok: false };
      const res = await this._scanAsk("scan_exclude_add", { hz: Math.round(hz), mode: mode });
      if (res.ok && skip) return this._scanAsk("scan_skip");
      return res;
    }

    scanUnexclude(hz, mode) {
      if (!this.connected || this.isListener() || !this.scanFeats.exclude) return Promise.resolve({ ok: false });
      return this._scanAsk("scan_exclude_remove", { hz: Math.round(hz), mode: mode });
    }

    scanTemplateSave(template, replace) {
      if (!this.connected || this.isListener() || !this.scanFeats.template || !template || !String(template.name || "").trim())
        return Promise.resolve({ ok: false });
      return this._scanAsk("scan_template_save", Object.assign({}, template, { replace: !!replace }));
    }

    scanTemplateDelete(name) {
      if (!this.connected || this.isListener() || !this.scanFeats.template) return Promise.resolve({ ok: false });
      return this._scanAsk("scan_template_delete", { name: String(name || "") });
    }

    async qsy(hz, mode) {
      /* Se caler sur un spot : le mode d'abord (s'il est connu et utilisable), puis la fréquence. Refusé pendant
         l'émission ici ET par la station (changement de fréquence refusé hors réception confirmée). */
      if (!this.connected) return { ok: false, reason: "not_connected" };
      if (this._ptt() && this._ptt().state !== "RX") { this.ui.log(reasonText("tx_active"), "warn"); return { ok: false, reason: "tx_active" }; }
      if (!Number.isFinite(hz) || hz <= 0) return { ok: false, reason: "invalid_params" };
      const rig = this.state && this.state.rig ? this.state.rig : {};
      if (mode && rig.mode !== mode) {
        const done = await this.setMode(mode, 0);
        if (!done.ok) return done;
      }
      this.pendingHz = null;
      return this.setFrequency(Math.round(hz));
    }

    async freedvQsy(hz) {
      /* Clic sur une fréquence de la liste « Activité FreeDV » : QSY immédiat (opérateurs ; refusé en émission). */
      const rig = this.state && this.state.rig ? this.state.rig : {};
      return this.qsy(hz, freedvQsyMode(rig.mode));
    }

    async setBeeps(changes) {
      /* Roger bip, bip de liaison perdue : réglages de la STATION (elle seule émet les bips). */
      const res = await this.send("beeps_set", changes);
      if (res.ok && res.settings) { this.beeps = res.settings; if (this.ui.beeps) this.ui.beeps(this.beeps); }
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    // ---- SELCALL : squelch numérique de la station (n'agit que sur le son reçu, jamais sur l'émission)

    _onFreedvEvent(msg) {
      /* Indicatif décodé et abandon après panne : journal de la page ; la séquence notée s'affiche par state.freedv. */
      if (msg.kind === "callsign" && typeof msg.callsign === "string") {
        this.ui.log(Number.isFinite(msg.snr_db) ? I18N.t("rigsession.freedv_callsign_snr", { callsign: msg.callsign.slice(0, 12), snr: msg.snr_db })
          : I18N.t("rigsession.freedv_callsign", { callsign: msg.callsign.slice(0, 12) }), "");
      } else if (msg.kind === "fault") {
        this.ui.log(I18N.t("rigsession.freedv_fault", { cause: String(msg.cause || I18N.t("rigsession.freedv_fault_default")).slice(0, 200) }), "warn");
      }
      if (this.ui.freedvEvent) { try { this.ui.freedvEvent(msg); } catch (e) { /* affichage seulement */ } }
    }

    _onBreizhEvent(msg) {
      /* Journal de la liaison ; un repli pendant MON émission = alerte (bip court de la page, jamais de la station). */
      if (typeof msg.event !== "string" || typeof msg.detail !== "string") return;
      const entry = { t: typeof msg.t === "string" ? msg.t : "", event: msg.event, detail: msg.detail.slice(0, 300) };
      this.breizhEvents = (this.breizhEvents || []).concat([entry]).slice(-BREIZH_EVENTS_MAX);
      const alarm = entry.event === "fallback" && this._mineActive();
      const level = ["fallback", "lost", "refused"].includes(entry.event) ? (alarm ? "bad" : "warn") : "";
      this.ui.log(I18N.t("rigsession.breizh_event", { detail: entry.detail }), level);
      if (this.ui.breizhEvent) { try { this.ui.breizhEvent(entry, alarm); } catch (e) { /* affichage seulement */ } }
    }

    breizhEffectsOff() {
      /* Vrai si la voix part par Breizh : la page coupe égaliseur, chorus et réverbération (limiteur gardé). */
      const v = this.isListener() ? null : breizhView(this.state && this.state.breizh);
      return !!(v && v.effectsOff);
    }

    _setServiceNotice(raw) {
      this.serviceNotice = serviceNoticeText(raw);
      if (this.ui.serviceNotice) { try { this.ui.serviceNotice(this.serviceNotice); } catch (e) { /* affichage seul */ } }
    }

    _setSelcall(status) {
      const before = this.selcall;
      this.selcall = status;
      const call = !!before && before.state === "standby" && status.state === "open";      // appel reçu : bip discret
      if (call && status.last_call) {
        const c = status.last_call;
        this.ui.log(I18N.t("rigsession.selcall_call_detail", { code: c.code, offset: (c.delta_hz > 0 ? "+" : "") + c.delta_hz, snr: c.snr_db }), "");
      }
      if (this.ui.selcall) this.ui.selcall(status, call);
    }

    async _selcallCommand(cmd, params) {
      const res = await this.send(cmd, params || {});
      if (res.ok && res.status) this._setSelcall(res.status);
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    selcallActivate(code) { return this._selcallCommand("selcall_activate", { code: String(code) }); }
    selcallRearm() { return this._selcallCommand("selcall_rearm"); }
    selcallDeactivate() { return this._selcallCommand("selcall_deactivate"); }
    selcallOptions(options) { return this._selcallCommand("selcall_options", options); }

    adaptSpotMode(mode) {
      /* Mode d'un spot adapté à ce poste (USB -> USB-D si l'émission l'exige) ; null si le poste ne l'a pas. */
      return adaptMode(mode, this.hello ? this.hello.tx_modes : [], this._caps().modes);
    }

    // ---- état

    _ptt() { return this.state && this.state.ptt ? this.state.ptt : null; }
    _mineActive() { const p = this._ptt(); return !!p && p.owner === this.clientId && ACTIVE_STATES.includes(p.state); }
    _mineTx() { const p = this._ptt(); return !!p && p.owner === this.clientId && p.state === "TX"; }

    _afterState() {
      if (this.micTrack) this.micTrack.enabled = this._mineTx() && !this.ft8TxActive() && !this.sstvTx.isSending;   // micro ouvert seulement en TX confirmé, jamais en FT8 ni en SSTV
      if (this.voice) { try { this.voice.setTx(this._mineTx()); } catch (e) { /* affichage seulement */ } }   // traîne coupée au retour en RX
      const active = this._mineActive();
      const ft8Cut = /^(ft8|sstv)_/.test(String((this._ptt() || {}).last_cut_reason || ""));   // FT8, SSTV : dit dans leur rubrique
      if (this._wasActive && !active && !ft8Cut && !this.ft8TxActive() && !this.sstvTx.isSending) {   // fin d'émission (un créneau FT8 se dit dans sa rubrique) i18n-ok
        const p = this._ptt();
        const why = cutText(p && p.last_cut_reason);
        this.ui.log(why ? I18N.t("client.back_to_rx_why", { why: why }) : I18N.t("client.back_to_rx"), "",
                    helpLink("coupure." + (p && p.last_cut_reason)));
      }
      this._wasActive = active;
      this._trackSpectrum();
      const rig = (this.state && this.state.rig) || {};
      const now = this.env.now();
      if (this.pendingHz !== null && (rig.frequency_hz === this.pendingHz || now - this.pendingSince > PENDING_MAX_MS)) this.pendingHz = null;
      this._trackBand(now, rig, active);
      this._powerAfterState(rig);
      this.ui.state(this.view());
      if (this.ui.ft8) { try { this.ui.ft8("state"); } catch (e) { /* affichage seulement */ } }
    }

    // ---- allumage et extinction du poste (fonction « power », lot P2)

    _powerAfterState(rig) {
      if (!this._powerOnConnect) return;
      this._powerOnConnect = false;                                    // une fois par connexion demandée
      if (this.powerOffered && rig && rig.power === "off" && !this.powerRun) this.powerOn("connect").catch(() => {});
    }

    _powerUi() {
      if (this.ui.power) { try { this.ui.power(powerStepsView(this.powerRun)); } catch (e) { /* affichage seulement */ } }
      if (this.state && this.connected) this.ui.state(this.view());   // bandeau « POSTE ÉTEINT » à jour tout de suite
    }

    _powerProgress(msg) {
      const step = typeof msg.step === "string" ? msg.step : "";
      if (!step) return;
      if (!this.powerRun) this.powerRun = { status: "running", steps: {}, how: "connect" };
      this.powerRun.steps[step] = { status: msg.status, detail: msg.detail, ort: msg.ort, remaining_s: msg.remaining_s };
      this._powerUi();
    }

    async powerOn(how) {
      /* Allume le poste (opérateur, fonction « power ») : fenêtre des étapes ; l'allumage va jusqu'au bout même si la
         fenêtre est masquée. Résultat : `result` de la station (ok, result, rig) ou refus (reason, ort, detail). */
      if (!this.connected || !this.powerOffered) return { ok: false, reason: "power_disabled" };
      if (this.powerRun && this.powerRun.status === "running") return { ok: false, reason: "power_busy" };
      this.powerRun = { status: "running", steps: {}, how: how === "button" ? "button" : "connect" };
      this._powerUi();
      let res;
      try {
        res = await this.send("power_on", { how: this.powerRun.how }, POWER_ON_TIMEOUT_MS);
      } catch (err) {
        res = { ok: false, reason: "no_reply", detail: I18N.t("client.no_reply") };
      }
      const run = this.powerRun;
      if (!run) return res;
      if (res && res.ok) {
        run.status = "done";
        run.done = res.result === "already_on" ? I18N.t("rigsession.power_already_on")
          : I18N.t("rigsession.power_on_done", { rig: String(res.rig || "").slice(0, 120) });
        this.ui.log(run.done, "");
      } else {
        run.status = "error";
        const text = res && typeof res.detail === "string" && res.detail && res.reason !== "power_busy"
          ? res.detail.slice(0, 300) + (res.ort ? " [" + String(res.ort).slice(0, 12) + "]" : "")
          : reasonText(res && res.reason, res && res.detail, res && res.ort);
        run.error = { text: I18N.t("rigsession.power_on_failed", { detail: text }), reason: res && res.reason, step: res && res.step };
        if (res && res.step && !(run.steps[res.step] && run.steps[res.step].status === "error")) {
          run.steps[res.step] = { status: "error", detail: res.detail, ort: res.ort };
        }
        this.ui.log(run.error.text, "bad");
      }
      this._powerUi();
      return res;
    }

    powerHide() {
      /* « Masquer » la fenêtre pendant l'allumage (il continue) ; « Continuer sans le poste » après une erreur. */
      if (!this.powerRun) return;
      if (this.powerRun.status === "running") this.powerRun.hidden = true;
      else this.powerRun = null;
      this._powerUi();
    }

    async powerOff() {
      /* Arrêt du poste à distance, CONFIRMÉ par l'opérateur dans la page (STOP maintenu 3 s, puis confirmation). */
      if (!this.connected || !this.powerOffered) return { ok: false, reason: "power_disabled" };
      const res = await this.send("power_off", { confirm: true });
      if (res && res.ok) this.ui.log(I18N.t("rigsession.power_off_done"), "");
      else this.ui.log(I18N.t("rigsession.power_off_refused", { detail: reasonText(res && res.reason, res && res.detail, res && res.ort) }), "warn");
      return res;
    }

    stopHoldChoices() {
      return stopHoldChoices(this.hello, this.state && this.state.rig);
    }

    _onRigSettings(msg) {
      if (!this.rigSettingsOffered) return;
      const view = rigSettingsView(msg, this._rigSettingsAsked);
      if (!view) return;
      if (view.dialog) this._rigSettingsAsked = true;
      this.rigSettings = view;
      if (this.ui.rigSettings) { try { this.ui.rigSettings(view); } catch (e) { /* un affichage fautif ne touche pas la liaison */ } }
    }

    async rigSettingsApply(ids) {
      /* « Régler le poste pour le distant » : la station choisit les valeurs, enregistre les valeurs d'origine et les
         remet à la fin ; jamais pendant une émission (refus de la station). */
      if (!this.connected || !this.rigSettingsOffered) return { ok: false, reason: "rig_settings_unavailable" };
      const wanted = (Array.isArray(ids) ? ids : []).filter((i) => typeof i === "string").slice(0, 16);
      if (!wanted.length) return { ok: false, reason: "rig_settings_nothing" };
      const res = await this.send("rig_settings_apply", { ids: wanted });
      if (res && res.ok) {
        const done = Array.isArray(res.switched) ? res.switched.length : 0;
        const failed = Array.isArray(res.failed) ? res.failed.length : 0;
        this.ui.log(I18N.t("rigsettings.applied", { n: done }) + (failed ? " · " + I18N.t("rigsettings.applied_failed", { n: failed }) : ""), failed ? "warn" : "");
      } else {
        this.ui.log(I18N.t("rigsettings.apply_refused", { detail: reasonText(res && res.reason, res && res.detail, res && res.ort) }), "warn");
      }
      return res;
    }

    _onSpectrum(data) {
      /* Balayage binaire du canal « spectrum » : les plus anciens (canal non ordonné) sont jetés. */
      const frame = parseSpectrumFrame(data);
      if (!frame || frame.seq <= this._spectrumSeq) return;
      this._spectrumSeq = frame.seq;
      this.spectrumFrame = frame;
      if (this.ui.spectrum) { try { this.ui.spectrum(frame); } catch (e) { /* un affichage fautif ne touche pas la liaison */ } }
    }

    _trackSpectrum() {
      /* Spectre HF (second port du poste) : prévient l'utilisateur quand la station revient au mode normal, et quand il revient. */
      const sp = (this.state && this.state.spectrum) || {};
      const key = (sp.state || "off") + "|" + (sp.code || "");
      if (key === this._spectrumKey) return;
      const before = this._spectrumKey;
      this._spectrumKey = key;
      if (sp.state === "error") this.ui.log(I18N.t("client.spectrum_error", { message: String(sp.message || sp.code || "").slice(0, 400) }), "warn");
      else if (sp.state === "ok" && before && before.startsWith("error")) this.ui.log(I18N.t("client.spectrum_back"), "");
    }

    _trackBand(now, rig, active) {
      /* Mémorise la dernière fréquence et le dernier mode de chaque bande, une fois stables (registres de bande). */
      const p = this._ptt();
      if (this.pendingHz !== null || active || (p && p.state !== "RX") || !rig.frequency_hz || !rig.mode) return;
      const key = rig.frequency_hz + "|" + rig.mode;
      if (this._bandSeen !== key) { this._bandSeen = key; this._bandSince = now; return; }
      if (now - this._bandSince >= BAND_STABLE_MS) {
        const next = rememberBand(this.bandMemory, rig.frequency_hz, rig.mode);
        if (next) {
          this.bandMemory = next;
          try { this.storage.set("trx.bands", JSON.stringify(next)); } catch (e) { /* ignoré */ }
        }
      }
    }

    view() {
      const p = this._ptt() || {};
      const rig = (this.state && this.state.rig) || {};
      const audio = (this.state && this.state.audio) || {};
      const state = p.state || "RX";
      const mine = this._mineActive();
      const other = !!p.owner && !mine && state !== "RX";
      const caps = this.hello && this.hello.capabilities ? this.hello.capabilities.modes : [];
      const txHint = txModeHint(rig.mode, this.hello ? this.hello.tx_modes : [], caps);
      const fn = rig.functions || {}, lv = rig.levels || {};
      const capsInfo = this.hello && this.hello.capabilities ? this.hello.capabilities : {};
      const controls = [];
      const fnControl = (key, label) => { if (key in fn) controls.push({ key: key, label: label, on: !!fn[key] }); };
      fnControl("NR", "NR"); fnControl("NB", "NB");
      if ("PREAMP" in lv) controls.push({ key: "PREAMP", label: preampText(lv.PREAMP), on: lv.PREAMP > 0 });
      if ("ATT" in lv) controls.push({ key: "ATT", label: lv.ATT > 0 ? "ATT " + Math.round(lv.ATT) : "ATT", on: lv.ATT > 0 });
      if ("ANF" in fn || "MN" in fn) controls.push({ key: "NOTCH", label: fn.MN ? "NOTCH M" : fn.ANF ? "NOTCH A" : "NOTCH", on: !!(fn.ANF || fn.MN) });
      fnControl("AIP", "IP+");
      if ("AGC" in lv) controls.push({ key: "AGC", label: AGC_LABELS[Math.round(lv.AGC)] || "AGC", on: lv.AGC > 0 });
      fnControl("COMP", "COMP");
      const widths = capsInfo.filters && rig.mode ? capsInfo.filters[rig.mode] : null;
      const preset = this._filterPreset();
      if (preset) controls.push({ key: "FIL", label: "FIL" + preset + (rig.passband_hz ? " " + formatWidth(rig.passband_hz) : ""), on: true });
      else if (filterSteps(this._rigSpec(), rig.mode)) {             // paliers imposés : largeur RELUE sur le poste
        controls.push({ key: "FIL", label: rig.passband_hz ? "FIL " + formatWidth(rig.passband_hz) : "FIL", on: true });
      } else if (!this._presetsExpected() && Array.isArray(widths) && widths.length > 1 && rig.passband_hz) controls.push({ key: "FIL", label: filterLabel(widths, rig.passband_hz), on: true });
      fnControl("RIT", "RIT"); fnControl("XIT", "ΔTX");                  // clarifieur (ΔTX = XIT : décale l'ÉMISSION)
      fnControl("TUNER", "TUNER");
      if ("RFPOWER" in lv) controls.push({ key: "PWR", label: powerLabel(lv.RFPOWER, this.hello ? this.hello.max_power_w : 0), on: true });
      const instruments = [];
      const add = (key, label, text, fraction) => { if (key in lv) instruments.push({ key, label, text, fraction }); };
      add("COMP_METER", "COMP", Number(lv.COMP_METER).toFixed(1) + " dB", Math.min(1, Math.max(0, lv.COMP_METER / 30)));
      add("VD_METER", "Vd", Number(lv.VD_METER).toFixed(1) + " V", Math.min(1, Math.max(0, (lv.VD_METER - 10) / 6)));
      add("TEMP_METER", I18N.t("controls.temp_meter"), Math.round(lv.TEMP_METER) + " °C", Math.min(1, Math.max(0, (lv.TEMP_METER - 20) / 50)));
      if ("ATT" in lv) instruments.push({ key: "ATT", label: "ATT", text: lv.ATT > 0 ? Math.round(lv.ATT) + " dB" : "off", fraction: 0 });
      const swr = "SWR" in lv ? { fraction: Math.min(1, Math.max(0, (lv.SWR - 1) / 2)), text: Number(lv.SWR).toFixed(1) } : null;
      const alcFraction = "ALC" in lv ? Math.min(1, Math.max(0, lv.ALC)) : null;
      const alc = alcFraction === null ? null : { fraction: alcFraction, text: Math.round(alcFraction * 100) + " %" };
      const power = "RFPOWER_METER" in lv ? Math.min(1, Math.max(0, lv.RFPOWER_METER)) : null;
      return {
        connected: this.connected, armed: this.armed,
        frequencyIcom: formatIcomFrequency(this.pendingHz !== null ? this.pendingHz : rig.frequency_hz), modeShort: shortMode(rig.mode),
        frequencyHz: this.pendingHz !== null ? this.pendingHz : (Number.isFinite(rig.frequency_hz) ? rig.frequency_hz : null), frequencyPending: this.pendingHz !== null, band: (bandOf(this.pendingHz !== null ? this.pendingHz : rig.frequency_hz) || {}).key || null,
        controls: controls, controlsLocked: state !== "RX", instruments: instruments, power: power, swr: swr, alc: alc,
        local: localView(p), temp: tempView(p),
        powerText: power === null ? "—" : Math.round(power * 100) + " %",
        // Squelch (étape 396) : état RÉEL lu sur le poste (rig.dcd) quand la fiche du poste le permet ; le repère ESTIMÉ sur
        // le S-mètre n'est alors pas montré (il ne correspond pas au poste). Repère ÉTALONNÉ (étape 411, hello.squelch_cal) :
        // toujours montré, avec la valeur « S5,4 » comme l'afficheur du poste
        squelch: "SQL" in lv ? lv.SQL : null,
        squelchOpen: typeof rig.dcd === "boolean" ? rig.dcd : null,
        squelchCal: this._squelchCal(),
        squelchMark: "SQL" in lv && (this._squelchCal() || typeof rig.dcd !== "boolean") ? squelchMarkerFraction(lv.SQL, this._squelchCal()) : null,
        squelchText: "SQL" in lv ? squelchSText(lv.SQL, this._squelchCal()) : null,
        clarifier: clarifierView(fn, rig, this._caps()),
        indicators: indicatorsView(fn, lv, rig, this._caps()),
        host: this.isListener() ? null : hostView(this.state && this.state.host),
        breizh: this.isListener() ? null : breizhView(this.state && this.state.breizh),
        // diffusion en direct : opérateurs seulement (state.diffusion absent pour un visiteur ou sans le module)
        diffusion: this.isListener() || !this.diffusionOffered ? null : (this.state && this.state.diffusion) || null,
        diffusionSdr: !this.isListener() && !!this.diffusionSdrOffered,   // diffusion depuis le SDR offerte (0.371.0+)
        rigPower: powerBannerView(rig, this.hello && this.hello.features, this.hello && this.hello.role,
                                  !!(this.powerRun && this.powerRun.status === "running")),   // bandeau « POSTE ÉTEINT »
        powerOffered: !!this.powerOffered,
        net: netView(this.state && this.state.net),                  // sonde réseau : la liaison de CE client
        freedv: freedvView(this.state && this.state.freedv, Date.now() / 1000),   // FreeDV : tous, visiteurs compris
        memories: this.memories, rig: rig,
        frequency: formatFrequency(rig.frequency_hz), mode: modeLabel(rig.mode),
        passband: rig.passband_hz === null || rig.passband_hz === undefined ? "" : rig.passband_hz + " Hz",
        sText: sMeterText(rig.strength_db), sFraction: sMeterFraction(rig.strength_db),
        pttState: state, pttLabel: pttLabels()[state] || state, mine: mine, owner: p.owner || null, other: other,
        tot: state === "TX" && p.tot_remaining_s !== null && p.tot_remaining_s !== undefined ? Math.round(p.tot_remaining_s) : null,
        totWarning: !!p.tot_warning, fault: p.fault || "",
        rxLevel: audio.rx_db === undefined ? "—" : audio.rx_db + " dBFS", txLevel: audio.tx_db === undefined ? "—" : audio.tx_db + " dBFS",
        txHoles: Number.isInteger(audio.tx_underruns) ? audio.tx_underruns : null,     // trous dans le son envoyé au poste (réseau en retard)
        clients: (this.state && this.state.clients) || [], lastCut: cutText(p.last_cut_reason),
        listener: this.isListener(), presence: presenceView(this.state && this.state.presence, this.hello && this.hello.role),
        rigConnected: rig.connected !== false,
        dataModeHint: txHint || dataModeHint(rig.mode, caps),
        txBlocked: !!txHint,
      };
    }

    // ---- écran maintenu allumé (Screen Wake Lock : HTTPS requis ; relâché par le navigateur quand la page est masquée)

    async _acquireWakeLock() {
      if (!this.keepAwake || !this.connected || this.wakeLock) return;
      if (!this.env.requestWakeLock) {
        if (!this._wakeWarned) {
          this._wakeWarned = true;
          this.ui.log(I18N.t("client.wake_unavailable"), "warn");
        }
        return;
      }
      try {
        const lock = await this.env.requestWakeLock();
        if (!this.connected || this.wakeLock) { try { await lock.release(); } catch (e) { /* déjà relâché */ } return; }
        this.wakeLock = lock;
        if (lock.addEventListener) lock.addEventListener("release", () => { if (this.wakeLock === lock) this.wakeLock = null; });
        if (!this._wakeLogged) { this._wakeLogged = true; this.ui.log(I18N.t("client.wake_on"), ""); }
      } catch (err) {
        this.ui.log(I18N.t("client.wake_failed", { error: err && err.name ? err.name : err }), "warn");
      }
    }

    _releaseWakeLock() {
      const lock = this.wakeLock;
      this.wakeLock = null;
      if (lock && lock.release) {
        try { const r = lock.release(); if (r && r.catch) r.catch(() => {}); } catch (e) { /* déjà relâché */ }
      }
    }

    // ---- minuterie : signal de vie, ping, statistiques

    _tick() {
      const now = this.env.now();
      if (this.lastMessageAt && now - this.lastMessageAt > STALE_MS) { this._onClosed("silence"); return; }    // la station envoie son état plusieurs fois par seconde
      if (!this._txSilenceAlerted && this.lastMessageAt && now - this.lastMessageAt > TX_SILENCE_MS && this._mineActive()) {
        this._txSilenceAlerted = true;                                 // l'utilisateur parle peut-être dans le vide : on le prévient sans attendre la coupure
        this.ui.log(I18N.t("rigsession.tx_silence"), "bad");                  // délai TX_SILENCE_MS (1,5 s) écrit dans le texte
        this._linkAlert("lost");
      }
      if (this._mineActive() || now < this.hbUntil || this.ft8TxActive() || DCAL.running(this.digitalCal) || this.sstvTx.wantsBeats) this._sendRaw({ cmd: "heartbeat" });   // FT8 armé, étalonnage, image SSTV : tout du long
      this._netTick(now);
      if (now - this.lastPing >= PING_EVERY_MS) {
        this.lastPing = now;
        this.send("get_state").then(() => { this.pingFailures = 0; this.lastRttMs = Math.round(this.env.now() - now); this.ui.rtt(this.lastRttMs); })
          .catch(() => { this.pingFailures += 1; });
      }
      if (this.env.collectStats && now - this.lastStats >= PING_EVERY_MS) {
        this.lastStats = now;
        Promise.resolve(this.env.collectStats(this.pc)).then((r) => {
          if (r && r.net) this.ui.stats(r.net);
          if (r && r.conceal) this.netAudio(r.conceal);
          if (r && r.diag) this.ui.diag(r.diag);
        }).catch(() => {});
      }
    }

    // ---- actions de l'utilisateur

    setArmed(value) {
      this.armed = !!value && this.connected;
      this.ui.armed(this.armed);
      if (!this.armed && this.ft8TxActive()) this.ft8Stop().catch(() => {});   // « Émission autorisée » retirée : FT8 désarmé
      if (!this.armed && DCAL.running(this.digitalCal)) this.stop().catch(() => {});   // étalonnage arrêté aussi
      if (!this.armed && this.sstvTx.isSending) this.sstvTxStop().catch(() => {});   // image SSTV arrêtée aussi
    }

    async pressPtt() {
      if (!this.connected) return null;
      const mine = this._mineActive();
      const p = this._ptt();
      if (!mine && !this.armed) { this.ui.log(I18N.t("client.arm_first"), "warn"); return null; }
      if (!mine && p && p.state !== "RX") { this.ui.log(I18N.t("rigsession.tx_busy", { owner: p.owner || "?" }), "warn"); return null; }
      this.hbUntil = this.env.now() + HEARTBEAT_GRACE_MS;
      const res = await this.send("toggle", { origin: "web" });   // origin : statistiques d'usage seulement
      if (!res.ok) { this.hbUntil = 0; this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason)); }
      return res;
    }

    async selcallCalibrate() {
      /* Réglage automatique du niveau de la trame d'après l'ALC : une ÉMISSION (ton par paliers), mêmes conditions. */
      if (!this.connected) return null;
      const p = this._ptt();
      if (!this.armed) { this.ui.log(I18N.t("client.calibrate_arm_first"), "warn"); return null; }
      if (p && p.state !== "RX") { this.ui.log(I18N.t("client.calibrate_tx_busy", { owner: p.owner || "?" }), "warn"); return null; }
      this.hbUntil = this.env.now() + HEARTBEAT_GRACE_MS;
      const res = await this.send("selcall_calibrate");
      if (!res.ok) { this.hbUntil = 0; this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason)); }
      return res;
    }

    async selcallSend() {
      /* Appel SELCALL manuel : c'est une ÉMISSION de ce client (mêmes conditions que le PTT : « Émission autorisée »,
         personne d'autre en émission) ; la station émet la trame du code armé, micro fermé. Annuler = stop(). */
      if (!this.connected) return null;
      const p = this._ptt();
      if (!this.armed) { this.ui.log(I18N.t("client.selcall_arm_first"), "warn"); return null; }
      if (p && p.state !== "RX") { this.ui.log(I18N.t("rigsession.selcall_tx_busy", { owner: p.owner || "?" }), "warn"); return null; }
      this.hbUntil = this.env.now() + HEARTBEAT_GRACE_MS;            // battements dès la demande, comme pour le PTT
      const res = await this.send("selcall_send", { origin: "web" });
      if (!res.ok) { this.hbUntil = 0; this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason)); }
      return res;
    }

    async stop() {
      if (!this.connected) return null;
      const res = await this.send("stop");
      this.hbUntil = 0;
      return res;
    }

    async setFrequency(hz) {
      const res = await this.send("set_frequency", { hz: hz });
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async expressAck(item) {
      /* Installation express (docs/protocole.md § 29) : point de la liste de fin lu ; n'agit jamais sur le poste. */
      const res = await this.send("express", { action: "ack", item: item });
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async setMode(mode, passband) {
      const res = await this.send("set_mode", { mode: mode, passband: passband || 0 });
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    recordError(text) {
      /* Erreur JavaScript de la page (window.onerror) : gardée en mémoire, jamais envoyée sans l'utilisateur. */
      this.pageErrors.push({ t: this._epoch(), text: String(text).slice(0, 300) });
      if (this.pageErrors.length > 10) this.pageErrors.shift();
    }

    problemReport(description, device) {
      /* Texte du rapport, à montrer à l'utilisateur avant envoi. `device` : appareil, écran, disposition, thème. */
      const rig = (this.state && this.state.rig) || {};
      const sp = (this.state && this.state.spectrum) || {};
      const p = this._ptt();
      const dev = device || {};
      return formatProblemReport({
        now: this._epoch(), description: description, version: this.hello && this.hello.version,
        protocol: this.hello && this.hello.protocol, account: this.clientId, connected: this.connected,
        userAgent: dev.userAgent, screen: dev.screen, layout: dev.layout, theme: dev.theme,
        rig: this.state ? I18N.t("problemreport.rig_line", { frequency: formatFrequency(rig.frequency_hz), mode: rig.mode || "?",
                                                             cat: rig.connected ? I18N.t("problemreport.cat_active") : I18N.t("problemreport.cat_lost"),
                                                             ptt: p ? p.state : "?" }) +
             (p && p.local_remaining_s ? I18N.t("problemreport.local_use") : "") : null,
        spectrum: this.hello && this.hello.spectrum ? (sp.state || "?") + (sp.code ? " (" + sp.code + ")" : "") : null,
        rtt: this.lastRttMs, losses: this.losses, errors: this.pageErrors, logs: this.recentLogs,
      });
    }

    async sendProblemReport(text) {
      /* Rangé sur la station (fichier texte), joint ensuite au rapport de dépannage d'openRemoteTRX Console (menu 6.3). */
      const res = await this.send("bug_report", { text: String(text).slice(0, MAX_REPORT_CHARS) });
      if (res.ok) this.ui.log(I18N.t("rigsession.bug_report_sent_name", { name: res.name }), "");
      else this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async releaseLocal() {
      /* « Reprendre la main » : lève l'attente « poste utilisé sur place ». Ne commande rien au poste ; refusé par la
         station pendant une émission au micro du poste. */
      const res = await this.send("local_release");
      if (res.ok) this.ui.log(I18N.t("client.local_released"), "");
      else this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async pressModePill() {
      /* Bouton du mode (en haut à gauche) : bascule USB-D / LSB-D (voir pillModeTarget). Refusé pendant l'émission. */
      if (!this.connected) return { ok: false };
      if (this._ptt() && this._ptt().state !== "RX") { this.ui.log(reasonText("tx_active"), "warn"); return { ok: false, reason: "tx_active" }; }
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const target = pillModeTarget(rig.mode, this._caps().modes);
      if (!target) { this.ui.log(I18N.t("client.no_data_mode"), "warn"); return { ok: false }; }
      if (target === rig.mode) return { ok: true };
      return this.setMode(target, 0);
    }

    _caps() {
      return this.hello && this.hello.capabilities ? this.hello.capabilities : {};
    }

    async _rigSetting(cmd, params) {
      const res = await this.send(cmd, params);
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async toggleFunction(name) {
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const current = !!(rig.functions && rig.functions[name]);
      return this._rigSetting("set_function", { name: name, on: !current });
    }

    async cyclePreamp() {
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const known = this._caps().preamps;
      const values = [0].concat(Array.isArray(known) && known.length ? known : [10]);
      const i = values.indexOf(Math.round((rig.levels || {}).PREAMP || 0));
      return this._rigSetting("set_level", { name: "PREAMP", value: values[(i + 1) % values.length] });
    }

    async toggleAttenuator() {
      /* ATT : arrêt <-> première valeur déclarée par le poste (« Attenuator: 20dB »), sinon 20 dB. */
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const known = this._caps().attenuators;
      const on = Array.isArray(known) && known.length ? known[0] : 20;
      return this._rigSetting("set_level", { name: "ATT", value: ((rig.levels || {}).ATT || 0) > 0 ? 0 : on });
    }

    async setNotch(kind) {
      /* Notch : "off", "auto" (ANF) ou "manual" (MN). Les deux fonctions ne sont jamais allumées ensemble. */
      const fn = (this.state && this.state.rig && this.state.rig.functions) || {};
      const want = { ANF: kind === "auto", MN: kind === "manual" };
      const steps = [];
      for (const name of ["ANF", "MN"]) if (name in fn && !!fn[name] && !want[name]) steps.push([name, false]);   // éteindre d'abord
      for (const name of ["ANF", "MN"]) if (name in fn && !fn[name] && want[name]) steps.push([name, true]);
      let res = { ok: true };
      for (const [name, on] of steps) {
        res = await this._rigSetting("set_function", { name: name, on: on });
        if (!res.ok) break;
      }
      return res;
    }

    async cycleNotch() {
      const fn = (this.state && this.state.rig && this.state.rig.functions) || {};
      const order = ["off"].concat("ANF" in fn ? ["auto"] : [], "MN" in fn ? ["manual"] : []);
      const current = fn.MN ? "manual" : fn.ANF ? "auto" : "off";
      return this.setNotch(order[(order.indexOf(current) + 1) % order.length]);
    }

    async setLevelValue(name, value) {
      /* Fenêtre de réglage (NR, NB) : la station vérifie la plage déclarée par le poste et refuse pendant l'émission. */
      return this._rigSetting("set_level", { name: name, value: value });
    }

    async cycleAgc() {
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const i = AGC_CYCLE.indexOf(Math.round((rig.levels || {}).AGC));
      return this._rigSetting("set_level", { name: "AGC", value: AGC_CYCLE[(i + 1) % AGC_CYCLE.length] });
    }

    _filterPreset() {
      /* Préréglage FIL1/2/3 relu par la station sur le port B (spectrum.settings.filter), sinon null. */
      const sp = this.state && this.state.spectrum && this.state.spectrum.settings;
      return sp && [1, 2, 3].includes(sp.filter) ? sp.filter : null;
    }

    _presetsExpected() {
      /* Station avec port B (Icom) : la largeur par Hamlib RÉÉCRIRAIT les largeurs des préréglages du poste ; pas
         d'ancien bouton tant que le préréglage n'est pas lisible (port B en panne ou en pause). i18n-ok */
      return !!(this.hello && this.hello.spectrum && this.hello.spectrum.source === "civ_port");
    }

    _squelchCal() {                     // étalonnage du squelch annoncé par la station (étape 411), validé
      return squelchCal(this.hello && this.hello.squelch_cal);
    }

    _rigSpec() {
      return this.hello && this.hello.rig_spec ? this.hello.rig_spec : null;
    }

    async cycleFilter() {
      const preset = this._filterPreset();
      if (preset) return this.setSpectrum("filter", preset % 3 + 1);            // FIL1 -> FIL2 -> FIL3 -> FIL1
      if (this._presetsExpected()) return { ok: false };
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const quick = quickWidths(this._rigSpec(), rig.mode);
      if (quick) return this.setMode(rig.mode, nextWidth(quick, rig.passband_hz));   // 1.8 -> 2.4 -> … -> 4.0 -> 1.8
      if (filterSteps(this._rigSpec(), rig.mode)) return { ok: false, dialog: true };   // autre mode : la fenêtre des paliers
      const widths = this._caps().filters && rig.mode ? this._caps().filters[rig.mode] : null;
      if (!Array.isArray(widths) || widths.length < 2 || !rig.passband_hz) return { ok: false };
      const next = widths[(nearestIndex(widths, rig.passband_hz) + 1) % widths.length];
      return this.setMode(rig.mode, next);
    }

    filterDialogView() {
      /* Fenêtre FIL (appui long) : « presets » = trois curseurs (Icom, largeurs lues par la station sur le port B),
         « steps » = un curseur sur les paliers du mode (largeur relue), « fixed » = FM, « none » = rien de connu. */
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const p = this._ptt();
      const locked = !this.connected || (p && p.state !== "RX") || this.isListener();
      if (this._filterPreset()) {
        const sp = this.state.spectrum.settings || {};
        const widths = Array.isArray(sp.filter_widths) ? sp.filter_widths : null;
        const steps = Array.isArray(sp.filter_steps) ? sp.filter_steps : null;
        return { kind: "presets", locked, mode: rig.mode || "", current: this._filterPreset(), steps,
                 rows: [1, 2, 3].map((n) => ({ filter: n, hz: widths ? widths[n - 1] : null })), known: !!(widths && steps) };
      }
      const steps = filterSteps(this._rigSpec(), rig.mode);
      if (steps) return { kind: "steps", locked, mode: rig.mode || "", steps, hz: rig.passband_hz || null,
                          quick: quickWidths(this._rigSpec(), rig.mode) };
      return { kind: "none", locked, mode: rig.mode || "" };
    }

    async readFilterWidths() {
      /* Icom : la station passe un instant sur chaque préréglage puis remet le vôtre (lu à l'ouverture de la fenêtre). */
      if (!this._filterPreset()) return { ok: false };
      return this.setSpectrum("filter_widths", null);
    }

    async setFilterWidth(filter, hz) {
      const rig = this.state && this.state.rig ? this.state.rig : {};
      if (this._filterPreset()) return this.setSpectrum("filter_width", { filter: filter, hz: Math.round(hz) });
      const steps = filterSteps(this._rigSpec(), rig.mode);
      if (!steps || !rig.mode) return { ok: false };
      return this.setMode(rig.mode, nearestStep(steps, hz));
    }

    async cyclePower() {
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const current = rig.levels ? rig.levels.RFPOWER : undefined;
      return this._rigSetting("set_level", { name: "RFPOWER", value: nextPower(current) });
    }

    nudgeFrequency(weight, steps) {
      /* Un ou plusieurs crans sur un chiffre : l'affichage suit tout de suite, une seule commande part peu après. */
      if (!this.connected || !steps) return false;
      const p = this._ptt();
      if (p && p.state !== "RX") { this.ui.log(reasonText("tx_active"), "warn"); return false; }
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const base = this.pendingHz !== null ? this.pendingHz : rig.frequency_hz;
      if (!Number.isFinite(base)) return false;
      this.pendingHz = nudgedFrequency(base, weight, steps);
      this.pendingSince = this.env.now();
      this.ui.state(this.view());
      if (this._nudgeTimer === null) this._nudgeTimer = this.env.setTimeout(() => { this._nudgeTimer = null; this._flushNudge(); }, NUDGE_FLUSH_MS);
      return true;
    }

    async _flushNudge() {
      let sent = null;
      while (this.pendingHz !== null && this.pendingHz !== sent && this.connected) {
        sent = this.pendingHz;
        try {
          const res = await this.setFrequency(sent);
          if (!res.ok) { this.pendingHz = null; this.ui.state(this.view()); return; }
        } catch (err) { this.pendingHz = null; this.ui.log(err.message, "warn"); return; }
      }
    }

    async goBand(key) {
      if (!this.connected) return { ok: false };
      if (this._ptt() && this._ptt().state !== "RX") { this.ui.log(reasonText("tx_active"), "warn"); return { ok: false, reason: "tx_active" }; }
      const rig = this.state && this.state.rig ? this.state.rig : {};
      const target = bandTarget(this.bandMemory, key, this.hello ? this.hello.tx_modes : [], this._caps().modes);
      if (!target) return { ok: false };
      if (target.mode && rig.mode !== target.mode) {
        const done = await this.setMode(target.mode, 0);                                       // le mode d'abord, puis la fréquence
        if (!done.ok) return done;
      }
      this.pendingHz = null;
      return this.setFrequency(target.hz);
    }

    async pressControl(key) {
      if (!this.connected) return { ok: false };
      if (this._ptt().state !== "RX") {
        this.ui.log(reasonText("tx_active"), "warn");                 // la station refuserait aussi : inutile de le lui demander
        return { ok: false, reason: "tx_active" };
      }
      if (key === "PWR") return this.cyclePower();
      if (key === "ATT") return this.toggleAttenuator();
      if (key === "NOTCH") return this.cycleNotch();
      if (key === "PREAMP") return this.cyclePreamp();
      if (key === "AGC") return this.cycleAgc();
      if (key === "FIL") return this.cycleFilter();
      return this.toggleFunction(key);
    }

    async setOffset(name, hz) {
      /* Décalage du clarifieur (RIT, ou XIT = ΔTX qui décale l'ÉMISSION), arrondi à 10 Hz ; refusé par la station pendant l'émission. */
      const res = await this.send("set_offset", { name: name, hz: Math.round(hz / 10) * 10 });
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async setSquelch(value) {
      const res = await this.send("set_squelch", { value: value });
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async saveMemory(fields) {
      const params = { name: fields.name, hz: fields.hz, mode: fields.mode, favorite: !!fields.favorite };
      if (fields.memoryId) params.memory_id = fields.memoryId;
      const res = await this.send("memory_save", params);
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async deleteMemory(memoryId) {
      const res = await this.send("memory_delete", { memory_id: memoryId });
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async recallMemory(memoryId) {
      const res = await this.send("memory_recall", { memory_id: memoryId });
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    // ---- mises en page (designer) : profil de CE compte, stocké sur la station ; aucun effet sur le poste
    async getLayout() {
      const res = await this.send("layout_get");
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;                          // { ok, profile, source: "user" | "factory", warnings }
    }

    async saveLayout(profile) {
      const res = await this.send("layout_save", { profile: profile });
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;                          // refus : res.errors liste les problèmes, en français
    }

    async resetLayout() {
      const res = await this.send("layout_reset");
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async kickListener(account) {
      /* Opérateur : déconnecter un visiteur (il peut revenir ; pour l'en empêcher, désactiver son compte sur la station). */
      const res = await this.send("listener_kick", { account: account });
      if (!res.ok) this.ui.log(I18N.t("client.kick_refused", { detail: refusalOnly(res.reason) || res.reason }), "warn");
      return res;
    }

    async setListenersOpen(on) {
      /* Opérateur : commutateur « Écoute des visiteurs » (mémorisé sur la station ; fermer déconnecte les visiteurs). */
      const res = await this.send("listeners_open", { on: !!on });
      this.ui.log(res.ok ? (on ? I18N.t("client.listeners_opened") : I18N.t("client.listeners_closed"))
        : I18N.t("client.listeners_refused", { detail: refusalOnly(res.reason) || res.reason }), res.ok ? "" : "warn");
      return res;
    }

    _voiceProfilesResult(res) {
      /* Liste à jour des profils d'égaliseur de CE compte, ou null si la station refuse (motif dans le journal). */
      if (res && res.ok && Array.isArray(res.profiles)) { this.voiceProfileList = res.profiles; return res.profiles; }
      if (res && !res.ok) this.ui.log(I18N.t("rigsession.voice_profiles_refused", { detail: res.detail || refusalOnly(res.reason) || res.reason }), "warn");
      return null;
    }

    async voiceProfiles() {
      /* Profils d'égaliseur de CE compte, rangés sur la station (fonction « voice_profiles »). */
      return this._voiceProfilesResult(await this.send("voice_profiles"));
    }

    async saveVoiceProfile(name, settings) {
      return this._voiceProfilesResult(await this.send("voice_profile_save", { name: name, settings: settings }));
    }

    async deleteVoiceProfile(name) {
      return this._voiceProfilesResult(await this.send("voice_profile_delete", { name: name }));
    }

    // ---- mesure de TOS (docs/tos-cahier-des-charges.md) : chaque point est une prise d'émission NORMALE de ce client
    async swrPlan(lowHz, highHz, points, powerPct) {
      return this.send("swr_plan", { low_hz: lowHz, high_hz: highHz, points: points, power_pct: powerPct });
    }

    async swrStart(lowHz, highHz, points, powerPct) {
      const res = await this.send("swr_start", { low_hz: lowHz, high_hz: highHz, points: points, power_pct: powerPct });
      if (!res.ok) this.ui.log(I18N.t("rigsession.swr_refused", { detail: reasonText(res.reason, res.detail, res.ort) }), "warn");
      return res;
    }

    async swrCancel() {
      return this.send("swr_cancel");
    }

    async swrLast() {
      return this.send("swr_last");
    }

    // ---- banc du SQLvox (lot SV1, étape 497) : la station garde les 10 dernières secondes REÇUES ; réception seule

    sqlvoxBenchOffered() {
      return !!(this.connected && this.hello && Array.isArray(this.hello.features) && this.hello.features.includes("sqlvox_bench"));
    }

    async sqlvoxSample(label) {
      if (!this.sqlvoxBenchOffered() || (label !== "voice" && label !== "other")) return null;
      const res = await this.send("sqlvox_sample", { label: label });
      if (res.ok) {
        this.ui.log(I18N.t("sqlvox.kept", { label: I18N.t(label === "voice" ? "sqlvox.voice" : "sqlvox.other"),
                                           count: res.count, max: res.max }), "");
      } else this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    // ---- sonde de qualité réseau (fonction « netprobe ») : mesure et affiche, n'agit jamais sur l'émission

    _netStart(hello) {
      const offered = NP && Array.isArray(hello.features) && hello.features.includes("netprobe");
      this.netOffered = !!offered;
      this.netOffline = null;
      if (!offered) { this.net = null; return; }
      const now = this.env.now();
      this.net = { seq: 0, beats: [], nextPing: now, nextReport: now + NET_REPORT_EVERY_MS, nextClock: now };
      const since = this.netLostAt ? this.netLostAt - NET_BACKLOG_BEFORE_MS : Infinity;   // pas de perte : jamais partis seulement
      const backlog = this.netReports.filter((r) => !r.sent || r.report.t >= since).map((r) => r.report);
      this.netReports.forEach((r) => { r.sent = true; });
      this.netLostAt = 0;                                                // remis une seule fois
      if (backlog.length && hello.role !== "listener") this.send("net_backlog", { reports: backlog }).catch(() => {});
    }

    _netHealthCheck(now) {
      /* GET /health toutes les 5 s, hors WebRTC : il répond quand seul WebRTC est tombé (diagnostic de la station). */
      const h = this.netHealth;
      if (!this.env.health || h.busy || now < h.nextAt) return;
      h.busy = true; h.nextAt = now + NET_HEALTH_EVERY_MS;
      Promise.resolve().then(() => this.env.health()).then((ok) => { if (ok) h.ok += 1; else h.fail += 1; })
        .catch(() => { h.fail += 1; }).then(() => { h.busy = false; });
    }

    netAudio(conceal) {
      /* Statistiques de l'audio reçu (getStats) : échantillons masqués par le décodeur = trous audibles. */
      if (!conceal || !Number.isFinite(conceal.concealed) || !Number.isFinite(conceal.total)) return;
      const c = this.netConceal, last = c.last;
      if (last && conceal.total >= last.total && conceal.concealed >= last.concealed) {
        c.concealed += conceal.concealed - last.concealed; c.total += conceal.total - last.total;
      }
      c.last = { concealed: conceal.concealed, total: conceal.total };
    }

    _netKeep(report, sent) {
      this.netReports = this.netReports.concat([{ report: report, sent: sent }]).slice(-NET_KEEP_REPORTS);
    }

    _netOfflineTick(now) {
      /* Pendant une reconnexion : /health continue, un résumé toutes les 10 s, remis à la station au retour. */
      if (!this.netOffered) return;
      if (!this.netOffline) this.netOffline = { nextReport: now + NET_REPORT_EVERY_MS };
      this._netHealthCheck(now);
      if (now < this.netOffline.nextReport) return;
      this.netOffline.nextReport = now + NET_REPORT_EVERY_MS;
      const h = this.netHealth, netType = this.env.netType ? this.env.netType() : null;
      this._netKeep({ t: this._epoch(), net_type: netType || null, health_ok: h.ok, health_fail: h.fail, degraded: false, ice: null }, false);
      h.ok = 0; h.fail = 0;
    }

    _netTick(now) {
      const net = this.net;
      if (!net) return;
      this._netHealthCheck(now);
      if (now >= net.nextPing) {
        net.seq += 1;
        const t = Math.round(now), ping = { cmd: "net_ping", seq: net.seq, t: t };
        if (now >= net.nextClock) { ping.w = this._epoch(); net.nextClock = now + NET_CLOCK_EVERY_MS; }
        net.beats.push({ seq: net.seq, sentMs: t, pongMs: null });
        while (net.beats.length && now - net.beats[0].sentMs > NET_KEEP_BEATS_MS) net.beats.shift();
        net.nextPing = now + NET_PING_EVERY_MS;
        this._sendRaw(ping);
      }
      if (now >= net.nextReport) {
        net.nextReport = now + NET_REPORT_EVERY_MS;
        const report = this._netReport(now);
        this._netKeep(report, !!(this.dc && this.dc.readyState === "open"));
        this._sendRaw({ cmd: "net_report", report: report });
      }
    }

    _netPong(msg) {
      if (!this.net) return;
      const beat = this.net.beats.find((b) => b.seq === msg.seq);
      if (beat && beat.sentMs === msg.t && beat.pongMs === null) beat.pongMs = Math.round(this.env.now());
    }

    _netReport(now) {
      /* Résumé de 10 s (docs/protocole.md § 15) : battement vu du client, /health, trous du son reçu. */
      const s = NP.windowStats(this.net.beats, Math.round(now), NET_REPORT_EVERY_MS);
      const ice = this.pc && typeof this.pc.iceConnectionState === "string" ? this.pc.iceConnectionState : null;
      const netType = this.env.netType ? this.env.netType() : null;
      const h = this.netHealth, c = this.netConceal;
      const concealed = c.total > 0 ? NP.round1(Math.min(100, 100 * c.concealed / c.total)) : null;
      const report = { t: this._epoch(), net_type: netType || null, loss_pct: s.loss_pct, rtt_mean_ms: s.rtt_mean_ms,
                       rtt_p95_ms: s.rtt_p95_ms, jitter_ms: s.jitter_ms, health_ok: Math.min(100, h.ok), health_fail: Math.min(100, h.fail),
                       degraded: concealed !== null && concealed > NET_DEGRADED_PCT, concealed_pct: concealed,
                       ice: ["new", "checking", "connected", "completed", "disconnected", "failed", "closed"].includes(ice) ? ice : null };
      h.ok = 0; h.fail = 0; c.concealed = 0; c.total = 0;
      return report;
    }

    netView() {
      /* Liaison de CE client vue par la station (state.net), ou null : station sans sonde. */
      return this.state && this.state.net && typeof this.state.net === "object" ? this.state.net : null;
    }

    async netStats(days, device) {
      return this.send("net_stats", { days: days || 30, device: device || "" });
    }

    async netClear() {
      return this.send("net_clear");
    }

    async netThresholds(values) {
      /* values : {net_type, rtt_warn, rtt_alert, loss_warn, loss_alert} ou {net_type, reset: true}. */
      return this.send("net_thresholds", values);
    }

    async netVpnIgnore(address) {
      return this.send("net_vpn_ignore", { address: address });
    }

    async netExport() {
      /* Export ANONYME des 30 derniers jours (zip fabriqué par la station), reçu par morceaux : {name, bytes} ou {error}. */
      const parts = [];
      let first = null;
      for (let i = 0; first === null || i < first.parts; i++) {
        const res = await this.send("net_export", { part: i });
        if (!res || !res.ok || typeof res.data !== "string") return { error: reasonText(res && res.reason, res && res.detail, res && res.ort) };
        if (first === null) first = res;
        parts.push(decodeBase64(res.data));
        if (i >= 99) break;
      }
      const bytes = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
      let at = 0;
      for (const p of parts) { bytes.set(p, at); at += p.length; }
      return { name: String(first.name || "openremotetrx-reseau.zip").replace(/[^\w.-]/g, "_"), bytes: bytes };
    }

    /* FreeDV (fonction « freedv », opérateurs) : mode de la station en réception ; refusé pendant l'émission. */
    async freedvSet(on) {
      const res = await this.send("freedv_set", { on: !!on });
      if (res && !res.ok) this.ui.log(I18N.t("rigsession.freedv_refused", { detail: reasonText(res.reason, res.detail, res.ort) }), "warn");
      return res;
    }

    /* Breizh Audio Box (fonction « breizh », opérateurs) : réglages pris à la PROCHAINE émission (écran : lot 3 Breizh). */
    async breizhSet(changes) {
      return this.send("breizh_set", changes);
    }

    async breizhReactivate() {
      return this.send("breizh_reactivate");
    }

    async breizhLog() {
      /* Journal rangé sur la station (50 derniers) : remplace celui de la page. */
      const res = await this.send("breizh_log");
      if (res && res.ok && Array.isArray(res.entries)) this.breizhEvents = res.entries.slice(-BREIZH_EVENTS_MAX);
      return this.breizhEvents || [];
    }

    _sdrStart(hello) {
      /* Module SDR (fonction « sdr », docs/protocole.md § 18) : opérateurs seulement ; la rubrique se montre si annoncé. */
      this.sdrOffered = !!(hello && Array.isArray(hello.features) && hello.features.includes("sdr")
        && !(hello.role === "listener"));
      this.sdrAudioOffered = this.sdrOffered && hello.features.includes("sdr_audio");
      this.sdrState = null;
      this.sdrWatching = false;
      this.sdrListening = false;
      if (this.ui.sdrState) this.ui.sdrState(null);
    }

    async sdr(action, args) {
      /* Commande « sdr » : watch (passerelle), state et set (module, n'agit JAMAIS sur le poste). */
      return this.send("sdr", { action: action, args: args || {} });
    }

    async sdrWatch(on) {
      if (!this.sdrOffered || !this.connected || this.sdrWatching === !!on) return { ok: true };
      this.sdrWatching = !!on;
      const res = await this.sdr("watch", { on: !!on });
      if (!res.ok) this.sdrWatching = false;
      return res;
    }

    async sdrListen(on) {
      /* Écouter le son du SDR (seconde piste de la connexion) ; la station le coupe pendant toute émission. */
      if (!this.sdrAudioOffered || !this.connected) return { ok: false, reason: "sdr_audio_unavailable" };
      const res = await this.sdr("listen", { on: !!on });
      if (res.ok) this.sdrListening = !!res.on;
      return res;
    }

    async sdrCalibrate(args) {
      /* Étalonnage du SDR (lot AN2b) : une épreuve à la fois ; la station prend le SDR pour cette page (bail de
         10 min) et le rend sur « end » ou à la déconnexion. Une épreuve peut durer jusqu'à 25 s. */
      if (!this.sdrOffered || !this.connected) return { ok: false, reason: "sdr_unavailable" };
      return this.send("sdr", { action: "calibrate", args: args || {} }, 40000);
    }

    async sdrCapture(op, extra) {
      /* Capture de l'analyse du signal (lots AN4a, AN4c) : op = start, stop, status, save {keep}, keep {id, keep} ou
         forget {id} ; l'état suit dans sdr_state.capture. */
      if (!this.connected) return { ok: false, reason: "sdr_unavailable" };
      return this.sdr("capture", Object.assign({}, extra || {}, { op: op }));
    }

    async sdrCaptureDownload(onProgress, id) {
      /* Dernier fichier .orxa, par morceaux de 30 ko (un message du canal de données ne dépasse pas 64 ko), quatre
         demandes à la fois : { ok, name, bytes } ou le refus. */
      const which = typeof id === "string" && id ? { id: id } : {};     // capture sauvegardée (lot AN4c) ou la dernière
      const first = await this.sdr("capture", Object.assign({ op: "part", part: 0 }, which));
      if (!first || !first.ok || !first.data) return first;
      const total = first.data.parts, parts = new Array(total);
      parts[0] = decodeBase64(first.data.data);
      let next = 1, done = 1, failed = null;
      const worker = async () => {
        while (next < total && !failed) {
          const i = next++;
          const res = await this.sdr("capture", Object.assign({ op: "part", part: i }, which));
          if (!res || !res.ok || !res.data || res.data.size !== first.data.size) { failed = res || { ok: false }; return; }
          parts[i] = decodeBase64(res.data.data);
          done++;
          if (onProgress) onProgress(Math.round(100 * done / total));
        }
      };
      await Promise.all([worker(), worker(), worker(), worker()]);
      if (failed) return failed.ok === false && failed.reason ? failed : { ok: false, reason: "sdr_error" };
      const bytes = new Uint8Array(parts.reduce((n, p) => n + p.length, 0));
      let at = 0;
      for (const p of parts) { bytes.set(p, at); at += p.length; }
      if (bytes.length !== first.data.size) return { ok: false, reason: "sdr_error" };
      return { ok: true, name: String(first.data.name || "capture.orxa").replace(/[^\w.-]/g, "_"), bytes: bytes };
    }

    async sdrCaptureUpload(bytes, name, masks, onProgress) {
      /* Analyse refaite sur un fichier .orxa de cet appareil (lot AN4e) : envoyé par morceaux de 30 ko, UN à la fois
         (limite de messages par seconde de la station), puis « reprocess ». { ok, … } ou le refus. */
      if (!this.connected) return { ok: false, reason: "sdr_unavailable" };
      if (!(bytes instanceof Uint8Array) || !bytes.length || bytes.length > CAPTURE_MAX_BYTES) return { ok: false, reason: "sdr_capture_bad" };
      const parts = Math.ceil(bytes.length / CAPTURE_PART);
      for (let k = 0; k < parts; k++) {
        const chunk = bytes.subarray(k * CAPTURE_PART, (k + 1) * CAPTURE_PART);
        const res = await this.sdr("capture", { op: "upload", part: k, parts: parts, size: bytes.length, data: encodeBase64(chunk) });
        if (!res || !res.ok) return res || { ok: false, reason: "sdr_error" };
        if (onProgress) onProgress(Math.round(100 * (k + 1) / parts));
      }
      return this.sdr("capture", { op: "reprocess", source: "upload", masks: masks, name: String(name || "").slice(0, 80) });
    }

    async sdrSet(args) {
      /* Réglages du SDR, vérifiés ici avec les mêmes limites que la station (sdr.js) avant l'envoi. */
      const sx = typeof root !== "undefined" && root.TrxSdr ? root.TrxSdr : null;
      const problem = sx ? sx.checkSettings(args) : "";
      if (problem) return { ok: false, reason: "sdr_invalid", detail: problem };
      const res = await this.sdr("set", args);
      if (res.ok && res.data) { this.sdrState = Object.assign({ kind: "sdr_state" }, res.data); if (this.ui.sdrState) this.ui.sdrState(this.sdrState); }
      return res;
    }

    async friends(action, args) {
      /* Présence de groupe « Amis » (fonction « friends », docs/protocole.md § 16) : relayée au module « presence »,
         qui n'agit jamais sur le poste ; réponse { ok, action, data } ou { ok: false, reason, detail }. */
      return this.send("friends", { action: action, args: args || {} });
    }

    _friendsStart(hello) {
      this.friendsOffered = !!(hello && Array.isArray(hello.features) && hello.features.includes("friends")
                               && hello.role !== "listener");
      this.friendsView = null;
      this.friendsAt = 0;
      this.friendsBackPoint = null;
      if (this.ui.friends) this.ui.friends(null);
      if (this.friendsOffered) this.friendsRefresh().catch(() => {});
    }

    async friendsRefresh() {
      /* Relit la vue (groupes, membres déjà déchiffrés par la station) ; appelée à la connexion, sur l'avis
         « friends_changed » et par la page quand le bloc est affiché. */
      if (!this.friendsOffered || !this.connected) return null;
      const res = await this.friends("view");
      if (res && res.ok && res.data && typeof res.data === "object") {
        this.friendsView = res.data;
        this.friendsAt = this.env.now();
        if (this.ui.friends) this.ui.friends(this.friendsView);
      }
      return res;
    }

    async friendsAction(action, args) {
      /* Action de l'opérateur (créer, inviter, rejoindre, partage…) ; refus écrit au journal, vue relue après un succès. */
      const res = await this.friends(action, args);
      if (res && res.ok) this.friendsRefresh().catch(() => {});
      else this.ui.log(I18N.t("rigsession.friends_refused", { detail: reasonText(res && res.reason, res && res.detail, res && res.ort) }), "warn");
      return res;
    }

    async journal(action, args) {
      /* Journal de trafic (fonction « journal », docs/protocole.md § 26, lot J5) : relayé au module « journal », qui
         n'agit jamais sur le poste ; réponse { ok, action, data } ou { ok: false, reason, detail }. */
      return this.send("journal", { action: action, args: args || {} });
    }

    async ft8Set(on) {
      /* Mode FT8 de la STATION (fonction « ft8 », docs/protocole.md § 31) : en entrant, la station met le poste dans le
         mode numérique et sur la fréquence FT8 de la bande ; en sortant, poste inchangé. Opérateurs seulement. */
      if (!this.connected || !this.ft8Offered) return { ok: false, reason: "ft8_unavailable" };
      return this.send("ft8_set", { on: !!on });
    }

    refusalText(code, detail) {
      /* Texte d'un refus de la station (catalogue client.*), code inconnu compris. */
      return typeof code === "string" && code ? reasonText(code, detail) : I18N.t("refus._inconnu", { code: "?" });
    }

    cutText(code) { return cutText(code); }

    // ---- étalonnage de l'émission numérique (lot N4a, docs/protocole.md § 32) : mêmes commandes et gardes que
    // l'application. L'étalonnage est UNE émission de cette page (la station règle, émet, mesure et remet tout).

    _digitalRender() { if (this.ui.digitalCal) { try { this.ui.digitalCal(); } catch (e) { /* affichage seulement */ } } }

    async digitalCalibrate() {
      if (!this.connected || !this.digitalCalOffered || DCAL.running(this.digitalCal)) return null;
      const p = this._ptt();
      if (!this.armed) { this.ui.log(I18N.t("digitalcal.page_arm_first"), "warn"); return null; }
      if (p && p.state !== "RX") { this.ui.log(I18N.t("digitalcal.tx_busy", { owner: p.owner || "?" }), "warn"); return null; }
      this.hbUntil = this.env.now() + HEARTBEAT_GRACE_MS;            // battements dès la demande, puis tout l'essai
      this.digitalCal = DCAL.progress({ state: "sending" });
      this._digitalRender();
      let res;
      try { res = await this.send("digital_calibrate"); } catch (e) { res = { ok: false, reason: "timeout" }; this.stop().catch(() => {}); }   // sans réponse : STOP
      if (!res || !res.ok) {
        this.hbUntil = 0;
        this.digitalCal = DCAL.progress({ state: "failed", reason: (res && res.reason) || "", detail: (res && res.detail) || "" });
        this.ui.log(I18N.t("digitalcal.refused", { detail: reasonText(res && res.reason, res && res.detail, res && res.ort) }), "warn");
      }
      this._digitalRender();
      return res;
    }

    async digitalCheck() {
      /* Contrôle des réglages du poste avant une émission numérique : LECTURE SEULE à la station. */
      if (!this.connected || !this.digitalCheckOffered || DCAL.running(this.digitalCal)) return null;
      if (this.digitalCheckResult && this.digitalCheckResult.checking) return null;
      this.digitalCheckResult = { checking: true, ok: false, reason: "", detail: "", changed: [], warnings: [], atMs: 0 };
      this._digitalRender();
      let res;
      try { res = await this.send("digital_check"); } catch (e) { res = { ok: false, reason: "timeout" }; }
      this.digitalCheckResult = DCAL.check(res, this.env.epoch ? this.env.epoch() : Date.now());
      const cal = DCAL.calState(res && res.calibration);
      if (cal) this.digitalCalState = cal;
      this._digitalRender();
      return res;
    }

    async digitalModLevelSet() {
      /* « Mettre USB MOD Level à 50 % » : bouton EXPRÈS après confirmation ; en réception seulement (la station le
         revérifie sous le verrou de l'émission) ; jamais pendant un étalonnage. */
      if (!this.connected || !this.modLevelOffered || !this.digitalModLevel || this.digitalModLevel.writable !== true) return null;
      const p = this._ptt();
      if ((p && p.state !== "RX") || DCAL.running(this.digitalCal)) return null;
      if (this.modLevelSetResult && this.modLevelSetResult.sending) return null;
      this.modLevelSetResult = { sending: true };
      this._digitalRender();
      let res;
      try { res = await this.send("digital_mod_level_set"); } catch (e) { res = { ok: false, reason: "timeout" }; }
      this.modLevelSetResult = DCAL.modLevelSet(res);
      const cal = DCAL.calState(res && res.calibration);
      if (cal) this.digitalCalState = cal;
      const label = this.digitalModLevel.label || "";
      if (res && res.ok) {
        this.digitalCheckResult = null; this.digitalCal = null;        // ancien contrôle et ancien avis caducs
        this.ui.log(DCAL.modLevelSetText(this.modLevelSetResult, label, (c, d) => this.refusalText(c, d)), "");
        this._digitalRender();
        if (this.modLevelSetResult.changed) this.digitalCheck().catch(() => {});   // niveau changé : contrôle refait aussitôt
      } else {
        this.ui.log(I18N.t("digitalcal.mod_set_refused", { detail: reasonText(res && res.reason, res && res.detail, res && res.ort) }), "warn");
        this._digitalRender();
      }
      return res;
    }

    digitalCalDismiss() { if (!DCAL.running(this.digitalCal)) { this.digitalCal = null; this._digitalRender(); } }

    // ---- émission FT8 (lot W5b, docs/protocole.md § 33) : mêmes commandes et mêmes gardes que l'application.
    // Rien n'émet ici : chaque créneau est une prise d'émission NORMALE décidée et vérifiée par la station.

    ft8ArmedByMe() {
      const tx = this.state && this.state.ft8 && this.state.ft8.tx;
      return !!(tx && typeof tx === "object" && tx.armed === true && this.clientId && tx.owner === this.clientId);
    }

    /* Armement demandé ou en cours pour cette page : battements, et STOP à la moindre coupure côté page. */
    ft8TxActive() { return !!this.ft8Arming || this.ft8ArmedByMe(); }

    _ft8TxUsable() {
      return !!this.connected && !!this.ft8TxOffered && !!(this.state && this.state.ft8 && this.state.ft8.on === true);
    }

    async ft8Arm(txHz) {
      /* « Armer FT8 » : N'ÉMET RIEN ; la station vérifie et réserve le FT8 pour cette page. « Émission autorisée »
         exigée (même double sécurité que le PTT) ; battements dès la demande. */
      if (!this._ft8TxUsable() || this.ft8TxActive()) return null;
      if (!this.armed) { this.ui.log(I18N.t("ft8.page_arm_first"), "warn"); return null; }
      const p = this._ptt();
      if (p && p.state !== "RX") { this.ui.log(I18N.t("rigsession.tx_busy", { owner: p.owner || "?" }), "warn"); return null; }
      const hz = Math.max(200, Math.min(2900, Math.round(Number(txHz) || 1500)));
      this.ft8Arming = true;
      this.hbUntil = this.env.now() + HEARTBEAT_GRACE_MS;
      let res;
      let lost = false;
      try { res = await this.send("ft8_arm", { tx_hz: hz, origin: "web" }); } catch (e) { res = { ok: false, reason: "timeout" }; lost = true; }   // origin : statistiques
      this.ft8Arming = false;
      if (lost && this.connected) this.send("ft8_stop").catch(() => {});   // sans réponse : dans le doute, désarmé (fail-safe)
      if (res && res.ok) this.hbUntil = this.env.now() + HEARTBEAT_GRACE_MS;   // jusqu'à l'état qui montre l'armement
      else { this.hbUntil = 0; this.ui.log(I18N.t("ft8.tx_refused_log", { detail: reasonText(res && res.reason, res && res.detail, res && res.ort) }), "warn"); }
      return res;
    }

    async ft8Send(message, parity) {
      /* UN message au prochain créneau de la parité donnée (remplace le message en attente). */
      if (!this._ft8TxUsable() || !this.ft8ArmedByMe()) return null;
      const text = String(message || "").toUpperCase().trim().split(/\s+/).filter((w) => w).join(" ").slice(0, 40);
      if (!text) return null;
      return this.send("ft8_send", { message: text, parity: parity === 1 ? 1 : 0 });
    }

    async ft8QsoCq(parity) {
      /* QSO enchaîné par la station, appel CQ ; un seul QSO à la fois. */
      if (!this._ft8TxUsable() || !this.ft8QsoOffered || !this.ft8ArmedByMe() || this._ft8QsoRunning()) return null;
      return this.send("ft8_qso", { cq: "", parity: parity === 1 ? 1 : 0 });
    }

    async ft8QsoReply(row) {
      /* QSO enchaîné en réponse à un message décodé : la station le retrouve dans SES décodages (jamais un texte de la page). */
      if (!this._ft8TxUsable() || !this.ft8QsoOffered || !this.ft8ArmedByMe() || this._ft8QsoRunning()) return null;
      if (!row || !Number.isFinite(row.startMs) || typeof row.msg !== "string" || !row.msg) return null;
      return this.send("ft8_qso", { reply_to: { start_ms: row.startMs, msg: row.msg.slice(0, 40) } });
    }

    _ft8QsoRunning() {
      const q = this.state && this.state.ft8 && this.state.ft8.tx && this.state.ft8.tx.qso;
      return !!(q && typeof q === "object" && q.done === false);
    }

    async ft8StopAfter() {
      /* L'émission en cours va à son terme, puis désarmé. */
      if (!this._ft8TxUsable() || !this.ft8ArmedByMe()) return null;
      return this.send("ft8_stop_after");
    }

    async ft8Stop() {
      /* STOP du FT8 : émission en cours coupée net, désarmé. Envoyé dès que la page a armé ou demandé l'armement. */
      if (!this.connected || !this.ft8TxOffered || !this.ft8TxActive()) return null;
      this.hbUntil = 0;
      return this.send("ft8_stop");
    }

    async sstv(action, args) {
      /* Réception SSTV (fonction « sstv », docs/protocole.md § 30) : OPÉRATEURS ; set {on}, gallery, keep, delete.
       * Réception seule : rien n'agit sur le poste. `set` lit aussi l'émission SSTV (champ `tx`, § 30.1) : sortir du
       * mode SSTV coupe une image en cours (STOP d'abord) et oublie l'autorisation du TOT et l'image. */
      const a = args || {};
      if (action === "set" && a.on !== true) {
        if (this.sstvTx.isSending) await this.sstvTxStop().catch(() => {});
        this.sstvOn = false; this.sstvTx.left(); this._sstvTxRender();
      }
      const res = await this.send("sstv", { action: action, args: a });
      if (action === "set" && a.on === true) {
        this.sstvTx.left();
        this.sstvOn = !!(res && res.ok);
        if (this.sstvOn) this.sstvTx.onStatus(res.tx, this.clientId);
        this._sstvTxRender();
      }
      return res;
    }

    // ---- émission SSTV (lot SS7, docs/protocole.md § 30.1) : mêmes commandes et mêmes gardes que l'application.
    // Envoyer la photo n'émet rien ; « Émettre l'image » est UNE prise d'émission normale vérifiée par la station.

    _sstvTxRender(kind) { if (this.ui.sstvTx) { try { this.ui.sstvTx(kind || "render"); } catch (e) { /* affichage seulement */ } } }

    sstvTxView() { return this.sstvTx.view(); }

    digitalRigMode() { return this.digitalMode || ""; }

    sstvTxClearReason() { this.sstvTx.reason = ""; this._sstvTxRender(); }

    _sstvTxUsable() { return !!this.connected && !!this.sstvTxOffered && !!this.sstvOn && this.sstvTx.offered; }

    _sstvRefused(res) {
      this.ui.log(I18N.t("sstvtx.refused_log", { detail: reasonText(res && res.reason, res && res.detail, res && res.ort) }), "warn",
                  helpLink("refus." + ((res && res.reason) || "")));
    }

    async sstvTxPrepare(mode, bytes) {
      /* Image composée (PNG à la taille du mode) : envoyée à la station par morceaux, un à la fois. N'ÉMET RIEN. */
      if (!this._sstvTxUsable() || this.sstvTx.isSending || !(bytes instanceof Uint8Array)) return null;
      const parts = this.sstvTx.prepare(mode, bytes, encodeBase64(bytes));
      this._sstvTxRender();
      if (!parts) return null;
      const token = this.sstvTx.upToken;
      let res = null;
      for (let part = 0; part < parts.length; part += 1) {
        if (this.sstvTx.upToken !== token || this.sstvTx.upMode !== mode) return null;   // photo remplacée, mode SSTV quitté
        try { res = await this.send("sstv_upload", { mode: mode, part: part, parts: parts.length, data: parts[part] }); }
        catch (e) { if (this.sstvTx.upToken === token) this.sstvTx.onTimeout("sstv_upload"); this._sstvTxRender(); return null; }
        if (this.sstvTx.upToken !== token) return null;
        this.sstvTx.onResult("sstv_upload", part, res, this.clientId, (r) => reasonText(r && r.reason, r && r.detail, r && r.ort));
        if (!res || !res.ok) this._sstvRefused(res);
        this._sstvTxRender();
        if (!res || !res.ok || res.ready === true) return res;
      }
      return res;
    }

    async sstvTxAck() {
      /* « Autoriser » dans la fenêtre du TOT réservé (une fois au passage en mode SSTV) ; le réglage du TOT ne change pas. */
      if (!this._sstvTxUsable()) return null;
      this.sstvTx.ackSent();
      this._sstvTxRender();
      let res;
      try { res = await this.send("sstv_tot_ack"); } catch (e) { res = { ok: false, reason: "timeout" }; }
      this.sstvTx.onResult("sstv_tot_ack", 0, res, this.clientId, (r) => reasonText(r && r.reason, r && r.detail, r && r.ort));
      if (!res || !res.ok) this._sstvRefused(res);
      this._sstvTxRender();
      return res;
    }

    sstvTxDecline() { this.sstvTx.declineAck(); this._sstvTxRender(); }
    sstvTxAskAgain() { this.sstvTx.askAgain(); this._sstvTxRender(); }

    async sstvTxSend(mode) {
      // « Émettre l'image » : « Émission autorisée » exigée (même double sécurité que le PTT), réception d'abord ;
      // battements dès la demande et toute l'image. Sans réponse : STOP (dans le doute, pas d'émission).
      if (!this._sstvTxUsable() || this.sstvTx.isSending) return null;
      if (!this.armed) { this.ui.log(I18N.t("sstvtx.page_arm_first"), "warn"); return null; }
      const p = this._ptt();
      if (p && p.state !== "RX") { this.ui.log(I18N.t("rigsession.tx_busy", { owner: p.owner || "?" }), "warn"); return null; }
      this.sstvTx.sendSent();
      this.hbUntil = this.env.now() + SSTV_SEND_TIMEOUT_MS;
      this._sstvTxRender();
      let res = null;
      try { res = await this.send("sstv_send", { mode: String(mode), origin: "web" }, SSTV_SEND_TIMEOUT_MS); }   // origin : statistiques
      catch (e) {
        this.sstvTx.onTimeout("sstv_send");
        this.hbUntil = 0;
        if (this.connected) this.send("sstv_stop").catch(() => {});
        this._sstvTxRender();
        return null;
      }
      this.sstvTx.onResult("sstv_send", 0, res, this.clientId, (r) => reasonText(r && r.reason, r && r.detail, r && r.ort));
      if (!res || !res.ok) { this.hbUntil = 0; this._sstvRefused(res); }
      this._sstvTxRender();
      return res;
    }

    async sstvTxStop() {
      /* STOP de l'image : son coupé net, retour en réception. Envoyé même sans état connu (fail-safe). */
      if (!this.connected || !this.sstvTxOffered) return null;
      this.hbUntil = 0;
      let res;
      try { res = await this.send("sstv_stop"); } catch (e) { return null; }
      if (res && res.ok) this.sstvTx.onStatus(res.tx, this.clientId);
      this._sstvTxRender();
      return res;
    }

    _onSstvTx(msg) {
      this.sstvTx.onMessage(msg, (c) => cutText(c));
      if (msg.event === "start") this.ui.log(I18N.t("sstvtx.start_log", { mode: this.sstvTx.sendingLabel }), "");
      else if (msg.event === "alert" && typeof msg.alert === "string") this.ui.log(msg.alert.slice(0, 300), "warn");
      else if (msg.event === "end") {
        this.hbUntil = 0;
        if (this.sstvTx.endText) this.ui.log(this.sstvTx.endText, this.sstvTx.endBad ? "warn" : "");
      }
      this._sstvTxRender();
    }

    async sstvImage(image) {
      /* Image PNG de la galerie de la station, réunie à partir de ses morceaux (36 000 octets chacun) ; null si
       * la station refuse (image effacée entre-temps). */
      const chunks = [];
      let parts = 1;
      for (let part = 0; part < parts; part += 1) {
        const res = await this.send("sstv", { action: "image", args: { image: image, part: part } });
        if (!res || !res.ok || typeof res.data !== "string") return null;
        parts = Math.max(1, Math.min(100, Number(res.parts) || 1));
        chunks.push(decodeBase64(res.data));
      }
      const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
      let at = 0;
      for (const c of chunks) { out.set(c, at); at += c.length; }
      return out;
    }

    async sstvTemplate(template) {
      /* Gabarit SSTV de la station (PNG avec transparence, lot SS3), réuni à partir de ses morceaux ; null si refusé. */
      const chunks = [];
      let parts = 1;
      for (let part = 0; part < parts; part += 1) {
        const res = await this.send("sstv", { action: "template", args: { template: template, part: part } });
        if (!res || !res.ok || typeof res.data !== "string") return null;
        parts = Math.max(1, Math.min(20, Number(res.parts) || 1));
        chunks.push(decodeBase64(res.data));
      }
      const out = new Uint8Array(chunks.reduce((n, c) => n + c.length, 0));
      let at = 0;
      for (const c of chunks) { out.set(c, at); at += c.length; }
      return out;
    }

    async sstvTemplateUpload(name, bytes, progress) {
      /* Envoi d'un gabarit (PNG) par morceaux de 48 000 caractères base64, un à la fois et dans l'ordre (lot SS3) ;
       * la station le vérifie au dernier morceau. Réponse du dernier morceau, ou le premier refus. */
      const b64 = encodeBase64(bytes);
      const parts = Math.ceil(b64.length / 48000);
      if (parts < 1 || parts > 9) return { ok: false, reason: "sstv_template_size" };
      let res = null;
      for (let part = 0; part < parts; part += 1) {
        res = await this.send("sstv", { action: "template_upload",
                                        args: { name: name, part: part, parts: parts, data: b64.slice(part * 48000, (part + 1) * 48000) } });
        if (!res || !res.ok) return res || { ok: false, reason: "sstv_unavailable" };
        if (progress) progress(Math.round(100 * (part + 1) / parts));
      }
      return res;
    }

    async cattrace(action, args) {
      /* Traceur CAT (fonction « cattrace », docs/protocole.md § 27) : ADMINISTRATEURS, lecture seule ; réponse
         { ok, action, data } ou { ok: false, reason, detail }. */
      return this.send("cattrace", { action: action, args: args || {} });
    }

    _journalStart(hello) {
      /* Opérateurs seulement : la rubrique se montre si la station annonce la fonction ; `info` lu à la connexion. */
      this.journalOffered = !!(hello && Array.isArray(hello.features) && hello.features.includes("journal")
                               && hello.role !== "listener");
      this.journalInfo = null;
      this.journalDraftsBy = {};
      if (this.ui.journal) this.ui.journal("reset");
      if (this.journalOffered) this.journalRefreshInfo().catch(() => {});
    }

    async journalRefreshInfo() {
      if (!this.journalOffered || !this.connected) return null;
      const res = await this.journal("info");
      if (res && res.ok) {
        this.journalInfo = res.data && typeof res.data === "object" ? res.data : {};
        if (this.ui.journal) this.ui.journal("info");
      }
      return res;
    }

    _journalDrafts(data) {
      /* Message du module à chaque changement : brouillons en attente d'une activité. */
      if (!this.journalOffered || (data.activity !== "ra" && data.activity !== "cb")) return;
      this.journalDraftsBy[data.activity] = Array.isArray(data.drafts) ? data.drafts : [];
      if (this.ui.journal) this.ui.journal("drafts", data);
    }

    async diffusion(action, args) {
      /* Diffusion en direct (fonction « diffusion », docs/protocole.md § 20) : relayée au module « diffusion », qui
         n'agit jamais sur le poste ; réponse { ok, action, data } ou { ok: false, reason, detail, ort }. */
      return this.send("diffusion", { action: action, args: args || {} });
    }

    async monitoring(action, args) {
      /* Monitoring inter-stations (fonction « monitoring », docs/protocole.md § 19) : relayé au module « monlink », qui
         n'agit jamais sur le poste ; réponse { ok, action, data } ou { ok: false, reason, detail, ort }. */
      return this.send("monitoring", { action: action, args: args || {} });
    }

    _monitoringStart(hello) {
      this.monitoringOffered = !!(hello && Array.isArray(hello.features) && hello.features.includes("monitoring")
                                  && hello.role !== "listener");
      this.monitoringView = null;
      if (this.ui.monitoring) this.ui.monitoring(null);
      if (this.monitoringOffered) this.monitoringRefresh().catch(() => {});
    }

    async monitoringRefresh() {
      /* Relit la vue du module (liaisons, dernières nouvelles) ; à la connexion, après une action, et toutes les 15 s
         quand la rubrique est ouverte. */
      if (!this.monitoringOffered || !this.connected) return null;
      const res = await this.monitoring("view");
      if (res && res.ok && res.data && typeof res.data === "object") {
        this.monitoringView = res.data;
        if (this.ui.monitoring) this.ui.monitoring(this.monitoringView);
      }
      return res;
    }

    async monitoringAction(action, args) {
      /* Action de l'opérateur (inviter, rejoindre, confirmer, demander, répondre…) ; refus écrit au journal avec son
         code, vue relue après un succès. */
      const res = await this.monitoring(action, args);
      if (res && res.ok) this.monitoringRefresh().catch(() => {});
      else this.ui.log(I18N.t("rigsession.monitoring_refused", { detail: reasonText(res && res.reason, res && res.detail, res && res.ort) }), "warn");
      return res;
    }

    async monitoringReport(peer) {
      /* Dernier rapport de dépannage reçu de `peer`, par morceaux (un message du canal de données ne dépasse pas
         64 ko) : { ok, name, bytes } ou le refus. */
      const first = await this.monitoring("report_part", { peer: peer, part: 0 });
      if (!first || !first.ok || !first.data) return first;
      const parts = [first.data.data];
      for (let i = 1; i < first.data.parts; i++) {
        const res = await this.monitoring("report_part", { peer: peer, part: i });
        if (!res || !res.ok || !res.data) return res;
        parts.push(res.data.data);
      }
      const mx = typeof root !== "undefined" && root.TrxMonitoring ? root.TrxMonitoring : null;
      const bytes = mx ? mx.joinParts(parts) : null;
      if (!bytes || bytes.length !== first.data.size) return { ok: false, reason: "report_incomplete", detail: I18N.t("client.report_incomplete") };
      return { ok: true, name: first.data.name, bytes: bytes };
    }

    async friendsQsy(member) {
      /* QSY vers un ami, APRÈS confirmation de l'opérateur (la page l'a demandée) : jamais pendant l'émission ;
         la station retient d'abord la fréquence et le mode actuels (bouton « Retour »), puis mode et fréquence
         partent par les commandes habituelles, avec leurs règles. Jamais d'émission. */
      if (this._ptt() && this._ptt().state !== "RX") { this.ui.log(reasonText("tx_active"), "warn"); return { ok: false, reason: "tx_active" }; }
      if (!member || !Number.isFinite(member.f) || !member.m) return { ok: false, reason: "invalid_params" };
      const mark = await this.friends("qsy_mark");
      if (mark && mark.ok && mark.data && mark.data.back) this.friendsBackPoint = mark.data.back;
      const res = await this.qsy(member.f, member.m);
      if (this.ui.friends) this.ui.friends(this.friendsView);
      return res;
    }

    async friendsBack() {
      /* « Retour » : fréquence et mode d'avant le premier QSY vers un ami (rendus une fois par la station). */
      if (this._ptt() && this._ptt().state !== "RX") { this.ui.log(reasonText("tx_active"), "warn"); return { ok: false, reason: "tx_active" }; }
      const res = await this.friends("qsy_back");
      const back = res && res.ok && res.data ? res.data.back : null;
      this.friendsBackPoint = null;
      if (this.ui.friends) this.ui.friends(this.friendsView);
      if (!back || !Number.isFinite(back.freq)) return { ok: false, reason: "no_back" };
      return this.qsy(back.freq, back.mode || null);
    }

    async hostInfo() {
      /* Synthèse du matériel de la station (opérateurs) : rubriques déjà rédigées par la station, affichées telles quelles. */
      const res = await this.send("host_info");
      return res && res.ok && Array.isArray(res.sections) ? res.sections : null;
    }

    async reopenListeners() {
      const res = await this.send("listeners_reopen");
      this.ui.log(res.ok ? I18N.t("client.listeners_reopened") : (res.detail || refusalOnly(res.reason) || res.reason), res.ok ? "" : "warn");
      return res;
    }

    async setSpectrum(name, value) {
      /* Réglage du spectre du poste (mode, span, ref, speed) : refusé par la station pendant l'émission ; relu sur le poste. */
      const res = await this.send("spectrum_set", { name: name, value: value });
      if (res.ok && this.state && this.state.spectrum) this.state.spectrum.settings = res.settings || this.state.spectrum.settings;
      if (!res.ok) this.ui.log(reasonText(res.reason, res.detail, res.ort), "warn", helpLink("refus." + res.reason));
      return res;
    }

    async applyMicProfile(profile, custom) {
      /* Profil du micro changé en cours de liaison : appliqué au micro tout de suite si le navigateur le permet. */
      const wanted = micConstraints(profile, custom);
      if (!this.rawMic || !this.rawMic.applyConstraints) return false;
      try {
        await this.rawMic.applyConstraints(wanted);
        this.ui.log(I18N.t("client.mic_applied", { echo: wanted.echoCancellation ? I18N.t("client.mic_echo_on") : I18N.t("client.mic_echo_off"),
                                                   noise: wanted.noiseSuppression ? I18N.t("client.mic_noise_on") : I18N.t("client.mic_noise_off") }), "");
        return true;
      } catch (e) {
        this.ui.log(I18N.t("client.mic_next_connection", { error: e && e.message ? e.message : e }), "warn");
        return false;
      }
    }

    watchSpectrum(on) {
      /* Vue HF ouverte ou fermée : la station n'envoie les balayages QUE pendant que la vue est affichée
         (données mobiles). Hors liaison : rien à faire, une nouvelle connexion part sans abonnement. */
      this._spectrumWatch = !!on;
      return this._sendSpectrumWatch(!!on && !this._pageHidden);
    }

    _sendSpectrumWatch(on) {
      if (!this.dc || this.dc.readyState !== "open") return Promise.resolve({ ok: false, reason: "not_connected" });
      return this.send("spectrum_watch", { on: on }).catch(() => ({ ok: false }));
    }

    onVisibility(hidden) {               // un navigateur en arrière-plan ralentit ses minuteries : on coupe avant
      if (hidden && this._mineActive()) {
        this.ui.log(I18N.t("client.page_hidden_tx"), "warn");
        this.stop().catch(() => {});
      }
      if (hidden && DCAL.running(this.digitalCal) && !this._mineActive()) {   // étalonnage pas encore en émission : arrêté aussi
        this.ui.log(I18N.t("client.page_hidden_tx"), "warn");
        this.stop().catch(() => {});
      }
      if (hidden && this.ft8TxActive()) {
        this.ui.log(I18N.t("ft8.page_hidden"), "warn");
        this.ft8Stop().catch(() => {});
      }
      if (hidden && this.sstvTx.isSending) {
        this.ui.log(I18N.t("sstvtx.page_hidden"), "warn");
        this.sstvTxStop().catch(() => {});
      }
      const wasHidden = !!this._pageHidden;
      this._pageHidden = !!hidden;
      if (this._spectrumWatch && wasHidden !== this._pageHidden) this._sendSpectrumWatch(!hidden);   // écran éteint, vue HF ouverte : plus de balayages
      if (!hidden) { this._acquireWakeLock(); this.onNetworkOnline(); }   // le navigateur a relâché le verrou ; au retour de la page, on retente sans attendre
    }
  }

  const SPECTRUM_HEADER = 16;

  function parseSpectrumFrame(data) {
    /* Trame du canal « spectrum » (voir trxstation/spectrum/frame.py) ; null si illisible. */
    let bytes = null;
    if (data instanceof ArrayBuffer) bytes = new Uint8Array(data);
    else if (data && data.buffer instanceof ArrayBuffer && typeof data.byteLength === "number") bytes = new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
    if (!bytes || bytes.length <= SPECTRUM_HEADER || bytes[0] !== 1) return null;
    const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
    const lowHz = view.getUint32(8, true), highHz = view.getUint32(12, true);
    if (!(highHz > lowHz)) return null;
    return { mode: bytes[1], outOfRange: (bytes[2] & 1) === 1, seq: view.getUint32(4, true), lowHz, highHz,
             points: bytes.subarray(SPECTRUM_HEADER) };
  }

  // Tables de textes : relues à chaque accès (getters), jamais calculées au chargement du script (catalogues pas encore là).
  const api = { I18N, refusalOnly, TrxClient, formatFrequency, sMeterText, sMeterFraction, levelFraction,
                powerStepsView, powerBannerView, serviceNoticeText, stopHoldChoices, rigSettingsView, get POWER_STEPS_SHOWN() { return powerStepsShown(); },
                get PTT_LABELS() { return pttLabels(); }, get LOCAL_REASONS() { return localReasons(); },
                get CLUSTER_TITLES() { return clusterTitles(); },
                reasonText, cutText, helpLink, parseKilohertz, matchesRigDevice, dataModeHint, dataModeFor, DATA_MODES, get MODE_LABELS() { return modeLabels(); },
                modeLabel, txModeHint, formatIcomFrequency, shortMode, sortMemories, chooseLayout, preampText, AGC_LABELS,
                squelchMarkerFraction, squelchCal, squelchCalDb, squelchSText, formatWidth, filterLabel, nearestIndex, AGC_CYCLE, filterSteps, quickWidths, nextWidth, nearestStep,
                POWER_STEPS, powerLabel, nextPower, parseFrequencyEntry, frequencyDigits, nudgedFrequency, STEPS_HZ, BANDS, bandOf, adaptMode, orderModes, pillModeTarget, localView, tempView, versionLabel, formatProblemReport, clusterStatusView, bandSpotLevels,
                loadBandMemory, rememberBand, bandTarget, get LOSS_REASONS() { return lossReasons(); }, describeLoss, lossSummary, loadLosses, MAX_LOSSES,
                LINK_ALERTS, ALERT_VOLUMES, alertVolume, alertDurationMs, parseSpectrumFrame, clarifierView, clarifierText,
                indicatorsView, hostView, vfoLabel, preampNumber, favoriteBands, get MIC_PROFILES() { return micProfiles(); }, micConstraints, micErrorText, ALC_OVERLOAD,
                LISTENER_COMMANDS, presenceView, durationText, get BREIZH_STATES() { return breizhStates(); }, breizhView,
                get FREEDV_ENGINE() { return freedvEngine(); }, freedvView, freedvStars,
                freedvActivityView, freedvQsyMode, freedvFreqText,
                get NET_DIAGNOSES() { return netDiagnoses(); }, get NET_TYPES() { return netTypes(); }, get NET_LEVELS() { return netLevels(); },
                netView, netStatsModel, vpnText, netDuration };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; } else { root.TrxWeb = api; }
})(typeof window !== "undefined" ? window : globalThis);
