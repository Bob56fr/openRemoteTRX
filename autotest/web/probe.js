// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
/* openRemoteTRX-Autotest, ESSAI CIBLÉ (étape 553, docs/prequalif-web-cahier-des-charges.md § 12) : une seule fonction
   du poste essayée en détail, pour un rapport précis à un projet tiers (Hamlib). Adresse de la page « ?essai=comp ».

   « comp » = processeur de parole (compresseur). Mode A (Yaesu, octets CAT directs) : forme du manuel (« PR0; »,
   « PR01; » / « PR02; »), formes envoyées par Hamlib (« PR; », « PR1; ») et forme 0 / 1 que Hamlib suppose pour
   d'autres Yaesu (« PR00; ») ; après chaque écriture, l'OPÉRATEUR dit ce que montre le poste (seule preuve qu'une
   écriture a agi). Mode B (Hamlib) : « u COMP », « l COMP », « U COMP 1 », « U COMP 0 », avec les octets échangés par
   Hamlib avec le poste (rigctld en « -vvvvv -Z », trace `cat` de chaque commande).

   AUCUNE émission : seules des lectures et l'écriture du processeur (réglage de réception) ; état de départ remis.
   Indépendant de la page : testé sous Node. */
(function (root) {
  "use strict";
  const { T } = (typeof module !== "undefined" && module.exports) ? require("./i18n.js") : root.AtI18n;

  const sleep = ms => new Promise(r => setTimeout(r, ms));
  const SETTLE = 300;                 // octets arrivés après la réponse attendue (« ?; » puis lecture) : gardés
  const SLOW = 3500;                  // FTDX10 : lecture refusée puis réessayée = 2,5 s
  const PROC = () => [["marche", T("En marche")], ["arret", T("Arrêté")], ["?", T("Je ne vois pas")]];
  const BACK = () => [["oui", T("Oui")], ["non", T("Non, je le remets à la main")]];
  const SSB_YAESU = new Set(["1", "2", "8", "C"]);                      // LSB, USB, DATA-L, DATA-U
  const SSB_HAMLIB = new Set(["LSB", "USB", "PKTLSB", "PKTUSB"]);

  const STEPS = {
    yaesu: [["C1", "Mode du poste (BLU)"], ["C2", "État de départ lu"], ["C3", "Formes de lecture de Hamlib"],
            ["C4", "Écriture PR02 (marche selon le manuel)"], ["C5", "Écriture PR01 (arrêt selon le manuel)"],
            ["C6", "Écriture PR00 (forme 0 / 1 d'autres Yaesu)"], ["C7", "Remise de l'état de départ"]],
    hamlib: [["C1", "Mode du poste (BLU)"], ["C2", "État de départ lu par Hamlib"], ["C3", "Hamlib : U COMP 1"],
             ["C4", "Hamlib : U COMP 0"], ["C5", "Remise de l'état de départ"]],
  };
  const PROBES = { comp: { name: "comp", label: "Processeur de parole (compresseur)", families: Object.keys(STEPS) } };

  function stepsFor(family) { return STEPS[family] || null; }

  class Probe {
    constructor({ link, ui, name }) {
      this.link = link; this.ui = ui; this.name = name || "comp"; this.family = link.family;
      this.results = []; this.steps = []; this.aborted = false; this.stopReason = null; this.orig = null; this.wrote = false;
    }
    emit(ev) { try { this.ui.event(ev); } catch (e) { /* l'affichage ne bloque jamais l'essai */ } }
    now(text) { this.emit({ type: "now", text }); }
    cur(code) { this.emit({ type: "step", code, state: "cur" }); }
    result(code, status, text, values) {
      const r = { code, status, text, values: values || {} };
      this.results.push(r); this.emit({ type: "result", result: r }); return r;
    }
    stop(reason) { this.aborted = true; this.stopReason = this.stopReason || reason; return Promise.resolve(true); }
    async ask(text, choices) {
      if (this.aborted) return null;
      try { return await this.ui.ask({ text, choices }); } catch (e) { return null; }
    }

    // ---------- une commande, avec la trace brute qui la concerne ----------
    async yaesu(kind, cmd, param) {
      const L = this.link, from = L.trace.length;
      const r = kind === "read" ? await L.read(cmd, cmd, SLOW) : await L.set(cmd, param, "PR0", "PR0", SLOW);
      await sleep(SETTLE);
      const sent = kind === "read" ? cmd + ";" : cmd + param + ";" + "PR0;";
      return { envoi: sent, statut: r.ok ? "ok" : r.ng ? "refus" : r.timeout ? "delai" : "erreur",
               valeur: r.ok ? r.value : null, ms: r.ms == null ? null : Math.round(r.ms), trace: L.trace.slice(from) };
    }
    async hamlib(line) {
      const L = this.link, from = L.trace.length;
      const r = await L.q(line);
      const v = r.valeurs && r.valeurs.length ? r.valeurs[0] : null;
      return { envoi: line, statut: r.erreur ? (r.erreur === "delai" ? "delai" : "erreur") : r.rprt === 0 ? "ok" : "refus",
               rprt: r.rprt == null ? null : r.rprt, valeur: v, ms: r.ms == null ? null : r.ms, erreur: r.erreur || null,
               trace: L.trace.slice(from) };
    }
    record(code, actions, extra) {
      const label = (STEPS[this.family].find(s => s[0] === code) || [, code])[1];
      const s = Object.assign({ code, label, actions }, extra || {});
      this.steps.push(s); return s;
    }
    show(a) {
      if (a.statut === "ok") return T("{c} : {v} en {ms} ms", { c: a.envoi, v: a.valeur == null ? T("accepté") : a.valeur, ms: a.ms });
      if (a.statut === "refus") return T("{c} : refusé en {ms} ms{r}", { c: a.envoi, ms: a.ms, r: a.rprt != null ? " (RPRT " + a.rprt + ")" : "" });
      if (a.statut === "delai") return T("{c} : pas de réponse en {ms} ms", { c: a.envoi, ms: a.ms });
      return T("{c} : erreur ({e})", { c: a.envoi, e: a.erreur || "?" });
    }
    seen(v) { return { marche: T("poste : en marche"), arret: T("poste : arrêté"), "?": T("poste : non vu") }[v] || T("poste : pas de réponse de l'opérateur"); }

    async run() {
      try {
        if (!STEPS[this.family]) {
          this.result("C1", "na", T("Essai ciblé pas encore prévu pour ce poste (Yaesu en mode A, ou Hamlib en mode B)."));
        } else if (this.family === "yaesu") await this.runYaesu();
        else await this.runHamlib();
      } catch (e) {
        this.emit({ type: "error", text: String(e && e.message || e) });
      } finally {
        await this.restore();
      }
      this.emit({ type: "done", results: this.results });
      return { results: this.results, samples: [], orig: {}, stop: this.stopReason,
               probe: { nom: this.name, famille: this.family, etapes: this.steps, conclusion: this.conclusion() } };
    }

    async ensureSsb(readMode, isSsb) {
      let m = await readMode();
      if (m && !isSsb(m)) {
        await this.ask(T("Le poste est en {m} : le processeur de parole n'agit qu'en BLU. Mettez le poste en USB ou LSB, puis répondez.", { m: m.name || m }), [["ok", T("C'est fait")]]);
        m = await readMode();
      }
      return m;
    }

    async runYaesu() {
      const L = this.link;
      // C1 : mode
      this.cur("C1"); this.now(T("Lecture du mode du poste…"));
      const m = await this.ensureSsb(() => L.readMode(), x => SSB_YAESU.has(x.code));
      const ssb = !!m && SSB_YAESU.has(m.code);
      this.record("C1", [], { mode: m ? m.name : null, blu: ssb });
      this.result("C1", ssb ? "ok" : "avert", m ? (ssb ? m.name : T("{m} : pas en BLU, les écritures peuvent être refusées.", { m: m.name })) : T("Mode illisible."));
      if (this.aborted) return;
      // C2 : état de départ (vu par l'opérateur, puis lu par « PR0; »)
      this.cur("C2");
      const seen0 = await this.ask(T("Avant tout changement : sur le poste, le processeur de parole (PROC) est-il en marche ?"), PROC());
      const a2 = await this.yaesu("read", "PR0");
      this.orig = a2.statut === "ok" && /^[0-2]/.test(a2.valeur || "") ? a2.valeur.slice(0, 1) : null;
      this.record("C2", [a2], { afficheur: seen0 });
      this.result("C2", a2.statut === "ok" ? "ok" : "avert", this.show(a2) + " ; " + this.seen(seen0));
      if (this.aborted) return;
      // C3 : formes de lecture envoyées par Hamlib (« PR; ») et sa forme « marche » sans « 0 » (« PR1; »)
      this.cur("C3"); this.now(T("Formes de lecture envoyées par Hamlib…"));
      const a3 = [await this.yaesu("read", "PR"), await this.yaesu("read", "PR1"), await this.yaesu("read", "PR0")];
      this.record("C3", a3);
      this.result("C3", a3[0].statut === "ok" ? "ok" : "avert", a3.map(a => this.show(a)).join(" ; "));
      // C4 à C6 : écritures, chacune confirmée par l'opérateur
      for (const [code, v] of [["C4", "2"], ["C5", "1"], ["C6", "0"]]) {
        if (this.aborted) return;
        this.cur(code); this.now(T("Écriture PR0{v}…", { v }));
        const a = await this.yaesu("write", "PR0", v);
        this.wrote = true;
        const seen = await this.ask(T("Après « PR0{v}; » : sur le poste, le processeur de parole (PROC) est-il en marche ?", { v }), PROC());
        this.record(code, [a], { ecrit: v, afficheur: seen });
        this.result(code, a.statut === "ok" ? "ok" : "avert", this.show(a) + " ; " + this.seen(seen));
      }
    }

    async runHamlib() {
      const L = this.link;
      this.cur("C1"); this.now(T("Lecture du mode du poste…"));
      const m = await this.ensureSsb(() => L.readMode(), x => SSB_HAMLIB.has(x.code));
      const ssb = !!m && SSB_HAMLIB.has(m.code);
      this.record("C1", [], { mode: m ? m.name : null, blu: ssb });
      this.result("C1", ssb ? "ok" : "avert", m ? (ssb ? m.name : T("{m} : pas en BLU, les écritures peuvent être refusées.", { m: m.name })) : T("Mode illisible."));
      if (this.aborted) return;
      this.cur("C2");
      const seen0 = await this.ask(T("Avant tout changement : sur le poste, le processeur de parole (PROC) est-il en marche ?"), PROC());
      this.now(T("Hamlib : lecture du processeur (u COMP, l COMP)…"));
      const a2 = [await this.hamlib("u COMP"), await this.hamlib("l COMP")];
      this.orig = a2[0].statut === "ok" ? a2[0].valeur : null;
      this.record("C2", a2, { afficheur: seen0 });
      this.result("C2", a2[0].statut === "ok" ? "ok" : "avert", a2.map(a => this.show(a)).join(" ; ") + " ; " + this.seen(seen0));
      for (const [code, v] of [["C3", "1"], ["C4", "0"]]) {
        if (this.aborted) return;
        this.cur(code); this.now(T("Hamlib : U COMP {v}…", { v }));
        const w = await this.hamlib("U COMP " + v);
        this.wrote = true;
        const r = await this.hamlib("u COMP");
        const seen = await this.ask(T("Après « U COMP {v} » : sur le poste, le processeur de parole (PROC) est-il en marche ?", { v }), PROC());
        this.record(code, [w, r], { ecrit: v, afficheur: seen });
        this.result(code, w.statut === "ok" ? "ok" : "avert", this.show(w) + " ; " + this.show(r) + " ; " + this.seen(seen));
      }
    }

    /* Remise : mode A, la valeur lue au départ est réécrite ; mode B (lecture de Hamlib peu sûre pour ce poste),
       l'opérateur vérifie et remet à la main s'il le faut. Toujours faite, même après STOP ou erreur. */
    async restore() {
      if (!STEPS[this.family] || !this.wrote) return;
      const code = STEPS[this.family][STEPS[this.family].length - 1][0];
      this.cur(code); this.now(T("Remise de l'état de départ…"));
      const actions = [];
      if (this.family === "yaesu" && this.orig != null) {
        try { actions.push(await this.yaesu("write", "PR0", this.orig)); } catch (e) { /* port perdu */ }
      }
      const wasStopped = this.aborted; this.aborted = false;          // la dernière question est toujours posée
      const back = await this.ask(T("Fin de l'essai : le processeur de parole est-il revenu dans son état de départ ?"), BACK());
      this.aborted = wasStopped;
      this.record(code, actions, { afficheur: back });
      const ok = back === "oui";
      this.result(code, ok ? "ok" : "avert", (actions.length ? actions.map(a => this.show(a)).join(" ; ") + " ; " : "")
        + (ok ? T("état de départ confirmé par l'opérateur") : T("à remettre à la main sur le poste")));
    }

    /* Conclusion : ce que chaque valeur écrite a fait sur le poste (vu par l'opérateur), et le sort des lectures. */
    conclusion() {
      const by = code => this.steps.find(s => s.code === code);
      if (this.family === "yaesu") {
        const eff = {};
        for (const c of ["C4", "C5", "C6"]) { const s = by(c); if (s) eff[s.ecrit] = { statut: s.actions[0].statut, relu: s.actions[0].valeur, afficheur: s.afficheur }; }
        const on = v => eff[v] && eff[v].afficheur === "marche", off = v => eff[v] && eff[v].afficheur === "arret";
        const codage = on("2") && off("1") ? "1_arret_2_marche" : on("1") && off("0") ? "0_arret_1_marche" : "indetermine";
        const c3 = by("C3"), forms = c3 ? Object.fromEntries(c3.actions.map(a => [a.envoi, { statut: a.statut, valeur: a.valeur, ms: a.ms }])) : {};
        return { codage, ecritures: eff, lectures: forms, depart: this.orig };
      }
      if (this.family === "hamlib") {
        const c2 = by("C2"), eff = {};
        for (const c of ["C3", "C4"]) { const s = by(c); if (s) eff[s.ecrit] = { statut: s.actions[0].statut, rprt: s.actions[0].rprt, relu: s.actions[1] && s.actions[1].valeur, afficheur: s.afficheur }; }
        const agit = eff["1"] && eff["0"] && eff["1"].afficheur === "marche" && eff["0"].afficheur === "arret";
        return { lecture: c2 ? { statut: c2.actions[0].statut, rprt: c2.actions[0].rprt, ms: c2.actions[0].ms } : null,
                 ecritures: eff, ecriture_agit: !!agit };
      }
      return null;
    }
  }

  const api = { PROBES, STEPS, Probe, stepsFor };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.AtProbe = api;
})(typeof window !== "undefined" ? window : globalThis);
