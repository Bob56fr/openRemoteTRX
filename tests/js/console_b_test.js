// SPDX-License-Identifier: AGPL-3.0-or-later
// Copyright (C) 2026 RF-DIY.COM
// Console web « modèle B » (static/b/menu.js, étape 650) : `node tests/js/console_b_test.js`
"use strict";
const assert = require("node:assert/strict");
const path = require("node:path");

const mb = require(path.join(__dirname, "../../trxstation/console_web/static/b/menu.js"));

const tests = [];
const test = (name, fn) => tests.push([name, fn]);

const OPERATORS = {
  type: "form", kind: "choice", home: true, prompt: "Choix (Entrée = retour) :",
  choices: [["1", "Ajouter un compte"], ["2", "Changer le mot de passe"], ["5", "Supprimer un compte"]],
  extra: [["", "retour"]],
};

test("sortie du menu : « Entrée = retour », sinon « q) Retour », sinon aucune", () => {
  assert.deepEqual(mb.exitOf(OPERATORS), { value: "", label: "retour" });
  assert.deepEqual(mb.exitOf({ kind: "choice", choices: [["1", "Charger"], ["q", "Retour"]], extra: [] }), { value: "q", label: "Retour" });
  assert.equal(mb.exitOf({ kind: "choice", choices: [["1", "A"]], extra: [["a", "tous"]] }), null);
  assert.equal(mb.exitOf(null), null);
});

test("barre du sous-menu : les choix puis les autres réponses de l'invite, jamais la sortie", () => {
  assert.deepEqual(mb.subButtons(OPERATORS).map((c) => c[0]), ["1", "2", "5"]);
  const profiles = { choices: [["1", "Charger"], ["2", "Enregistrer"], ["q", "Retour"]], extra: [["a", "aide"]] };
  assert.deepEqual(mb.subButtons(profiles), [["1", "Charger"], ["2", "Enregistrer"], ["a", "aide"]]);
});

test("état : liste du menu = home ; autre question = asking ; commande = running ; fin = done", () => {
  assert.equal(mb.stateOf({ asking: OPERATORS }), "home");
  assert.equal(mb.stateOf({ asking: OPERATORS, running: "trx-setup" }), "asking");    // question d'un outil pendant une commande
  assert.equal(mb.stateOf({ asking: { kind: "yesno" } }), "asking");
  assert.equal(mb.stateOf({ sudo: { retry: 0 } }), "asking");
  assert.equal(mb.stateOf({ editing: { name: "station.toml" } }), "asking");
  assert.equal(mb.stateOf({}), "running");
  assert.equal(mb.stateOf({ done: true, asking: OPERATORS }), "done");
  assert.equal(mb.stateOf(null), "done");
});

test("réponse enregistrée : retrouve le choix par sa valeur ou par son libellé", () => {
  assert.deepEqual(mb.choiceOf(OPERATORS, "Changer le mot de passe"), ["2", "Changer le mot de passe"]);
  assert.deepEqual(mb.choiceOf(OPERATORS, "5"), ["5", "Supprimer un compte"]);
  assert.deepEqual(mb.choiceOf(OPERATORS, ""), ["", ""]);                              // sortie
  assert.deepEqual(mb.choiceOf(OPERATORS, "réponse libre"), ["réponse libre", "réponse libre"]);
});

test("couleurs des lignes : mêmes signes que la page actuelle dans les cinq langues", () => {
  assert.equal(mb.toneOf("=== Comptes ==="), "head");
  assert.equal(mb.toneOf("[OK] enregistré"), "ok");
  assert.equal(mb.toneOf("[ACHTUNG] Port belegt"), "warn");
  assert.equal(mb.toneOf("[ERRO] falhou"), "bad");
  assert.equal(mb.toneOf("-> menu 6.1"), "hint");
  assert.equal(mb.toneOf("texte ordinaire"), "");
});

let passed = 0;
for (const [name, fn] of tests) {
  try { fn(); passed++; console.log("OK    " + name); } catch (e) { console.log("ÉCHEC " + name + "\n" + e.stack); process.exitCode = 1; }
}
console.log(passed + "/" + tests.length + " tests JavaScript réussis");
