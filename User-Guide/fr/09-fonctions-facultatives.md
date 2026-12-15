# 9. Fonctions facultatives

Toutes sont **désactivées** au départ. Active-les une fois la station validée (parties 3 à 5) : le menu **5.5**
« Fonctions en service » les met en service ou les arrête d'un numéro (il lance aussi le module de la fonction) ;
une fonction qui demande d'autres réglages est refusée avec le menu où les faire.

| Fonction | À quoi elle sert | Où l'activer |
|---|---|---|
| **Visiteurs** en réception seule | des comptes qui écoutent la station et voient l'écran, sans **aucune** commande (radio-club, démonstration) | menu 4.2, puis le commutateur « Écoute des visiteurs » de la page |
| **Cluster DX** | spots sur le spectre et pastilles sur les boutons de bande | menu 5.1 |
| **FreeDV** RADE V1 (réception) | voix numérique FreeDV décodée par la station | décodeurs à compiler (`sudo bash compiler-freedv.sh` dans le dossier du paquet Debian), puis menu 5.5 (« FreeDV en réception ») ; le locator de l'activité FreeDV : `[freedv] locator` (menu 8.1) |
| **SELCALL** | squelch par appel de groupe en BLU | menu 5.5, puis la rubrique SELCALL de la page |
| **Mesure de TOS** | courbe de TOS de l'antenne sur une bande, en FM, puissance réduite | page web ou application ; la station émet : bandes autorisées seulement |
| **Présence de groupe** | voir quels amis équipés d'openRemoteTRX sont en QSO, et les rejoindre | menu 5.3 |
| **Monitoring entre stations** | être aidé à distance par quelqu'un de confiance, ou aider un autre opérateur : état de la station et codes d'erreur, masqués et chiffrés, sans VPN ni port ouvert ; aucune commande possible vers la station aidée | menu 5.5 (« Monitoring entre stations »), puis menu 6.5 ou rubrique « Monitoring » de la page (partie 8.3) |
| **Breizh Audio Box** | traitement de la voix sur un autre PC du réseau local | menu 5.2 |
| **Diffusion en direct** | faire entendre le son du poste à quelques **auditeurs** sur Internet, sans compte sur la station : ils écoutent sur la page d'un serveur de diffusion (canal privé avec identifiant et mot de passe, ou public) ; indicateur **DIFFUSION** toujours visible dans la page ; ta voix pendant tes émissions n'est diffusée que si tu le demandes ; hors de tes bandes, silence pour les auditeurs (sauf réglage contraire) : leur page en dit la raison (hors bandes, émission sans ta voix, plus de son du poste), comme le menu 5.6 et l'indicateur 🔇 ; si la station a un SDR, choix **Source** : le son du SDR au lieu du poste (SDR qui suit le TRX ou réglage libre) ; le SDR doit être libre (la rubrique dit qui l'utilise) et reste réservé à la diffusion jusqu'à sa fin ; son coupé pendant tes émissions ; alerte sur le téléphone au début et à la fin | menu 5.6 (serveur et secrets donnés par l'administrateur du serveur), menu 5.5 (« Diffusion en direct »), puis menu 5.6 ou rubrique « Diffusion en direct » de la page pour lancer et arrêter |
| **Journal de trafic** (log des QSO) | carnet de trafic tenu par la station : brouillons des QSO probables ouverts d'après tes passages en émission, « Marquer QSO » (aussi dans Android Auto), fiche du QSO dans l'onglet « Log » de l'application avec grand clavier ou dans la rubrique « Journal de trafic » de la page web (deux colonnes, recherche), historique du correspondant et fiche de l'annuaire (HamQTH, QRZ.com) qui pré-remplit nom, QTH et locator ; export ADIF ; visiteurs : aucun accès | menu 5.5 (« Journal de trafic »), menu 5.7 (indicatif et locator de la station, journal CB pour le 11 m, comptes HamQTH et QRZ.com facultatifs, destinations : envoi de chaque QSO validé vers Log4OM, Wavelog ou Cloudlog) |
| **Rediffusion** d'un enregistrement | renvoyer en émission un enregistrement de la réception | accordée à l'assistant ; en général **interdite** au service amateur |
| **Récepteur SDR** (SDRplay) | second waterfall et écoute (AM, FM, BLU, CW) d'un SDR en réception seule, à côté du TRX ; son du SDR coupé pendant toute émission ; balance TRX / SDR et, au casque, une source par oreille ; zoom du waterfall (« Zoom − / + » autour de la fréquence écoutée, ◄ ► pour déplacer la fenêtre), palette de couleurs, largeur (au plus celle choisie au menu 2.4) et antenne A / B depuis la page ; spots du Cluster DX sur le waterfall du SDR (toucher un spot : le SDR l'écoute, le TRX ne bouge pas) ; la station ralentit ou suspend le SDR toute seule si elle est trop chargée ; SDR EN VEILLE quand personne n'affiche sa rubrique ni ne l'écoute depuis 1 minute (moins de charge et de chaleur), réveillé en quelques secondes à l'ouverture de la rubrique (« SDR en veille… réveil en cours ») ; SDR choisi et réglé au menu 2.4 d'openRemoteTRX Console (recherche sur tous les ports USB et hubs) ; « QSY du TRX » vers une fréquence lue sur le SDR ; SDR en marche : sous la fréquence du TRX, ligne violette « SDR » (fréquence, mode, filtre écoutés ; la toucher ouvre la rubrique SDR sur son waterfall), à droite deux bargraphs du son entendu (TRX : toucher = muet dans la page, remis à chaque connexion ; SDR : toucher = écoute lancée ou arrêtée, comme « Écouter »), S-mètres « S-TRX » et « S-SDR » (S-SDR pendant l'écoute du SDR, approché « ≈ » tant qu'il n'est pas calé : SDR sur la fréquence du TRX par « QSY TRX → SDR », un signal stable, puis « Caler le S-SDR sur le TRX » dans la rubrique SDR ; calage gardé dans le navigateur) | installer d'abord l'API SDRplay du fabricant, puis la station ; `trx-sdr --list` donne le numéro de série ; `[sdr]` et « sdr » dans `[modules] run` (menu 8.1) |


> **Étalonnage du SDR** (pour la diffusion avec analyse du signal) : rubrique SDR de la page, « Étalonnage du SDR ». Poste sur charge fictive ; choisis le montage (bascule sur l'entrée B chargée en 50 Ω, dérivation de réception du poste, coupleur), la fréquence de la porteuse et la puissance ; commence par « 0. Bruit » SANS émission ; pour chaque autre mesure (fréquence, niveaux, délais), lance d'abord toi-même une porteuse FM ou AM sans modulation, PUIS clique, garde-la jusqu'à la fin de la mesure et relâche (la station refuse une mesure sans émission et signale les crans sans porteuse) ; fais « Niveaux » avant « Délais » : les crans de « Délais » sont choisis d'après les niveaux mesurés (même entrée, sans saturation) ; « Enregistrer la fiche » puis « Terminer ». Pendant l'étalonnage, le SDR est réservé à ta page (rendu après 10 minutes sans mesure).

> **Récepteur SDR : protège son entrée.** Le SDR ne supporte pas la puissance de ton TRX. Antenne séparée, ou
> commutateur et séquenceur qui mettent l'entrée du SDR à la masse avant toute émission : c'est à toi de le prévoir,
> selon ton matériel. La station ne peut pas le faire à ta place (une émission au micro du poste n'est vue qu'après
> coup). Le SDR se désigne par son **numéro de série** : sur une machine qui en a plusieurs, ne mets jamais celui
> d'un SDR utilisé par une autre application. Branche-le sur son propre port USB, jamais sur le hub du poste.
> La ligne « Ports USB » de la carte ORDINATEUR (tableau de bord, menu 1.3) dit si un bus USB est trop chargé ou si
> le SDR est ralenti ; le détail et la marche à suivre sont dans le diagnostic (menu 6.1). Une prise bleue (USB 3)
> n'accélère pas un SDR USB 2 : il partage les 480 Mbit/s de la partie USB 2 de l'ordinateur.

> **Sécurité.** Retransmettre à des tiers ce que la station reçoit (visiteurs, auditeurs de la diffusion)
> engage ta responsabilité, surtout hors des bandes radioamateur ; par défaut, visiteurs et auditeurs n'entendent
> que du silence hors de tes bandes (deux réglages indépendants).

Selon le poste, deux fonctions de la page peuvent manquer : le **spectre HF du poste** (seulement par le second
port d'un Icom comme l'IC-7300MK2 ; sinon seul le spectre audio s'affiche) et les **préréglages de filtre FIL1/2/3**
(propres aux Icom).
