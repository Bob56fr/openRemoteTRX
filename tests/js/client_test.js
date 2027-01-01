// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Tests de la logique du client web (TrxClient) avec un faux navigateur : `node tests/js/client_test.js`
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");
const web = require(path.join(__dirname, "../../trxstation/gateway/api/static/client.js"));

class FakeDC {
  constructor() { this.readyState = "open"; this.sent = []; this.onmessage = null; this.onclose = null; }
  send(text) { this.sent.push(JSON.parse(text)); }
  close() { this.readyState = "closed"; }
}
class FakePC {
  constructor() { this.tracks = []; this.transceivers = []; this.dc = null; this.connectionState = "new";
                  this.localDescription = null; this.remote = null; this.closed = false; }
  addTrack(track) { this.tracks.push(track); }
  addTransceiver(kind, opts) { this.transceivers.push({ kind, opts }); }
  createDataChannel(label, opts) {
    const ch = new FakeDC(); ch.label = label; ch.opts = opts;
    this.channels = Object.assign(this.channels || {}, { [label]: ch });
    if (label === "control") this.dc = ch;
    return ch;
  }
  async createOffer() { return { sdp: "v=0 offre", type: "offer" }; }
  async setLocalDescription(d) { this.localDescription = d; }
  async setRemoteDescription(d) { this.remote = d; }
  close() { this.closed = true; this.connectionState = "closed"; }
}

function makeWorld(overrides) {
  const mic = { enabled: true, stopped: false, label: "Microphone (Realtek HD Audio Mic input)", stop() { this.stopped = true; } };
  const intervals = [], timeouts = [];
  let clock = 1000;
  const locks = [];
  const store = new Map();
  const env = Object.assign({
    store, online: true, visible: true,
    storage: { get: (k) => (store.has(k) ? store.get(k) : null), set: (k, v) => { store.set(k, String(v)); } },
    epoch: () => 1700000000000 + (clock - 1000), isOnline: () => env.online, isVisible: () => env.visible,
    pcs: [], offers: [], offerStatus: 200, mic, isSecureContext: true, locks,
    requestWakeLock: async () => {
      const lock = { released: false, listeners: [], addEventListener(type, fn) { this.listeners.push(fn); },
        release() { this.released = true; this.listeners.forEach((f) => f()); return Promise.resolve(); } };
      locks.push(lock); return lock;
    },
    RTCPeerConnection: function (config) { const pc = new FakePC(); pc.config = config; env.pcs.push(pc); return pc; },
    getUserMedia: async (constraints) => { env.constraints = constraints; return { getAudioTracks: () => [mic] }; },
    now: () => clock, advance: (ms) => { clock += ms; },
    tickAll: () => { for (const i of intervals.filter((x) => x.active)) i.f(); },
    setInterval: (f) => { intervals.push({ f, active: true }); return intervals.length - 1; },
    clearInterval: (id) => { intervals[id].active = false; },
    setTimeout: (f) => { timeouts.push({ f, active: true }); return timeouts.length - 1; },
    clearTimeout: (id) => { if (timeouts[id]) timeouts[id].active = false; },
    configs: [], getConfig: async () => ({ ice_servers: ["stun:stun.example.org:3478"], rig_audio: ["Microphone (USB Audio Device)", "Haut-parleurs (USB Audio Device)"] }),
    waitIceComplete: async () => {},
    postOffer: async (body) => { env.offers.push(body); return { status: env.offerStatus, body: { sdp: "v=0 réponse", type: "answer" } }; },
  }, overrides || {});
  env.tick = () => intervals.filter((t) => t.active).forEach((t) => t.f());
  env.activeIntervals = () => intervals.filter((t) => t.active).length;
  env.fireTimeouts = () => timeouts.filter((t) => t.active).forEach((t) => t.f());
  const ui = { statuses: [], logs: [], views: [], armedCalls: [], connectedCalls: [], modeLists: [], rtts: [], streams: [],
    status(text, kind) { this.statuses.push([text, kind]); }, state(v) { this.views.push(v); },
    log(text, level) { this.logs.push([text, level]); }, remoteStream(s, t) { this.streams.push([s, t]); },
    memoryLists: [], memories(list) { this.memoryLists.push(list); },
    lossEvents: [], lossLists: [], lossRecorded(e) { this.lossEvents.push(e); }, losses(l) { this.lossLists.push(l); },
    reconnects: [], reconnecting(info) { this.reconnects.push(info); },
    alerts: [], linkAlert(kind) { this.alerts.push(kind); },
    diags: [], stats() {}, diag(t) { this.diags.push(t); }, rtt(ms) { this.rtts.push(ms); }, modes(l) { this.modeLists.push(l); },
    armed(v) { this.armedCalls.push(v); }, connected(v) { this.connectedCalls.push(v); } };
  const client = new web.TrxClient(env, ui);
  const pc = () => env.pcs[env.pcs.length - 1];
  const dc = () => pc().dc;
  const hello = (extra) => dc().onmessage({ data: JSON.stringify(Object.assign({ type: "hello", protocol: 1, client_id: "phone",
    capabilities: { modes: ["USB", "LSB", "PKTUSB"] }, tx_modes: [] }, extra || {})) });
  const state = (ptt, rig) => dc().onmessage({ data: JSON.stringify({ type: "state",
    ptt: Object.assign({ state: "RX", owner: null, tot_remaining_s: null, tot_warning: false, last_cut_reason: "", fault: "" }, ptt || {}),
    rig: Object.assign({ connected: true, frequency_hz: 14200000, mode: "USB", passband_hz: 2400, strength_db: -12 }, rig || {}),
    audio: { rx_db: -23, tx_db: -90, gate_open: false }, clients: ["phone"] }) });
  const sentCommands = (name) => dc().sent.filter((m) => m.cmd === name);
  const answer = (ok, extra) => { const last = dc().sent.filter((m) => m.id !== undefined).pop();
    dc().onmessage({ data: JSON.stringify(Object.assign({ type: "result", id: last.id, ok }, extra || {})) }); };
  const connected = async (opts) => { await client.connect(Object.assign({ clientId: "phone", password: "mot de passe de test", useMic: true }, opts || {})); hello(); };
  return { env, ui, client, pc, dc, hello, state, sentCommands, answer, connected, mic };
}

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

test("fonctions pures", () => {
  assert.equal(web.formatFrequency(14200000), "14 200 000 Hz");
  assert.equal(web.formatFrequency(null), "—");
  assert.deepEqual([null, 0, 20, -6, -48, -54, -100].map(web.sMeterText), ["—", "S9", "S9+20 dB", "S8", "S1", "S0", "S0"]);
  assert.equal(web.sMeterFraction(60), 1); assert.equal(web.sMeterFraction(-90), 0); assert.equal(web.sMeterFraction(null), 0);
  assert.equal(web.parseKilohertz("14 200,5"), 14200500); assert.equal(web.parseKilohertz("abc"), null);
  assert.equal(web.parseKilohertz("0"), null); assert.equal(web.parseKilohertz("99999999999"), null);
  assert.match(web.reasonText("out_of_band"), /hors des bandes/);
  assert.match(web.reasonText("code_inconnu", "x"), /code_inconnu/);
  // étape 215 : code du catalogue joint par la station, affiché entre crochets ; tout autre texte ignoré
  assert.match(web.reasonText("out_of_band", "", "ORT-5107"), /hors des bandes.* \[ORT-5107\]$/);
  // étape 629 : {detail} d'un refus rempli par le détail de la station (sdr_channels, sstv_busy…)
  assert.match(web.reasonText("sdr_channels", "sstv 14.230 MHz"), /\(sstv 14\.230 MHz\)/);
  assert.doesNotMatch(web.reasonText("sdr_channels", "sstv 14.230 MHz"), /\{detail\}/);
  assert.doesNotMatch(web.reasonText("out_of_band", "", "<b>ORT</b>"), /</);
  assert.doesNotMatch(web.reasonText("out_of_band"), /ORT-/);
  // lot D3 (étape 573) : refus, coupure, échec de connexion -> conclusion du dépanneur (depanneur.js, fabriqué)
  const dep = require(path.join(__dirname, "../../trxstation/gateway/api/static/depanneur.js"));
  assert.equal(web.helpLink("refus.out_of_band", dep, "fr"), dep.url + "#s=cli:web&n=c-tx-bandes");
  assert.equal(web.helpLink("coupure.tot", dep, "de"), dep.url + "#s=cli:web&n=c-tx-tot&l=de");
  assert.equal(web.helpLink("connexion.web", dep, "es"), dep.url + "#s=cli:web&n=cx-web&l=es");
  assert.equal(web.helpLink("coupure.toggle", dep, "fr"), "");        // coupure voulue : rien à dépanner
  assert.equal(web.helpLink("refus.toString", dep, "fr"), "");
  assert.equal(web.helpLink("refus.out_of_band", null, "fr"), "");      // sans la table : pas de lien
  assert.equal(web.cutText("tot"), "durée maximale d'émission atteinte"); assert.equal(web.cutText(""), "");
});

test("identifiant tapé avec des majuscules : la page prend celui de la station (ptt.owner)", async () => {
  const w = makeWorld();
  await w.client.connect({ clientId: "PHONE", password: "mot de passe de test", useMic: true });
  w.hello();                                                   // la station renvoie le vrai compte : « phone »
  assert.equal(w.client.clientId, "phone");
  w.state({ state: "TX", owner: "phone" });
  assert.ok(w.client._mineTx());
});

test("reconnaissance des périphériques du poste", () => {
  const rig = ["Microphone (USB Audio Device)", "Haut-parleurs (USB Audio Device)"];
  assert.equal(web.matchesRigDevice("Microphone (USB Audio Device)", rig), true);
  assert.equal(web.matchesRigDevice("Par défaut - Microphone (USB Audio Device)", rig), true);      // préfixe de Chrome
  assert.equal(web.matchesRigDevice("Default - Haut-parleurs (USB Audio Device)", rig), true);
  assert.equal(web.matchesRigDevice("MICROPHONE (usb audio device)", rig), true);                    // sans casse
  assert.equal(web.matchesRigDevice("Microphone (Realtek HD Audio Mic input)", rig), false);
  assert.equal(web.matchesRigDevice("Voicemeeter Out B1 (VB-Audio Voicemeeter VAIO)", rig), false);
  assert.equal(web.matchesRigDevice("Microphone (USB Audio Device) #2", ["usb audio"]), true);       // réglage partiel côté station
  assert.equal(web.matchesRigDevice("", rig), false); assert.equal(web.matchesRigDevice("x", []), false);
  assert.equal(web.matchesRigDevice("usb", ["Microphone (USB Audio Device)"]), false);               // libellé trop court : pas d'inférence
  assert.equal(web.matchesRigDevice("Micro", null), false);
});

test("noms lisibles des modes et message bloquant quand la station restreint l'émission", () => {
  assert.equal(web.modeLabel("PKTUSB"), "USB-D (données)"); assert.equal(web.modeLabel("USB"), "USB"); assert.equal(web.modeLabel(undefined), "—");
  const allowed = ["PKTUSB", "PKTLSB"], modes = ["USB", "LSB", "PKTUSB", "PKTLSB"];
  assert.match(web.txModeHint("USB", allowed, modes), /Émission impossible en USB.*Passe en USB-D \(données\)/);
  assert.match(web.txModeHint("LSB", allowed, modes), /Passe en LSB-D/);                   // le mode données correspondant
  assert.match(web.txModeHint("CW", allowed, modes), /Passe en USB-D/);                     // sinon le premier autorisé
  assert.equal(web.txModeHint("PKTUSB", allowed, modes), "");                                // déjà autorisé
  assert.equal(web.txModeHint("USB", [], modes), ""); assert.equal(web.txModeHint("USB", undefined, modes), "");   // pas de restriction
  assert.equal(web.txModeHint(undefined, allowed, modes), "");
  assert.match(web.reasonText("mode_not_allowed"), /mode données/); assert.match(web.cutText("mode_changed"), /mode modifié/);
});

test("restriction d'émission : vue bloquée en USB, libre en USB-D, mode affiché lisiblement", async () => {
  const w = makeWorld();
  await w.connected(); w.hello({ tx_modes: ["PKTUSB", "PKTLSB"] }); w.state();
  let v = w.ui.views.at(-1);
  assert.equal(v.txBlocked, true); assert.match(v.dataModeHint, /Passe en USB-D/); assert.equal(v.mode, "USB");
  w.state({}, { mode: "PKTUSB" });
  v = w.ui.views.at(-1);
  assert.equal(v.txBlocked, false); assert.equal(v.dataModeHint, ""); assert.equal(v.mode, "USB-D (données)");
  const free = makeWorld();
  await free.connected(); free.state();                                                       // sans restriction : seul l'indice doux
  assert.equal(free.ui.views.at(-1).txBlocked, false); assert.match(free.ui.views.at(-1).dataModeHint, /USB-D/);
});

test("indice du mode données", () => {
  const modes = ["USB", "LSB", "PKTUSB", "PKTLSB"];
  assert.match(web.dataModeHint("USB", modes), /USB-D \(données\)/);
  assert.equal(web.dataModeHint("PKTUSB", modes), "");                       // déjà en mode données
  assert.equal(web.dataModeHint("FM", modes), "");                           // PKTFM non proposé par ce poste
  assert.equal(web.dataModeHint("USB", []), ""); assert.equal(web.dataModeHint(undefined, modes), "");
});

test("modes données selon la version de Hamlib (4.7 : FM-D, AM-D)", () => {
  const modes = ["AM", "CW", "USB", "LSB", "FM", "PKTLSB", "PKTUSB", "FM-D", "AM-D"];      // IC-7300MK2, Hamlib 4.7.2
  assert.equal(web.dataModeFor("FM", modes), "FM-D"); assert.equal(web.dataModeFor("AM", modes), "AM-D");
  assert.equal(web.dataModeFor("FM", ["PKTFM"]), "PKTFM"); assert.equal(web.dataModeFor("CW", modes), null);
  assert.match(web.dataModeHint("FM", modes), /FM-D \(données\)/);
  assert.equal(web.modeLabel ? web.modeLabel("FM-D") : web.MODE_LABELS["FM-D"], "FM-D (données)");
  assert.equal(web.adaptMode("FM", ["PKTUSB", "PKTLSB", "FM-D", "AM-D"], modes), "FM-D");
  assert.equal(web.adaptMode("FM", ["PKTUSB", "PKTLSB", "PKTFM", "PKTAM"], modes), null);     // ancien réglage : refus, pas d'erreur
});

test("micro choisi : identifiant exact demandé, nom affiché dans le journal", async () => {
  const w = makeWorld();
  await w.connected({ micDeviceId: "abc123" });
  assert.deepEqual(w.env.constraints.audio.deviceId, { exact: "abc123" });
  assert.ok(w.ui.logs.some(([t]) => /Micro utilisé : Microphone \(Realtek HD Audio Mic input\)/.test(t)));
  const free = makeWorld();
  await free.connected();
  assert.equal(free.env.constraints.audio.deviceId, undefined);               // périphérique par défaut
});

test("égaliseur de voix : piste envoyée = sortie de la chaîne, qui suit le TX confirmé ; échec = micro tel quel", async () => {
  const sentTrack = { kind: "audio", enabled: true }, calls = [];
  const voice = { track: sentTrack, stream: { id: "eq" }, setTx(on) { calls.push(on); }, close() { calls.push("close"); } };
  const w = makeWorld({ voiceChain: () => voice });
  await w.connected();
  assert.equal(w.client.micTrack, sentTrack);
  assert.equal(w.pc().tracks[0], sentTrack);
  assert.equal(sentTrack.enabled, false);                                     // fermée tant que l'émission n'est pas confirmée
  w.state({ state: "KEYING", owner: "phone" });
  assert.equal(calls[calls.length - 1], false);
  w.state({ state: "TX", owner: "phone" });
  assert.equal(sentTrack.enabled, true); assert.equal(calls[calls.length - 1], true);
  w.state({ state: "RX", owner: null });
  assert.equal(sentTrack.enabled, false); assert.equal(calls[calls.length - 1], false);
  w.client.disconnect();
  assert.ok(calls.includes("close")); assert.equal(w.mic.stopped, true);     // micro réel arrêté aussi
  const broken = makeWorld({ voiceChain: () => { throw new Error("pas de WebAudio"); } });
  await broken.connected();
  assert.equal(broken.client.micTrack, broken.mic);
  assert.ok(broken.ui.logs.some(([t, l]) => /Égaliseur indisponible/.test(t) && l === "warn"));
});

