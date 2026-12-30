// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Chargement de la page COMME DANS UN NAVIGATEUR (sans require ni module) : les scripts d'index.html jusqu'à client.js,
// dans leur ordre, puis création du client. Étape 637 : client.js lisait un script chargé après lui, le client ne se
// créait plus et la connexion restait sur « vérification… ». `node tests/js/load_order_test.js`
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const STATIC = path.join(__dirname, "../../trxstation/gateway/api/static");
const html = fs.readFileSync(path.join(STATIC, "index.html"), "utf-8");
const order = [...html.matchAll(/<script src="([^"]+)"><\/script>/g)].map((m) => m[1]);
const upto = order.slice(0, order.indexOf("client.js") + 1);
assert.ok(upto.length > 1 && upto.at(-1) === "client.js");

const noop = () => {};
const sandbox = { console, setTimeout, clearTimeout, setInterval, clearInterval, URL, TextEncoder, TextDecoder,
  navigator: { language: "fr-FR", languages: ["fr-FR"] }, location: { search: "", hostname: "localhost", protocol: "https:" },
  localStorage: { getItem: () => null, setItem: noop, removeItem: noop },
  document: { documentElement: { lang: "fr", dataset: {}, setAttribute: noop, style: {} }, addEventListener: noop,
              querySelectorAll: () => [], getElementById: () => null, hidden: false, cookie: "" },
  addEventListener: noop, matchMedia: () => ({ matches: false, addEventListener: noop }) };
sandbox.window = sandbox; sandbox.globalThis = sandbox; sandbox.self = sandbox;
vm.createContext(sandbox);
for (const f of upto) {
  vm.runInContext(fs.readFileSync(path.join(STATIC, f), "utf-8"), sandbox, { filename: f });
}
assert.ok(sandbox.TrxWeb && typeof sandbox.TrxWeb.TrxClient === "function", "TrxWeb.TrxClient absent après client.js");
const ui = new Proxy({}, { get: () => noop });
const env = { now: () => 0, setInterval: () => 0, clearInterval: noop, setTimeout: () => 0, clearTimeout: noop,
              storage: { get: () => null, set: noop } };
const client = new sandbox.TrxWeb.TrxClient(env, ui);                      // échouait à l'étape 637 (SSTVTX absent)
assert.ok(client.sstvTx && typeof client.sstvTx.view === "function");
assert.equal(client.sstvTxView(), null);
console.log("chargement comme dans un navigateur : " + upto.length + " scripts, client créé");
