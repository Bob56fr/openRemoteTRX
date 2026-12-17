# Cahier des charges — Portugais du Brésil (`pt`)

Demande de l'utilisateur du 2026-12-17 : ajouter une langue pour s'adresser aux radioamateurs d'Amérique du Sud,
Brésil d'abord. Traduction préparée hors du dépôt pendant qu'une autre conversation y travaillait (lots PT1 à PT3),
intégrée en une seule étape (576, station 0.439.0, application 0.122.0). Glossaire : `docs/i18n-glossaire.md`,
section « Portugais du Brésil ».

## 1. Décisions

1. **Code de langue `pt`**, textes écrits en portugais du BRÉSIL (tela, celular, arquivo, usuário, você) ; un
   téléphone ou un navigateur en `pt-BR` ou `pt-PT` est ramené à `pt` par le préfixe (`Tr.chooseLang`,
   `I18N.chooseLang`, `trxstation/i18n._code`) ; dates et nombres au format `pt-BR` (`Tr.locale`, `LOCALES`).
2. **Bandes : hors sujet** (rappel de l'utilisateur, 2026-12-17) : savoir où il a le droit d'émettre est la
   responsabilité de l'opérateur ; le programme ne vérifie ni région, ni pays, ni classe de licence. Seul point
   pratique : les bandes larges de l'installation express (R1 + 11 m) arrêtent 40 m à 7,200 MHz ; si un utilisateur
   de Région 2 le signale, élargir la liste par défaut (une ligne de données, sans question ni logique de région).
3. **Langue complète d'emblée** : tous les catalogues de la station (`trxstation/i18n/*.pt.json`, 15 domaines), de
   l'application (`app.pt.json`), le catalogue d'erreurs (bloc `pt` des 511 codes ORT et AND, registre des modules),
   le mode d'emploi de la console et le guide de l'opérateur sont traduits : `pt` entre directement dans `LANGS`
   (console, outils, page, application, alertes ntfy, pages des erreurs).
4. **Restent en anglais pour un opérateur en portugais** (jamais en français) : page « Télécharger »,
   entrées de `changes.toml`, formulaires de tickets GitHub. À traduire plus tard, sur demande.
5. **Mots à taper** : ceux des catalogues (TRANSMITIR, SIM, EXCLUIR, APAGAR) ; le mot français reste TOUJOURS accepté ;
   `answers.py` accepte SIM et NÃO (accent ignoré) ; CHARGE / ANTENNE de la qualification restent en français.

## 2. Compatibilité avec les stations plus anciennes

Une station d'avant 0.439.0 refuse `set_lang` `pt` (`invalid_params`) et prend le FRANÇAIS pour `/offer` `lang: pt`.
La station 0.439.0 annonce donc `lang_pt` dans `hello.features` (fonction toujours offerte). L'application
(`Tr.forStation`) :
- envoie `pt` au login (inchangé) ; à `hello`, si la langue retenue par la station (`hello.lang`) n'est pas celle
  voulue, `set_lang` `en` à une station sans `lang_pt` ;
- au changement de langue dans les Réglages, `set_lang` `pt` seulement à une station qui annonce `lang_pt`, sinon `en`.
La page est servie par la station elle-même : toujours de la même version, rien à prévoir.

## 3. Ce qui a changé (étape 576)

- Station : `trxstation/i18n/__init__.py` (`LANGS`, `NAMES`, nom Windows « portuguese »), `errors/emit.py` et
  `config.py` (`notify_lang`), menu 3.5 (langue des alertes parmi les cinq langues du catalogue d'erreurs, et plus
  seulement fr / en), liens de la console web, du dépanneur et de la page (anglais pour `pt`), `changes` et
  `sdr/masks` (repli anglais), `protocol.BASE_FEATURES` (`lang_pt`).
- Page : `i18n.js` (`LANGS`, `OFFERED`, `LOCALES`), nom de la langue dans `ui.js`.
- Application 0.122.0 : `Tr` (`LANGS`, `OFFERED`, `locale`, `forStation`), `locales_config.xml` (`pt-BR`), Réglages
  (nom et drapeau), `RigSession` (§ 2), `Depanneur` (anglais).
- Installateur Windows : langue `brazilianportuguese` (`BrazilianPortuguese.isl` d'Inno Setup) et ses 11 messages.
- Pages publiques : console (`console/pt/`), guide (`guide/pt/` et son PDF), erreurs (bouton « Português (Brasil) »).

## 3 bis. Dépanneur en portugais (étape 578)

Arbre `docs/depanneur/arbre.pt.toml` (traduit du français, mêmes nœuds et mêmes nombres, vérifié par
`build_depanneur.py`), textes de la page `[pt]` de `docs/depanneur/interface.toml`, page `depanneur/pt/` ; les liens
de la station, de la page, de l'application 0.123.0 et de la console web passent de `l=en` à `l=pt` (le repli anglais
reste pour une langue de la station absente du dépanneur).

## 3 ter. Notice de `station.toml` (étape 579)

`docs/station-toml/contenu.pt.toml` (traduit du français, « você »), `pt` dans `LANGS` et `UI` de
`scripts/build_station_toml_doc.py` (page `station-toml/pt/`, drapeau sur les autres pages), tuile « station.toml » de la
console web dans la langue de la console (`STATION_TOML_LANGS` de `console_web/docs.py`), lien du chapitre 07 du guide
portugais. Toute livraison qui ajoute un réglage l'explique AUSSI dans `contenu.pt.toml` (`check_all`).

## 3 quater. Traceur CAT et gabarits du SDR (étape 580)

`pt` dans `LANGS` de `trxstation/cattrace/decode.py` (rôle `pt` des 246 commandes des tables `rigctld`, `icom_civ`,
`yaesu_newcat`, et de « ?; » ; test : chaque rôle dans chaque langue) et de `trxstation/sdr/masks.py` (nom `pt` des
trois gabarits, désormais exigé). Les noms des gabarits partent aussi dans les fichiers `.orxa` et vers la page
d'analyse du VPS : clé ajoutée, aucune retirée (la page du VPS choisit sa langue elle-même).

## 4. Relecture

À faire relire par un radioamateur brésilien (liste dans le glossaire) : d'abord les textes de sécurité
(`refus.*`, `coupure.*`, `station.*`), puis les libellés courts plus longs que le français (débordements possibles
dans la page et l'application), puis les termes à unifier.

## 5. Essais réels

Page en portugais dans un vrai Chromium (débordements des boutons) ; application en portugais sur le S25, connectée à
une station 0.439.0 puis à minix-bzh tant qu'elle a une version plus ancienne (textes de la station en anglais, aucune
erreur `invalid_params`) ; console en portugais (menus, aide `h`, langue des alertes) ; installateur Windows en
portugais.
