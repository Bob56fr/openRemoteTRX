# 8. Dépannage

## 8.1 Le premier réflexe

1. **Diagnostic** (menu 6.1) : il dit ce qui ne va pas et quoi faire.
2. **Journal** (menu 6.2) : les messages commencent par un code « ORT-NNNN ».
3. Chaque code a sa page d'explication (cause, que faire) : https://bob56fr.github.io/openRemoteTRX/erreurs/
   (champ de recherche : tape le code).
4. **Dépanneur interactif** : https://bob56fr.github.io/openRemoteTRX/depanneur/ : une question à la fois
   (connexion, son, émission refusée), jusqu'à ce qu'il faut faire et le menu à ouvrir.
   Dans la Console Web, le lien « Dépanneur » en haut à gauche l'ouvre déjà rempli pour ta station.

## 8.2 Problèmes fréquents

| Symptôme | Cause probable | À faire |
|---|---|---|
| Le diagnostic ne trouve pas le poste | poste éteint ; mauvais port (le second port du poste, ou « Standard » chez Yaesu) ; débit du poste différent de celui de l'assistant ; pilote absent (Windows) | allumer ; reprendre le menu 2.5 avec le port de commande ; régler le débit (fiche du poste) |
| Pas de son reçu | carte son du poste prise par le bureau ; micro interdit aux applications (Windows) ; niveau trop bas (réglage du poste, gain du menu 2.9) | partie 1.4 ; partie 2, onglet Windows ; fiche du poste |
| L'émission part mais rien n'est modulé | le poste prend la voix de son micro, pas de l'USB, dans ce mode (Icom : DATA MOD ; Yaesu : MOD SOURCE et REAR SELECT) | fiche du poste, « Voix par l'USB » |
| Émission refusée « micro du poste ouvert » (ORT-5119) | la source de la modulation du poste est son micro dans ce mode (Icom : DATA MOD sur MIC ou MIC,USB) | mettre DATA MOD sur USB au poste (fiche du poste, « Voix par l'USB ») ; menu 2.11 de la console |
| Seuls les modes DATA peuvent émettre | l'assistant a noté que la voix ne passe pas par l'USB | régler le poste, puis relancer l'assistant et répondre « oui » |
| ALC au maximum, son saturé | niveau d'entrée USB du poste trop haut (Icom : USB MOD Level ; Yaesu : RPORT GAIN) | partie 3.4 |
| Le poste passe en émission au démarrage du PC | une ligne RTS ou DTR du port USB commande l'émission (Icom : USB SEND / USB Keying ; Yaesu : RPTT SELECT, PC KEYING) | **débrancher l'USB**, mettre ces réglages sur OFF (fiche du poste) |
| Raspberry Pi lent, son haché, USB du poste qui décroche | alimentation trop faible ou surchauffe (`vcgencmd get_throttled` différent de `throttled=0x0`) | alimentation officielle, ventilateur (partie 2, onglet Raspberry Pi) |
| « Micro indisponible » dans la page | page ouverte en HTTP | ouvrir l'adresse en **https://** |
| Page injoignable depuis le téléphone | station arrêtée ; adresse changée ; réseau en profil Public (Windows) | menu 1.1 ; partie 4.1 ; partie 2, onglet Windows |
| Connecté mais pas de son à distance | l'UDP ne passe pas (port ouvert sur la box) | VPN (partie 5) |
| Coupures toutes les 15 à 30 s | deux appareils sur le même profil VPN | un profil par appareil |
| Émission coupée toute seule | durée maximale atteinte, téléphone qui ne répond plus, fréquence hors bandes, opérateur sur place | normal : la raison est affichée dans la page et le journal |
| Plus rien ne répond, alerte « station mise en sécurité » | pannes répétées | partie 6.2 |
| Essai du poste refusé : « ORT-9313 … la station est en marche » | l'essai a besoin du poste pour lui seul | arrêter la station (menu 1.2), refaire l'essai, redémarrer la station |
| Un outil s'arrête avec « ORT-9312 … erreur inattendue » | défaut du logiciel dans un cas non prévu (nouveau poste, carte son…) | le message indique le fichier de détail (dossier `plantages`) : le joindre à la demande d'aide (partie 8.3) |

## 8.3 Demander de l'aide

1. Menu **6.3** : crée un rapport de dépannage (zip sur le Bureau, ou dans le dossier du compte sur un Pi sans bureau) **sans aucun mot de passe** (Windows comme Debian). Depuis la console web, le bouton
   **« Télécharger le rapport »** le récupère directement sur ton PC ou ton téléphone. Les traces des outils arrêtés sur une erreur
   (code ORT-9312) sont dans le dossier `plantages` du dossier d'état de la station, et le rapport les joint.
   Pour le lire toi-même : menu **6.6**, qui donne le lien de l'**analyseur** ; tu y déposes le zip et l'analyse se
   fait dans ton navigateur (le rapport n'est envoyé nulle part).
2. Depuis la page web : section « Signaler un problème » (texte relu avant l'envoi).
3. Ouvre un ticket sur https://github.com/Bob56fr/openRemoteTRX/issues avec le formulaire **en français**
   (« Signaler un bug »), décris ce que tu faisais, ce que tu attendais, ce qui s'est passé, et joins le rapport.
4. **Être aidé à distance** (monitoring entre stations, menu **6.5**, à activer d'abord : partie 9) : la personne qui
   t'aide crée un code de 10 caractères et te le dicte ; choisis « je suis aidé » à l'entrée du menu, tape-le au choix 2, puis comparez de vive voix les **6
   chiffres** affichés des deux côtés. Différents : réponds « non », la liaison est effacée. Choisis ensuite ce que tu
   envoies (« Diagnostic » conseillé ; fréquence et mode seulement si tu veux). Elle voit alors l'état de ta station
   et ses codes d'erreur, **masqués** (ni mot de passe, ni adresse, ni numéro de série), et peut te **demander** le mode
   assistance (nouvelles toutes les 30 secondes, pour une durée limitée) : c'est toi qui acceptes (choix 4). Elle ne
   peut **rien commander** sur ta station. Tu arrêtes tout quand tu veux (choix 7). Elle peut aussi te
   demander ton **rapport de dépannage** (celui du point 1, entièrement masqué) ; tu peux aussi l'envoyer
   toi-même (choix 5) ; elle en suit la progression sur sa console (demandé, accepté, reçu). De son côté, elle reçoit une alerte sur son téléphone si ta station ne donne plus
   de nouvelles. **Loin de ta station**, tout se fait aussi dans la page web, rubrique « Monitoring » : bouton
   « Être aidé : j'ai un code », comparaison des 6 chiffres, choix de ce qui part, réponse aux demandes, fin.
5. **Montrer ton écran à la personne qui t'aide** (écran partagé, menu **6.7**, rien à activer, marche même avant
   que la station soit configurée) : dans la console texte (terminal ou SSH, Debian ou Raspberry Pi), choix 1. La
   console affiche un code de 10 caractères : dicte-le, puis appuie sur Entrée. La personne qui t'aide ouvre le menu
   6.7, choix 2 (sur son PC, Windows compris) et tape le code : elle voit ta console en direct, chiffrée de bout en
   bout par le relais de rf-diy.com. Elle ne peut **rien taper** : c'est toi qui tapes ce qu'elle te dit (au téléphone
   par exemple). **Ctrl+]** arrête le partage (ta console continue) ; quitter la console arrête tout ; 2 heures au
   plus. Aussi en ligne de commande : `trx-console --partage` (toi) et `trx-console --voir CODE` (elle). Sa fenêtre
   doit être au moins aussi grande que la tienne (le titre de sa fenêtre le lui dit).
6. **Voir ce que la station dit au poste** (traceur CAT, page web, comptes **administrateurs** seulement, réglage
   `[cattrace]`, en service par défaut) : rubrique « Traceur CAT ». Chaque échange avec le poste (par rigctld) y
   paraît avec le nom et le rôle de la commande, la réponse, la durée, le récepteur (MAIN ou SUB) et son état ; les
   vues « Anomalies et changements » et « Erreurs et lenteurs » trient l'essentiel, sur toute la mémoire de la station, et les lectures
   inchangées sont regroupées ; un clic sur « … anomalies · … erreurs » ouvre ces échanges. Le traceur ne fait que lire : il n'envoie jamais rien au poste. Sur une erreur (ordre refusé, poste
   muet, fréquence incohérente, coupure de sécurité), la station **fige une trace** (30 s avant, 10 s après) : elle
   apparaît dans « Traces figées » (ouvrir, télécharger) et le rapport de dépannage (point 1) joint les 5 plus récentes.
   « Figer maintenant » en fige une à la demande.
   Le bouton **« Façade du poste »** dessine les boutons du poste d'après ces échanges (marche, arrêt, valeur,
   « jamais vu » en pointillés, ◆ = changé sur le poste, colonnes MAIN / COMMUN / SUB pour deux récepteurs) ;
   « Détacher (autre écran) » l'ouvre dans une autre fenêtre (autoriser les fenêtres surgissantes) ; dans une
   trace figée, un curseur de temps la montre à chaque instant. Cliquer un bouton montre son détail, jamais une action.
   **« Couche B (octets, mode diagnostic) »** : choisir une durée (1 à 30 min) puis « Démarrer » montre aussi les
   octets que rigctld échange avec le poste, décodés (vue « Couche B ») ; ≈ = réponse donnée sans interroger le
   poste, ⇄ = Hamlib a changé de VFO pour la commande. Le superviseur relance rigctld pour cela (coupure de 2 à
   3 s, seulement quand le poste est en réception) puis le remet en mode normal à l'échéance ou sur « Arrêter » (cette coupure
   s'affiche « Relance prévue », en gris : ce n'est pas une erreur) ;
   les durées mesurées sont alors un peu plus longues. Il faut Hamlib 5 (sinon la page le signale).
