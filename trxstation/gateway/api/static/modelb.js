// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Modèle B de la page (grand écran en paysage) : docs/page-modele-b-cahier-des-charges.md, lot F2.
//
// Le modèle B N'EST PAS une seconde page : il DÉPLACE des éléments existants (mêmes identifiants, mêmes gestionnaires
// de ui.js) dans des zones prévues par index.html (#mb-*), et les remet exactement à leur place pour revenir au
// modèle A. PTT, STOP, état d'émission, liaison et « Émission autorisée » restent dans la colonne de gauche (#top),
// jamais déplacés ni masqués. Aucune action sur la station.
//
// chooseModel() est une fonction pure (tests Node) ; Placement ne touche qu'au DOM.
(function (root) {
  "use strict";   // i18n-ok

  const MIN_WIDTH = 1400, MIN_HEIGHT = 860;            // fenêtre (px CSS) à partir de laquelle « automatique » choisit B
  const WIDE_WIDTH = 2200;                             // lot F5 : au-delà, deux onglets côte à côte (cahier § 10)
  const PREFS = ["auto", "a", "b"];

  function cleanPref(value) { return PREFS.includes(value) ? value : "auto"; }

  function chooseModel(pref, view) {
    // view : { width, height, coarse (écran tactile), custom (mise en page du designer active), current ("a" / "b"),
    // transmitting }. Renvoie "a" ou "b".
    // - mise en page personnelle du designer : elle l'emporte (modèle A, qui l'affiche) ;
    // - « a » / « b » choisis par l'opérateur : appliqués tels quels ;
    // - « auto » : B sur un ordinateur (pointeur fin) dont la fenêtre fait au moins 1400 × 860, sinon A ; pendant une
    // émission, un changement AUTOMATIQUE (fenêtre redimensionnée) attend le retour en réception.
    const v = view || {};
    if (v.custom) return "a";
    const p = cleanPref(pref);
    if (p !== "auto") return p;
    const wanted = !v.coarse && v.width >= MIN_WIDTH && v.height >= MIN_HEIGHT ? "b" : "a";
    if (v.transmitting && (v.current === "a" || v.current === "b") && wanted !== v.current) return v.current;
    return wanted;
  }

  // Où va chaque élément en modèle B : [identifiant de l'élément, identifiant de la zone]. L'ordre compte : il est
  // celui de l'affichage dans chaque zone. Ce qui n'est pas listé reste à sa place : la colonne de gauche (#top)
  // entière, et les rubriques d'outils de la partie basse (#bottom, centre bas).
  const MOVES = [
    ["hf-dock", "mb-scope"],                                             // spectre et waterfall HF du poste, centre haut
    ["sec-memories", "mb-right-lists"], ["sec-friends", "mb-right-lists"], ["sec-monitoring", "mb-right-lists"],
    ["sdr-controls", "mb-right-sdr"],                                    // réglages du SDR à droite, son waterfall reste dans l'onglet
    ["rc-dock", "mb-bar-actions"],                                       // « Ouvrir la console » dans la barre du haut (étape 535)
    // Diffusion (étape 535) : deux colonnes, « lancer » à gauche, pages, captures et auditeurs à droite ; le signal
    // d'essai (deux tons, porteuse) rangé sous la diffusion au lieu de s'afficher sous tous les onglets
    ["dif-form", "dif-col-a"], ["dif-sdr-use", "dif-col-a"], ["dif-stop-row", "dif-col-a"],
    ["dif-page-row", "dif-col-b"], ["dif-analysis-page-row", "dif-col-b"], ["dif-capture-row", "dif-col-b"],
    ["dif-keep-row", "dif-col-b"], ["dif-saved", "dif-col-b"], ["dif-redo-row", "dif-col-b"], ["dif-user-row", "dif-col-b"],
    ["dif-intro", "dif-col-b"], ["sec-testsig", "dif-extra"],
    ["sec-connect", "mb-set-audio"], ["sec-audio", "mb-set-audio"], ["sec-spatial", "mb-set-audio"],
    ["sec-breizh", "mb-set-functions"], ["sec-scrambler", "mb-set-functions"],
    ["sec-display", "mb-set-display"], ["sec-instruments", "mb-set-display"],
    ["sec-console", "mb-set-station"],
    ["sec-net", "mb-set-help"], ["sec-diag", "mb-set-help"], ["sec-cattrace", "mb-set-help"], ["sec-bug", "mb-set-help"],
  ];
  // Jamais déplacés par le modèle B (un test le vérifie sur MOVES) : commandes et états de l'émission.
  const LOCKED = ["ptt", "stop", "ptt-state", "tot", "status", "blk-armed", "top", "stop-countdown"];

  class Placement {
    constructor(doc) { this.doc = doc; this.homes = []; this.active = false; }

    apply(on) {
      // on vrai : déplace les éléments vers leurs zones ; faux : les remet à leur place (ordre inverse).
      if (on === this.active) return false;
      const doc = this.doc;
      if (on) {
        this.homes = [];
        for (const [id, zoneId] of MOVES) {
          const el = doc.getElementById(id), zone = doc.getElementById(zoneId);
          if (!el || !zone || !el.parentNode) continue;               // fonction absente de cette page : rien à déplacer
          this.homes.push({ el: el, parent: el.parentNode, next: el.nextSibling });
          zone.appendChild(el);
        }
      } else {
        for (let i = this.homes.length - 1; i >= 0; i -= 1) {
          const home = this.homes[i];
          home.parent.insertBefore(home.el, home.next && home.next.parentNode === home.parent ? home.next : null);
        }
        this.homes = [];
      }
      this.active = on;
      return true;
    }
  }

  // Écran multifonction (centre bas, lot F3) : un onglet = une rubrique EXISTANTE de la partie basse, dans l'ordre
  // validé par l'utilisateur (cahier § 7.4). `emits` : l'outil peut lancer une émission (pastille rouge) ; ce sera
  // toujours une prise d'émission normale du client, l'onglet ne change aucune règle. FT8 : quand il existera.
  const TABS = [
    { key: "sdr", section: "sec-sdr", label: "modelb.tab_sdr" },
    { key: "swr", section: "sec-swr", label: "modelb.tab_swr", emits: true },
    { key: "journal", section: "sec-journal", label: "modelb.tab_journal" },
    { key: "cluster", section: "sec-cluster", label: "modelb.tab_cluster" },
    { key: "voice", section: "sec-voice", label: "modelb.tab_voice" },
    { key: "replay", section: "sec-replay", label: "modelb.tab_replay", emits: true },
    { key: "diffusion", section: "sec-diffusion", label: "modelb.tab_diffusion" },
    { key: "freedv", section: "sec-freedv", label: "modelb.tab_freedv" },
    { key: "selcall", section: "sec-selcall", label: "modelb.tab_selcall", emits: true },
    { key: "sstv", section: "sec-sstv", label: "modelb.tab_sstv" },     // lot SS1b : réception seule pour l'instant
    { key: "ft8", section: "sec-ft8", label: "modelb.tab_ft8" },        // F6 (lot W5a) : réception ; émission au lot W5b
  ];
  // Colonne de droite (étape 535) : onglets au lieu d'accordéons. Mémoires, Amis, Monitoring = rubriques existantes
  // (titre = celui de la rubrique) ; SDR = ses réglages (#mb-right-sdr), offert seulement quand l'onglet SDR du centre
  // est affiché, et choisi de lui-même quand on vient d'afficher l'onglet SDR.
  const RIGHT_TABS = [
    { key: "memories", section: "sec-memories" },
    { key: "friends", section: "sec-friends" },
    { key: "monitoring", section: "sec-monitoring" },
    { key: "sdr", zone: "mb-right-sdr", label: "modelb.tab_sdr" },
  ];

  function pickRightTab(wanted, available, sdrJustShown) {
    if (sdrJustShown && available.includes("sdr")) return "sdr";
    return pickTab(wanted, available);
  }

  // Fenêtres détachées (étapes 536-537, cahier § 16.2) : la page ouvre une seconde fenêtre du navigateur et y DÉPLACE
  // des éléments existants (une seule connexion à la station, aucun flux en plus) ; fermer cette fenêtre les remet à
  // leur place. Rien de ce qui émet ne se détache (test) : PTT, STOP, état et outils d'émission restent dans la page.
  const DETACHABLE = [
    { key: "sdr", tab: "sdr", items: ["sec-sdr", "sdr-controls"], title: "modelb.tab_sdr" },
    { key: "cluster", tab: "cluster", items: ["sec-cluster"], title: "modelb.tab_cluster" },   // étape 537 : spots, QSY seul
    { key: "journal", tab: "journal", items: ["sec-journal"], title: "modelb.tab_journal" },   // étape 539 : journal de trafic
    // étape 539 : rubriques du panneau Réglages, dans une grande fenêtre (lecture et mesures, rien n'agit sur le poste)
    { key: "net", set: true, items: ["sec-net"], title: "netviews.network_quality", size: { w: 1500, h: 950 } },
    { key: "cattrace", set: true, items: ["sec-cattrace"], title: "cattrace.title", size: { w: 1600, h: 1000 } },
  ];
  const GEOM_DEFAULT = { w: 1200, h: 800 };

  function cleanGeom(value, def) {
    // taille et position retenues (JSON) -> { w, h, x?, y? } raisonnables ; abîmé = taille par défaut (def, ou 1200 × 800)
    let g = value;
    if (typeof value === "string") { try { g = JSON.parse(value); } catch (e) { g = null; } }
    const base = def && Number.isFinite(def.w) && Number.isFinite(def.h) ? def : GEOM_DEFAULT;
    const out = { w: base.w, h: base.h };
    if (!g || typeof g !== "object") return out;
    const n = (v, lo, hi) => (Number.isFinite(v) && v >= lo && v <= hi ? Math.round(v) : null);
    const w = n(g.w, 480, 8000), h = n(g.h, 320, 5000), x = n(g.x, -8000, 16000), y = n(g.y, -8000, 16000);
    if (w !== null) out.w = w;
    if (h !== null) out.h = h;
    if (x !== null && y !== null) { out.x = x; out.y = y; }
    return out;
  }

  function detachFeatures(saved, def) {
    // paramètres de window.open : fenêtre séparée (popup), taille retenue, position si connue
    const g = cleanGeom(saved, def);
    const parts = ["popup=yes", "width=" + g.w, "height=" + g.h];     // i18n-ok (paramètres du navigateur)
    if (g.x !== undefined) parts.push("left=" + g.x, "top=" + g.y);   // i18n-ok
    return parts.join(",");
  }

  // Panneau Réglages en onglets (étape 539) : un groupe par zone (son titre), une rangée de boutons par groupe ; une
  // seule rubrique affichée. Les rubriques sont celles que MOVES range dans les zones mb-set-*.
  const SETTINGS_GROUPS = [
    { zone: "mb-set-audio", label: "modelb.set_audio" }, { zone: "mb-set-functions", label: "modelb.set_functions" },
    { zone: "mb-set-display", label: "modelb.set_display" }, { zone: "mb-set-station", label: "modelb.set_station" },
    { zone: "mb-set-help", label: "modelb.set_help" },
  ];
  function settingsSections(zone) {
    return MOVES.filter(([, z]) => (zone ? z === zone : z.startsWith("mb-set-"))).map(([id]) => id);
  }

  // Boutons à appuis successifs du modèle B (étape 538 : FIL, largeur, antenne, lignes/s du SDR) : valeur suivante,
  // retour à la première après la dernière ; valeur actuelle inconnue = la première. null si rien à choisir.
  function cycleNext(values, current) {
    const list = Array.isArray(values) ? values.map(String) : [];
    if (!list.length) return null;
    const i = list.indexOf(String(current));
    return list[(i + 1) % list.length];
  }

  // Zoom de la page (étape 535), en % : à la place de « Déconnecter » (l'appui long sur STOP déconnecte)
  const ZOOMS = [50, 70, 80, 90, 100, 110, 120, 130, 150, 170, 180, 200];
  function cleanZoom(value) {
    const n = Number(value);
    return ZOOMS.includes(n) ? n : 100;
  }

  // Séparateur entre le spectre HF et les onglets (étape 535) : hauteur du spectre mémorisée en PART de la hauteur
  // commune (spectre + outils), pour suivre la fenêtre ; chaque zone garde au moins `min` px ; rien de valable = null
  // (partage d'origine).
  const SPLIT_MIN = 140;
  function splitPx(ratio, total, min) {
    const r = Number(ratio), m = Number.isFinite(min) ? min : SPLIT_MIN;
    if (!Number.isFinite(r) || r <= 0 || r >= 1 || !Number.isFinite(total) || total < 2 * m) return null;
    return Math.max(m, Math.min(total - m, Math.round(r * total)));
  }

  // Fonctions FACULTATIVES que l'opérateur peut masquer sur son appareil (cahier § 7.7), modèles A et B. Jamais
  // l'émission, les alertes, l'écran de connexion, les réglages ni « Signaler un problème » (test).
  const MASKABLE = TABS.map((t) => t.section).concat(["sec-memories", "sec-friends", "sec-monitoring", "sec-breizh",
                                                      "sec-scrambler", "sec-spatial", "sec-console"]);

  function cleanMasked(value) {
    // liste mémorisée (JSON) -> identifiants connus seulement, sans doublon ; toute valeur abîmée = rien de masqué
    let list = value;
    if (typeof value === "string") { try { list = JSON.parse(value); } catch (e) { list = []; } }
    if (!Array.isArray(list)) return [];
    return MASKABLE.filter((id) => list.includes(id));
  }

  function pickTab(wanted, available) {
    // onglet affiché : celui demandé s'il est disponible, sinon le premier disponible, sinon aucun
    if (available.includes(wanted)) return wanted;
    return available.length ? available[0] : null;
  }

  function tabCount(width) {
    // nombre d'onglets affichés côte à côte : deux sur un très grand écran, un sinon
    return Number.isFinite(width) && width >= WIDE_WIDTH ? 2 : 1;
  }

  function pickTabs(wanted, previous, available, count) {
    // onglets affichés : celui demandé (pickTab), puis, s'il y a la place, le précédent choisi, sinon le suivant
    // disponible dans l'ordre ; jamais deux fois le même
    const first = pickTab(wanted, available);
    if (first === null) return [];
    if (count < 2) return [first];
    const others = available.filter((k) => k !== first);
    if (!others.length) return [first];
    return [first, others.includes(previous) ? previous : others[0]];
  }

  function chooseTab(key, shown) {
    // clic sur un onglet : déjà affiché = rien ne bouge ; sinon il remplace le plus ancien des deux
    // retour : [demandé, précédent] à mémoriser
    if (shown.includes(key)) return [shown[0], shown[1] || null];
    return [key, shown.length ? shown[0] : null];
  }

  function sdrRows(cssHeight) {
    // lignes du waterfall du SDR : une par pixel CSS affiché, entre 200 (hauteur historique, modèle A) et 800 ;
    // un grand écran montre ainsi plus d'historique au lieu d'étirer les mêmes lignes
    if (!Number.isFinite(cssHeight) || cssHeight <= 0) return 200;
    return Math.max(200, Math.min(800, Math.round(cssHeight)));
  }

  function utcClock(date) {
    const d = date instanceof Date ? date : new Date();
    const two = (n) => String(n).padStart(2, "0");
    return two(d.getUTCHours()) + ":" + two(d.getUTCMinutes()) + " UTC";            // i18n-ok (heure, unité)
  }

  const api = { SETTINGS_GROUPS, settingsSections, cycleNext, DETACHABLE, cleanGeom, detachFeatures, RIGHT_TABS, pickRightTab, ZOOMS, cleanZoom, SPLIT_MIN, splitPx, MIN_WIDTH, MIN_HEIGHT, WIDE_WIDTH, tabCount, pickTabs, chooseTab, sdrRows, PREFS, MOVES, LOCKED, TABS, MASKABLE, cleanPref, chooseModel, cleanMasked, pickTab,
                Placement, utcClock };
  if (typeof module !== "undefined" && module.exports) { module.exports = api; } else { root.TrxModelB = api; }
})(typeof window !== "undefined" ? window : globalThis);
