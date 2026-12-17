// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Installation express, lot E3 (docs/installation-express-cahier-des-charges.md § 6.4, § 6.5 ; docs/protocole.md § 29) :
// panneau « Ta première émission » et liste de fin, tant que la station envoie le message « express ». Rien ici
// n'agit sur le poste ni n'émet : la fréquence proposée passe par les commandes habituelles (mode puis fréquence),
// l'émission par le PTT habituel (bascule) ; les défis de sécurité sont notés par la STATION, jamais cochés ici.
// Calculs purs testés sous Node (tests/js/express_test.js).
(function (root) {
  "use strict";   // i18n-ok

  const I18N = root.TrxI18n || (typeof require === "function" ? require("./i18n.js") : null);

  const CHALLENGES = ["stop", "close", "band"];
  const ACKABLE = ["bands", "compatible", "callsign", "rig_tot", "alerts", "app", "remote"];

  function valid(msg) {
    return !!(msg && msg.type === "express" && Array.isArray(msg.items) && !msg.finished);
  }

  function freqText(hz) {
    if (!Number.isFinite(hz)) return "";
    return I18N.decimal(hz / 1e6, 3) + " MHz";
  }

  /* Puissance réglée sur le poste (niveau RFPOWER de 0 à 1) en watts si la station connaît la puissance maximale. */
  function powerText(levels, maxW) {
    const f = levels && Number.isFinite(levels.RFPOWER) ? Math.min(1, Math.max(0, levels.RFPOWER)) : null;
    if (f === null) return I18N.t("express.power_unknown");
    const value = maxW > 0 ? Math.round(f * maxW) + " W" : Math.round(f * 100) + " %";
    return I18N.t("express.power", { power: value });
  }

  function remaining(msg) {
    if (!valid(msg)) return 0;
    return msg.items.filter((i) => i && !i.done).length;
  }

  function itemText(id, msg) {
    if (id === "bands") return I18N.t("express.item_bands", { count: Number.isFinite(msg.bands) ? msg.bands : 0 });
    if (id === "compatible") return I18N.t("express.item_compatible", { name: String(msg.name || msg.model || "").slice(0, 40) });
    return I18N.t("express.item_" + id);
  }

  function challengeText(id, msg) {
    if (id === "band") {
      return Number.isFinite(msg.outside_hz) ? I18N.t("express.ch_band", { freq: freqText(msg.outside_hz) })
                                             : I18N.t("express.ch_band_none");
    }
    return I18N.t("express.ch_" + id);
  }

  /* Ce qui est montré : panneau ouvert (première émission pas faite, ou ouvert par l'opérateur) ou bandeau. */
  function view(msg, opened) {
    if (!valid(msg)) return null;
    const first = !msg.first_tx;
    return {
      open: first || !!opened, first: first,
      title: first ? I18N.t("express.title_first") : I18N.t("express.title_list"),
      banner: I18N.t("express.banner", { count: remaining(msg), total: msg.items.length }),
      suggest: msg.suggest && Number.isFinite(msg.suggest.hz) && typeof msg.suggest.mode === "string"
        ? { hz: msg.suggest.hz, mode: msg.suggest.mode.slice(0, 12),
            label: I18N.t("express.go", { freq: freqText(msg.suggest.hz), mode: msg.suggest.mode.slice(0, 12) }) }
        : null,
      challenges: CHALLENGES.map((id) => ({ id: id, done: !!(msg.challenges && msg.challenges[id]), text: challengeText(id, msg) })),
      items: msg.items.filter((i) => i && typeof i.id === "string").map((i) => ({
        id: i.id, done: !!i.done, ackable: ACKABLE.includes(i.id) && !i.done, text: itemText(i.id, msg),
      })),
    };
  }

  // ---- affichage (navigateur) ----
  let opened = false;
  let last = null;
  let timer = null;

  function el(doc, tag, cls, text) {
    const e = doc.createElement(tag);
    if (cls) e.className = cls;
    if (text !== undefined) e.textContent = text;
    return e;
  }

  function txLine(doc, client) {
    const mine = typeof client._mineTx === "function" && client._mineTx();
    return el(doc, "p", "note" + (mine ? " express-tx" : ""), mine ? I18N.t("express.tx_now") : I18N.t("express.look"));
  }

  function liveLines(doc, client, box) {
    const st = client.state || {};
    const rig = st.rig || {};
    const p = box.querySelector(".express-live");
    if (!p) return;
    p.textContent = "";
    p.appendChild(el(doc, "p", "note", powerText(rig.levels, client.hello ? client.hello.max_power_w : 0)));
    p.appendChild(txLine(doc, client));
  }

  function render(doc, client, msg) {
    last = valid(msg) ? msg : null;
    const box = doc.getElementById("express-card");
    if (!box) return;
    const v = view(last, opened);
    if (timer) { clearInterval(timer); timer = null; }
    box.textContent = "";
    if (!v) { box.hidden = true; return; }
    box.hidden = false;
    if (!v.open) {
      box.className = "alert express-card express-banner";   // i18n-ok (classes CSS)
      box.appendChild(el(doc, "span", "", v.banner));
      box.onclick = () => { opened = true; render(doc, client, last); };
      return;
    }
    box.onclick = null;
    box.className = "alert express-card";   // i18n-ok (classes CSS)
    box.appendChild(el(doc, "div", "ctl-title", v.title));
    if (v.first) {
      box.appendChild(el(doc, "p", "note express-warn", I18N.t("express.reminder")));   // i18n-ok (classes CSS)
      box.appendChild(el(doc, "div", "express-live"));
      if (v.suggest) {
        const go = el(doc, "button", "chip", v.suggest.label);
        go.onclick = async () => {
          go.disabled = true;
          try {
            const res = await client.setMode(v.suggest.mode, 0);
            if (res && res.ok) await client.setFrequency(v.suggest.hz);
          } finally { go.disabled = false; }
        };
        box.appendChild(go);
      }
      box.appendChild(el(doc, "p", "note", I18N.t("express.how")));
      liveLines(doc, client, box);
      timer = setInterval(() => liveLines(doc, client, box), 1000);
    } else {
      box.appendChild(el(doc, "p", "note express-ok", I18N.t("express.first_done")));   // i18n-ok (classes CSS)
    }
    box.appendChild(el(doc, "div", "ctl-title", I18N.t("express.challenges_title")));
    const ch = el(doc, "ul", "express-list");
    for (const c of v.challenges) ch.appendChild(el(doc, "li", c.done ? "done" : "", (c.done ? "✓ " : "○ ") + c.text));
    box.appendChild(ch);
    box.appendChild(el(doc, "div", "ctl-title", I18N.t("express.list_title")));
    const list = el(doc, "ul", "express-list");
    for (const it of v.items) {
      const li = el(doc, "li", it.done ? "done" : "", (it.done ? "✓ " : "○ ") + it.text);
      if (it.ackable) {
        const b = el(doc, "button", "chip", I18N.t("express.noted"));
        b.onclick = async () => { b.disabled = true; const res = await client.expressAck(it.id); if (!res || !res.ok) b.disabled = false; };
        li.appendChild(doc.createTextNode(" "));
        li.appendChild(b);
      }
      list.appendChild(li);
    }
    box.appendChild(list);
    if (!v.first) {
      const close = el(doc, "button", "chip", I18N.t("express.collapse"));
      close.onclick = () => { opened = false; render(doc, client, last); };
      box.appendChild(close);
    }
  }

  const api = { CHALLENGES: CHALLENGES, ACKABLE: ACKABLE, valid: valid, view: view, remaining: remaining,
                powerText: powerText, freqText: freqText, render: render };
  if (typeof module !== "undefined" && module.exports) module.exports = api;
  root.TrxExpress = api;
})(typeof window !== "undefined" ? window : globalThis);