test("SELCALL : état du hello, appel reçu détecté (veille -> ouvert), commandes et refus", async () => {
  const w = makeWorld();
  const calls = [];
  w.ui.selcall = (status, call) => calls.push([status && status.state, call]);
  await w.client.connect({ clientId: "phone", password: "mot de passe de test", useMic: true });
  const status = (state, extra) => Object.assign({ state, code: "4721", history: ["4721"], filter_mode: "attenuate", attenuation_db: 20, last_call: null }, extra || {});
  w.hello({ selcall: status("standby") });
  assert.deepEqual(calls.pop(), ["standby", false]);
  w.dc().onmessage({ data: JSON.stringify({ type: "selcall", status: status("open", { last_call: { code: "4721", delta_hz: -42.5, snr_db: 11.3, at: 1 } }) }) });
  assert.deepEqual(calls.pop(), ["open", true]);                                   // appel reçu : bip chez le client
  assert.ok(w.ui.logs.some(([t]) => /SELCALL : appel 4721 reçu \(décalage -42.5 Hz/.test(t)));
  w.dc().onmessage({ data: JSON.stringify({ type: "selcall", status: status("open") }) });
  assert.deepEqual(calls.pop(), ["open", false]);                                  // déjà ouvert : pas de second bip
  const pending = w.client.selcallActivate("1234");
  const sent = w.sentCommands("selcall_activate").pop();
  assert.equal(sent.code, "1234");
  w.answer(false, { reason: "selcall_unavailable" });
  assert.equal((await pending).ok, false);
  assert.ok(w.ui.logs.some(([t, l]) => /SELCALL n'est pas en service/.test(t) && l === "warn"));
  const other = makeWorld();
  other.ui.selcall = (s) => calls.push([s, false]);
  await other.connected();
  assert.deepEqual(calls.pop(), [null, false]);                                    // station sans SELCALL
});

test("appel SELCALL manuel : une émission (Émission autorisée exigée, battements dès la demande)", async () => {
  const w = makeWorld();
  await w.connected();
  w.state();
  assert.equal(await w.client.selcallSend(), null);                                 // pas armé : rien n'est envoyé
  assert.ok(w.ui.logs.some(([t]) => /Émission autorisée/.test(t)));
  assert.equal(w.sentCommands("selcall_send").length, 0);
  w.client.setArmed(true);
  const pending = w.client.selcallSend();
  assert.equal(w.sentCommands("selcall_send").length, 1);
  assert.ok(w.client.hbUntil > 0);                                                   // battements avant la confirmation
  w.answer(true, { ptt: { state: "TX", owner: "phone" } });
  assert.equal((await pending).ok, true);
  w.state({ state: "TX", owner: "car" });
  assert.equal(await w.client.selcallSend(), null);                                 // autre client en émission
});

test("micro = entrée/sortie audio du poste : REFUSÉ (la réception serait renvoyée dans l'émission)", async () => {
  const w = makeWorld();
  w.mic.label = "Par défaut - Microphone (USB Audio Device)";
  await w.connected();
  assert.equal(w.pc().tracks.length, 0); assert.equal(w.pc().transceivers[0].opts.direction, "recvonly");
  assert.equal(w.mic.stopped, true); assert.equal(w.client.micTrack, null);
  assert.ok(w.ui.logs.some(([t, l]) => /Micro REFUSÉ/.test(t) && l === "bad"));
  const before = w.mic.enabled;
  w.state({ state: "TX", owner: "phone" });                                   // même en émission : la piste refusée n'est jamais rouverte
  assert.equal(w.mic.enabled, before); assert.equal(w.pc().tracks.length, 0);
  const forced = makeWorld();
  forced.mic.label = "Microphone (USB Audio Device)";
  await forced.connected({ ignoreRigWarning: true });                         // l'utilisateur affirme que ce n'est pas le poste
  assert.equal(forced.pc().tracks.length, 1); assert.equal(forced.mic.stopped, false);
});

test("sans liste de périphériques du poste (config indisponible ou fichiers de test) : aucun refus", async () => {
  const w = makeWorld({ getConfig: async () => ({ ice_servers: [] }) });
  w.mic.label = "Microphone (USB Audio Device)";
  await w.connected();
  assert.equal(w.pc().tracks.length, 1);
});

test("écran maintenu allumé : verrou pris à la connexion, repris au retour au premier plan, relâché à la déconnexion", async () => {
  const w = makeWorld();
  await w.connected();
  await new Promise((r) => setImmediate(r));
  assert.equal(w.env.locks.length, 1); assert.equal(w.client.wakeLock, w.env.locks[0]);
  assert.ok(w.ui.logs.some(([t]) => /Écran maintenu allumé/.test(t)));
  w.env.locks[0].release();                                                  // le navigateur relâche le verrou quand la page est masquée
  assert.equal(w.client.wakeLock, null);
  w.client.onVisibility(false);                                              // retour au premier plan : un nouveau verrou
  await new Promise((r) => setImmediate(r));
  assert.equal(w.env.locks.length, 2); assert.equal(w.client.wakeLock, w.env.locks[1]);
  assert.equal(w.ui.logs.filter(([t]) => /Écran maintenu allumé/.test(t)).length, 1);   // annoncé une seule fois
  w.client.disconnect();
  assert.equal(w.env.locks[1].released, true); assert.equal(w.client.wakeLock, null);
});

test("écran maintenu allumé : désactivé, indisponible ou refusé n'empêche jamais la connexion", async () => {
  const off = makeWorld();
  await off.connected({ keepAwake: false });
  await new Promise((r) => setImmediate(r));
  assert.equal(off.env.locks.length, 0);
  const unsupported = makeWorld({ requestWakeLock: null });
  await unsupported.connected();
  unsupported.client.onVisibility(false); unsupported.client.onVisibility(false);
  assert.equal(unsupported.ui.logs.filter(([t, l]) => /indisponible/.test(t) && l === "warn").length, 1);   // un seul avertissement
  assert.equal(unsupported.client.connected, true);
  const denied = makeWorld({ requestWakeLock: async () => { const e = new Error("non"); e.name = "NotAllowedError"; throw e; } });
  await denied.connected();
  await new Promise((r) => setImmediate(r));
  assert.ok(denied.ui.logs.some(([t, l]) => /NotAllowedError/.test(t) && l === "warn")); assert.equal(denied.client.connected, true);
  const lateLock = makeWorld();
  await lateLock.connected();
  await new Promise((r) => setImmediate(r));
  lateLock.client.disconnect();
  lateLock.client.onVisibility(false);                                       // déconnecté : aucun nouveau verrou
  await new Promise((r) => setImmediate(r));
  assert.equal(lateLock.env.locks.length, 1);
});

test("l'indice du mode données est dans la vue", async () => {
  const w = makeWorld();
  await w.connected(); w.state();
  assert.match(w.ui.views.at(-1).dataModeHint, /USB-D/);
  w.state({}, { mode: "PKTUSB" });
  assert.equal(w.ui.views.at(-1).dataModeHint, "");
});

test("diagnostic audio : statistiques transmises à l'interface", async () => {
  const w = makeWorld({ collectStats: async () => ({ net: "RTT réseau 3 ms", diag: "son reçu : 120 paquets, niveau 12 %" }) });
  await w.connected();
  w.env.advance(3000); w.env.tick();
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(w.ui.diags, ["son reçu : 120 paquets, niveau 12 %"]);
});

test("connexion avec micro : micro fermé, mot de passe envoyé une seule fois", async () => {
  const w = makeWorld();
  await w.connected();
  assert.equal(w.env.offers.length, 1);
  assert.deepEqual(Object.keys(w.env.offers[0]).sort(), ["agent", "client_id", "device", "lang", "password", "sdp", "type"]);
  assert.equal(w.env.offers[0].lang, "fr");                                         // langue des textes de la station (lot T1)
  assert.match(w.env.offers[0].device, /^[0-9a-f]{32}$/); assert.equal(w.env.offers[0].agent, "page");   // sonde réseau
  assert.equal(w.env.offers[0].password, "mot de passe de test"); assert.equal(JSON.stringify(w.env.offers[0]).includes("token"), false);
  assert.equal(w.pc().dc.label, "control"); assert.equal(w.pc().tracks.length, 1);
  assert.equal(w.mic.enabled, false);                                       // fermé tant que l'émission n'est pas confirmée
  assert.equal(w.env.constraints.audio.autoGainControl, false);
  assert.equal(w.client.connected, true); assert.deepEqual(w.ui.modeLists.at(-1), ["USB", "LSB", "PKTUSB"]);
  assert.equal(w.env.activeIntervals(), 1);
});

test("page non sécurisée : réception seule, avertissement, pas de micro demandé", async () => {
  const w = makeWorld({ isSecureContext: false });
  await w.connected();
  assert.equal(w.pc().tracks.length, 0); assert.equal(w.pc().transceivers[0].opts.direction, "recvonly");
  assert.ok(w.ui.logs.some(([t, l]) => /HTTPS/.test(t) && l === "warn"));
  assert.equal(w.env.constraints, undefined);
});

test("micro refusé : réception seule, la connexion continue", async () => {
  const w = makeWorld({ getUserMedia: async () => { const e = new Error("non"); e.name = "NotAllowedError"; throw e; } });
  await w.connected();
  assert.equal(w.pc().transceivers[0].opts.direction, "recvonly"); assert.equal(w.client.connected, true);
  assert.ok(w.ui.logs.some(([t]) => /NotAllowedError/.test(t)));
});

test("serveurs ICE : ceux de la station, ou aucun si la configuration est indisponible", async () => {
  const w = makeWorld();
  await w.connected();
  assert.deepEqual(w.pc().config, { iceServers: [{ urls: "stun:stun.example.org:3478" }] });
  const vpn = makeWorld({ getConfig: async () => ({ ice_servers: [] }) });
  await vpn.connected();
  assert.deepEqual(vpn.pc().config, { iceServers: [] });
  const down = makeWorld({ getConfig: async () => { throw new Error("config 500"); } });
  await down.connected();
  assert.deepEqual(down.pc().config, { iceServers: [] });
  assert.ok(down.ui.logs.some(([t, l]) => /sans serveur STUN/.test(t) && l === "warn"));
});

test("identifiants refusés (401) : erreur claire, connexion nettoyée", async () => {
  const w = makeWorld({ offerStatus: 401 });
  await assert.rejects(() => w.client.connect({ clientId: "phone", password: "faux", useMic: false }), /mot de passe refusé/);
  assert.equal(w.env.pcs[0].closed, true);
  assert.equal(w.client.connected, false); assert.deepEqual(w.ui.statuses.at(-1), ["Erreur", "bad"]);
  const busy = makeWorld({ offerStatus: 503 });
  await assert.rejects(() => busy.client.connect({ clientId: "a", password: "b", useMic: false }), /occupée/);
});

test("l'état met l'affichage à jour (fréquence, S-mètre, mode, niveaux)", async () => {
  const w = makeWorld();
  await w.connected();
  w.state();
  const v = w.ui.views.at(-1);
  assert.equal(v.frequency, "14 200 000 Hz"); assert.equal(v.mode, "USB"); assert.equal(v.passband, "2400 Hz");
  assert.equal(v.sText, "S7"); assert.equal(v.pttLabel, "RÉCEPTION"); assert.equal(v.mine, false); assert.equal(v.rxLevel, "-23 dBFS");
});

test("PTT refusé tant que l'émission n'est pas autorisée", async () => {
  const w = makeWorld();
  await w.connected(); w.state();
  assert.equal(await w.client.pressPtt(), null);
  assert.equal(w.sentCommands("toggle").length, 0);
  assert.ok(w.ui.logs.some(([t, l]) => /Émission autorisée/.test(t) && l === "warn"));
});

test("PTT autorisé : toggle envoyé, micro ouvert seulement en TX confirmé et propriétaire, heartbeats pendant l'émission", async () => {
  const w = makeWorld();
  await w.connected(); w.state(); w.client.setArmed(true);
  const pending = w.client.pressPtt();
  assert.equal(w.sentCommands("toggle").length, 1);
  assert.equal(w.sentCommands("toggle")[0].origin, "web");                   // statistiques d'usage (ST1)
  w.answer(true, { ptt: { state: "TX" } });
  assert.equal((await pending).ok, true);
  w.env.tick();                                                              // heartbeats dès la demande (période de grâce)
  assert.ok(w.sentCommands("heartbeat").length >= 1);
  assert.equal(w.mic.enabled, false);                                        // pas encore confirmé par l'état
  w.state({ state: "TX", owner: "phone", tot_remaining_s: 80 });
  assert.equal(w.mic.enabled, true);
  const before = w.sentCommands("heartbeat").length;
  for (let i = 0; i < 20; i++) { w.env.advance(500); w.state({ state: "TX", owner: "phone", tot_remaining_s: 80 }); w.env.tick(); }   // 10 s : la station parle sans cesse
  assert.ok(w.sentCommands("heartbeat").length >= before + 2);               // continue bien après la période de grâce
  assert.equal(w.ui.views.at(-1).mine, true); assert.equal(w.ui.views.at(-1).tot, 80);
});

test("pas de heartbeat tant qu'on n'émet pas ; micro fermé si l'émission appartient à un autre", async () => {
  const w = makeWorld();
  await w.connected(); w.state();
  for (let i = 0; i < 5; i++) { w.env.advance(500); w.env.tick(); }
  assert.equal(w.sentCommands("heartbeat").length, 0);
  w.state({ state: "TX", owner: "car" });
  assert.equal(w.mic.enabled, false);
  assert.equal(w.ui.views.at(-1).other, true);
  assert.equal(await w.client.pressPtt(), null);                             // non propriétaire : pas de toggle
  assert.equal(w.sentCommands("toggle").length, 0);
});

test("fin d'émission : le micro se ferme, la case « Émission autorisée » RESTE cochée", async () => {
  const w = makeWorld();
  await w.connected(); w.state(); w.client.setArmed(true);
  const callsBefore = w.ui.armedCalls.length;
  w.state({ state: "TX", owner: "phone" });
  assert.equal(w.mic.enabled, true); assert.equal(w.client.armed, true);
  w.state({ state: "RX", owner: null, last_cut_reason: "tot" });
  assert.equal(w.mic.enabled, false);                                         // le micro, lui, se ferme toujours
  assert.equal(w.client.armed, true); assert.equal(w.ui.armedCalls.length, callsBefore);   // aucun désarmement automatique
  assert.ok(w.ui.logs.some(([t]) => /durée maximale/.test(t)));
  const again = w.client.pressPtt(); w.answer(true); await again;             // l'émission suivante n'exige pas de recocher
  assert.equal(w.sentCommands("toggle").length, 1);
  w.client.disconnect();
  assert.equal(w.client.armed, false);                                        // mais une déconnexion remet tout à zéro
});

test("refus de la station : message en français, plus de heartbeats", async () => {
  const w = makeWorld();
  await w.connected(); w.state(); w.client.setArmed(true);
  const pending = w.client.pressPtt();
  w.answer(false, { reason: "out_of_band", detail: "27.495 MHz" });
  assert.equal((await pending).ok, false);
  assert.ok(w.ui.logs.some(([t, l]) => /hors des bandes/.test(t) && l === "warn"));
  const before = w.sentCommands("heartbeat").length;
  w.env.advance(5000); w.env.tick();
  assert.equal(w.sentCommands("heartbeat").length, before);
});

test("STOP : toujours possible, même sans autorisation ni propriété", async () => {
  const w = makeWorld();
  await w.connected(); w.state({ state: "TX", owner: "car" });
  const pending = w.client.stop();
  assert.equal(w.sentCommands("stop").length, 1);
  w.answer(true); await pending;
});

test("page masquée pendant l'émission : STOP envoyé", async () => {
  const w = makeWorld();
  await w.connected(); w.state({ state: "TX", owner: "phone" });
  w.client.onVisibility(true);
  assert.equal(w.sentCommands("stop").length, 1);
  assert.ok(w.ui.logs.some(([t]) => /masquée/.test(t)));
  const idle = makeWorld();
  await idle.connected(); idle.state();
  idle.client.onVisibility(true);
  assert.equal(idle.sentCommands("stop").length, 0);                         // rien à couper
});

test("accord : validation côté client et envoi de set_frequency / set_mode", async () => {
  const w = makeWorld();
  await w.connected(); w.state();
  const f = w.client.setFrequency(7074000);
  assert.deepEqual(w.sentCommands("set_frequency").at(-1).hz, 7074000); w.answer(true); await f;
  const m = w.client.setMode("LSB", 2400);
  assert.equal(w.sentCommands("set_mode").at(-1).mode, "LSB"); w.answer(false, { reason: "tx_active" }); await m;
  assert.ok(w.ui.logs.some(([t]) => /verrouillés/.test(t)));
});

test("commande sans réponse : échec après le délai, sans bloquer", async () => {
  const w = makeWorld();
  await w.connected(); w.state();
  const p = w.client.setFrequency(7074000);
  w.env.fireTimeouts();
  await assert.rejects(p, /pas de réponse/);
});

test("ping : mesure le temps de réponse de la station", async () => {
  const w = makeWorld();
  await w.connected();
  w.env.advance(3000); w.env.tick();
  w.env.advance(42); w.answer(true, { state: {} });
  await new Promise((r) => setImmediate(r));
  assert.deepEqual(w.ui.rtts, [42]);
});

test("déconnexion et perte de connexion : micro arrêté, minuterie stoppée, rien ne reste actif", async () => {
  const w = makeWorld();
  await w.connected(); w.state({ state: "TX", owner: "phone" });
  w.pc().connectionState = "failed"; w.pc().onconnectionstatechange();
  assert.equal(w.client.connected, false); assert.equal(w.mic.stopped, true);
  assert.equal(w.env.activeIntervals(), 0); assert.equal(w.env.pcs[0].closed, true);
  assert.ok(w.ui.logs.some(([t, l]) => /coupée par la station/.test(t) && l === "bad"));
  const before = w.sentCommands("heartbeat").length;
  w.env.tick();
  assert.equal(w.sentCommands("heartbeat").length, before);
  const d = makeWorld();
  await d.connected(); d.client.disconnect();
  assert.equal(d.client.connected, false); assert.equal(d.ui.connectedCalls.at(-1), false);
});

test("reconnexion : l'ancienne connexion est fermée et une seule minuterie reste active", async () => {
  const w = makeWorld();
  await w.connected();
  await w.client.connect({ clientId: "phone", password: "autre mot de passe", useMic: true }); w.hello();
  assert.equal(w.env.pcs.length, 2); assert.equal(w.env.pcs[0].closed, true); assert.equal(w.env.activeIntervals(), 1);
});

test("messages mal formés ou inconnus : ignorés sans exception", async () => {
  const w = makeWorld();
  await w.connected();
  w.dc().onmessage({ data: "pas du json" });
  w.dc().onmessage({ data: JSON.stringify({ type: "inconnu" }) });
  w.dc().onmessage({ data: JSON.stringify({ type: "error", code: "rate_limited" }) });
  assert.ok(w.ui.logs.some(([t]) => /rate_limited/.test(t)));
});


test("spectre HF : la page prévient du retour au mode normal, une seule fois, puis du rétablissement", async () => {
  const w = makeWorld();
  await w.connected();
  const send = (spectrum) => w.dc().onmessage({ data: JSON.stringify({ type: "state",
    ptt: { state: "RX", owner: null, tot_remaining_s: null, tot_warning: false, last_cut_reason: "", fault: "" },
    rig: { connected: true, frequency_hz: 14200000, mode: "USB", passband_hz: 2400, strength_db: -12 },
    audio: {}, clients: ["phone"], spectrum }) });
  const spectrumLogs = () => w.ui.logs.filter(([text]) => text.startsWith("Spectre HF"));
  send({ state: "waiting", code: "", message: "" }); send({ state: "ok", code: "", message: "" });
  assert.equal(spectrumLogs().length, 0);                                  // démarrage normal : rien à signaler
  const problem = { state: "error", code: "no_answer", message: "Aucune réponse CI-V sur COM7. Mode normal : un seul port, sans waterfall HF." };
  send(problem); send(problem); send(problem);
  assert.equal(spectrumLogs().length, 1);
  assert.match(spectrumLogs()[0][0], /problème de configuration.*Mode normal/); assert.equal(spectrumLogs()[0][1], "warn");
  send({ state: "ok", code: "", message: "" });
  assert.match(spectrumLogs().at(-1)[0], /de nouveau disponible/);
  w.state();                                                               // station sans spectre : aucun message
  assert.equal(spectrumLogs().length, 2);
});


test("spectre HF : canal non ordonné sans renvoi, trames décodées, anciennes et illisibles jetées", async () => {
  const w = makeWorld();
  const frames = [];
  w.ui.spectrum = (f) => frames.push(f);
  await w.connected();
  const sc = w.pc().channels.spectrum;
  assert.deepEqual(sc.opts, { ordered: false, maxRetransmits: 0 }); assert.equal(sc.binaryType, "arraybuffer");
  const frame = (seq, low, high, points) => {
    const buf = new ArrayBuffer(16 + points.length), v = new DataView(buf), b = new Uint8Array(buf);
    b[0] = 1; b[1] = 1; b[2] = 1; v.setUint32(4, seq, true); v.setUint32(8, low, true); v.setUint32(12, high, true);
    b.set(points, 16); return buf;
  };
  sc.onmessage({ data: frame(5, 14000000, 14200000, [0, 80, 160]) });
  sc.onmessage({ data: frame(4, 14000000, 14200000, [1, 1, 1]) });                // arrivé en retard : jeté
  sc.onmessage({ data: frame(6, 14200000, 14000000, [1]) });                      // bords incohérents : jeté
  sc.onmessage({ data: new ArrayBuffer(10) });                                     // trop court
  sc.onmessage({ data: "texte" });
  assert.equal(frames.length, 1);
  assert.deepEqual([frames[0].seq, frames[0].lowHz, frames[0].highHz, frames[0].mode, frames[0].outOfRange], [5, 14000000, 14200000, 1, true]);
  assert.deepEqual(Array.from(frames[0].points), [0, 80, 160]);
  w.ui.spectrum = () => { throw new Error("affichage cassé"); };                  // un affichage fautif ne casse rien
  sc.onmessage({ data: frame(7, 14000000, 14200000, [2]) });
  assert.equal(w.client.spectrumFrame.seq, 7);
  w.client.disconnect();
  assert.equal(w.client.spectrumFrame, null); assert.equal(sc.readyState, "closed");
});

test("spectre HF : balayages demandés seulement vue ouverte ET page visible", async () => {
  const w = makeWorld();
  await w.connected();
  const watch = () => w.sentCommands("spectrum_watch").map((m) => m.on);
  assert.deepEqual(watch(), []);                                           // connexion : rien n'est demandé
  w.client.watchSpectrum(true);
  w.client.onVisibility(true);                                             // écran éteint, vue ouverte
  w.client.onVisibility(true);                                             // répété : rien de plus
  w.client.onVisibility(false);
  w.client.watchSpectrum(false);
  assert.deepEqual(watch(), [true, false, true, false]);
  w.client.onVisibility(true); w.client.onVisibility(false);               // vue fermée : la visibilité ne demande rien
  assert.deepEqual(watch(), [true, false, true, false]);
  w.client.onVisibility(true); w.client.watchSpectrum(true);               // vue ouverte page masquée : pas d'envoi demandé
  assert.deepEqual(watch().at(-1), false);
  w.client.onVisibility(false);
  assert.deepEqual(watch().at(-1), true);
  w.client.disconnect();
  const res = await w.client.watchSpectrum(true);                          // hors liaison : rien, aucune exception
  assert.equal(res.ok, false);
});

function replyTo(w, cmd, ok, extra) {         // réponse à LA commande `cmd` (la page envoie d'autres requêtes entre-temps)
  const sent = w.sentCommands(cmd).at(-1);
  w.dc().onmessage({ data: JSON.stringify(Object.assign({ type: "result", id: sent.id, ok }, extra || {})) });
}

test("alimentation du poste : vues de la fenêtre, du bandeau et du STOP maintenu (lot P2)", () => {
  assert.deepEqual(web.powerStepsView(null), { visible: false });
  const running = web.powerStepsView({ status: "running", steps: { ports: { status: "ok" }, wait: { status: "running", remaining_s: 21.2 } } });
  assert.equal(running.lines.length, 5);
  assert.deepEqual(running.lines.map((l) => l.status), ["ok", "pending", "pending", "running", "pending"]);
  assert.equal(running.lines[3].detail, "encore 22 s au plus");
  assert.equal(running.canHide, true); assert.equal(running.canRetry, false);
  const failed = web.powerStepsView({ status: "error", error: { text: "Allumage impossible : port" },
                                       steps: { ports: { status: "error", detail: "port COM6 absent", ort: "ORT-2809" } } });
  assert.equal(failed.lines[0].detail, "port COM6 absent [ORT-2809]");
  assert.ok(failed.canRetry && failed.canContinue && !failed.canHide);
  assert.equal(web.powerStepsView({ status: "done", done: "TRX allumé : 7 074,00 kHz USB" }).autoCloseMs, 3000);
  // bandeau
  assert.equal(web.powerBannerView({ power: "on" }, ["power"], "operator", false).shown, false);
  assert.equal(web.powerBannerView({ power: "off" }, ["power"], "operator", false).canPowerOn, true);
  assert.equal(web.powerBannerView({ power: "off" }, ["power"], "operator", true).canPowerOn, false);
  assert.match(web.powerBannerView({ power: "off" }, [], "operator", false).text, /menu 2\.8/);
  assert.match(web.powerBannerView({ power: "off" }, ["power"], "listener", false).text, /seul un opérateur/);
  // STOP maintenu
  assert.deepEqual(web.stopHoldChoices({ features: ["power"], role: "operator" }, { power: "on" }),
                   { disconnect: true, powerOff: true, powerReason: "" });
  assert.match(web.stopHoldChoices({ features: [], role: "operator" }, {}).powerReason, /menu 2\.8/);
  assert.equal(web.stopHoldChoices({ features: [], capabilities: { can_set_power: false } }, {}).powerReason, "Votre poste ne le permet pas");
  assert.equal(web.stopHoldChoices({ features: ["power"], role: "listener" }, {}).powerReason, "Compte visiteur");
  assert.equal(web.stopHoldChoices({ features: ["power"] }, { power: "off" }).powerReason, "Le poste est déjà éteint");
});

test("alimentation du poste : connexion demandée à un poste éteint = power_on une fois, avec ses étapes", async () => {
  const w = makeWorld();
  const views = [];
  w.ui.power = (v) => views.push(v);
  await w.client.connect({ clientId: "phone", password: "x", useMic: false });
  w.hello({ features: ["ptt", "power"], role: "operator" });
  w.state({}, { power: "off", frequency_hz: null, mode: null });
  assert.equal(w.sentCommands("power_on").length, 1);
  assert.equal(w.sentCommands("power_on")[0].how, "connect");
  w.state({}, { power: "off", frequency_hz: null, mode: null });
  assert.equal(w.sentCommands("power_on").length, 1);                           // une fois par connexion
  w.dc().onmessage({ data: JSON.stringify({ type: "power_progress", step: "ports", status: "ok", detail: "" }) });
  w.dc().onmessage({ data: JSON.stringify({ type: "power_progress", step: "wait", status: "running", detail: "", remaining_s: 25 }) });
  assert.equal(views.at(-1).lines[3].status, "running");
  assert.equal(w.client.view().rigPower.canPowerOn, false);                     // allumage en cours : pas de second bouton
  replyTo(w, "power_on", true, { result: "on", seconds: 9.4, rig: "7 074,00 kHz USB, en réception" });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(views.at(-1).status, "done");
  assert.match(views.at(-1).text, /TRX allumé : 7 074,00 kHz USB/);
  w.client.powerHide();
  assert.equal(views.at(-1).visible, false);
});

test("alimentation du poste : refus explicite, Réessayer, et jamais à une reconnexion automatique ni sans la fonction", async () => {
  const w = makeWorld();
  const views = [];
  w.ui.power = (v) => views.push(v);
  await w.client.connect({ clientId: "phone", password: "x", useMic: false });
  w.hello({ features: ["ptt", "power"], role: "operator" });
  w.state({}, { power: "off" });
  replyTo(w, "power_on", false, { reason: "port_moved", ort: "ORT-2809", step: "ports",
                    detail: "le poste est maintenant sur COM7 (station.toml dit COM6) : refaire le menu 2.5" });
  await new Promise((r) => setTimeout(r, 0));
  const v = views.at(-1);
  assert.equal(v.status, "error"); assert.ok(v.canRetry && v.canContinue);
  assert.match(v.text, /maintenant sur COM7.*\[ORT-2809\]/);
  assert.equal(v.lines[0].status, "error");
  w.client.powerOn("button");
  assert.equal(w.sentCommands("power_on").at(-1).how, "button");
  // reconnexion automatique : aucun allumage
  const w2 = makeWorld();
  await w2.client.connect({ clientId: "phone", password: "x", useMic: false }, true);
  w2.hello({ features: ["ptt", "power"], role: "operator" });
  w2.state({}, { power: "off" });
  assert.equal(w2.sentCommands("power_on").length, 0);
  // station sans la fonction, ou visiteur : aucun allumage, bandeau seulement
  const w3 = makeWorld();
  await w3.client.connect({ clientId: "phone", password: "x", useMic: false });
  w3.hello({ features: ["ptt"], role: "operator" });
  w3.state({}, { power: "off" });
  assert.equal(w3.sentCommands("power_on").length, 0);
  assert.match(w3.client.view().rigPower.text, /hors service/);
});

test("alimentation du poste : arrêt confirmé = power_off avec confirm", async () => {
  const w = makeWorld();
  await w.client.connect({ clientId: "phone", password: "x", useMic: false });
  w.hello({ features: ["ptt", "power"], role: "operator" });
  w.state({}, { power: "on" });
  const off = w.client.powerOff();
  assert.deepEqual(w.sentCommands("power_off").map((m) => m.confirm), [true]);
  replyTo(w, "power_off", false, { reason: "local_active", detail: "poste utilisé sur place", ort: "ORT-5005" });
  assert.equal((await off).reason, "local_active");
  assert.ok(w.ui.logs.some(([text]) => /Arrêt du poste refusé/.test(text)));
});

// ---- émission FT8 de la page (lot W5b, docs/protocole.md § 33) : tests de panne côté page
async function ft8World(extraFeatures) {
  const w = makeWorld();
  await w.client.connect({ clientId: "phone", password: "x", useMic: true });
  w.hello({ features: ["ptt", "ft8", "ft8_tx"].concat(extraFeatures || ["ft8_qso"]), role: "operator",
            ft8: { tx: true, callsign: "F4XYZ", locator: "IN88", mode: "PKTUSB" } });
  w.ft8 = (tx, ptt) => w.dc().onmessage({ data: JSON.stringify({ type: "state",
    ptt: Object.assign({ state: "RX", owner: null, tot_remaining_s: null, tot_warning: false, last_cut_reason: "", fault: "" }, ptt || {}),
    rig: { connected: true, frequency_hz: 14074000, mode: "PKTUSB", passband_hz: 3000, strength_db: -12 },
    audio: { rx_db: -23, tx_db: -90, gate_open: false }, clients: ["phone"],
    ft8: { on: true, mode: "PKTUSB", tx: tx === undefined ? { armed: false } : tx } }) });
  w.beats = () => w.sentCommands("heartbeat").length;
  w.ft8();
  return w;
}

test("FT8 (page) : armer exige « Émission autorisée » et le poste en réception ; battements dès la demande", async () => {
  const w = await ft8World();
  assert.equal(w.client.ft8TxOffered, true);
  assert.equal(await w.client.ft8Arm(1500), null);                       // pas armé : rien n'est envoyé
  assert.equal(w.sentCommands("ft8_arm").length, 0);
  assert.ok(w.ui.logs.some(([t]) => /Émission autorisée/.test(t)));
  w.client.setArmed(true);
  w.ft8({ armed: false }, { state: "TX", owner: "car" });
  assert.equal(await w.client.ft8Arm(1500), null);                       // autre client en émission
  w.ft8();
  const pending = w.client.ft8Arm(99999);
  const sent = w.sentCommands("ft8_arm")[0];
  assert.equal(sent.tx_hz, 2900); assert.equal(sent.origin, "web");      // fréquence audio bornée
  w.env.tick();
  assert.equal(w.beats(), 1);                                            // battements avant la réponse
  replyTo(w, "ft8_arm", false, { reason: "ft8_clock", detail: "écart 2,5 s" });
  assert.equal((await pending).ok, false);
  const before = w.beats();
  w.env.advance(400); w.env.tick();
  assert.equal(w.beats(), before);                                       // refusé : plus de battements
  assert.ok(w.ui.logs.some(([t]) => /refusée/.test(t)));
});

test("FT8 (page) : armé par cette page = battements TOUT du long, micro jamais ouvert, pas de « retour en réception » à chaque créneau", async () => {
  const w = await ft8World();
  w.client.setArmed(true);
  w.ft8({ armed: true, owner: "phone", sent: 0, skipped: 0 });
  w.env.advance(400); w.env.tick();
  const b = w.beats();
  assert.ok(b >= 1);                                                     // entre deux émissions aussi
  w.ft8({ armed: true, owner: "phone", sending: { message: "CQ F4XYZ IN88", start_ms: 0 } }, { state: "TX", owner: "phone" });
  assert.equal(w.mic.enabled, false);                                    // la porte de la station ne laisse passer que le FT8
  w.ft8({ armed: true, owner: "phone" }, { state: "RX", owner: null, last_cut_reason: "ft8_sent" });
  assert.ok(!w.ui.logs.some(([t]) => /Retour en réception/i.test(t)));
  w.env.tick();
  assert.ok(w.beats() > b);
  w.ft8({ armed: true, owner: "car" });                                  // armé par un autre : aucun battement de cette page
  const c = w.beats(); w.env.advance(400); w.env.tick();
  assert.equal(w.beats(), c);
});

test("FT8 (page) : « Émission autorisée » décochée, page masquée, sans réponse à l'armement : ft8_stop (fail-safe)", async () => {
  const w = await ft8World();
  w.client.setArmed(true);
  w.ft8({ armed: true, owner: "phone" });
  w.client.setArmed(false);
  assert.equal(w.sentCommands("ft8_stop").length, 1);
  w.client.onVisibility(true);
  assert.equal(w.sentCommands("ft8_stop").length, 2);
  assert.ok(w.ui.logs.some(([t]) => /masquée/.test(t)));
  w.client.onVisibility(false);
  w.ft8({ armed: true, owner: "car" });                                  // pas à nous : rien à désarmer
  w.client.setArmed(false); w.client.onVisibility(true);
  assert.equal(w.sentCommands("ft8_stop").length, 2);
  // sans réponse à « Armer FT8 » : désarmé par précaution
  w.client.onVisibility(false); w.ft8(); w.client.setArmed(true);
  const pending = w.client.ft8Arm(1500);
  w.env.fireTimeouts();
  assert.equal((await pending).ok, false);
  assert.equal(w.sentCommands("ft8_stop").length, 3);
});

test("FT8 (page) : message, QSO, arrêts seulement armé par cette page ; un QSO à la fois ; station sans ft8_qso", async () => {
  const w = await ft8World();
  assert.equal(await w.client.ft8Send("CQ F4XYZ IN88", 0), null);         // pas armé par nous
  assert.equal(await w.client.ft8QsoCq(0), null);
  assert.equal(await w.client.ft8StopAfter(), null);
  assert.equal(await w.client.ft8Stop(), null);
  w.client.setArmed(true);
  w.ft8({ armed: true, owner: "phone" });
  w.client.ft8Send("  k1abc   f4xyz rr73 ", 1);
  assert.deepEqual([w.sentCommands("ft8_send")[0].message, w.sentCommands("ft8_send")[0].parity], ["K1ABC F4XYZ RR73", 1]);
  w.client.ft8QsoReply({ startMs: 15000, msg: "CQ K1ABC FN42" });
  assert.deepEqual(w.sentCommands("ft8_qso")[0].reply_to, { start_ms: 15000, msg: "CQ K1ABC FN42" });
  w.ft8({ armed: true, owner: "phone", qso: { kind: "reply", call: "K1ABC", done: false } });
  assert.equal(await w.client.ft8QsoCq(0), null);                        // un QSO déjà en cours
  w.ft8({ armed: true, owner: "phone", qso: { kind: "reply", call: "K1ABC", done: true } });
  w.client.ft8QsoCq(1);
  assert.deepEqual([w.sentCommands("ft8_qso")[1].cq, w.sentCommands("ft8_qso")[1].parity], ["", 1]);
  w.client.ft8StopAfter(); w.client.ft8Stop();
  assert.equal(w.sentCommands("ft8_stop_after").length, 1);
  assert.equal(w.sentCommands("ft8_stop").length, 1);
  // désarmé par la station : plus de battements de grâce
  const seen = [];
  w.ui.ft8 = (kind, msg) => { if (kind === "tx") seen.push(msg.type); };
  w.dc().onmessage({ data: JSON.stringify({ type: "ft8_tx_state", armed: false, reason: "heartbeat" }) });
  assert.deepEqual(seen, ["ft8_tx_state"]);
  assert.equal(w.client.hbUntil, 0);
  const old = await ft8World([]);                                         // station sans QSO enchaîné
  old.client.setArmed(true); old.ft8({ armed: true, owner: "phone" });
  assert.equal(await old.client.ft8QsoCq(0), null);
  // visiteur : rien d'offert
  const v = makeWorld();
  await v.client.connect({ clientId: "ecoute", password: "x", useMic: false });
  v.hello({ features: ["ptt", "ft8", "ft8_tx"], role: "listener", ft8: { tx: true, callsign: "F4XYZ" } });
  assert.equal(!!v.client.ft8TxOffered, false);
});

// ---- étalonnage de l'émission numérique dans la page (lot N4a, docs/protocole.md § 32) : tests de panne côté page
async function calWorld(role) {
  const w = makeWorld();
  const ex = require(path.join(__dirname, "../protocol/messages.json"));
  await w.client.connect({ clientId: "phone", password: "x", useMic: true });
  w.hello({ features: ["ptt", "digital_calibrate", "digital_check", "digital_mod_level"], role: role || "operator",
            digital: ex.hello_digital_calibration.digital });
  w.state({}, { mode: "PKTUSB" });
  w.ex = ex;
  w.beats = () => w.sentCommands("heartbeat").length;
  return w;
}

test("étalonnage (page) : « Émission autorisée » et poste en réception exigés ; battements de la demande au dernier message", async () => {
  const w = await calWorld();
  assert.equal(w.client.digitalCalState.state, "ok");
  assert.equal(await w.client.digitalCalibrate(), null);
  assert.equal(w.sentCommands("digital_calibrate").length, 0);
  assert.ok(w.ui.logs.some(([t]) => /Émission autorisée/.test(t)));
  w.client.setArmed(true);
  w.state({ state: "TX", owner: "car" }, { mode: "PKTUSB" });
  assert.equal(await w.client.digitalCalibrate(), null);              // autre client en émission
  w.state({}, { mode: "PKTUSB" });
  const pending = w.client.digitalCalibrate();
  assert.equal(w.sentCommands("digital_calibrate").length, 1);
  assert.equal(w.client.digitalCal.state, "sending");
  replyTo(w, "digital_calibrate", true, { plan: { steps: 30 } });
  await pending;
  w.dc().onmessage({ data: JSON.stringify(w.ex.digital_calibration[0]) });   // préparation, rampe : battements tout du long
  w.env.advance(400); w.env.tick();
  w.env.advance(4000); w.state({}, { mode: "PKTUSB" }); w.env.tick();   // au-delà du délai de grâce : toujours
  const b = w.beats();
  assert.ok(b >= 2);
  assert.equal(await w.client.digitalCalibrate(), null);              // pas deux étalonnages à la fois
  w.dc().onmessage({ data: JSON.stringify(w.ex.digital_calibration[1]) });
  assert.equal(w.client.digitalCal.state, "done");
  w.env.advance(400); w.env.tick();
  assert.equal(w.beats(), b);                                           // fini : plus de battements
});

test("étalonnage (page) : case décochée, page masquée, sans réponse : STOP ; refus montré", async () => {
  const w = await calWorld();
  w.client.setArmed(true);
  const pending = w.client.digitalCalibrate();
  replyTo(w, "digital_calibrate", true, {});
  await pending;
  w.dc().onmessage({ data: JSON.stringify(w.ex.digital_calibration[0]) });
  w.client.onVisibility(true);
  assert.equal(w.sentCommands("stop").length, 1);                      // pas encore en émission : arrêté quand même
  w.client.onVisibility(false);
  w.client.setArmed(false);
  assert.equal(w.sentCommands("stop").length, 2);
  w.dc().onmessage({ data: JSON.stringify({ type: "digital_calibration", state: "cut", reason: "cut", steps: [] }) });
  assert.ok(w.ui.logs.some(([t]) => /interrompu/.test(t)));
  // sans réponse à la demande : STOP par précaution
  w.client.setArmed(true);
  const lost = w.client.digitalCalibrate();
  w.env.fireTimeouts();
  assert.equal((await lost).ok, false);
  assert.equal(w.sentCommands("stop").length, 3);
  assert.equal(w.client.digitalCal.state, "failed");
  // refus de la station
  const refused = w.client.digitalCalibrate();
  replyTo(w, "digital_calibrate", false, { reason: "digital_cal_mode", detail: "PKTUSB" });
  await refused;
  assert.equal(w.client.digitalCal.reason, "digital_cal_mode");
  assert.ok(w.ui.logs.some(([t]) => /Étalonnage refusé/.test(t)));
  w.client.digitalCalDismiss();
  assert.equal(w.client.digitalCal, null);
});

async function sstvWorld(role) {
  const w = makeWorld();
  const ex = require(path.join(__dirname, "../protocol/messages.json"));
  await w.client.connect({ clientId: "phone", password: "x", useMic: true });
  w.hello({ features: ["ptt", "sstv", "sstv_tx"], role: role || "operator", digital: { mode: "PKTUSB" } });
  w.state({}, { mode: "PKTUSB" });
  w.ex = ex;
  w.beats = () => w.sentCommands("heartbeat").length;
  if ((role || "operator") === "operator") {
    const on = w.client.sstv("set", { on: true });
    replyTo(w, "sstv", true, { sstv: {}, tx: Object.assign({}, ex.sstv_tx_status.tx, { ack: true }) });
    await on;
  }
  return w;
}

async function sstvSending(w) {
  if (w.client.sstvTx.isSending) {                                          // image précédente coupée par la station
    w.dc().onmessage({ data: JSON.stringify({ type: "sstv_tx", event: "end", status: "cut", reason: "sstv_stop" }) });
    w.state({}, { mode: "PKTUSB" });
  }
  w.client.setArmed(true);
  const p = w.client.sstvTxSend("robot36");
  replyTo(w, "sstv_send", true, { tx: Object.assign({}, w.ex.sstv_tx_status.tx,
    { sending: { owner: "phone", mode: "robot36", label: "Robot 36", seconds: 36.9 } }) });
  await p;
  w.dc().onmessage({ data: JSON.stringify(w.ex.sstv_tx_start) });
  w.state({ state: "TX", owner: "phone" }, { mode: "PKTUSB" });
}

test("SSTV (page) : émettre exige « Émission autorisée » et la réception ; battements de la demande à la fin de l'image ; micro fermé", async () => {
  const w = await sstvWorld();
  assert.equal(w.client.sstvTxOffered, true);
  assert.equal(w.client.digitalRigMode(), "PKTUSB");
  assert.deepEqual(w.client.sstvTxView().modes.map((m) => m.name), ["robot36", "martin1"]);
  assert.equal(await w.client.sstvTxSend("robot36"), null);
  assert.equal(w.sentCommands("sstv_send").length, 0);
  assert.ok(w.ui.logs.some(([t]) => /Émission autorisée/.test(t)));
  w.client.setArmed(true);
  w.state({ state: "TX", owner: "car" }, { mode: "PKTUSB" });
  assert.equal(await w.client.sstvTxSend("robot36"), null);               // autre client en émission
  w.state({}, { mode: "PKTUSB" });
  const p = w.client.sstvTxSend("robot36");
  assert.equal(w.sentCommands("sstv_send").length, 1);
  assert.equal(w.sentCommands("sstv_send")[0].origin, "web");
  assert.equal(await w.client.sstvTxSend("robot36"), null);               // une image à la fois
  w.env.advance(400); w.env.tick();
  const b0 = w.beats();
  assert.ok(b0 >= 1);                                                      // son fabriqué par la station : battements déjà
  replyTo(w, "sstv_send", true, { tx: Object.assign({}, w.ex.sstv_tx_status.tx,
    { sending: { owner: "phone", mode: "robot36", label: "Robot 36", seconds: 36.9 } }) });
  await p;
  w.dc().onmessage({ data: JSON.stringify(w.ex.sstv_tx_start) });
  w.state({ state: "TX", owner: "phone" }, { mode: "PKTUSB" });
  assert.equal(w.mic.enabled, false);                                      // micro jamais ouvert pendant l'image
  assert.ok(w.ui.logs.some(([t]) => /image Robot 36 partie/.test(t)));
  w.env.advance(400); w.state({ state: "TX", owner: "phone" }, { mode: "PKTUSB" }); w.env.tick();
  w.env.advance(4000); w.state({ state: "TX", owner: "phone" }, { mode: "PKTUSB" }); w.env.tick();
  const b1 = w.beats();
  assert.ok(b1 > b0);
  w.dc().onmessage({ data: JSON.stringify(w.ex.sstv_tx_end) });
  w.state({}, { mode: "PKTUSB" });
  assert.ok(w.ui.logs.some(([t]) => /Image Robot 36 émise/.test(t)));
  w.env.advance(4000); w.state({}, { mode: "PKTUSB" }); w.env.tick();
  assert.equal(w.beats(), b1);                                             // image finie : plus de battements
});

test("SSTV (page) : case décochée, page masquée, rubrique fermée, sans réponse : STOP ; refus du mode montré", async () => {
  const w = await sstvWorld();
  await sstvSending(w);
  w.client.setArmed(false);
  assert.equal(w.sentCommands("sstv_stop").length, 1);
  await sstvSending(w);
  w.client.onVisibility(true);
  assert.equal(w.sentCommands("sstv_stop").length, 2);
  assert.ok(w.ui.logs.some(([t]) => /Page masquée pendant l'émission SSTV/.test(t)));
  w.client.onVisibility(false);
  await sstvSending(w);
  const off = w.client.sstv("set", { on: false });                        // rubrique fermée : STOP AVANT la sortie du mode
  assert.equal(w.sentCommands("sstv_stop").length, 3);
  assert.equal(w.sentCommands("sstv").filter((c) => c.args && c.args.on === false).length, 0);
  replyTo(w, "sstv_stop", true, {});
  await new Promise((ok) => setImmediate(ok));
  replyTo(w, "sstv", true, {});
  await off;
  assert.equal(w.client.sstvTxView(), null);                               // autorisation et image oubliées
  assert.equal(await w.client.sstvTxSend("robot36"), null);               // hors du mode SSTV : rien n'est envoyé
  // de retour dans le mode SSTV : sans réponse à « Émettre l'image », STOP par précaution
  const on = w.client.sstv("set", { on: true });
  replyTo(w, "sstv", true, { sstv: {}, tx: w.ex.sstv_tx_status.tx });
  await on;
  w.state({}, { mode: "PKTUSB" });
  const lost = w.client.sstvTxSend("robot36");
  w.env.fireTimeouts();
  assert.equal(await lost, null);
  assert.equal(w.sentCommands("sstv_stop").length, 4);
  assert.equal(w.client.sstvTx.isSending, false);
  assert.ok(/pas répondu/.test(w.client.sstvTxView().notice));
  // refus du mode du poste : montré, bouton « Passer en … » proposé
  const refused = w.client.sstvTxSend("robot36");
  replyTo(w, "sstv_send", false, { reason: "sstv_mode", detail: "USB" });
  await refused;
  assert.equal(w.client.sstvTxView().modeRefused, true);
  assert.ok(w.ui.logs.some(([t]) => /Émission SSTV refusée/.test(t)));
  w.env.advance(4000); w.state({}, { mode: "PKTUSB" }); w.env.tick();
  const b = w.beats();
  w.env.advance(400); w.state({}, { mode: "PKTUSB" }); w.env.tick();
  assert.equal(w.beats(), b);                                              // refus : plus de battements
});

test("SSTV (page) : photo envoyée morceau par morceau, un à la fois ; refus ou sans réponse = envoi abandonné ; visiteur sans émission", async () => {
  const w = await sstvWorld();
  const bytes = new Uint8Array(40000).fill(7);                             // 53 336 caractères base64 : deux morceaux
  const up = w.client.sstvTxPrepare("robot36", bytes);
  assert.equal(w.sentCommands("sstv_upload").length, 1);
  const first = w.sentCommands("sstv_upload")[0];
  assert.deepEqual([first.mode, first.part, first.parts, first.data.length], ["robot36", 0, 2, 48000]);
  assert.equal(Object.keys(first)[0], "cmd");                              // gros message : `cmd` écrit en premier
  replyTo(w, "sstv_upload", true, { mode: "robot36", received: 1, parts: 2, ready: false, tx: w.ex.sstv_tx_status.tx });
  await new Promise((ok) => setImmediate(ok));
  assert.equal(w.sentCommands("sstv_upload").length, 2);
  assert.equal(w.client.sstvTxView().uploadPct, 50);
  replyTo(w, "sstv_upload", true, w.ex.sstv_upload_result);
  await up;
  assert.equal(w.client.sstvTxView().ready, "robot36");
  assert.equal(w.sentCommands("sstv_send").length, 0);                    // envoyer la photo n'émet rien
  const bad = w.client.sstvTxPrepare("robot36", bytes);
  replyTo(w, "sstv_upload", false, { reason: "sstv_upload", detail: "PNG" });
  await bad;
  assert.equal(w.sentCommands("sstv_upload").length, 3);
  assert.equal(w.client.sstvTxView().uploadPct, null);
  const lost = w.client.sstvTxPrepare("robot36", bytes);
  w.env.fireTimeouts();
  await lost;
  assert.equal(w.sentCommands("sstv_upload").length, 4);
  assert.ok(/pas répondu à l'envoi/.test(w.client.sstvTxView().notice));
  // autorisation du TOT : une commande, sans émission
  const ack = w.client.sstvTxAck();
  replyTo(w, "sstv_tot_ack", true, { tx: Object.assign({}, w.ex.sstv_tx_status.tx, { ack: true }) });
  await ack;
  assert.equal(w.client.sstvTxView().ack, true);
  // visiteur : pas d'émission SSTV
  const v = await sstvWorld("listener");
  assert.equal(v.client.sstvTxOffered, false);
  assert.equal(await v.client.sstvTxSend("robot36"), null);
  assert.equal(await v.client.sstvTxPrepare("robot36", bytes), null);
});

test("contrôle et niveau du poste (page) : lecture seule, un à la fois ; écriture en réception seulement, contrôle refait", async () => {
  const w = await calWorld();
  const c1 = w.client.digitalCheck();
  assert.equal(await w.client.digitalCheck(), null);                   // un contrôle à la fois
  replyTo(w, "digital_check", false, w.ex.digital_check_refused);
  await c1;
  assert.equal(w.client.digitalCheckResult.reason, "digital_settings_changed");
  assert.equal(w.client.digitalCalState.state, "recalibrate");
  w.state({ state: "TX", owner: "car" }, { mode: "PKTUSB" });
  assert.equal(await w.client.digitalModLevelSet(), null);             // pas pendant une émission
  w.state({}, { mode: "PKTUSB" });
  const set = w.client.digitalModLevelSet();
  replyTo(w, "digital_mod_level_set", true, w.ex.digital_mod_level_set_result);
  await set;
  assert.equal(w.client.digitalCalState.state, "none");                // étalonnage à refaire
  assert.equal(w.sentCommands("digital_check").length, 2);             // niveau changé : contrôle refait aussitôt
  assert.ok(w.ui.logs.some(([t]) => /45/.test(t)));
  const v = await calWorld("listener");                                 // visiteur : rien d'offert
  assert.equal(v.client.digitalCalOffered, false);
  assert.equal(await v.client.digitalCalibrate(), null);
  assert.equal(await v.client.digitalCheck(), null);
});

(async () => {
  let failed = 0;
  for (const [name, fn] of tests) {
    try { await fn(); console.log("OK    " + name); }
    catch (err) { failed++; console.log("ECHEC " + name + "\n      " + (err && err.stack ? err.stack.split("\n").slice(0, 4).join("\n      ") : err)); }
  }
  console.log(`${tests.length - failed}/${tests.length} tests JavaScript réussis`);
  process.exit(failed ? 1 : 0);
})();


// --------------------------------------------------------------------------- afficheur, mémoires, squelch, indicateurs

test("fréquence au format des postes : MHz.kHz.10 Hz", () => {
  assert.equal(web.formatIcomFrequency(3822500), "3.822.50");
  assert.equal(web.formatIcomFrequency(14200000), "14.200.00");
  assert.equal(web.formatIcomFrequency(144300000), "144.300.00");
  assert.equal(web.formatIcomFrequency(7074000), "7.074.00");
  assert.equal(web.formatIcomFrequency(500000), "0.500.00");
  assert.equal(web.formatIcomFrequency(28074010), "28.074.01");
  assert.equal(web.formatIcomFrequency(null), "—"); assert.equal(web.formatIcomFrequency(undefined), "—"); assert.equal(web.formatIcomFrequency(NaN), "—");
});

test("noms courts des modes, étiquettes AGC et préampli", () => {
  assert.equal(web.shortMode("PKTUSB"), "USB-D"); assert.equal(web.shortMode("LSB"), "LSB"); assert.equal(web.shortMode(null), "—");
  assert.equal(web.AGC_LABELS[2], "AGC-F"); assert.equal(web.AGC_LABELS[6], "AGC-A");
  assert.equal(web.preampText(0), "P.AMP"); assert.equal(web.preampText(10), "P.AMP 10"); assert.equal(web.preampText(20), "P.AMP 20");
});

test("mémoires : favorites d'abord, puis par fréquence, le tri ne modifie pas la liste d'origine", () => {
  const list = [
    { id: "a", name: "Quarante", hz: 7100000, mode: "LSB", favorite: false },
    { id: "b", name: "Vingt", hz: 14200000, mode: "PKTUSB", favorite: false },
    { id: "c", name: "Dix", hz: 28400000, mode: "USB", favorite: true },
    { id: "d", name: "Quatre-vingts", hz: 3650000, mode: "LSB", favorite: true },
    { id: "e", name: "Bis", hz: 7100000, mode: "LSB", favorite: false },
  ];
  assert.deepEqual(web.sortMemories(list).map((m) => m.id), ["d", "c", "e", "a", "b"]);       // favorites, puis fréquence, puis nom
  assert.deepEqual(list.map((m) => m.id), ["a", "b", "c", "d", "e"]);
  assert.deepEqual(web.sortMemories(null), []); assert.deepEqual(web.sortMemories(undefined), []); assert.deepEqual(web.sortMemories("texte"), []);
  assert.deepEqual(web.sortMemories([null, 5, "x", { id: "a" }, { id: "b", name: "ok", hz: "14" }, list[0]]).map((m) => m.id), ["a"]);   // éléments mal formés écartés
});

test("disposition : portrait par défaut, paysage proposé (automatique seulement si l'écran est assez large)", () => {
  assert.equal(web.chooseLayout("portrait", true, 1200), "portrait");
  assert.equal(web.chooseLayout("landscape", false, 360), "landscape");
  assert.equal(web.chooseLayout("auto", false, 900), "portrait");              // écran large mais tenu en portrait
  assert.equal(web.chooseLayout("auto", true, 800), "landscape");
  assert.equal(web.chooseLayout("auto", true, 500), "portrait");               // petit téléphone couché : trop étroit pour deux colonnes
  assert.equal(web.chooseLayout(undefined, true, 800), "landscape"); assert.equal(web.chooseLayout("n'importe quoi", false, 800), "portrait");
});

test("mémoires : liste reçue à la connexion, mise à jour par la station, vidée à la déconnexion", async () => {
  const w = makeWorld();
  await w.connected();
  w.hello({ memories: [{ id: "a", name: "Vingt", hz: 14200000, mode: "USB", favorite: false },
                       { id: "b", name: "Quatre-vingts", hz: 3700000, mode: "LSB", favorite: true }] });
  assert.deepEqual(w.ui.memoryLists.at(-1).map((m) => m.id), ["b", "a"]);      // favorite en tête
  assert.deepEqual(w.client.memories.map((m) => m.id), ["b", "a"]);
  w.dc().onmessage({ data: JSON.stringify({ type: "memories", items: [{ id: "c", name: "Dix", hz: 28400000, mode: "USB", favorite: false }] }) });
  assert.deepEqual(w.ui.memoryLists.at(-1).map((m) => m.id), ["c"]);
  w.dc().onmessage({ data: JSON.stringify({ type: "memories", items: "n'importe quoi" }) });     // message mal formé : liste vide, pas d'exception
  assert.deepEqual(w.ui.memoryLists.at(-1), []);
  w.client.disconnect();
  assert.deepEqual(w.ui.memoryLists.at(-1), []); assert.deepEqual(w.client.memories, []);
});

test("mémoires : enregistrer, modifier, supprimer, rappeler envoient les bonnes commandes", async () => {
  const w = makeWorld();
  await w.connected(); w.state();
  let pending = w.client.saveMemory({ name: "Réseau 40 m", hz: 7100000, mode: "LSB", favorite: true });
  w.answer(true, { memory: { id: "x1" } });
  assert.equal((await pending).ok, true);
  const first = w.sentCommands("memory_save")[0];
  assert.deepEqual([first.name, first.hz, first.mode, first.favorite, "memory_id" in first], ["Réseau 40 m", 7100000, "LSB", true, false]);   // création : pas de memory_id
  pending = w.client.saveMemory({ memoryId: "x1", name: "Renommée", hz: 7105000, mode: "LSB", favorite: false });
  w.answer(true);
  await pending;
  assert.equal(w.sentCommands("memory_save").at(-1).memory_id, "x1");
  pending = w.client.recallMemory("x1"); w.answer(true); await pending;
  assert.equal(w.sentCommands("memory_recall").at(-1).memory_id, "x1");
  pending = w.client.deleteMemory("x1"); w.answer(true); await pending;
  assert.equal(w.sentCommands("memory_delete").at(-1).memory_id, "x1");
});

test("mémoires : refus de la station affichés en français (rappel pendant l'émission, mémoire disparue)", async () => {
  const w = makeWorld();
  await w.connected(); w.state();
  let pending = w.client.recallMemory("x1");
  w.answer(false, { reason: "tx_active" });
  assert.equal((await pending).ok, false);
  assert.ok(w.ui.logs.some(([t, l]) => /pendant l'émission/.test(t) && l === "warn"));
  pending = w.client.recallMemory("zz"); w.answer(false, { reason: "unknown_memory" }); await pending;
  assert.ok(w.ui.logs.some(([t]) => /n'existe plus/.test(t)));
  pending = w.client.saveMemory({ name: "x", hz: 1, mode: "USB" }); w.answer(false, { reason: "storage_error", detail: "disque plein" }); await pending;
  assert.ok(w.ui.logs.some(([t]) => /pas pu enregistrer/.test(t)));
});

test("squelch : commande set_squelch avec une valeur de 0 à 1", async () => {
  const w = makeWorld();
  await w.connected(); w.state();
  const pending = w.client.setSquelch(0.35);
  w.answer(true);
  assert.equal((await pending).ok, true);
  assert.equal(w.sentCommands("set_squelch").at(-1).value, 0.35);
  const refused = w.client.setSquelch(0.9); w.answer(false, { reason: "rig_error", detail: "RPRT -11" }); await refused;
  assert.ok(w.ui.logs.some(([, l]) => l === "warn"));
});

test("boutons de commande : NR, NB, préampli, IP+, AGC, compresseur, filtre, tuner — seulement ceux que le poste fournit", async () => {
  const w = makeWorld();
  await w.connected(); w.hello({ capabilities: { modes: ["USB"], filters: { USB: [3000, 2400, 1800] }, preamps: [10, 20] } });
  w.state({}, { functions: { NR: false, NB: true, AIP: true, COMP: false, TUNER: false }, levels: { PREAMP: 10, AGC: 2, SQL: 0.25 } });
  const v = w.ui.views.at(-1);
  assert.deepEqual(v.controls.map((c) => [c.key, c.label, c.on]), [["NR", "NR", false], ["NB", "NB", true], ["PREAMP", "P.AMP 10", true], ["AIP", "IP+", true],
    ["AGC", "AGC-F", true], ["COMP", "COMP", false], ["FIL", "FIL 2.4k", true], ["TUNER", "TUNER", false]]);
  assert.equal(v.squelch, 0.25);
  w.state({}, { functions: { NB: false }, levels: { PREAMP: 0 } });          // un poste qui ne fournit presque rien : pas de bouton inventé
  const v2 = w.ui.views.at(-1);
  assert.deepEqual(v2.controls.map((c) => [c.key, c.on]), [["NB", false], ["PREAMP", false], ["FIL", true]]);
  assert.equal(v2.squelch, null);
  w.state({}, {});
  assert.deepEqual(w.ui.views.at(-1).controls.map((c) => c.key), ["FIL"]);   // seule la largeur du filtre est connue (passband), rien d'autre
  w.state({}, { passband_hz: 0 });
  assert.deepEqual(w.ui.views.at(-1).controls, []);                           // largeur inconnue : pas de bouton de filtre
});

test("FIL1/2/3 : préréglages du poste par le port B ; jamais la largeur par Hamlib sur une station avec port B", async () => {
  const w = makeWorld();
  await w.connected();
  w.hello({ capabilities: { modes: ["USB"], filters: { USB: [3000, 2400, 1800] } }, spectrum: { source: "civ_port", level_max: 160, max_fps: 10 } });
  const send = (settings) => w.dc().onmessage({ data: JSON.stringify({ type: "state",
    ptt: { state: "RX", owner: null, tot_remaining_s: null, tot_warning: false, last_cut_reason: "", fault: "" },
    rig: { connected: true, frequency_hz: 14200000, mode: "USB", passband_hz: 2400, strength_db: -12 },
    audio: {}, clients: ["phone"], spectrum: { state: "ok", code: "", message: "", settings } }) });
  send({ filter: 2 });
  assert.deepEqual(w.ui.views.at(-1).controls.find((c) => c.key === "FIL"), { key: "FIL", label: "FIL2 2.4k", on: true });
  const press = w.client.pressControl("FIL"); w.answer(true, { settings: { filter: 3 } }); await press;
  assert.deepEqual(w.sentCommands("spectrum_set").at(-1), Object.assign({}, w.sentCommands("spectrum_set").at(-1), { name: "filter", value: 3 }));
  assert.equal(w.sentCommands("set_mode").length, 0);                         // jamais de largeur réécrite par Hamlib
  send({ filter: 3 });
  const wrap = w.client.pressControl("FIL"); w.answer(true); await wrap;
  assert.equal(w.sentCommands("spectrum_set").at(-1).value, 1);              // FIL3 -> FIL1
  send({ filter: null });                                                     // port B en pause ou en panne : pas d'ancien bouton
  assert.equal(w.ui.views.at(-1).controls.find((c) => c.key === "FIL"), undefined);
  assert.equal((await w.client.pressControl("FIL")).ok, false); assert.equal(w.sentCommands("set_mode").length, 0);
});

test("largeurs des filtres (étape 395) : trois curseurs Icom par le port B, paliers du FTDX10 et appui bref 1.8 à 4.0 k", async () => {
  const { filterSteps, quickWidths, nextWidth, nearestStep } = web;
  const ssb = [300, 400, 600, 850, 1100, 1200, 1500, 1650, 1800, 1950, 2100, 2250, 2400, 2450, 2500, 2600, 2700, 2800, 2900, 3000, 3200, 3500, 4000];
  const cw = [50, 100, 500, 1200, 2400, 4000];
  const spec = { filters: { kind: "steps", presets: 0, steps: { USB: ssb, CW: cw }, quick: [1800, 2400, 2800, 3000, 3500, 4000] } };
  assert.equal(filterSteps(spec, "USB"), ssb); assert.equal(filterSteps(spec, "FM"), null);
  assert.deepEqual(quickWidths(spec, "USB"), [1800, 2400, 2800, 3000, 3500, 4000]);
  assert.equal(quickWidths(spec, "CW"), null);                                // le CW n'a pas tous ces paliers
  assert.equal(nextWidth([1800, 2400, 4000], 2400), 4000); assert.equal(nextWidth([1800, 2400, 4000], 4000), 1800);
  assert.equal(nextWidth([1800, 2400, 4000], 2000), 2400); assert.equal(nextWidth([1800, 2400], null), 1800);
  assert.equal(nearestStep(ssb, 2440), 2450);
  // Yaesu : texte = largeur RELUE ; appui bref = palier suivant de la liste courte ; CW : la fenêtre des paliers
  const w = makeWorld();
  await w.connected();
  w.hello({ capabilities: { modes: ["USB", "CW"], filters: { USB: [3000, 2400] } }, rig_spec: spec });
  w.state({}, { mode: "USB", passband_hz: 2400 });
  assert.deepEqual(w.ui.views.at(-1).controls.find((c) => c.key === "FIL"), { key: "FIL", label: "FIL 2.4k", on: true });
  const press = w.client.pressControl("FIL"); w.answer(true); await press;
  assert.deepEqual([w.sentCommands("set_mode").at(-1).mode, w.sentCommands("set_mode").at(-1).passband], ["USB", 2800]);
  assert.deepEqual(w.client.filterDialogView().kind, "steps");
  const set = w.client.setFilterWidth(null, 2440); w.answer(true); await set;
  assert.equal(w.sentCommands("set_mode").at(-1).passband, 2450);             // toujours un palier du poste
  w.state({}, { mode: "CW", passband_hz: 500 });
  const before = w.sentCommands("set_mode").length;
  assert.equal((await w.client.pressControl("FIL")).dialog, true);
  assert.equal(w.sentCommands("set_mode").length, before);
  // Icom : fenêtre à trois curseurs sur les largeurs relues par la station
  const v = makeWorld();
  await v.connected();
  v.hello({ capabilities: { modes: ["USB"] }, spectrum: { source: "civ_port", level_max: 160, max_fps: 10 },
            rig_spec: { filters: { kind: "presets", presets: 3, steps: {}, quick: [] } } });
  v.dc().onmessage({ data: JSON.stringify({ type: "state",
    ptt: { state: "RX", owner: null, tot_remaining_s: null, tot_warning: false, last_cut_reason: "", fault: "" },
    rig: { connected: true, frequency_hz: 14200000, mode: "USB", passband_hz: 2400, strength_db: -12 }, audio: {}, clients: ["phone"],
    spectrum: { state: "ok", code: "", message: "", settings: { filter: 2, filter_widths: [3000, 2400, 1800], filter_steps: [50, 100, 1800, 2400, 3000] } } }) });
  const view = v.client.filterDialogView();
  assert.equal(view.kind, "presets"); assert.equal(view.known, true); assert.equal(view.current, 2);
  assert.deepEqual(view.rows.map((r) => r.hz), [3000, 2400, 1800]);
  const read = v.client.readFilterWidths(); v.answer(true); await read;
  assert.equal(v.sentCommands("spectrum_set").at(-1).name, "filter_widths");
  const one = v.client.setFilterWidth(3, 1500); v.answer(true); await one;
  assert.deepEqual(v.sentCommands("spectrum_set").at(-1).value, { filter: 3, hz: 1500 });
  assert.equal(v.sentCommands("set_mode").length, 0);                         // jamais de largeur par Hamlib sur un Icom
});

test("squelch (étape 396) : état réel lu sur le poste quand il est connu, sinon le repère estimé", async () => {
  const w = makeWorld();
  await w.connected();
  w.state({}, { levels: { SQL: 0.3 } });
  assert.equal(w.ui.views.at(-1).squelchOpen, null); assert.notEqual(w.ui.views.at(-1).squelchMark, null);   // estimation
  w.state({}, { levels: { SQL: 0.3 }, dcd: true });
  assert.equal(w.ui.views.at(-1).squelchOpen, true); assert.equal(w.ui.views.at(-1).squelchMark, null);       // poste : ouvert
  w.state({}, { levels: { SQL: 0.3 }, dcd: false });
  assert.equal(w.ui.views.at(-1).squelchOpen, false);
});

test("boutons de commande : verrouillés pendant l'émission", async () => {
  const w = makeWorld();
  await w.connected(); w.state({}, { functions: { NR: false } });
  assert.equal(w.ui.views.at(-1).controlsLocked, false);
  w.state({ state: "TX", owner: "phone" }, { functions: { NR: false } });
  assert.equal(w.ui.views.at(-1).controlsLocked, true);
  const before = w.sentCommands("set_function").length;
  const res = await w.client.pressControl("NR");                              // refusé sans même interroger la station
  assert.equal(res.ok, false); assert.equal(w.sentCommands("set_function").length, before);
  assert.ok(w.ui.logs.some(([t, l]) => /pendant l'émission/.test(t) && l === "warn"));
});

test("NR, NB, IP+, compresseur, tuner : bascule vers l'état inverse de celui du poste", async () => {
  const w = makeWorld();
  await w.connected(); w.state({}, { functions: { NR: false, NB: true, COMP: false, TUNER: true } });
  for (const [key, expected] of [["NR", true], ["NB", false], ["COMP", true], ["TUNER", false]]) {
    const pending = w.client.pressControl(key); w.answer(true); await pending;
    const sent = w.sentCommands("set_function").at(-1);
    assert.deepEqual([sent.name, sent.on], [key, expected]);
  }
  const unknown = w.client.pressControl("AIP"); w.answer(true); await unknown;      // état inconnu : on le met en service
  assert.equal(w.sentCommands("set_function").at(-1).on, true);
});

test("préampli : cycle arrêt puis les valeurs du poste puis arrêt ; sans liste, 10 dB", async () => {
  const w = makeWorld();
  await w.connected(); w.hello({ capabilities: { modes: ["USB"], preamps: [10, 20] } });
  const seen = [];
  for (const level of [0, 10, 20, 7]) {
    w.state({}, { levels: { PREAMP: level } });
    const pending = w.client.pressControl("PREAMP"); w.answer(true); await pending;
    seen.push(w.sentCommands("set_level").at(-1).value);
  }
  assert.deepEqual(seen, [10, 20, 0, 0]);                                     // une valeur inconnue (7) : on revient à l'arrêt, le plus sûr
  const bare = makeWorld();
  await bare.connected(); bare.state({}, { levels: { PREAMP: 0 } });
  const p = bare.client.pressControl("PREAMP"); bare.answer(true); await p;
  assert.equal(bare.sentCommands("set_level").at(-1).value, 10);
  assert.equal(bare.sentCommands("set_level").at(-1).name, "PREAMP");
});

test("AGC : rapide, moyen, lent puis retour", async () => {
  const w = makeWorld();
  await w.connected();
  const seen = [];
  for (const level of [2, 5, 3, 1, 0]) {
    w.state({}, { levels: { AGC: level } });
    const pending = w.client.pressControl("AGC"); w.answer(true); await pending;
    seen.push(w.sentCommands("set_level").at(-1).value);
  }
  assert.deepEqual(seen, [5, 3, 2, 2, 2]);                                    // hors cycle (superrapide, arrêt) : on repart de RAPIDE
  assert.equal(w.sentCommands("set_level").at(-1).name, "AGC");
  assert.deepEqual(web.AGC_CYCLE, [2, 5, 3]);
});

test("filtre de réception : passe à la largeur suivante du mode, par set_mode", async () => {
  const w = makeWorld();
  await w.connected(); w.hello({ capabilities: { modes: ["USB", "CW"], filters: { USB: [3000, 2400, 1800], CW: [1200, 500, 250] } } });
  const seen = [];
  for (const passband of [3000, 2400, 1800]) {
    w.state({}, { mode: "USB", passband_hz: passband });
    const pending = w.client.pressControl("FIL"); w.answer(true); await pending;
    const sent = w.sentCommands("set_mode").at(-1);
    seen.push([sent.mode, sent.passband]);
  }
  assert.deepEqual(seen, [["USB", 2400], ["USB", 1800], ["USB", 3000]]);
  w.state({}, { mode: "CW", passband_hz: 480 });                              // largeur réelle proche de 500 Hz : suivante = 250
  const cw = w.client.pressControl("FIL"); w.answer(true); await cw;
  assert.deepEqual([w.sentCommands("set_mode").at(-1).mode, w.sentCommands("set_mode").at(-1).passband], ["CW", 250]);
  w.state({}, { mode: "FM", passband_hz: 12000 });                            // mode sans liste de largeurs : rien n'est envoyé
  const before = w.sentCommands("set_mode").length;
  assert.equal((await w.client.pressControl("FIL")).ok, false); assert.equal(w.sentCommands("set_mode").length, before);
});

test("étiquette du filtre et repère de squelch sur l'échelle du S-mètre", () => {
  assert.equal(web.formatWidth(2400), "2.4k"); assert.equal(web.formatWidth(3000), "3k"); assert.equal(web.formatWidth(500), "500");
  assert.equal(web.filterLabel([3000, 2400, 1800], 2400), "FIL 2.4k"); assert.equal(web.filterLabel([3000, 2400, 1800], 2450), "FIL 2.4k");
  assert.equal(web.filterLabel([3000, 2400, 1800], 1000), "FIL 1k");                                  // largeur personnalisée : affichée telle quelle
  assert.equal(web.nearestIndex([3000, 2400, 1800], 1900), 2); assert.equal(web.nearestIndex([], 1), -1);
  assert.equal(web.squelchMarkerFraction(0), null); assert.equal(web.squelchMarkerFraction(null), null); assert.equal(web.squelchMarkerFraction(undefined), null);
  assert.ok(Math.abs(web.squelchMarkerFraction(120 / 255) - 54 / 114) < 1e-9);                          // 120/255 = S9
  assert.ok(Math.abs(web.squelchMarkerFraction(241 / 255) - 1) < 1e-9); assert.equal(web.squelchMarkerFraction(1), 1);
  assert.ok(web.squelchMarkerFraction(0.1) < web.squelchMarkerFraction(0.3) && web.squelchMarkerFraction(0.3) < web.squelchMarkerFraction(0.6));
  assert.equal(web.squelchMarkerFraction(-0.5), null); assert.equal(web.squelchMarkerFraction(2), 1);
});

test("étalonnage du squelch (étape 411) : interpolation, « S5,4 », repère montré même avec l'état réel du poste", async () => {
  const P = [0.12, 0.16, 0.20, 0.25, 0.29, 0.33, 0.38, 0.42, 0.47, 0.54];
  assert.deepEqual(web.squelchCal({ points: P }), P);
  assert.equal(web.squelchCal({ points: P.slice(0, 9) }), null);
  assert.equal(web.squelchCal({ points: [...P.slice(0, 9), 0.4] }), null);                 // pas croissant
  assert.equal(web.squelchCal(null), null);
  const near = (a, b) => Math.abs(a - b) < 1e-9;
  assert.ok(near(web.squelchCalDb(0.12, P), -48) && near(web.squelchCalDb(0.47, P), 0) && near(web.squelchCalDb(0.54, P), 10));
  assert.ok(near(web.squelchCalDb(0.06, P), -51) && near(web.squelchCalDb(0.18, P), -39) && near(web.squelchCalDb(1, P), 60));
  assert.equal(web.squelchCalDb(0, P), null);
  assert.equal(web.squelchSText(0.47, P), "S9,0");                                        // décimale de la langue (fr)
  assert.equal(web.squelchSText(0.18, P), "S2,5");
  assert.equal(web.squelchSText(0.54, P), "S9+10");
  assert.equal(web.squelchSText(0.47, null), null);
  assert.ok(near(web.squelchMarkerFraction(0.47, P), 54 / 114));                            // S9
  const w = makeWorld();
  await w.connected();
  w.hello({ squelch_cal: { points: P, levels_db: [-48, -42, -36, -30, -24, -18, -12, -6, 0, 10], source: "station" } });
  w.state({}, { levels: { SQL: 0.47 }, dcd: false });
  const v = w.ui.views.at(-1);
  assert.ok(near(v.squelchMark, 54 / 114));                                                  // montré malgré dcd
  assert.equal(v.squelchText, "S9,0");
  assert.deepEqual(v.squelchCal, P);
});

test("repère de squelch : seulement quand le squelch est activé", async () => {
  const w = makeWorld();
  await w.connected();
  w.state({}, { levels: { SQL: 0 } });
  assert.equal(w.ui.views.at(-1).squelchMark, null);
  w.state({}, { levels: { SQL: 0.47 } });
  assert.ok(Math.abs(w.ui.views.at(-1).squelchMark - web.squelchMarkerFraction(0.47)) < 1e-9 && w.ui.views.at(-1).squelchMark > 0.4);
  w.state({}, {});
  assert.equal(w.ui.views.at(-1).squelchMark, null);
});

test("puissance, ROS et ALC : graphiques bornés à l'échelle, et seulement quand le poste les fournit", async () => {
  const w = makeWorld();
  await w.connected();
  w.state({ state: "TX", owner: "phone" }, { levels: { RFPOWER_METER: 0.42, SWR: 1.3, ALC: 0.1, COMP_METER: 6, VD_METER: 13.8, TEMP_METER: 31, ATT: 0, AGC: 3 } });
  const v = w.ui.views.at(-1);
  assert.equal(v.power, 0.42); assert.equal(v.powerText, "42 %");
  assert.equal(v.swr.text, "1.3"); assert.ok(Math.abs(v.swr.fraction - 0.15) < 1e-9);
  assert.equal(v.alc.text, "10 %"); assert.ok(Math.abs(v.alc.fraction - 0.1) < 1e-9);
  const byKey = Object.fromEntries(v.instruments.map((i) => [i.key, i]));
  assert.ok(!("SWR" in byKey) && !("ALC" in byKey) && !("AGC" in byKey));                              // plus en doublon dans la partie défilante
  assert.equal(byKey.VD_METER.text, "13.8 V"); assert.equal(byKey.TEMP_METER.text, "31 °C"); assert.equal(byKey.ATT.text, "off"); assert.equal(byKey.COMP_METER.text, "6.0 dB");
  w.state({}, { levels: { RFPOWER_METER: 7, SWR: 99, ALC: -3 } });                                      // valeurs aberrantes : l'échelle ne déborde jamais
  const wild = w.ui.views.at(-1);
  assert.equal(wild.power, 1); assert.equal(wild.swr.fraction, 1); assert.equal(wild.alc.fraction, 0);
  w.state({}, {});
  const none = w.ui.views.at(-1);
  assert.equal(none.power, null); assert.equal(none.powerText, "—"); assert.equal(none.swr, null); assert.equal(none.alc, null);
  assert.deepEqual(none.instruments, []);
});

test("l'afficheur reçoit la fréquence au format du poste et le mode court", async () => {
  const w = makeWorld();
  await w.connected(); w.state({}, { frequency_hz: 3822500, mode: "PKTLSB" });
  const v = w.ui.views.at(-1);
  assert.equal(v.frequencyIcom, "3.822.50"); assert.equal(v.modeShort, "LSB-D");
});



// --------------------------------------------------------------------------- puissance d'émission

test("puissance : étiquette en watts quand le maximum est connu, sinon en pourcentage", () => {
  assert.equal(web.powerLabel(0.25, 100), "PWR 25W"); assert.equal(web.powerLabel(0.05, 100), "PWR 5W"); assert.equal(web.powerLabel(1, 100), "PWR 100W");
  assert.equal(web.powerLabel(0.05, 50), "PWR 2.5W"); assert.equal(web.powerLabel(0.8, 100), "PWR 80W");
  assert.equal(web.powerLabel(0.5, 0), "PWR 50%"); assert.equal(web.powerLabel(0.05, undefined), "PWR 5%"); assert.equal(web.powerLabel(1, null), "PWR 100%");
  assert.equal(web.powerLabel(undefined, 100), "PWR"); assert.equal(web.powerLabel(-1, 100), "PWR");
  assert.equal(web.powerLabel(0.502, 100), "PWR 50W"); assert.equal(web.powerLabel(0.051, 100), "PWR 5W"); assert.equal(web.powerLabel(0.996, 100), "PWR 100W");   // arrondis du poste
  assert.equal(web.powerLabel(0.37, 100), "PWR 37W"); assert.equal(web.powerLabel(0.37, 0), "PWR 37%");                                                         // valeur hors palier : telle quelle
  assert.deepEqual(web.POWER_STEPS, [0.05, 0.1, 0.25, 0.5, 0.8, 1]);
});

test("puissance : un appui passe à la valeur supérieure puis reboucle au début", () => {
  const loop = [0.05, 0.1, 0.25, 0.5, 0.8, 1, 0.05];
  for (let i = 0; i < loop.length - 1; i++) assert.equal(web.nextPower(loop[i]), loop[i + 1], "depuis " + loop[i]);
  assert.equal(web.nextPower(0.3), 0.5); assert.equal(web.nextPower(0), 0.05); assert.equal(web.nextPower(0.78), 0.8);   // entre deux paliers : le palier supérieur
  assert.equal(web.nextPower(0.051), 0.1); assert.equal(web.nextPower(0.047), 0.1); assert.equal(web.nextPower(0.502), 0.8);   // valeurs relues, arrondies par le poste : même palier
  assert.equal(web.nextPower(0.996), 0.05); assert.equal(web.nextPower(0.999), 0.05);                                           // ~100 % : retour au début
  assert.equal(web.nextPower(undefined), 0.05); assert.equal(web.nextPower(null), 0.05); assert.equal(web.nextPower(7), 0.05);   // inconnue : la plus faible
});

test("puissance : bouton PWR, cycle, verrouillé en émission, absent si le poste ne la fournit pas", async () => {
  const w = makeWorld();
  await w.connected(); w.hello({ max_power_w: 100 });
  w.state({}, { levels: { RFPOWER: 1 } });
  let v = w.ui.views.at(-1);
  assert.deepEqual(v.controls.at(-1), { key: "PWR", label: "PWR 100W", on: true });
  const seen = [];
  for (const level of [1, 0.05, 0.1, 0.25, 0.5, 0.8]) {
    w.state({}, { levels: { RFPOWER: level } });
    const pending = w.client.pressControl("PWR"); w.answer(true); await pending;
    const sent = w.sentCommands("set_level").at(-1);
    assert.equal(sent.name, "RFPOWER"); seen.push(sent.value);
  }
  assert.deepEqual(seen, [0.05, 0.1, 0.25, 0.5, 0.8, 1]);
  w.state({}, { levels: { RFPOWER: 0.5 } });
  assert.equal(w.ui.views.at(-1).controls.at(-1).label, "PWR 50W");
  w.hello({ max_power_w: 0 }); w.state({}, { levels: { RFPOWER: 0.5 } });
  assert.equal(w.ui.views.at(-1).controls.at(-1).label, "PWR 50%");           // maximum inconnu : pourcentage
  w.state({ state: "TX", owner: "phone" }, { levels: { RFPOWER: 0.5 } });
  assert.equal(w.ui.views.at(-1).controlsLocked, true);
  const before = w.sentCommands("set_level").length;
  assert.equal((await w.client.pressControl("PWR")).ok, false); assert.equal(w.sentCommands("set_level").length, before);
  w.state({}, {});
  assert.ok(!w.ui.views.at(-1).controls.some((c) => c.key === "PWR"));
});

// --------------------------------------------------------------------------- saisie de fréquence, chiffres, bandes

test("saisie de fréquence : kHz, MHz ou format du poste, refus de tout le reste", () => {
  const ok = [["7074", 7074000], ["7 074,5", 7074500], ["14205.5", 14205500], ["14.205", 14205000], ["7,074", 7074000], ["145", 145000000],
              ["7.074.00", 7074000], ["14.205.50", 14205500], ["144.300.00", 144300000], ["3.822.5", 3822500], ["0.5", 500000], ["1000", 1000000], [" 28 400 ", 28400000]];
  for (const [text, hz] of ok) assert.equal(web.parseFrequencyEntry(text), hz, text);
  for (const bad of ["", "   ", ".", "abc", "7074abc", "7..074", "7.074.000", "-7074", "1e3", null, undefined, "0", "0.0005", "9999999", "7074 kHz", "7.07.4"])
    assert.equal(web.parseFrequencyEntry(bad), null, String(bad));
});

test("chiffres de l'afficheur : le poids en Hz de chacun, y compris au-delà de 100 MHz", () => {
  const show = (hz) => web.frequencyDigits(hz).map((d) => d.char + (d.weight === null ? "" : ":" + d.weight)).join(" ");
  assert.equal(show(7074000), "7:1000000 . 0:100000 7:10000 4:1000 . 0:100 0:10");
  assert.equal(show(3822500), "3:1000000 . 8:100000 2:10000 2:1000 . 5:100 0:10");
  assert.equal(show(144300000), "1:100000000 4:10000000 4:1000000 . 3:100000 0:10000 0:1000 . 0:100 0:10");
  assert.equal(show(28074010), "2:10000000 8:1000000 . 0:100000 7:10000 4:1000 . 0:100 1:10");
  assert.deepEqual(web.frequencyDigits(null), []); assert.deepEqual(web.frequencyDigits(NaN), []);
  assert.equal(web.frequencyDigits(14200000).map((d) => d.char).join(""), web.formatIcomFrequency(14200000));
});

test("crans de fréquence : retenue entre chiffres, bornes", () => {
  assert.equal(web.nudgedFrequency(7074000, 1000, 1), 7075000); assert.equal(web.nudgedFrequency(7074000, 1000, -1), 7073000);
  assert.equal(web.nudgedFrequency(7099000, 1000, 1), 7100000);                // la retenue passe sur le chiffre voisin
  assert.equal(web.nudgedFrequency(14000000, 10, -1), 13999990); assert.equal(web.nudgedFrequency(29999990, 100, 3), 30000290);
  assert.equal(web.nudgedFrequency(1500, 1000, -5), 1000); assert.equal(web.nudgedFrequency(5999999000, 1e6, 10), 6000000000);   // bornes
  assert.deepEqual(web.STEPS_HZ.slice(0, 4), [10, 100, 500, 1000]);
});

test("crans de fréquence : l'affichage suit tout de suite, UNE seule commande part, la confirmation du poste libère l'affichage", async () => {
  const w = makeWorld();
  await w.connected(); w.state({}, { frequency_hz: 7074000 });
  assert.equal(w.client.nudgeFrequency(1000, 1), true); assert.equal(w.client.nudgeFrequency(1000, 1), true); assert.equal(w.client.nudgeFrequency(100, -2), true);
  const view = w.ui.views.at(-1);
  assert.equal(view.frequencyIcom, "7.075.80"); assert.equal(view.frequencyPending, true);       // 7074000 + 2000 - 200
  assert.equal(w.sentCommands("set_frequency").length, 0);                                          // regroupés : rien n'est parti
  w.env.fireTimeouts(); await new Promise((r) => setImmediate(r));
  assert.equal(w.sentCommands("set_frequency").length, 1); assert.equal(w.sentCommands("set_frequency")[0].hz, 7075800);
  w.answer(true); await new Promise((r) => setImmediate(r));
  w.state({}, { frequency_hz: 7074000 });                                                           // état en retard : on garde la valeur demandée
  assert.equal(w.ui.views.at(-1).frequencyIcom, "7.075.80");
  w.state({}, { frequency_hz: 7075800 });                                                           // le poste confirme
  assert.equal(w.ui.views.at(-1).frequencyPending, false); assert.equal(w.ui.views.at(-1).frequencyIcom, "7.075.80");
});

test("crans de fréquence : refusé en émission, valeur oubliée si le poste refuse ou ne répond pas", async () => {
  const w = makeWorld();
  await w.connected(); w.state({ state: "TX", owner: "phone" }, { frequency_hz: 7074000 });
  assert.equal(w.client.nudgeFrequency(1000, 1), false); assert.equal(w.sentCommands("set_frequency").length, 0);
  assert.ok(w.ui.logs.some(([t, l]) => /pendant l'émission/.test(t) && l === "warn"));
  w.state({}, { frequency_hz: 7074000 });
  w.client.nudgeFrequency(1000, 1);
  w.env.fireTimeouts(); await new Promise((r) => setImmediate(r));
  w.answer(false, { reason: "rig_error" }); await new Promise((r) => setImmediate(r));
  assert.equal(w.ui.views.at(-1).frequencyPending, false); assert.equal(w.ui.views.at(-1).frequencyIcom, "7.074.00");   // retour à la vraie fréquence
  w.client.nudgeFrequency(1000, 1);                                                                   // sans confirmation : abandon après le délai
  w.env.advance(3000); w.state({}, { frequency_hz: 7074000 });
  assert.equal(w.ui.views.at(-1).frequencyPending, false);
  const idle = makeWorld();
  assert.equal(idle.client.nudgeFrequency(1000, 1), false);                                           // non connecté
  await idle.connected(); idle.state({}, { frequency_hz: null });
  assert.equal(idle.client.nudgeFrequency(1000, 1), false);                                           // fréquence inconnue : rien d'inventé
  assert.equal(idle.client.nudgeFrequency(1000, 0), false);
});

test("bandes : repérage, point de départ, mémoire, respect des modes d'émission", () => {
  assert.equal(web.bandOf(14200000).key, "20"); assert.equal(web.bandOf(7100000).key, "40"); assert.equal(web.bandOf(50313000).key, "6");
  assert.equal(web.bandOf(14350000).key, "20"); assert.equal(web.bandOf(14350001), null); assert.equal(web.bandOf(7500000), null); assert.equal(web.bandOf(null), null);
  assert.deepEqual(web.BANDS.map((b) => b.key), ["160", "85", "80", "60", "45", "40", "30", "20", "17", "15", "12", "11", "10", "6"]);
  assert.equal(web.bandOf(3450000).key, "85"); assert.equal(web.bandOf(6660000).key, "45");
  assert.equal(web.bandOf(27430000).key, "11"); assert.equal(web.bandOf(28000000).key, "10");
  assert.deepEqual(web.bandTarget({}, "85", [], []), { hz: 3450000, mode: "PKTLSB" });
  assert.deepEqual(web.bandTarget({}, "45", [], []), { hz: 6660000, mode: "PKTLSB" });
  assert.deepEqual(web.bandTarget({}, "11", ["PKTUSB", "PKTLSB"], ["USB", "PKTUSB"]), { hz: 27430000, mode: "PKTUSB" });   // USB -> USB-D si l'émission l'exige
  for (let i = 1; i < web.BANDS.length; i++) assert.ok(web.BANDS[i - 1].hi < web.BANDS[i].lo, "bandes sans chevauchement");
  assert.deepEqual(web.bandTarget({}, "20", [], []), { hz: 14200000, mode: "USB" });
  assert.deepEqual(web.bandTarget({}, "40", [], []), { hz: 7100000, mode: "LSB" });
  assert.deepEqual(web.bandTarget({ 20: { hz: 14074000, mode: "PKTUSB" } }, "20", [], []), { hz: 14074000, mode: "PKTUSB" });          // la dernière utilisée
  assert.deepEqual(web.bandTarget({}, "40", ["PKTUSB", "PKTLSB"], ["LSB", "PKTLSB", "PKTUSB"]), { hz: 7100000, mode: "PKTLSB" });       // LSB -> LSB-D si l'émission est limitée aux modes données
  assert.deepEqual(web.bandTarget({}, "40", [], ["USB", "FM"]), { hz: 7100000, mode: null });                                           // mode absent du poste : on ne le change pas
  assert.equal(web.bandTarget({}, "99", [], []), null);
  const m1 = web.rememberBand({}, 14074000, "PKTUSB");
  assert.deepEqual(m1, { 20: { hz: 14074000, mode: "PKTUSB" } }); assert.equal(web.rememberBand(m1, 14074000, "PKTUSB"), null);
  assert.equal(web.rememberBand({}, 7500000, "USB"), null); assert.equal(web.rememberBand({}, 14200000, null), null);
  assert.deepEqual(web.rememberBand(m1, 7074000, "PKTUSB"), { 20: { hz: 14074000, mode: "PKTUSB" }, 40: { hz: 7074000, mode: "PKTUSB" } });
  const store = { get: () => JSON.stringify({ 20: { hz: 14074000, mode: "PKTUSB" }, 40: { hz: 14074000, mode: "USB" }, 15: { hz: 21100000, mode: "US\nB" }, 99: { hz: 1, mode: "USB" }, 10: "x" }) };
  assert.deepEqual(web.loadBandMemory(store), { 20: { hz: 14074000, mode: "PKTUSB" } });                                              // entrées hors bande ou mal formées écartées
  assert.deepEqual(web.loadBandMemory({ get: () => "{ pas du json" }), {}); assert.deepEqual(web.loadBandMemory({ get: () => null }), {});
});

test("modes : USB-D, LSB-D, FM-D, AM-D d'abord (noms Hamlib 4.6 ou 4.7), puis les autres dans l'ordre du poste", () => {
  assert.deepEqual(web.orderModes(["USB", "LSB", "CW", "FM", "AM", "PKTUSB", "PKTLSB", "PKTFM", "PKTAM"]),
                   ["PKTUSB", "PKTLSB", "PKTFM", "PKTAM", "USB", "LSB", "CW", "FM", "AM"]);
  assert.deepEqual(web.orderModes(["USB", "FM-D", "AM-D", "PKTUSB"]), ["PKTUSB", "FM-D", "AM-D", "USB"]);
  assert.deepEqual(web.orderModes(["USB", "CW"]), ["USB", "CW"]);
  assert.deepEqual(web.orderModes(null), []);
});

test("pastilles des boutons de bande : spots actifs du gris au rouge, bandes inconnues ignorées", () => {
  const levels = web.bandSpotLevels({ "20m": 12, "40m": 2, "10m": 30, "11m": 5, "2m": 40, "80m": 0, "17m": "x" });
  assert.deepEqual(levels, { 20: { count: 12, level: 2 }, 40: { count: 2, level: 1 }, 10: { count: 30, level: 3 }, 11: { count: 5, level: 2 } });
  assert.deepEqual(web.bandSpotLevels(null), {});
});

test("cluster DX : état des flux lisible, débit adapté à la vitesse de chaque flux, module silencieux signalé", () => {
  const data = { kind: "cluster_status", health: "orange", sources: [
    { name: "RBN", type: "rbn", verdict: "ok", last_10min: 340, last_spot_age_s: 2 },
    { name: "on0dxk", type: "telnet", verdict: "calme", last_10min: 3, last_spot_age_s: 2000 },
    { name: "db0sue", type: "telnet", verdict: "reserve", last_10min: 0, last_spot_age_s: null },
    { name: "clusterdx", type: "web", verdict: "ok", last_10min: 1, last_spot_age_s: 300 },
    { name: "W3LPL", type: "telnet", verdict: "attente", retry_in_s: 30 },
    { name: "VE7CC", type: "telnet", verdict: "echec", code: "callsign_refused" }] };
  const view = web.clusterStatusView(data, 10);
  assert.equal(view.title, "Une partie des flux seulement"); assert.equal(view.stale, false);
  assert.equal(view.lines[0].text, "RBN (RBN) : reçoit · 34 spots/min · dernier il y a 12 s");          // flux rapide : par minute
  assert.equal(view.lines[1].text, "on0dxk (cluster) : connecté, mais calme · 3 spots en 10 min · dernier il y a 34 min");
  assert.equal(view.lines[2].text, "db0sue (cluster) : en réserve (secours)"); assert.equal(view.lines[2].dot, "");
  assert.equal(view.lines[3].text, "clusterdx (page CB) : reçoit · 1 spot en 10 min · dernier il y a 5 min");
  assert.match(view.lines[4].text, /connexion en cours · nouvel essai dans 30 s/);
  assert.match(view.lines[5].text, /refusé · callsign_refused : voir openRemoteTRX Console, menu 5.1/); assert.equal(view.lines[5].dot, "red");
  const old = web.clusterStatusView(data, 120);
  assert.equal(old.stale, true); assert.match(old.staleText, /Plus de nouvelles du module Cluster DX depuis 2 min/);
  assert.equal(web.clusterStatusView({ health: "?" }, 0).health, "red");                                 // valeur douteuse : rouge
});

test("signaler un problème : rapport lisible, sans mot de passe, rangé sur la station", async () => {
  const w = makeWorld();
  await w.connected(); w.hello({ version: "0.40.0", spectrum: { level_max: 160 } });
  w.state({}, { frequency_hz: 7074000, mode: "PKTUSB" });
  w.client.recordError("TypeError: x is undefined");
  for (let i = 0; i < 12; i++) w.client.recordError("erreur " + i);                        // 10 au plus
  const text = w.client.problemReport("Le waterfall reste noir", { userAgent: "Chrome Android", screen: "412×860", layout: "portrait" });
  assert.match(text, /=== Rapport de problème openRemoteTRX ===/);
  assert.match(text, /Le waterfall reste noir/); assert.match(text, /Station : v0\.40\.0/); assert.match(text, /Chrome Android/);
  assert.match(text, /7 074 000 Hz PKTUSB/); assert.match(text, /erreur 11/); assert.doesNotMatch(text, /erreur 0\b/);
  assert.doesNotMatch(text, /mot de passe|password/i);                                     // jamais de secret
  assert.ok(web.formatProblemReport({ now: 0, description: "x".repeat(40000), logs: [] }).length <= 30000);
  const done = w.client.sendProblemReport(text);
  const msg = w.sentCommands("bug_report").at(-1);
  assert.equal(msg.text, text); assert.equal(Object.keys(msg)[0], "cmd");                   // « cmd » d'abord : la station reconnaît le préfixe
  w.answer(true, { name: "page-20261028-100000-phone.txt" }); await done;
  assert.ok(w.ui.logs.some(([t]) => /Rapport envoyé à la station/.test(t)));
  const refused = w.client.sendProblemReport(text); w.answer(false, { reason: "report_too_soon" }); await refused;
  assert.ok(w.ui.logs.some(([t]) => /vient déjà d'être envoyé/.test(t)));
});

test("version de la station : affichée seulement si elle a une forme de version", () => {
  assert.equal(web.versionLabel("0.37.0"), "v0.37.0");
  assert.equal(web.versionLabel("1.2.3-beta.1"), "v1.2.3-beta.1");
  for (const bad of [undefined, null, 37, "", "abc", "0.37", "<b>1.0.0</b>", "1.0.0 " + "x".repeat(50)]) assert.equal(web.versionLabel(bad), "", String(bad));
});

test("poste utilisé sur place : texte du bandeau, reprise de la main", async () => {
  assert.deepEqual(web.localView({ state: "RX" }), { active: false, transmitting: false, text: "" });
  const knob = web.localView({ local_remaining_s: 101, local_reason: "frequency", local_tx: false });
  assert.equal(knob.active, true); assert.equal(knob.transmitting, false);
  assert.match(knob.text, /POSTE UTILISÉ SUR PLACE \(fréquence changée sur le poste\) : PTT à distance bloqué encore 1:41/);
  const mic = web.localView({ local_remaining_s: 120, local_reason: "tx", local_tx: true });
  assert.equal(mic.transmitting, true); assert.match(mic.text, /micro du poste.*pendant l'émission locale/);
  const w = makeWorld();
  await w.connected();
  const done = w.client.releaseLocal();
  assert.equal(w.sentCommands("local_release").length, 1);
  w.answer(false, { reason: "local_tx" }); await done;
  assert.ok(w.ui.logs.some(([t]) => /émet en ce moment depuis son micro/.test(t)));
  const again = w.client.releaseLocal(); w.answer(true); await again;
  assert.ok(w.ui.logs.some(([t]) => /Main reprise/.test(t)));
});

test("température du poste : bandeau d'avertissement puis de coupure", () => {
  assert.deepEqual(web.tempView({ state: "RX" }), { level: "", text: "" });
  assert.deepEqual(web.tempView(null), { level: "", text: "" });
  const warm = web.tempView({ temp_alert: "warn", temp_c: 43.6 });
  assert.equal(warm.level, "warn"); assert.match(warm.text, /Poste chaud \(44 °C\)/);
  const hot = web.tempView({ temp_alert: "hot", temp_c: 51 });
  assert.equal(hot.level, "hot"); assert.match(hot.text, /POSTE TROP CHAUD \(51 °C\).*coupée et refusée/);
  assert.equal(web.tempView({ temp_alert: "<b>", temp_c: 51 }).level, "");
});

test("bouton du mode : USB-D <-> LSB-D, USB -> USB-D, LSB -> LSB-D, autre -> USB-D ; refusé pendant l'émission", async () => {
  const all = ["USB", "LSB", "CW", "FM", "PKTUSB", "PKTLSB"];
  assert.equal(web.pillModeTarget("PKTUSB", all), "PKTLSB");
  assert.equal(web.pillModeTarget("PKTLSB", all), "PKTUSB");
  assert.equal(web.pillModeTarget("USB", all), "PKTUSB");
  assert.equal(web.pillModeTarget("LSB", all), "PKTLSB");
  for (const other of ["CW", "FM", "AM", null]) assert.equal(web.pillModeTarget(other, all), "PKTUSB");
  assert.equal(web.pillModeTarget("USB", ["USB", "LSB"]), null);                     // poste sans mode données : rien
  const w = makeWorld();
  await w.connected(); w.hello({ capabilities: { modes: all }, tx_modes: [] });
  w.state({}, { frequency_hz: 7074000, mode: "PKTUSB" });
  const done = w.client.pressModePill();
  assert.deepEqual([w.sentCommands("set_mode").at(-1).mode, w.sentCommands("set_mode").at(-1).passband], ["PKTLSB", 0]);
  w.answer(true); await done;
  w.state({ state: "TX", owner: "phone" }, { frequency_hz: 7074000, mode: "PKTLSB" });
  const count = w.sentCommands("set_mode").length;
  assert.equal((await w.client.pressModePill()).reason, "tx_active");
  assert.equal(w.sentCommands("set_mode").length, count);                                 // rien envoyé pendant l'émission
});

test("bandes : la dernière fréquence stable est mémorisée, puis rappelée (mode d'abord, puis fréquence)", async () => {
  const w = makeWorld();
  await w.connected(); w.hello({ capabilities: { modes: ["USB", "LSB", "PKTUSB", "PKTLSB"] }, tx_modes: [] });
  w.state({}, { frequency_hz: 14074000, mode: "PKTUSB" });
  w.env.advance(800); w.state({}, { frequency_hz: 14074000, mode: "PKTUSB" });
  assert.equal(w.env.store.get("trx.bands"), undefined);                                              // pas encore stable
  w.env.advance(1000); w.state({}, { frequency_hz: 14074000, mode: "PKTUSB" });
  assert.deepEqual(JSON.parse(w.env.store.get("trx.bands")), { 20: { hz: 14074000, mode: "PKTUSB" } });
  w.state({}, { frequency_hz: 7100000, mode: "LSB" });                                                  // on part sur 40 m
  let pending = w.client.goBand("20");
  await new Promise((r) => setImmediate(r)); w.answer(true);
  await new Promise((r) => setImmediate(r)); w.answer(true); await pending;
  assert.deepEqual([w.sentCommands("set_mode").at(-1).mode, w.sentCommands("set_mode").at(-1).passband], ["PKTUSB", 0]);
  assert.equal(w.sentCommands("set_frequency").at(-1).hz, 14074000);
  assert.ok(w.dc().sent.findIndex((m) => m.cmd === "set_mode") < w.dc().sent.findIndex((m) => m.cmd === "set_frequency"));
  w.state({}, { frequency_hz: 14074000, mode: "PKTUSB" });                                             // déjà dans le bon mode : pas de set_mode
  const modes = w.sentCommands("set_mode").length;
  pending = w.client.goBand("20"); await new Promise((r) => setImmediate(r)); w.answer(true); await pending;
  assert.equal(w.sentCommands("set_mode").length, modes);
  pending = w.client.goBand("10"); await new Promise((r) => setImmediate(r)); w.answer(true);        // bande jamais utilisée : point de départ usuel
  await new Promise((r) => setImmediate(r)); w.answer(true); await pending;
  assert.deepEqual([w.sentCommands("set_mode").at(-1).mode, w.sentCommands("set_frequency").at(-1).hz], ["USB", 28400000]);
  w.state({ state: "TX", owner: "phone" }, { frequency_hz: 14074000, mode: "PKTUSB" });
  const frequencies = w.sentCommands("set_frequency").length;
  assert.equal((await w.client.goBand("40")).ok, false); assert.equal(w.sentCommands("set_frequency").length, frequencies);    // refusé en émission
  w.state({ state: "TX", owner: "phone" }, { frequency_hz: 7074000, mode: "LSB" });
  w.env.advance(5000); w.state({ state: "TX", owner: "phone" }, { frequency_hz: 7074000, mode: "LSB" });
  assert.equal(JSON.parse(w.env.store.get("trx.bands"))["40"], undefined);                              // rien n'est mémorisé pendant l'émission
  assert.equal(w.ui.views.at(-1).band, "40");
});

test("bandes : les modes d'émission autorisés sont respectés au rappel", async () => {
  const w = makeWorld();
  await w.connected(); w.hello({ capabilities: { modes: ["USB", "LSB", "PKTUSB", "PKTLSB"] }, tx_modes: ["PKTUSB", "PKTLSB"] });
  w.state({}, { frequency_hz: 14200000, mode: "PKTUSB" });
  const pending = w.client.goBand("80"); await new Promise((r) => setImmediate(r)); w.answer(true);
  await new Promise((r) => setImmediate(r)); w.answer(true); await pending;
  assert.equal(w.sentCommands("set_mode").at(-1).mode, "PKTLSB"); assert.equal(w.sentCommands("set_frequency").at(-1).hz, 3700000);
});

// --------------------------------------------------------------------------- journal des pertes de connexion

const lossOpts = { clientId: "phone", password: "mot de passe de test", useMic: false };

test("perte de connexion : rapport complet, enregistré, signalé à l'écran", async () => {
  const w = makeWorld();
  await w.connected(); w.state({ state: "RX" });
  w.env.advance(65000); w.state({});                                           // 65 s de session
  w.client.lastRttMs = 85; w.client.pingFailures = 2;
  w.client.ui.log("Une ligne avant la coupure", "");
  w.dc().onclose();
  const e = w.ui.lossEvents.at(-1);
  assert.deepEqual([e.kind, e.code, e.title], ["lost", "datachannel_closed", "Canal de contrôle fermé"]);
  assert.equal(e.details.sessionS, 65); assert.equal(e.details.lastRttMs, 85); assert.equal(e.details.pingFailures, 2); assert.equal(e.details.online, true);
  assert.equal(e.details.visible, true); assert.equal(e.details.ptt, "RX"); assert.equal(e.details.txMine, false);
  assert.ok(e.logs.some((l) => /Une ligne avant la coupure/.test(l.text)) && e.logs.length <= 8);
  assert.equal(w.client.connected, false); assert.deepEqual(w.ui.statuses.at(-1), ["Déconnecté", "bad"]);
  assert.ok(w.ui.logs.some(([t, l]) => /Connexion perdue : Canal de contrôle fermé/.test(t) && l === "bad"));
  assert.equal(JSON.parse(w.env.store.get("trx.losses")).length, 1);            // survit au rechargement de la page
  assert.equal(w.ui.lossLists.at(-1).length, 1);
});

test("perte de connexion : les 10 dernières seulement, la plus récente d'abord, rechargées après redémarrage de la page", async () => {
  const w = makeWorld();
  const codes = ["datachannel_closed", "connection_failed", "ice_failed", "connection_closed", "silence"];
  for (let i = 0; i < 12; i++) {
    await w.connected(); w.state({});
    w.env.advance(1000);
    const pc = w.pc();
    if (i % 5 === 0) w.dc().onclose();
    else if (i % 5 === 1) { pc.connectionState = "failed"; pc.onconnectionstatechange(); }
    else if (i % 5 === 2) { pc.iceConnectionState = "failed"; pc.oniceconnectionstatechange(); }
    else if (i % 5 === 3) { pc.connectionState = "closed"; pc.onconnectionstatechange(); }
    else { w.env.advance(6000); w.env.tick(); }
  }
  const list = w.client.losses;
  assert.equal(list.length, web.MAX_LOSSES); assert.equal(list.length, 10);
  assert.deepEqual(list.slice(0, 5).map((e) => e.code), ["connection_failed", "datachannel_closed", "silence", "connection_closed", "ice_failed"]);   // i = 11, 10, 9, 8, 7
  assert.ok(list[0].t >= list[9].t);                                             // ordre : la plus récente en tête
  assert.deepEqual([...new Set(list.map((e) => e.code))].sort(), [...codes].sort());
  const again = makeWorld({ storage: w.env.storage });                           // page rechargée : l'historique est toujours là
  assert.equal(again.client.losses.length, 10); assert.equal(again.client.losses[0].code, list[0].code);
  again.client.clearLosses();
  assert.equal(again.client.losses.length, 0); assert.equal(JSON.parse(w.env.store.get("trx.losses")).length, 0);
});

test("perte de connexion : « disconnected » seul n'est qu'un avertissement, la déconnexion voulue n'est jamais une perte", async () => {
  const w = makeWorld();
  await w.connected(); w.state({});
  w.pc().connectionState = "disconnected"; w.pc().onconnectionstatechange();
  assert.equal(w.client.connected, true); assert.equal(w.ui.lossEvents.length, 0);
  assert.ok(w.ui.logs.some(([t, l]) => /instable/.test(t) && l === "warn"));
  w.client.disconnect();                                                         // l'utilisateur se déconnecte
  assert.equal(w.ui.lossEvents.length, 0); assert.equal(w.client.losses.length, 0);
  const closed = w.pc(); closed.connectionState = "closed";
  assert.equal(closed.onconnectionstatechange, null);                            // plus aucun rappel après une déconnexion voulue
});

test("perte de connexion : silence de la station détecté, avec le contexte (hors ligne, page masquée, émission en cours)", async () => {
  const w = makeWorld();
  await w.connected(); w.state({});
  w.env.advance(4000); w.env.tick();
  assert.equal(w.client.connected, true);                                        // 4 s sans nouvelle : encore toléré
  w.state({});                                                                   // une nouvelle arrive : le compteur repart
  w.env.advance(4000); w.env.tick();
  assert.equal(w.client.connected, true);
  w.env.online = false; w.env.visible = false;
  w.env.advance(2000); w.env.tick();                                             // 6 s de silence cette fois
  const e = w.ui.lossEvents.at(-1);
  assert.deepEqual([e.code, e.kind], ["silence", "lost"]); assert.equal(e.details.lastMsgAgoS, 6);
  assert.equal(e.details.online, false); assert.equal(e.details.visible, false);
  const text = web.describeLoss(e);
  assert.match(text, /PLUS de réseau/); assert.match(text, /MASQUÉE/); assert.match(text, /dernier message il y a 6 s/);
  const tx = makeWorld();
  await tx.connected(); tx.state({ state: "TX", owner: "phone" });
  tx.env.advance(6000); tx.env.tick();
  assert.equal(tx.ui.lossEvents.at(-1).details.txMine, true); assert.match(web.describeLoss(tx.ui.lossEvents.at(-1)), /ton émission : coupée par la station/);
});

test("échecs de connexion : identifiants, station occupée, réponse inattendue, station injoignable", async () => {
  const cases = [[401, "auth", /mot de passe refusé/], [503, "busy", /occupée/], [500, "http", /répondu 500/]];
  for (const [status, code, message] of cases) {
    const w = makeWorld({ offerStatus: status });
    await assert.rejects(() => w.client.connect(lossOpts), message);
    const e = w.ui.lossEvents.at(-1);
    assert.deepEqual([e.kind, e.code], ["failed", code]); assert.equal(w.client.connected, false); assert.deepEqual(w.ui.statuses.at(-1), ["Erreur", "bad"]);
    assert.equal(w.client.losses.length, 1);
  }
  const down = makeWorld({ postOffer: async () => { throw new TypeError("Failed to fetch"); } });
  await assert.rejects(() => down.client.connect(lossOpts), /injoignable/);
  const e = down.ui.lossEvents.at(-1);
  assert.deepEqual([e.kind, e.code], ["failed", "network"]); assert.match(e.details.detail, /Failed to fetch/);
  const broken = makeWorld({ RTCPeerConnection: function () { throw new Error("WebRTC indisponible"); } });
  await assert.rejects(() => broken.client.connect(lossOpts), /WebRTC indisponible/);
  assert.equal(broken.ui.lossEvents.at(-1).code, "client_error"); assert.match(broken.ui.lossEvents.at(-1).details.detail, /WebRTC indisponible/);
});

test("échec de connexion : le canal de contrôle ne s'ouvre jamais (UDP bloqué) : délai, rapport et nettoyage", async () => {
  const w = makeWorld();
  await w.client.connect(lossOpts);                                              // la station répond, mais « hello » n'arrive jamais
  assert.equal(w.client.connected, false); assert.equal(w.ui.lossEvents.length, 0);
  w.env.fireTimeouts();
  const e = w.ui.lossEvents.at(-1);
  assert.deepEqual([e.kind, e.code], ["failed", "no_hello"]); assert.match(e.explain, /UDP/);
  assert.equal(w.client.closed, true); assert.deepEqual(w.ui.statuses.at(-1), ["Erreur", "bad"]); assert.equal(w.pc().closed, true);
  assert.ok(w.ui.logs.some(([t, l]) => /jamais ouvert/.test(t) && l === "bad"));
  const ok = makeWorld();
  await ok.client.connect(lossOpts); ok.hello();                                // hello à temps : le délai est annulé
  ok.env.fireTimeouts();
  assert.equal(ok.client.connected, true); assert.equal(ok.ui.lossEvents.length, 0);
});

test("rapport de perte : texte lisible, résumé, historique corrompu ignoré", async () => {
  const w = makeWorld();
  await w.connected(); w.state({ state: "RX" });
  w.env.advance(125000); w.state({}); w.client.lastRttMs = 40;
  w.pc().connectionState = "failed"; w.pc().iceConnectionState = "disconnected"; w.pc().onconnectionstatechange();
  const e = w.ui.lossEvents.at(-1);
  const fmt = (t) => "01/01/2026 12:00:" + String(Math.floor(t / 1000) % 60).padStart(2, "0");
  const text = web.describeLoss(e, fmt);
  for (const part of ["Perte de connexion — 01/01/2026", "Raison : Liaison réseau échouée", "Explication :", "Piste :", "session 2 min 5 s", "dernier temps de réponse 40 ms",
                      "PTT RX", "ICE : disconnected", "Dernières lignes du journal :"]) assert.ok(text.includes(part), part);
  assert.match(web.lossSummary(e, fmt), /^01\/01\/2026 12:00:\d\d · Liaison réseau échouée$/);
  const failed = Object.assign({}, e, { kind: "failed" });
  assert.match(web.describeLoss(failed, fmt), /^Échec de connexion/); assert.match(web.lossSummary(failed, fmt), /\(échec de connexion\)$/);
  assert.deepEqual(web.loadLosses({ get: () => "{ pas du json" }), []); assert.deepEqual(web.loadLosses({ get: () => '{"a":1}' }), []);
  assert.deepEqual(web.loadLosses({ get: () => JSON.stringify([null, 5, { title: "x" }, { title: "ok", t: 1 }]) }).map((x) => x.title), ["ok"]);
  assert.equal(web.loadLosses({ get: () => JSON.stringify(Array.from({ length: 30 }, (_, i) => ({ title: "t" + i, t: i }))) }).length, 10);
  for (const code of Object.keys(web.LOSS_REASONS)) {
    const r = web.LOSS_REASONS[code];
    assert.ok(["lost", "failed"].includes(r.kind) && r.title && r.explain && r.hint, code);
  }
});


// --------------------------------------------------------------------------- reconnexion automatique

const PASSWORD = "s3cret-mdp-de-test";
const nextTick = () => new Promise((r) => setImmediate(r));
async function up(w, extra) {
  await w.client.connect(Object.assign({ clientId: "phone", password: PASSWORD, useMic: false, reconnectWindowS: 15 }, extra || {}));
  w.hello(); w.state({});
}
async function ticks(w, count, ms) {                                              // le temps passe par pas de 500 ms, la boucle de reconnexion bat
  for (let i = 0; i < count; i++) { w.env.advance(ms || 500); w.env.tickAll(); await nextTick(); await nextTick(); await nextTick(); }
}
const lastReconnect = (w) => w.ui.reconnects.at(-1);
function flaky() {                                                                 // une station dont on peut couper l'accès
  const state = { down: false, offers: [] };
  state.postOffer = async (body) => {
    state.offers.push(body);
    if (state.down) throw new TypeError("Failed to fetch");
    return { status: 200, body: { sdp: "v=0 réponse", type: "answer" } };
  };
  return state;
}

test("reconnexion : une micro-coupure est rattrapée sans redemander le mot de passe, rien n'est réarmé", async () => {
  const net = flaky(), w = makeWorld({ postOffer: net.postOffer });
  await up(w, { useMic: true }); w.client.setArmed(true);
  assert.equal(net.offers.length, 1);
  w.dc().onclose();                                                                // micro-coupure 4G
  assert.deepEqual([lastReconnect(w).active, lastReconnect(w).remainingS, lastReconnect(w).windowS], [true, 15, 15]);
  assert.deepEqual(w.ui.statuses.at(-1), ["Reconnexion…", "busy"]);
  assert.equal(w.client.connected, false); assert.equal(w.client.armed, false);       // « Émission autorisée » est décochée : il faudra la recocher
  assert.ok(w.ui.logs.some(([t, l]) => /Reconnexion automatique pendant 15 s/.test(t) && l === "bad"));
  assert.equal(w.client.losses.length, 1);                                         // la perte est consignée une fois
  await ticks(w, 2);
  assert.equal(net.offers.length, 2);                                              // un essai est parti
  assert.deepEqual([net.offers[1].client_id, net.offers[1].password], ["phone", PASSWORD]);   // avec les mêmes identifiants, sans rien demander
  assert.deepEqual(w.ui.statuses.at(-1), ["Reconnexion…", "busy"]);
  w.hello(); w.state({});                                                          // la station répond
  assert.deepEqual([lastReconnect(w).active, lastReconnect(w).outcome], [false, "ok"]);
  assert.equal(w.client.connected, true); assert.equal(w.client.armed, false); assert.equal(w.mic.enabled, false);   // jamais d'émission reprise toute seule
  assert.ok(w.ui.logs.some(([t]) => /Reconnecté après \d+ s \(1 essai\)\. Recoche « Émission autorisée »/.test(t)));
  assert.equal(w.client.losses.length, 1);
  assert.deepEqual([w.client.losses[0].details.reconnect.outcome, w.client.losses[0].details.reconnect.attempts], ["ok", 1]);
  assert.match(web.lossSummary(w.client.losses[0]), /· reconnecté en \d+ s$/); assert.match(web.describeLoss(w.client.losses[0]), /reconnexion automatique réussie après \d+ s, 1 essai\(s\)/);
  assert.ok([...w.env.store.values()].every((v) => !v.includes(PASSWORD)));          // le mot de passe n'est JAMAIS enregistré
  assert.equal(JSON.parse(w.env.store.get("trx.losses"))[0].details.reconnect.outcome, "ok");
  await ticks(w, 6); assert.equal(net.offers.length, 2);                           // plus aucun essai une fois reconnecté
});

test("reconnexion : essais répétés jusqu'à la fin du délai, UNE seule entrée dans l'historique, puis abandon définitif", async () => {
  const net = flaky(), w = makeWorld({ postOffer: net.postOffer });
  await up(w);
  net.down = true;
  w.dc().onclose();
  const seen = [];
  for (let i = 0; i < 40; i++) { await ticks(w, 1); seen.push(lastReconnect(w).remainingS); if (!lastReconnect(w).active) break; }
  assert.equal(seen[0], 15);                                                       // le décompte part de 15 s
  assert.ok(seen.includes(10) && seen.includes(5));                                // et descend seconde après seconde
  const attempts = net.offers.length - 1;
  assert.ok(attempts >= 4 && attempts <= 6, "essais : " + attempts);                // espacés 1,5 s puis 3 s puis 4,5 s
  assert.deepEqual([lastReconnect(w).active, lastReconnect(w).outcome], [false, "timeout"]);
  assert.deepEqual(w.ui.statuses.at(-1), ["Déconnecté", "bad"]);
  assert.ok(w.ui.logs.some(([t, l]) => /Reconnexion abandonnée : plus de liaison après 15 s/.test(t) && l === "bad"));
  assert.equal(w.client.losses.length, 1);                                         // les essais ratés n'encombrent pas l'historique
  assert.deepEqual([w.client.losses[0].details.reconnect.outcome, w.client.losses[0].details.reconnect.attempts], ["timeout", attempts]);
  assert.match(web.describeLoss(w.client.losses[0]), /abandonnée \(délai écoulé\) après 1[5-9] s/);
  assert.equal(w.client.reconnecting, null); assert.equal(w.client._credentials, null);   // le mot de passe est oublié
  const sent = net.offers.length;
  await ticks(w, 20); assert.equal(net.offers.length, sent);                       // plus aucun essai, ni aucune minuterie qui tourne
});

test("reconnexion : identifiants refusés = arrêt immédiat, un seul essai (la station bloque après 5 échecs)", async () => {
  const net = flaky(), w = makeWorld({ postOffer: net.postOffer });
  await up(w);
  const bodies = [];
  w.env.postOffer = async (body) => { bodies.push(body); return { status: 401, body: null }; };
  w.dc().onclose();
  await ticks(w, 3);
  assert.equal(bodies.length, 1);
  assert.deepEqual([lastReconnect(w).active, lastReconnect(w).outcome], [false, "auth"]);
  assert.deepEqual(w.ui.statuses.at(-1), ["Déconnecté", "bad"]); assert.ok(w.ui.logs.some(([t]) => /identifiants refusés par la station/.test(t)));
  await ticks(w, 12); assert.equal(bodies.length, 1);
  assert.equal(w.client.losses[0].details.reconnect.outcome, "auth"); assert.equal(w.client._credentials, null);
});

test("visiteurs : un compte visiteur n'envoie RIEN d'autre que get_state et spectrum_watch", async () => {
  const w = makeWorld();
  await w.connected({ useMic: false });
  w.hello({ role: "listener", pseudo: "Radio-club" });
  w.state({});
  for (const cmd of ["toggle", "stop", "set_frequency", "memory_recall", "spectrum_set", "listener_kick", "bug_report"]) {
    const res = await w.client.send(cmd, {});
    assert.equal(res.reason, "forbidden", cmd);
    assert.equal(w.sentCommands(cmd).length, 0, cmd);
  }
  w.client._sendRaw({ cmd: "heartbeat" });
  assert.equal(w.sentCommands("heartbeat").length, 0);
  const pending = w.client.send("get_state");
  assert.equal(w.sentCommands("get_state").length, 1);
  w.answer(true); await pending;
  assert.equal(w.ui.views.at(-1).listener, true);
  const op = makeWorld();
  await op.connected({ useMic: false }); op.hello({ role: "operator" }); op.state({});
  op.client.send("stop");
  assert.equal(op.sentCommands("stop").length, 1); assert.equal(op.ui.views.at(-1).listener, false);
});

test("visiteurs : présence (🎧 N, pseudos ×2, attente de l'opérateur, surcharge, Déconnecter pour l'opérateur seul)", () => {
  const presence = { operators: 1, listeners: 3, max_listeners: 5, grace_remaining_s: null, suspended: null,
    people: [{ pseudo: "Kriss", role: "operator", since_s: 4000, count: 1 }, { pseudo: "Club", role: "listener", since_s: 125, count: 2 },
             { pseudo: "<b>x</b>", role: "listener", since_s: 5, count: 1 }],
    connections: [{ id: "phone", pseudo: "Kriss", role: "operator", source: "a", since_s: 4000 },
                  { id: "club1", pseudo: "Club", role: "listener", source: "198.51.100.7", since_s: 125 }] };
  const op = web.presenceView(presence, "operator");
  assert.equal(op.label, "🎧 3"); assert.deepEqual(op.people.map((p) => p.text), ["Kriss", "Club ×2", "<b>x</b>"]);
  assert.deepEqual(op.people.map((p) => p.since), ["1 h 06", "2 min", "5 s"]);
  assert.deepEqual(op.kick.map((k) => k.account), ["club1"]); assert.match(op.kick[0].detail, /198\.51\.100\.7/);
  const vis = web.presenceView(Object.assign({}, presence, { connections: undefined }), "listener");
  assert.deepEqual(vis.kick, []); assert.equal(vis.canReopen, false);
  assert.equal(web.presenceView(Object.assign({}, presence, { listeners: 0 }), "operator").label, "");
  assert.match(web.presenceView(Object.assign({}, presence, { grace_remaining_s: 42.4 }), "listener").grace, /dans 42 s/);
  const hot = web.presenceView(Object.assign({}, presence, { suspended: { message: "Station surchargée (processeur à 87 °C)" } }), "operator");
  assert.match(hot.suspended, /87 °C/); assert.equal(hot.canReopen, true);
  assert.equal(web.presenceView(null, "operator"), null);
});

test("visiteurs : accès refusé (403) avec le message de la station ; « bye » = aucune reconnexion automatique", async () => {
  const w = makeWorld({ postOffer: async () => ({ status: 403, body: { error: "operator_absent", message: "L'opérateur n'est pas connecté à la station." } }) });
  await assert.rejects(() => w.client.connect(lossOpts), /opérateur n'est pas connecté/);
  const e = w.ui.lossEvents.at(-1);
  assert.deepEqual([e.kind, e.code], ["failed", "refused"]); assert.match(e.details.detail, /opérateur n'est pas connecté/);
  const full = makeWorld({ postOffer: async () => ({ status: 503, body: { error: "listeners_full", message: "Nombre maximal de visiteurs atteint." } }) });
  await assert.rejects(() => full.client.connect(lossOpts), /visiteurs atteint/);
  const net = flaky(), v = makeWorld({ postOffer: net.postOffer });
  await up(v);
  v.dc().onmessage({ data: JSON.stringify({ type: "bye", reason: "operator_absent", message: "Opérateur absent." }) });
  const sent = net.offers.length;
  v.dc().onclose();
  await ticks(v, 10);
  assert.equal(net.offers.length, sent);                                          // la station a dit pourquoi : on ne réessaie pas
  assert.ok(v.ui.logs.some(([t]) => /fermé la connexion : Opérateur absent/.test(t)));
});

test("reconnexion : déconnexion voulue ou annulation = aucun essai ; une connexion manuelle reprend la main", async () => {
  const net = flaky(), w = makeWorld({ postOffer: net.postOffer });
  await up(w); w.client.disconnect();                                               // l'utilisateur se déconnecte
  assert.ok(!w.ui.reconnects.some((r) => r.active)); assert.equal(w.client._credentials, null);
  await ticks(w, 8); assert.equal(net.offers.length, 1);
  const c = makeWorld({ postOffer: net.postOffer });
  await up(c); c.dc().onclose();
  assert.equal(lastReconnect(c).active, true);
  c.client.cancelReconnect();                                                       // bouton « Annuler »
  assert.deepEqual([lastReconnect(c).active, lastReconnect(c).outcome], [false, "cancelled"]); assert.deepEqual(c.ui.statuses.at(-1), ["Déconnecté", ""]);
  const before = net.offers.length;
  await ticks(c, 8); assert.equal(net.offers.length, before);
  const d = makeWorld({ postOffer: net.postOffer });
  await up(d); d.dc().onclose();
  d.client.disconnect();                                                            // « Déconnecter » pendant la reconnexion
  assert.equal(lastReconnect(d).outcome, "cancelled"); const n = net.offers.length; await ticks(d, 8); assert.equal(net.offers.length, n);
  const e = makeWorld({ postOffer: net.postOffer });
  await up(e); e.dc().onclose();
  await e.client.connect({ clientId: "phone", password: "nouveau", useMic: false, reconnectWindowS: 0 });   // connexion manuelle pendant la reconnexion
  assert.equal(e.client.reconnecting, null); e.hello();
  assert.equal(net.offers.at(-1).password, "nouveau");
  const m = net.offers.length; await ticks(e, 8); assert.equal(net.offers.length, m);
});

test("reconnexion : sans réseau on attend (pas d'essai inutile), au retour du réseau on retente aussitôt", async () => {
  const net = flaky(), w = makeWorld({ postOffer: net.postOffer });
  await up(w);
  w.env.online = false;
  w.dc().onclose();
  await ticks(w, 6);                                                                // 3 s hors ligne
  assert.equal(net.offers.length, 1); assert.equal(lastReconnect(w).remainingS, 12); assert.equal(lastReconnect(w).attempt, 0);
  w.env.online = true; w.client.onNetworkOnline();                                  // événement « online » du navigateur
  await ticks(w, 1);
  assert.equal(net.offers.length, 2); w.hello();
  assert.equal(lastReconnect(w).outcome, "ok");
  const v = makeWorld({ postOffer: net.postOffer });
  await up(v); v.env.online = false; v.dc().onclose();
  await ticks(v, 2); const base = net.offers.length;
  v.env.online = true; v.client.onVisibility(false);                                // retour de la page au premier plan : même effet
  await ticks(v, 1); assert.equal(net.offers.length, base + 1);
});

test("reconnexion : durée réglable (15, 30, 60 s), valeurs hors limites ramenées, 0 = désactivée comme avant", async () => {
  for (const [window, wanted] of [[30, 30], [60, 60], [500, 300], [-5, 0], ["abc", 0], [undefined, 0], [14.6, 15]]) {
    const w = makeWorld(); await up(w, { reconnectWindowS: window });
    assert.equal(w.client.autoWindowS, wanted, String(window));
  }
  const net = flaky(), long = makeWorld({ postOffer: net.postOffer });
  await up(long, { reconnectWindowS: 30 }); net.down = true; long.dc().onclose();
  assert.equal(lastReconnect(long).remainingS, 30);
  await ticks(long, 58);                                                            // 29 s : toujours en reconnexion
  assert.equal(lastReconnect(long).active, true); assert.ok(lastReconnect(long).remainingS <= 2);
  await ticks(long, 4);                                                             // 31 s : abandon
  assert.deepEqual([lastReconnect(long).active, lastReconnect(long).outcome], [false, "timeout"]);
  assert.match(long.ui.logs.map(([t]) => t).join("\n"), /plus de liaison après 30 s/);
  const off = makeWorld({ postOffer: net.postOffer }); net.down = false;
  await up(off, { reconnectWindowS: 0 }); off.dc().onclose();                       // désactivée : comportement d'origine
  assert.equal(off.ui.reconnects.filter((r) => r.active).length, 0); assert.deepEqual(off.ui.statuses.at(-1), ["Déconnecté", "bad"]);
  assert.equal(off.client.losses.length, 1); assert.equal(off.client._credentials, null);
});

test("reconnexion : un canal qui ne s'ouvre pas est abandonné au bout de 6 s pour réessayer", async () => {
  const net = flaky(), w = makeWorld({ postOffer: net.postOffer });
  await up(w, { reconnectWindowS: 60 });
  w.dc().onclose();
  await ticks(w, 2);
  assert.equal(net.offers.length, 2); assert.equal(lastReconnect(w).attempt, 1);    // essai 1 parti, mais « hello » n'arrive pas
  w.env.fireTimeouts();                                                             // le délai de 6 s s'écoule
  assert.equal(w.client.reconnecting.busy, false); assert.equal(w.pc().closed, true);
  assert.equal(w.client.losses.length, 1);                                          // pas d'entrée supplémentaire pour cet essai raté
  await ticks(w, 6);                                                                // après une attente, nouvel essai
  assert.equal(net.offers.length, 3); w.hello();
  assert.deepEqual([lastReconnect(w).outcome, w.client.losses[0].details.reconnect.attempts], ["ok", 2]);
});

test("reconnexion : seulement après une VRAIE coupure ; un premier échec de connexion n'en déclenche pas ; une nouvelle perte relance le cycle", async () => {
  const w = makeWorld({ offerStatus: 500 });
  await assert.rejects(() => w.client.connect({ clientId: "phone", password: PASSWORD, useMic: false, reconnectWindowS: 15 }), /répondu 500/);
  assert.equal(w.client._credentials, null); assert.equal(w.client.reconnecting, null); assert.equal(w.ui.reconnects.filter((r) => r.active).length, 0);
  const n = makeWorld();
  await n.client.connect({ clientId: "phone", password: PASSWORD, useMic: false, reconnectWindowS: 15 });   // jamais de « hello »
  n.env.fireTimeouts();
  assert.equal(n.client.reconnecting, null); assert.equal(n.ui.reconnects.filter((r) => r.active).length, 0);
  const net = flaky(), s = makeWorld({ postOffer: net.postOffer });
  await up(s); s.env.advance(7000); s.env.tickAll();                                // silence de la station : c'est aussi une vraie coupure
  assert.equal(s.ui.lossEvents.at(-1).code, "silence"); assert.equal(lastReconnect(s).active, true);
  await ticks(s, 2); s.hello();
  assert.equal(lastReconnect(s).outcome, "ok");
  s.state({}); s.dc().onclose();                                                    // nouvelle coupure : nouveau cycle complet
  assert.deepEqual([lastReconnect(s).active, lastReconnect(s).remainingS], [true, 15]); assert.equal(s.client.losses.length, 2);
  await ticks(s, 2); s.hello();
  assert.deepEqual([s.client.losses[0].details.reconnect.outcome, s.client.losses[1].details.reconnect.outcome], ["ok", "ok"]);
});

// --------------------------------------------------------------------------- sons d'alerte de la liaison

test("sons de liaison : trois motifs distincts (descendant, montant, grave), volumes, durées", () => {
  const { LINK_ALERTS, alertVolume, alertDurationMs } = web;
  const pitches = (kind) => LINK_ALERTS[kind].notes.map(([hz]) => hz);
  assert.ok(pitches("lost")[0] > pitches("lost")[1], "perdue : notes descendantes");
  assert.ok(pitches("restored")[0] < pitches("restored")[1], "rétablie : notes montantes");
  assert.ok(Math.max(...pitches("failed")) < Math.min(...pitches("lost"), ...pitches("restored")), "échec : plus grave que les deux autres");
  assert.equal(LINK_ALERTS.failed.notes.length, 3);
  for (const kind of ["lost", "restored", "failed"]) {
    assert.ok(alertDurationMs(kind) > 200 && alertDurationMs(kind) < 3000);
    assert.ok(LINK_ALERTS[kind].vibrate.every((ms) => ms > 0));
  }
  assert.ok(alertDurationMs("lost") < 3000, "plus court que son intervalle de répétition");
  assert.equal(alertVolume("off"), 0); assert.equal(alertVolume("inconnu"), alertVolume("normal"));
  assert.ok(alertVolume("low") < alertVolume("normal") && alertVolume("normal") < alertVolume("high") && alertVolume("high") <= 0.5);
  assert.equal(alertDurationMs("autre"), 0);
});

test("sons de liaison : micro-coupure = « perdue » répété pendant la reconnexion, puis « rétablie »", async () => {
  const net = flaky(), w = makeWorld({ postOffer: net.postOffer });
  await up(w);
  assert.deepEqual(w.ui.alerts, []);                                                // connexion normale : aucun son
  net.down = true; w.dc().onclose();
  assert.deepEqual(w.ui.alerts, ["lost"]);
  await ticks(w, 7);                                                                // 3,5 s : un rappel
  assert.deepEqual(w.ui.alerts, ["lost", "lost"]);
  net.down = false; await ticks(w, 6); w.hello();
  assert.equal(w.ui.alerts.at(-1), "restored"); assert.ok(!w.ui.alerts.includes("failed"));
  assert.equal(w.client.armed, false);                                              // rien ne reprend tout seul : il faut réarmer
});

test("sons de liaison : reconnexion abandonnée (délai écoulé ou identifiants refusés) = « échec »", async () => {
  const net = flaky(), w = makeWorld({ postOffer: net.postOffer });
  await up(w);
  net.down = true; w.dc().onclose();
  await ticks(w, 34);                                                               // 17 s > 15 s
  assert.equal(lastReconnect(w).outcome, "timeout");
  assert.equal(w.ui.alerts.at(-1), "failed"); assert.equal(w.ui.alerts.filter((k) => k === "failed").length, 1);
  assert.ok(w.ui.alerts.filter((k) => k === "lost").length >= 4);
  const a = makeWorld();
  await up(a);
  a.env.offerStatus = 401; a.dc().onclose();
  await ticks(a, 3);
  assert.equal(lastReconnect(a).outcome, "auth"); assert.deepEqual(a.ui.alerts, ["lost", "failed"]);
});

test("sons de liaison : sans reconnexion automatique, une perte = « échec » tout de suite", async () => {
  const w = makeWorld();
  await up(w, { reconnectWindowS: 0 });
  w.dc().onclose();
  assert.deepEqual(w.ui.alerts, ["failed"]);
});

test("sons de liaison : déconnexion voulue, annulation, premier échec de connexion = aucun son", async () => {
  const w = makeWorld();
  await up(w); w.client.disconnect();
  assert.deepEqual(w.ui.alerts, []);
  const net = flaky(), c = makeWorld({ postOffer: net.postOffer });
  await up(c); net.down = true; c.dc().onclose(); c.client.cancelReconnect();
  assert.deepEqual(c.ui.alerts, ["lost"]);                                          // le « perdue » initial seulement
  await ticks(c, 10);
  assert.deepEqual(c.ui.alerts, ["lost"]);
  const f = makeWorld({ offerStatus: 500 });
  await assert.rejects(() => f.client.connect({ clientId: "phone", password: PASSWORD, useMic: false, reconnectWindowS: 15 }));
  assert.deepEqual(f.ui.alerts, []);
});

test("sons de liaison : pendant SON émission, 1,5 s de silence de la station = alerte immédiate, puis « rétablie » si elle répond", async () => {
  const w = makeWorld();
  await up(w);
  w.state({ state: "TX", owner: "phone", tot_remaining_s: 80 });
  w.env.advance(1000); w.env.tick();
  assert.deepEqual(w.ui.alerts, []);
  w.env.advance(600); w.env.tick();                                                 // 1,6 s sans message
  assert.deepEqual(w.ui.alerts, ["lost"]);
  assert.ok(w.ui.logs.some(([t, l]) => /arrête de parler/.test(t) && l === "bad"));
  w.env.advance(500); w.env.tick();
  assert.deepEqual(w.ui.alerts, ["lost"]);                                          // une seule alerte par silence
  assert.ok(w.sentCommands("heartbeat").length > 0);                                // les battements continuent : la station décide de la coupure
  w.state({ state: "TX", owner: "phone", tot_remaining_s: 77 });
  assert.deepEqual(w.ui.alerts, ["lost", "restored"]);
  const rx = makeWorld();                                                           // en réception, un silence court ne sonne pas
  await up(rx); rx.env.advance(1600); rx.env.tick();
  assert.deepEqual(rx.ui.alerts, []);
  const other = makeWorld();                                                        // l'émission d'un autre : pas d'alerte pour moi
  await up(other); other.state({ state: "TX", owner: "autre" }); other.env.advance(1600); other.env.tick();
  assert.deepEqual(other.ui.alerts, []);
});

test("Breizh : vue de state.breizh (textes, voyant, réactivation, effets coupés)", () => {
  assert.equal(web.breizhView(null), null); assert.equal(web.breizhView({}), null);
  const ready = web.breizhView({ state: "ready", route: "breizh", bypass: false, return_gain_db: -3.5, rtt_ms: 4, late: 0, lost: 0,
                                 peer: "Breizh 0.10.0", reactivate_in_s: null });
  assert.equal(ready.level, "ok"); assert.equal(ready.effectsOff, true); assert.equal(ready.canReactivate, false);
  assert.equal(ready.returnGainText, "−3,5 dB"); assert.equal(ready.details, "Breizh 0.10.0 · aller-retour 4 ms");
  const fallback = web.breizhView({ state: "fallback", route: "direct", bypass: false, return_gain_db: 6, rtt_ms: null, late: 3, lost: 1,
                                    peer: "", reactivate_in_s: 12 });
  assert.equal(fallback.level, "warn"); assert.equal(fallback.effectsOff, false); assert.equal(fallback.canReactivate, true);
  assert.equal(fallback.returnGainText, "+6 dB"); assert.equal(fallback.details, "3 bloc(s) partis sans traitement · retour de Breizh dans 12 s");
  const direct = web.breizhView({ state: "ready", route: "direct", bypass: true, return_gain_db: 0 });
  assert.equal(direct.level, "off"); assert.equal(direct.effectsOff, false); assert.match(direct.text, /« Direct » choisi/);
  assert.equal(web.breizhView({ state: "inconnu", route: "x" }).text, web.BREIZH_STATES.connecting);
  assert.equal(web.breizhView({ state: "refused", route: "direct" }).canReactivate, true);
  for (const key of ["connecting", "ready", "active", "fallback", "refused"]) assert.ok(web.BREIZH_STATES[key]);
});

test("Breizh : événements, alerte du repli pendant MON émission, journal, commandes, effets coupés", async () => {
  const w = makeWorld();
  const events = [];
  w.ui.breizhEvent = (entry, alarm) => events.push([entry.event, alarm]);
  await w.connected();
  const bzh = (breizh, ptt) => w.dc().onmessage({ data: JSON.stringify({ type: "state",
    ptt: Object.assign({ state: "RX", owner: null, tot_remaining_s: null, tot_warning: false, last_cut_reason: "", fault: "" }, ptt || {}),
    rig: { connected: true, frequency_hz: 14200000, mode: "USB", passband_hz: 2400, strength_db: -12 },
    audio: {}, clients: ["phone"], breizh: Object.assign({ state: "ready", route: "breizh", bypass: false, return_gain_db: 0 }, breizh || {}) }) });
  bzh();
  assert.equal(w.client.breizhEffectsOff(), true); assert.equal(w.client.view().breizh.level, "ok");
  bzh({ bypass: true, route: "direct" });
  assert.equal(w.client.breizhEffectsOff(), false);
  w.dc().onmessage({ data: JSON.stringify({ type: "breizh_event", t: "2026-11-04T10:00:00Z", event: "lost", detail: "Breizh ne répond plus" }) });
  bzh({}, { state: "TX", owner: "phone" });
  w.dc().onmessage({ data: JSON.stringify({ type: "breizh_event", t: "2026-11-04T10:00:01Z", event: "fallback", detail: "repli" }) });
  w.dc().onmessage({ data: JSON.stringify({ type: "breizh_event", event: 5, detail: "mal formé" }) });     // ignoré
  assert.deepEqual(events, [["lost", false], ["fallback", true]]);
  assert.equal(w.client.breizhEvents.length, 2);
  const breizhLogs = w.ui.logs.filter((l) => l[0].startsWith("Breizh Audio Box : "));
  assert.deepEqual(breizhLogs.map((l) => l[1]), ["warn", "bad"]);
  const done = w.client.breizhLog();
  w.answer(true, { entries: [{ t: "x", event: "connected", detail: "joint" }] });
  assert.deepEqual((await done).map((e) => e.event), ["connected"]);
  w.client.breizhSet({ bypass: false }); w.client.breizhReactivate();
  assert.equal(w.sentCommands("breizh_set")[0].bypass, false); assert.equal(w.sentCommands("breizh_reactivate").length, 1);
  w.hello();                                                                     // nouvelle connexion : journal vidé
  assert.deepEqual(w.client.breizhEvents, []);
});

test("VOX du poste coupé à la connexion : texte de la station dans le journal, avec son code", async () => {
  const w = makeWorld();
  await w.connected();
  const ex = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "..", "protocol", "messages.json"), "utf8"));
  w.dc().onmessage({ data: JSON.stringify(ex.rig_notice) });
  w.dc().onmessage({ data: JSON.stringify({ type: "rig_notice", event: "vox_still_on", detail: "impossible à couper", ort: "ORT-5036" }) });
  const logs = w.ui.logs.filter((l) => l[0].includes("VOX") || l[0].includes("impossible"));
  assert.deepEqual(logs.map((l) => l[1]), ["warn", "bad"]);
  assert.ok(logs[0][0].endsWith("[ORT-5034]"));
});

test("TOS élevé : bandeau de la page (et bip) avec le texte de la station", async () => {
  const w = makeWorld();
  const shown = [];
  w.ui.rigNotice = (event, text, level) => shown.push([event, level, text]);
  await w.connected();
  w.dc().onmessage({ data: JSON.stringify({ type: "rig_notice", event: "swr_high", detail: "TOS 2.7 sur 24.9500 MHz", ort: "ORT-5039", swr: 2.7 }) });
  assert.equal(shown.length, 1);
  assert.equal(shown[0][0], "swr_high");
  assert.ok(shown[0][2].startsWith("TOS 2.7") && shown[0][2].endsWith("[ORT-5039]"));
});

test("Message du service d'accès par Internet : hello puis changement, texte nettoyé (étape 669)", async () => {
  assert.equal(web.serviceNoticeText(null), "");
  assert.equal(web.serviceNoticeText(" Maintenance\u001b[31m dimanche\n "), "Maintenance[31m dimanche");
  assert.equal(web.serviceNoticeText("y".repeat(900)).length, 500);
  const w = makeWorld();
  const shown = [];
  w.ui.serviceNotice = (text) => shown.push(text);
  await w.connected();
  const ex = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "..", "protocol", "messages.json"), "utf8"));
  w.dc().onmessage({ data: JSON.stringify(ex.service_notice) });
  w.dc().onmessage({ data: JSON.stringify({ type: "service_notice", text: "" }) });
  assert.deepEqual(shown.slice(-2), [ex.service_notice.text, ""]);
});

test("FreeDV : vue de state.freedv (voyant, textes, indicatifs, séquences en étoiles)", () => {
  const ex = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "..", "protocol", "messages.json"), "utf8"));
  assert.equal(web.freedvView(null), null); assert.equal(web.freedvView({}), null);
  const off = web.freedvView(ex.hello.freedv, 0);
  assert.equal(off.level, "off"); assert.equal(off.on, false); assert.match(off.text, /mode FreeDV non choisi/);
  const voice = web.freedvView(ex.state_freedv.freedv, 1794338400);
  assert.equal(voice.level, "ok"); assert.equal(voice.text, "Voix FreeDV · SNR +7,5 dB");
  assert.deepEqual(voice.lastCall, { callsign: "W6GOK", snrText: "9 dB", when: "il y a 38 s" });
  assert.equal(voice.sequences[0].stars, "★★★★★"); assert.equal(voice.sequences[0].callsigns, "W6GOK");
  const search = web.freedvView(Object.assign({}, ex.state_freedv.freedv, { confirmed: false, sync: "candidate" }), 0);
  assert.equal(search.level, "warn"); assert.match(search.text, /recherche d'un signal/);
  const restart = web.freedvView(Object.assign({}, ex.state_freedv.freedv, { engine: "relance", restarts: 2, cause: "radae_rx gelé" }), 0);
  assert.equal(restart.level, "warn"); assert.equal(restart.cause, "radae_rx gelé"); assert.equal(restart.restarts, 2);
  const fault = web.freedvView({ on: false, fault: "radae_rx gelé" });
  assert.equal(fault.level, "bad"); assert.match(fault.text, /abandonné : radae_rx gelé/);
  assert.equal(web.freedvStars(2), "★★☆☆☆"); assert.equal(web.freedvStars(9), "★★★★★");
  for (const key of ["demarrage", "ecoute", "relance", "panne", "arret"]) assert.ok(web.FREEDV_ENGINE[key]);
});

test("Activité FreeDV : vue de la liste (textes, distances, mode autre que RADE V1, périmée, visiteur) et mode du QSY", () => {
  assert.equal(web.freedvActivityView(null), null); assert.equal(web.freedvActivityView({ kind: "spots" }), null);
  const msg = { kind: "freedv_activity", status: "ok", total: 1, locator: false, t: 1000, freqs: [
    { f: 14236000, note: 2, tx: [{ c: "W6GOK", km: null, on: true, min: null, m: "RADE" }], rx: [{ c: "K1ABC", km: null, snr: -2, m: "RADEV1" }] },
    { f: "x" }, null] };
  const v = web.freedvActivityView(msg, 14236400, 1010);
  assert.equal(v.text, "1 station connectée à FreeDV Reporter · distances absentes ([freedv] locator)");
  assert.equal(v.rows.length, 1); assert.equal(v.rows[0].freqText, "14236,0 kHz"); assert.equal(v.rows[0].here, true);
  assert.deepEqual(v.rows[0].tx, [{ text: "W6GOK ÉMET RADE", on: true }]); assert.deepEqual(v.rows[0].rx, ["K1ABC -2 dB"]);
  assert.equal(web.freedvActivityView(msg, 7000000, 1010).rows[0].here, false);
  const stale = web.freedvActivityView(msg, 0, 1100);                                  // plus de 60 s : périmée, vide
  assert.equal(stale.status, "erreur"); assert.equal(stale.rows.length, 0); assert.match(stale.text, /périmée/);
  assert.match(web.freedvActivityView(Object.assign({}, msg, { status: "connexion" }), 0, 1010).text, /^Connexion/);
  assert.equal(web.freedvActivityView(Object.assign({}, msg, { status: "erreur", message: "injoignable" }), 0, 1010).text, "injoignable");
  assert.equal(web.freedvQsyMode("USB"), null); assert.equal(web.freedvQsyMode("PKTUSB"), null);
  assert.equal(web.freedvQsyMode("LSB"), "USB"); assert.equal(web.freedvQsyMode(undefined), "USB");
  const ex = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "..", "protocol", "messages.json"), "utf8")).module_freedv_activity;
  const shared = web.freedvActivityView(ex.data, 7196200, ex.data.t + 5);
  assert.equal(shared.text, "61 stations connectées à FreeDV Reporter"); assert.equal(shared.rows.length, 2);
  assert.equal(shared.rows[0].here, true); assert.equal(shared.rows[0].tx[1].text, "DL2BHM 1012 km (1 min)");
});

test("FreeDV : commande, refus en français, indicatif et abandon dans le journal", async () => {
  const w = makeWorld();
  const events = [];
  w.ui.freedvEvent = (msg) => events.push(msg.kind);
  await w.connected();
  const pending = w.client.freedvSet(true);
  assert.deepEqual(w.sentCommands("freedv_set")[0].on, true);
  w.answer(false, { reason: "freedv_tx" });
  assert.equal((await pending).ok, false);
  assert.ok(w.ui.logs.some(([t, l]) => t === "FreeDV : " + web.refusalOnly("freedv_tx") && l === "warn"));
  w.dc().onmessage({ data: JSON.stringify({ type: "freedv_event", kind: "callsign", callsign: "W6GOK", snr_db: 9, t: 1 }) });
  w.dc().onmessage({ data: JSON.stringify({ type: "freedv_event", kind: "fault", cause: "radae_rx gelé" }) });
  assert.ok(w.ui.logs.some(([t]) => t === "FreeDV : indicatif W6GOK décodé (SNR 9 dB)."));
  assert.ok(w.ui.logs.some(([t, l]) => /FreeDV abandonné : radae_rx gelé\. Son du poste remis\./.test(t) && l === "warn"));
  assert.deepEqual(events, ["callsign", "fault"]);
});

test("sonde réseau : rien sans la fonction « netprobe », appareil gardé d'une connexion à l'autre", async () => {
  const w = makeWorld();
  await w.connected();
  for (let i = 0; i < 12; i++) { w.env.advance(1000); w.state(); w.env.tick(); }   // la station parle : pas de « silence »
  assert.equal(w.sentCommands("net_ping").length, 0); assert.equal(w.sentCommands("net_report").length, 0);
  w.dc().onmessage({ data: JSON.stringify({ type: "net_ping", seq: 3, t: 500 }) });   // une station plus récente : écho quand même
  assert.equal(w.sentCommands("net_pong")[0].seq, 3);
  const device = w.env.offers[0].device;
  await w.connected();
  assert.equal(w.env.offers[1].device, device);                                    // même appareil : rangé dans le stockage
  assert.equal(w.client.netView(), null);
});

test("sonde réseau : battements, échos, résumés de 10 s, remise après une coupure, commandes", async () => {
  const w = makeWorld();
  await w.client.connect({ clientId: "phone", password: "mot de passe de test", useMic: false });
  w.hello({ features: ["ptt", "netprobe"], role: "operator" });
  for (let i = 0; i < 12; i++) {
    w.env.advance(1000); w.env.tick();
    const ping = w.sentCommands("net_ping").at(-1);
    w.env.advance(40);
    w.dc().onmessage({ data: JSON.stringify({ type: "net_pong", seq: ping.seq, t: ping.t, tr: 1 }) });
  }
  const pings = w.sentCommands("net_ping");
  assert.ok(pings.length >= 11 && pings.length <= 13); assert.ok(Number.isInteger(pings[0].t));
  assert.equal(typeof pings[0].w, "number"); assert.equal(pings[1].w, undefined);   // heure du client : une fois par minute
  const reports = w.sentCommands("net_report");
  assert.equal(reports.length, 1);
  assert.equal(reports[0].report.loss_pct, 0); assert.equal(reports[0].report.rtt_mean_ms, 40);
  assert.equal(reports[0].report.health_ok, 0); assert.equal(reports[0].report.ice, null);
  w.dc().onmessage({ data: JSON.stringify({ type: "net_ping", seq: 9, t: 777 }) });
  assert.deepEqual(w.sentCommands("net_pong").at(-1), { cmd: "net_pong", seq: 9, t: 777, tr: w.env.now() });
  w.dc().onmessage({ data: JSON.stringify({ type: "net_event", event: "outage", outage: { diagnosis: "vpn_shared" } }) });
  assert.equal(w.client.netEvents[0].outage.diagnosis, "vpn_shared");
  w.state();
  for (const p of [w.client.netStats(7), w.client.netClear(), w.client.netVpnIgnore("192.168.27.2"),
                   w.client.netThresholds({ net_type: "4g", reset: true })]) p.catch(() => {});   // sans réponse ici
  assert.equal(w.sentCommands("net_stats")[0].days, 7); assert.equal(w.sentCommands("net_clear").length, 1);
  assert.equal(w.sentCommands("net_vpn_ignore")[0].address, "192.168.27.2");
  assert.equal(w.sentCommands("net_thresholds")[0].reset, true);
  // coupure puis reconnexion : les résumés d'avant la perte sont remis à la station
  w.client.disconnect(true);
  await w.client.connect({ clientId: "phone", password: "mot de passe de test", useMic: false }, true);
  w.hello({ features: ["ptt", "netprobe"], role: "operator" });
  const backlog = w.sentCommands("net_backlog");
  assert.equal(backlog.length, 1); assert.equal(backlog[0].reports.length, 1);
  assert.equal(Object.keys(backlog[0])[0], "cmd");                                 // « cmd » en premier : message long admis
});

test("sonde réseau : /health toutes les 5 s, trous du son reçu, résumés pendant la reconnexion remis au retour", async () => {
  const net = flaky();
  let healthy = true;
  const w = makeWorld({ postOffer: net.postOffer, health: async () => healthy, collectStats: async () => null });
  await w.client.connect({ clientId: "phone", password: PASSWORD, useMic: false, reconnectWindowS: 60 });
  w.hello({ features: ["netprobe"], role: "operator" });
  w.client.netAudio({ concealed: 0, total: 0 });
  for (let i = 0; i < 21; i++) {
    if (i === 10) w.client.netAudio({ concealed: 960, total: 48000 });               // 2 % masqués : son dégradé
    w.env.advance(500); w.state(); w.env.tick(); await nextTick(); await nextTick();
  }
  const report = w.sentCommands("net_report")[0].report;
  assert.equal(report.health_ok, 2); assert.equal(report.health_fail, 0);
  assert.equal(report.concealed_pct, 2); assert.equal(report.degraded, true);
  // coupure : la reconnexion échoue 25 s, /health aussi ; les résumés hors ligne sont remis au retour
  net.down = true; healthy = false;
  w.dc().onclose();
  await ticks(w, 50);
  net.down = false; healthy = true;
  await ticks(w, 6);
  w.hello({ features: ["netprobe"], role: "operator" });
  const backlog = w.sentCommands("net_backlog")[0].reports;
  assert.ok(backlog.length >= 2);
  assert.ok(backlog.some((r) => r.health_fail > 0 && r.health_ok === 0));
});

test("sonde réseau : export reçu par morceaux et assemblé", async () => {
  const w = makeWorld();
  await w.connected();
  const zip = Buffer.from("PK\u0003\u0004 faux zip de 40 octets pour l'essai.....");
  const parts = [zip.subarray(0, 25), zip.subarray(25)];
  const done = w.client.netExport();
  for (let i = 0; i < 2; i++) {
    await nextTick();
    w.answer(true, { name: "openremotetrx-reseau-20261109-1200.zip", part: i, parts: 2, size: zip.length,
                     data: parts[i].toString("base64") });
  }
  const res = await done;
  assert.equal(res.name, "openremotetrx-reseau-20261109-1200.zip");
  assert.deepEqual(Buffer.from(res.bytes), zip);
  assert.deepEqual(w.sentCommands("net_export").map((m) => m.part), [0, 1]);
  const refused = w.client.netExport();
  await nextTick();
  w.answer(false, { reason: "netprobe_unavailable" });
  assert.match((await refused).error, /absente/);
});

test("sonde réseau : un visiteur mesure son lien mais ne remet rien", async () => {
  const w = makeWorld();
  await w.client.connect({ clientId: "club1", password: "mot de passe de test", useMic: false });
  w.hello({ features: ["netprobe"], role: "listener" });
  for (let i = 0; i < 11; i++) { w.env.advance(1000); w.state(); w.env.tick(); }
  assert.equal(w.sentCommands("net_ping").length, 11); assert.equal(w.sentCommands("net_report").length, 1);
  w.client.disconnect(true);
  await w.client.connect({ clientId: "club1", password: "mot de passe de test", useMic: false }, true);
  w.hello({ features: ["netprobe"], role: "listener" });
  assert.equal(w.sentCommands("net_backlog").length, 0);
});

test("sons de liaison : une interface dont le son plante ne gêne jamais la liaison", async () => {
  const net = flaky(), w = makeWorld({ postOffer: net.postOffer });
  w.ui.linkAlert = () => { throw new Error("AudioContext cassé"); };
  await up(w);
  w.dc().onclose();
  await ticks(w, 2); w.hello();
  assert.equal(lastReconnect(w).outcome, "ok"); assert.equal(w.client.connected, true);
});

test("Amis : rien sans la fonction « friends » ni pour un visiteur ; vue relue à la connexion et sur l'avis du module", async () => {
  const w = makeWorld();
  const seen = []; w.ui.friends = (v) => seen.push(v);
  await w.client.connect({ clientId: "phone", password: "mot de passe de test", useMic: false });
  w.hello({ features: ["ptt"], role: "operator" });
  assert.equal(w.client.friendsOffered, false); assert.equal(w.sentCommands("friends").length, 0);
  w.hello({ features: ["ptt", "friends"], role: "listener" });
  assert.equal(w.client.friendsOffered, false); assert.equal(w.sentCommands("friends").length, 0);
  w.hello({ features: ["ptt", "friends"], role: "operator" });
  assert.deepEqual(w.sentCommands("friends").at(-1), { cmd: "friends", id: w.sentCommands("friends").at(-1).id, action: "view", args: {} });
  const VIEW = { pseudo: "F4ABC", registered: true, groups: [{ g: "a".repeat(32), name: "Club", role: "a", status: "member", members: [] }] };
  w.answer(true, { action: "view", data: VIEW });
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(w.client.friendsView, VIEW); assert.deepEqual(seen.at(-1), VIEW);
  w.dc().onmessage({ data: JSON.stringify({ type: "module", module: "presence", data: { kind: "friends_changed", scope: "operators" } }) });
  assert.equal(w.sentCommands("friends").filter((c) => c.action === "view").length, 2);
  w.answer(false, { reason: "module_absent" });
  await new Promise((r) => setTimeout(r, 0));
  assert.deepEqual(w.client.friendsView, VIEW);                                     // une vue ratée ne l'efface pas
  const act = w.client.friendsAction("share", { g: "a".repeat(32), level: "f" });
  w.answer(false, { reason: "share", detail: "niveau f, o ou x" });
  assert.equal((await act).ok, false);
  assert.ok(w.ui.logs.some((l) => l[0].startsWith("Amis : ") && l[1] === "warn"));
});

test("Amis : QSY vers un ami jamais en émission ; point de retour retenu, puis « Retour »", async () => {
  const w = makeWorld();
  await w.client.connect({ clientId: "phone", password: "mot de passe de test", useMic: false });
  w.hello({ features: ["ptt", "friends"], role: "operator" });
  w.answer(true, { action: "view", data: { groups: [] } });
  await new Promise((r) => setTimeout(r, 0));
  w.state({ state: "TX", owner: "phone" });
  const before = w.sentCommands("friends").length;
  assert.equal((await w.client.friendsQsy({ f: 14205000, m: "LSB" })).reason, "tx_active");
  assert.equal(w.sentCommands("friends").length, before); assert.equal(w.sentCommands("set_frequency").length, 0);
  w.state({}, { frequency_hz: 7074000, mode: "PKTUSB" });
  const q = w.client.friendsQsy({ f: 14205000, m: "USB" });
  assert.equal(w.sentCommands("friends").at(-1).action, "qsy_mark");
  w.answer(true, { action: "qsy_mark", data: { back: { freq: 7074000, mode: "PKTUSB" } } });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(w.sentCommands("set_mode").at(-1).mode, "USB"); w.answer(true, {});
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(w.sentCommands("set_frequency").at(-1).hz, 14205000); w.answer(true, {});
  assert.equal((await q).ok, true);
  assert.deepEqual(w.client.friendsBackPoint, { freq: 7074000, mode: "PKTUSB" });
  w.state({}, { frequency_hz: 14205000, mode: "USB" });
  const back = w.client.friendsBack();
  assert.equal(w.sentCommands("friends").at(-1).action, "qsy_back");
  w.answer(true, { action: "qsy_back", data: { back: { freq: 7074000, mode: "PKTUSB" } } });
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(w.sentCommands("set_mode").at(-1).mode, "PKTUSB"); w.answer(true, {});
  await new Promise((r) => setTimeout(r, 0));
  assert.equal(w.sentCommands("set_frequency").at(-1).hz, 7074000); w.answer(true, {});
  assert.equal((await back).ok, true); assert.equal(w.client.friendsBackPoint, null);
  const none = w.client.friendsBack();
  w.answer(true, { action: "qsy_back", data: { back: null } });
  assert.equal((await none).reason, "no_back");
});

test("réglages du poste pour le distant : vue, fenêtre une fois par connexion, commande (lot 3)", async () => {
  const ex = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "..", "protocol", "messages.json"), "utf8"));
  assert.equal(web.rigSettingsView(null), null);
  const ask = web.rigSettingsView(ex.rig_settings, false);
  assert.equal(ask.dialog, true); assert.equal(ask.canApply, true); assert.deepEqual(ask.toChange, ["data_mod"]);
  assert.equal(ask.micBlocked, true);
  assert.equal(ask.lines.length, 1); assert.equal(ask.lines[0].text, "DATA MOD : MIC → USB");
  assert.match(ask.lines[0].why, /USB de la station/);
  assert.equal(web.rigSettingsView(ex.rig_settings, true).dialog, false);          // déjà montrée à cette connexion
  const never = web.rigSettingsView(Object.assign({}, ex.rig_settings, { mode: "never",
    items: ex.rig_settings.items.map((i) => Object.assign({}, i, { state: i.state === "to_change" ? "read_only" : i.state })) }), false);
  assert.equal(never.dialog, true); assert.equal(never.canApply, false);          // micro du poste : prévenu même en « jamais »
  assert.match(never.lines[0].note, /menu du poste/);
  const unconfirmed = web.rigSettingsView({ mode: "never", items: [Object.assign({}, ex.rig_settings.items[0], { verified: false, state: "read_only" })] }, false);
  assert.equal(unconfirmed.dialog, false);                                        // lecture jamais confirmée : aucun avis
  const auto = web.rigSettingsView({ mode: "auto", pending_restore: false,
    items: [Object.assign({}, ex.rig_settings.items[0], { current: "USB", current_class: "remote_ok", state: "switched" })] }, false);
  assert.equal(auto.dialog, false); assert.match(auto.statusText, /Poste réglé pour le distant \(réglages changés : 1/);
  assert.match(web.rigSettingsView({ mode: "auto", pending_restore: true, items: [] }, false).statusText, /à remettre/);

  const w = makeWorld();
  const views = [];
  w.ui.rigSettings = (v) => views.push(v);
  await w.client.connect({ clientId: "phone", password: "x", useMic: false });
  w.hello({ features: ["ptt", "rig_settings"], role: "operator" });
  w.dc().onmessage({ data: JSON.stringify(ex.rig_settings) });
  w.dc().onmessage({ data: JSON.stringify(ex.rig_settings) });
  assert.deepEqual(views.map((v) => v.dialog), [true, false]);                    // une seule fenêtre par connexion
  const done = w.client.rigSettingsApply(w.client.rigSettings.toChange);
  assert.deepEqual(w.sentCommands("rig_settings_apply")[0].ids, ["data_mod"]);
  replyTo(w, "rig_settings_apply", true, { switched: ["data_mod"], failed: [] });
  assert.equal((await done).ok, true);
  assert.ok(w.ui.logs.some((l) => l[0].includes("Poste réglé pour le distant")));

  const visitor = makeWorld();
  const seen = [];
  visitor.ui.rigSettings = (v) => seen.push(v);
  await visitor.client.connect({ clientId: "ecoute", password: "x", useMic: false });
  visitor.hello({ features: ["ptt", "rig_settings"], role: "listener" });
  visitor.dc().onmessage({ data: JSON.stringify(ex.rig_settings) });
  assert.deepEqual(seen, []);
  assert.equal((await visitor.client.rigSettingsApply(["data_mod"])).reason, "rig_settings_unavailable");
});

test("scan de fréquences (lot SC5) : listes du hello, bandeau pour tous, commandes des opérateurs, refus, silence", async () => {
  const ex = require(path.join(__dirname, "../protocol/messages.json"));
  const w = makeWorld();
  const renders = [];
  w.ui.scan = (k) => renders.push(k);
  await w.client.connect({ clientId: "phone", password: "x", useMic: false });
  w.hello({ features: ["ptt", "scan", "scan_spectrum", "scan_zone", "scan_exclude", "scan_template"], role: "operator",
            scan_excludes: ex.hello.scan_excludes, scan_templates: ex.hello.scan_templates, scan_zones: ex.hello.scan_zones });
  w.state({}, {});
  assert.ok(w.client.scanOffered && w.client.scanFeatures().spectrum && w.client.scanFeatures().template);
  assert.deepEqual(w.client.scanExcludes, ex.hello.scan_excludes);
  assert.equal(w.client.scanTemplates[0].name, "CB DX haut");
  assert.equal(renders.at(-1), "reset");
  // lancement : paramètres tels quels ; refus = avis « Scan refusé »
  let p = w.client.scanStart({ source: "memories", dwell_ms: 1000 }, false);
  assert.equal(w.sentCommands("scan_start")[0].source, "memories");
  replyTo(w, "scan_start", false, { reason: "scan_tuner" });
  await p;
  assert.ok(w.client.scanNotice.startsWith("Scan refusé"));
  p = w.client.scanStart({ source: "memories" }, true);
  replyTo(w, "scan_start", true, ex.scan_start_result);
  await p;
  assert.equal(w.client.scanNotice, "");
  // message `scan` : silence pendant la recherche, stations entendues gardées après l'arrêt, effacées au scan suivant
  w.dc().onmessage({ data: JSON.stringify(ex.scan) });
  assert.equal(w.client.scanMuted(), true);
  w.dc().onmessage({ data: JSON.stringify(ex.scan_watching) });
  assert.equal(w.client.scanMuted(), false);
  assert.equal(w.client.scanHeard.length, 2);
  w.dc().onmessage({ data: JSON.stringify({ type: "scan", active: false, owner: "phone", phase: "stopped", reason: "user", differences: [], heard: [] }) });
  assert.equal(w.client.scanHeard.length, 2);
  w.dc().onmessage({ data: JSON.stringify(Object.assign({}, ex.scan, { phase: "preparing", excludes: [] })) });
  assert.equal(w.client.scanHeard.length, 0);
  assert.deepEqual(w.client.scanExcludes, []);
  // sauter pendant la présentation : ajout puis passer
  p = w.client.scanExclude(7122000.4, "LSB", true);
  assert.deepEqual([w.sentCommands("scan_exclude_add")[0].hz, w.sentCommands("scan_exclude_add")[0].mode], [7122000, "LSB"]);
  replyTo(w, "scan_exclude_add", true, { excludes: [{ hz: 7122000, mode: "LSB" }] });
  await new Promise((ok) => setImmediate(ok));
  assert.equal(w.sentCommands("scan_skip").length, 1);
  replyTo(w, "scan_skip", true);
  await p;
  assert.equal(w.client.scanExcludes.length, 1);
  p = w.client.scanTemplateSave({ name: "  " }, false);
  assert.equal((await p).ok, false);                                            // nom vide : rien ne part
  assert.equal(w.sentCommands("scan_template_save").length, 0);
  // station entendue pendant l'émission : QSY refusé par la page
  w.state({ state: "TX", owner: "phone" }, {});
  assert.equal((await w.client.qsy(7122000, "LSB")).reason, "tx_active");
  // déconnexion : tout oublié
  w.client.disconnect(true);
  assert.ok(!w.client.scanOffered && w.client.scanMsg === null && !w.client.scanMuted());

  // visiteur : bandeau (et silence) mais aucune commande
  const v = makeWorld();
  await v.client.connect({ clientId: "ecoute", password: "x", useMic: false });
  v.hello({ features: ["ptt", "scan", "scan_exclude"], role: "listener", client_id: "ecoute" });
  v.dc().onmessage({ data: JSON.stringify(ex.scan) });
  assert.ok(!v.client.scanOffered && v.client.scanMsg && v.client.scanMuted());
  for (const call of [() => v.client.scanStart({}), () => v.client.scanStop(), () => v.client.scanSkip(), () => v.client.scanReturn(),
                      () => v.client.scanExclude(7122000, "LSB"), () => v.client.scanUnexclude(7122000, "LSB"),
                      () => v.client.scanTemplateSave({ name: "x" }), () => v.client.scanTemplateDelete("x")]) {
    assert.equal((await call()).ok, false);
  }
  assert.equal(v.dc().sent.filter((m) => /^scan/.test(m.cmd)).length, 0);
});
