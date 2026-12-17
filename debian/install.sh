#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
# Installation d'openRemoteTRX sur Debian 12 ou 13 (PC avec ou sans bureau, Raspberry Pi OS 64 bits). Relançable sans danger :
# une nouvelle exécution répare ou met à jour, sans jamais écraser la configuration.
#
#   sudo bash install.sh                  installe ou met à jour (la version d'avant est gardée)
#   sudo bash install.sh --importer F     reprend la station.toml F d'un autre PC (comptes, alertes, bandes)
#   sudo bash install.sh --desinstaller   désinstalle (la configuration est gardée si tu le demandes)
#   sudo bash /opt/trx-remote/previous/install.sh --reactiver   revient à la version précédente, sans réseau
#   bash install.sh --image                fabrication de l'image Raspberry Pi (pi-gen, dans le chroot) : aucune
#                                          question, rien démarré ; premier démarrage et page d'installation activés
#
# Une station.toml posée à côté de ce script est importée automatiquement à la première installation.
set -Eeuo pipefail

APP_DIR=/opt/trx-remote
CONF_DIR=/etc/trx-remote
CONF=$CONF_DIR/station.toml
IMPORT=$CONF_DIR/station.import.toml
STATE_DIR=/var/lib/trx-remote
LOG=/var/log/trx-remote-install.log
SERVICE_USER=trx
UNIT_DIR=/etc/systemd/system
UNITS=(rigctld.service trx-gateway.service trx-supervisor.service trx-dashboard.service trx-update-check.timer trx-stats.timer trx-remote.target)
# Copiées, jamais activées ici (timer ; menu 4.6) ; trx-firstboot et trx-express : par --image seulement (étape 568)
HELPER_UNITS=(trx-update-check.service trx-stats.service trx-console-web@.service trx-firstboot.service trx-express.service)
IMAGE_UNITS=(trx-firstboot.service trx-express.service)
TMPFILES=/etc/tmpfiles.d/trx-remote.conf
MM_RULE=/etc/udev/rules.d/99-trx-remote-modemmanager.rules
WATCHDOG_CONF=/etc/systemd/system.conf.d/trx-remote-watchdog.conf   # watchdog matériel du Raspberry Pi (tenu par systemd)
SLEEP_MARK=$APP_DIR/veille-masquee      # cibles de veille masquées par install.sh (rendues à la désinstallation)
SLEEP_TARGETS=(sleep.target suspend.target hibernate.target hybrid-sleep.target)
SENSOR_MODULES=/etc/modules-load.d/trx-remote-sensors.conf   # capteur de température du processeur (coretemp, k10temp)
BRLTTY_OVERRIDE=/etc/udev/rules.d/85-brltty.rules
BACKPORTS_SOURCES=/etc/apt/sources.list.d/trx-remote-backports.sources   # Hamlib 4.7 sur Debian 13 (étape 93)
DESKTOP_FILE=/usr/share/applications/trx-console.desktop
ICON_FILE=/usr/share/icons/hicolor/scalable/apps/trx-console.svg
GNOME_EXT_DIR=/usr/share/gnome-shell/extensions/trx-distant@rf-diy.com   # indicateur de la barre du haut (lecture seule)
COMMANDS=(trx-console trx-setup trx-monitor trx-hwtest trx-qualif trx-journal-android trx-netreport trx-sdr trx-stats)
APT_PACKAGES=(python3 python3-venv python3-pip python3-dev build-essential pkg-config libffi-dev libssl-dev
              libhamlib-utils alsa-utils libportaudio2 ca-certificates
              iw                 # iw : signal et mise en veille du Wi-Fi dans le rapport de dépannage (étape 361)
              fonts-dejavu-core  # polices de l'image de l'écran d'état USB (étape 427, trxstation/dashboard/render.py)
              ethtool)           # Wake-on-LAN armé sur la carte réseau ? (étape 429, arrêt du PC depuis l'application)
MIN_FREE_MB=2000
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)
TARGET_USER=${SUDO_USER:-}
HAS_DESKTOP=0      # bureau graphique installé (sinon : openRemoteTRX Console par SSH ou sur la console texte)
if compgen -G '/usr/share/xsessions/*.desktop' >/dev/null || compgen -G '/usr/share/wayland-sessions/*.desktop' >/dev/null; then
  HAS_DESKTOP=1
fi
STEP="préparation"

if [[ ! -f $HERE/releases.sh ]]; then
  printf 'Fichier manquant : releases.sh. Décompresse tout le zip et lance install.sh depuis son dossier.\n'
  exit 1
fi
# shellcheck source=releases.sh
. "$HERE/releases.sh"          # RELEASES, CURRENT_LINK, PREVIOUS_LINK, VENV, activate_release...

# ------------------------------------------------------------------ affichage

if [[ -t 1 ]]; then
  GREEN=$'\e[32m'; ORANGE=$'\e[33m'; RED=$'\e[31m'; BOLD=$'\e[1m'; RESET=$'\e[0m'
else
  GREEN=""; ORANGE=""; RED=""; BOLD=""; RESET=""
fi
step()  { STEP=$1; printf '\n%s== %s ==%s\n' "$BOLD" "$1" "$RESET"; screen_notice update "$1"; }
# Écran d'état USB (étape 431) : étape en cours, fin, abandon, lus par trx-dashboard (trxstation/screen_notice.py)
screen_notice() {
  [[ -d ${STATE_DIR:-} ]] || return 0
  local text=${2//\"/\'} tmp="$STATE_DIR/screen-notice.json.tmp"
  printf '{"kind":"%s","text":"%s","version":"%s","at":%s}\n' "$1" "${text//\\/}" "${TRX_VERSION:-}" "$(date +%s)" \
    >"$tmp" 2>/dev/null && chmod 0644 "$tmp" && mv -f "$tmp" "$STATE_DIR/screen-notice.json" 2>/dev/null || true
}
ok()    { printf '  %s[OK]%s %s\n' "$GREEN" "$RESET" "$1"; }
warn()  { printf '  %s[ATTENTION]%s %s\n' "$ORANGE" "$RESET" "$1"; }
fail()  { printf '  %s[ERREUR]%s %s\n' "$RED" "$RESET" "$1"; printf '\nInstallation arrêtée. Compte-rendu : %s\n' "$LOG"; exit 1; }
on_error() { printf '  %s[ERREUR]%s étape « %s » interrompue (ligne %s). Compte-rendu : %s\n' "$RED" "$RESET" "$STEP" "$1" "$LOG"; }
trap 'on_error $LINENO' ERR

ask_yes() {   # ask_yes "Question" défaut(o/n) : lit au clavier même si la sortie est enregistrée
  local answer="" default=$2
  printf '  %s (%s) : ' "$1" "$([[ $default == o ]] && echo O/n || echo o/N)"
  { read -r answer </dev/tty; } 2>/dev/null || true
  printf '%s\n' "${answer:-$default}"
  answer=${answer:-$default}
  [[ ${answer,,} == o || ${answer,,} == oui || ${answer,,} == y ]]
}

usage() { sed -n '2,10p' "$0" | sed 's/^# \{0,1\}//'; }

# ------------------------------------------------------------------ options

MODE=install
IMPORT_SOURCE=""
IMAGE=0             # 1 : fabrication de l'image Raspberry Pi (chroot de pi-gen, lot E5a, étape 568)
while [[ $# -gt 0 ]]; do
  case $1 in
    --desinstaller|--uninstall) MODE=uninstall ;;
    --reactiver) MODE=reactivate ;;
    --importer) IMPORT_SOURCE=${2:-}; shift ;;
    --image) IMAGE=1 ;;
    -h|--aide|--help) usage; exit 0 ;;
    *) printf 'Option inconnue : %s\n' "$1"; usage; exit 2 ;;
  esac
  shift
done

if [[ $EUID -ne 0 ]]; then
  printf 'Cette installation a besoin des droits administrateur. Tape :\n\n    sudo bash install.sh\n\n'
  exit 1
fi
touch "$LOG" && chmod 0644 "$LOG"
exec > >(tee -a "$LOG") 2>&1
printf '\n===== %s : %s =====\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$MODE"

TRX_VERSION=$(sed -n 's/^version *= *"\(.*\)"/\1/p' "$HERE/app/pyproject.toml" 2>/dev/null | head -n1)
TRX_VERSION=${TRX_VERSION:-inconnue}

stop_station() {
  if systemctl list-unit-files trx-remote.target >/dev/null 2>&1 && systemctl is-active --quiet trx-remote.target; then
    systemctl stop trx-remote.target && ok "station arrêtée"
    return 0
  fi
  return 1
}

config_loads() {   # config_loads [FICHIER] : vrai si la version active accepte cette configuration
  "$VENV/bin/python" -c 'import sys; from trxstation import config; config.load(sys.argv[1])' "${1:-$CONF}" 2>/dev/null
}

# ------------------------------------------------------------------ sortie en cours de route

WAS_RUNNING=0
BUILDING=0          # 1 : releases/$TRX_VERSION est neuve et pas encore active (à retirer si on s'arrête)
FINISHED=0
on_exit() {
  [[ $FINISHED -eq 1 || $MODE == uninstall ]] && return 0
  screen_notice update_failed "${STEP:-}"
  if [[ $BUILDING -eq 1 && $(release_of "$CURRENT_LINK") != "$TRX_VERSION" ]]; then
    rm -rf "${RELEASES:?}/$TRX_VERSION"
    printf '  Version %s incomplète retirée : la version active reste inchangée.\n' "$TRX_VERSION"
  fi
  if [[ $WAS_RUNNING -eq 1 && -x $VENV/bin/python ]] && config_loads; then
    systemctl start trx-remote.target && printf '  Station relancée sur la version active.\n' || true
  fi
}
trap on_exit EXIT

# ------------------------------------------------------------------ services et lanceur (installation et retour arrière)

install_services() {   # units de la version active (dossier systeme/ donné), activées au démarrage
  local src=$1 unit
  install -D -m 0644 "$src/trx-remote-tmpfiles.conf" "$TMPFILES"
  systemd-tmpfiles --create "$TMPFILES"
  for unit in "${UNITS[@]}" "${HELPER_UNITS[@]}"; do install -D -m 0644 "$src/$unit" "$UNIT_DIR/$unit"; done
  systemctl daemon-reload
  systemctl enable "${UNITS[@]}" >/dev/null 2>&1
  hardware_watchdog
  disable_sleep
  ok "services enregistrés, démarrage automatique avec le PC (recherche de mise à jour : au démarrage puis toutes les 24 h)"
}

# Watchdog MATÉRIEL (Raspberry Pi seulement, décision de l'utilisateur du 2026-11-09) : systemd l'entretient ; si le
# système se fige (noyau, systemd), la puce redémarre le Pi, qui repart en réception. Jamais tenu par le superviseur :
# sa moindre panne ferait redémarrer le Pi, alors que systemd sait déjà le relancer (WatchdogSec de son unité).
hardware_watchdog() {
  local model
  model=$( { tr -d '\0' </proc/device-tree/model; } 2>/dev/null || true)
  # Image Raspberry Pi : fabriquée dans un chroot (sur un PC), pas de /dev/watchdog ni de modèle à lire ici
  if [[ $IMAGE -eq 0 ]] && [[ $model != "Raspberry Pi"* || ! -e /dev/watchdog ]]; then
    return 0
  fi
  install -d -m 0755 "$(dirname "$WATCHDOG_CONF")"
  printf '%s\n' "# openRemoteTRX (install.sh) : watchdog matériel du Raspberry Pi tenu par systemd (plafond de la puce : 15 s)." \
    "[Manager]" "RuntimeWatchdogSec=15" "RebootWatchdogSec=10min" >"$WATCHDOG_CONF"
  chmod 0644 "$WATCHDOG_CONF"
  [[ $IMAGE -eq 1 ]] || systemctl daemon-reexec
  ok "watchdog matériel du Raspberry Pi actif (redémarrage si le système se fige plus de 15 s)"
}

# Veille de l'ordinateur coupée (étape 422, décision de l'utilisateur du 2026-11-30) : une station en veille ne répond
# plus et ne se réveille pas seule ; l'écran de connexion de GNOME se met en veille après 15 min quand aucune session de
# bureau n'est ouverte (minix-bzh, après un arrêt par le menu 1.5). Seules les cibles pas encore masquées le sont, et
# notées dans $SLEEP_MARK : la désinstallation ne rend que celles-là (un masquage fait par l'utilisateur reste).
disable_sleep() {
  local target todo=()
  command -v systemctl >/dev/null || return 0
  for target in "${SLEEP_TARGETS[@]}"; do
    [[ $(systemctl is-enabled "$target" 2>/dev/null) == masked ]] || todo+=("$target")
  done
  [[ ${#todo[@]} -eq 0 ]] && return 0
  if systemctl mask "${todo[@]}" >/dev/null 2>&1; then
    install -d -m 0755 "$APP_DIR"
    printf '%s\n' "${todo[@]}" >>"$SLEEP_MARK"
    ok "mise en veille de l'ordinateur désactivée (en veille, la station ne répond plus) ; rendue à la désinstallation"
  else
    warn "mise en veille de l'ordinateur pas désactivée : sudo systemctl mask ${todo[*]}"
  fi
}

start_if_configured() {
  if [[ -f $CONF ]] && config_loads; then
    if systemctl restart trx-remote.target; then
      ok "station démarrée"
    else
      warn "la station n'a pas démarré : openRemoteTRX Console, menus « Diagnostic » et « Journal »"
    fi
    restart_network_console
    start_dashboard
  elif [[ -f $CONF ]]; then
    warn "configuration incomplète : la station démarrera après l'assistant d'openRemoteTRX Console"
  else
    ok "la station démarrera après l'assistant d'openRemoteTRX Console"
  fi
}

install_launcher() {
  local src=$1 cmd
  for cmd in "${COMMANDS[@]}"; do ln -sf "$VENV/bin/$cmd" "/usr/local/bin/$cmd"; done
  install -D -m 0644 "$src/trx-console.desktop" "$DESKTOP_FILE"
  install -D -m 0644 "$src/trx-console.svg" "$ICON_FILE"
  if [[ -d $src/gnome-extension ]]; then        # absent des versions d'avant 0.49.0 (retour arrière) : on laisse en place
    rm -rf "$GNOME_EXT_DIR"
    install -d -m 0755 "$GNOME_EXT_DIR"
    install -m 0644 "$src"/gnome-extension/* "$GNOME_EXT_DIR"/
  fi
  command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
  command -v gtk-update-icon-cache >/dev/null && gtk-update-icon-cache -q /usr/share/icons/hicolor || true
}

backup_config_for() {  # copie de station.toml prise avant de passer à la version $1 (retour arrière)
  [[ -f $CONF ]] || return 0
  cp -p "$CONF" "$CONF_DIR/station.toml.avant-$1"
  chown root:"$SERVICE_USER" "$CONF_DIR/station.toml.avant-$1" && chmod 0640 "$CONF_DIR/station.toml.avant-$1"
  local f keep_cur keep_prev
  keep_cur=$(release_of "$CURRENT_LINK"); keep_prev=$(release_of "$PREVIOUS_LINK")
  for f in "$CONF_DIR"/station.toml.avant-*; do
    [[ -f $f ]] || continue
    case ${f##*.avant-} in "$1"|"$keep_cur"|"$keep_prev") ;; *) rm -f "$f" ;; esac
  done
}

# openRemoteTRX Console sur le réseau (menu 4.6) : relancée sur la nouvelle version 30 s APRÈS l'installation, jamais tout de
# suite : cette installation peut tourner dans le terminal de cette console même (menu 7.1 ou 7.3 depuis le navigateur).
restart_network_console() {
  local link
  for link in "$UNIT_DIR"/multi-user.target.wants/trx-console-web@*.service; do
    [[ -L $link ]] || continue
    systemd-run --quiet --on-active=30 systemctl try-restart "$(basename "$link")" >/dev/null 2>&1 || true
    ok "openRemoteTRX Console sur le réseau : relancée dans 30 s sur cette version (reconnexion dans le navigateur)"
  done
}

# Tableau de bord des signes vitaux (étape 385) : service à part de trx-remote.target (l'écran reste allumé quand la
# passerelle tombe). L'installation séparée d'essai (openDashBoardDisplay, service --user du compte du bureau, même
# port 8450) est arrêtée d'abord : trx-dashboard la remplace.
start_dashboard() {
  local user_unit
  if [[ -n $TARGET_USER ]]; then
    user_unit="$(getent passwd "$TARGET_USER" | cut -d: -f6)/.config/systemd/user/opendashboard.service"
    if [[ -f $user_unit ]]; then
      systemctl --user -M "$TARGET_USER@" disable --now opendashboard.service >/dev/null 2>&1 || true
      ok "ancien tableau de bord séparé (openDashBoardDisplay) arrêté : remplacé par trx-dashboard"
    fi
  fi
  if systemctl restart trx-dashboard.service; then
    ok "tableau de bord des signes vitaux : http://127.0.0.1:8450/ (adresse réseau : en-tête d'openRemoteTRX Console)"
  else
    warn "tableau de bord des signes vitaux pas démarré : journalctl -u trx-dashboard"
  fi
}

# ------------------------------------------------------------------ désinstallation

uninstall() {
  step "Désinstallation d'openRemoteTRX"
  stop_station || true
  for unit in "${UNITS[@]}"; do
    systemctl disable "$unit" >/dev/null 2>&1 || true
    rm -f "$UNIT_DIR/$unit"
  done
  for link in "$UNIT_DIR"/multi-user.target.wants/trx-console-web@*.service; do
    [[ -L $link ]] && systemctl disable --now "$(basename "$link")" >/dev/null 2>&1 || true
  done
  systemctl disable "${IMAGE_UNITS[@]}" >/dev/null 2>&1 || true
  for unit in "${HELPER_UNITS[@]}"; do rm -f "$UNIT_DIR/$unit"; done
  systemctl daemon-reload
  ok "services supprimés"
  for cmd in "${COMMANDS[@]}"; do rm -f "/usr/local/bin/$cmd"; done
  rm -f "$DESKTOP_FILE" "$ICON_FILE" "$TMPFILES" "$MM_RULE" "$SENSOR_MODULES" "$BACKPORTS_SOURCES"
  if [[ -f $WATCHDOG_CONF ]]; then rm -f "$WATCHDOG_CONF"; systemctl daemon-reexec; ok "watchdog matériel rendu au système"; fi
  rm -rf "$GNOME_EXT_DIR"
  if [[ -f $SLEEP_MARK ]]; then
    mapfile -t masked <"$SLEEP_MARK"
    systemctl unmask "${masked[@]}" >/dev/null 2>&1 || true
    rm -f "$SLEEP_MARK"
    ok "mise en veille de l'ordinateur rendue au système"
  fi
  # Décodeurs FreeDV de compiler-freedv.sh (propres à la station, contrairement à Hamlib) : liens et dossier
  for fdv in freedv-ka9q radae_rx; do
    [[ -L /usr/local/bin/$fdv && $(readlink "/usr/local/bin/$fdv") == /usr/local/lib/trx-freedv/* ]] && rm -f "/usr/local/bin/$fdv"
  done
  rm -rf /usr/local/lib/trx-freedv
  # Décodeur FT8 de compiler-ft8lib.sh (lot W1a) : liens et dossier
  for ft8 in trx-ft8-decode trx-ft8-gen; do
    [[ -L /usr/local/bin/$ft8 && $(readlink "/usr/local/bin/$ft8") == /usr/local/lib/trx-ft8/* ]] && rm -f "/usr/local/bin/$ft8"
  done
  rm -rf /usr/local/lib/trx-ft8
  if [[ -f $BRLTTY_OVERRIDE ]] && grep -q 'trx-remote' "$BRLTTY_OVERRIDE"; then rm -f "$BRLTTY_OVERRIDE"; fi
  command -v udevadm >/dev/null && udevadm control --reload || true
  command -v update-desktop-database >/dev/null && update-desktop-database -q /usr/share/applications || true
  rm -rf "$APP_DIR"
  ok "logiciel (toutes les versions), icône et règles USB supprimés"
  if ask_yes "Effacer aussi la configuration (comptes, réglages du poste) et l'état de la station" n; then
    rm -rf "$CONF_DIR" "$STATE_DIR" /run/trx-remote
    rm -f /etc/systemd/system/sdrplay.service.d/openremotetrx-arret.conf
    rmdir /etc/systemd/system/sdrplay.service.d 2>/dev/null || true
    userdel "$SERVICE_USER" >/dev/null 2>&1 || true
    groupdel "$SERVICE_USER" >/dev/null 2>&1 || true
    ok "configuration et compte $SERVICE_USER effacés"
  else
    ok "configuration gardée dans $CONF_DIR (réutilisée par une prochaine installation)"
  fi
  printf '\nLes composants Debian (Hamlib, outils audio, Python) sont laissés en place.\n%sDésinstallation terminée.%s\n' "$BOLD" "$RESET"
}

if [[ $MODE == uninstall ]]; then uninstall; exit 0; fi

# ------------------------------------------------------------------ retour à une version déjà installée (sans réseau)

reactivate() {
  step "Retour à la version $TRX_VERSION"
  valid_version "$TRX_VERSION" || fail "version illisible dans $HERE/app/pyproject.toml"
  [[ $HERE == "$RELEASES/$TRX_VERSION" ]] \
    || fail "--reactiver se lance depuis $RELEASES/<version>/install.sh (version déjà installée)"
  local left
  left=$(release_of "$CURRENT_LINK")
  [[ $left != "$TRX_VERSION" ]] || fail "la version $TRX_VERSION est déjà la version active"
  "$HERE/venv/bin/python" -c 'import trxstation, aiohttp, aiortc, sounddevice, cryptography' 2>/dev/null \
    || fail "environnement Python de la version $TRX_VERSION abîmé : réinstalle-la depuis son zip"
  stop_station && WAS_RUNNING=1 || true
  activate_release "$TRX_VERSION" || fail "activation de la version $TRX_VERSION impossible"
  ok "version $TRX_VERSION active (version $left gardée comme précédente)"
  if [[ -f $CONF ]] && ! config_loads; then
    local backup=$CONF_DIR/station.toml.avant-$left
    if [[ -f $backup ]] && config_loads "$backup"; then
      cp -p "$CONF" "$CONF_DIR/station.toml.version-$left"
      cp -p "$backup" "$CONF"
      chown root:"$SERVICE_USER" "$CONF" "$CONF_DIR/station.toml.version-$left"
      chmod 0640 "$CONF" "$CONF_DIR/station.toml.version-$left"
      warn "configuration refusée par la version $TRX_VERSION : celle d'avant la mise à jour est remise (l'autre est gardée dans station.toml.version-$left)"
    else
      warn "configuration refusée par la version $TRX_VERSION : openRemoteTRX Console, menu « Assistant de configuration »"
    fi
  fi
  install_services "$HERE/systeme"
  install_launcher "$HERE/systeme"
  FINISHED=1
  start_if_configured
  printf '\n%s%sRetour terminé%s (openRemoteTRX %s).\n' "$GREEN" "$BOLD" "$RESET" "$TRX_VERSION"
}

if [[ $MODE == reactivate ]]; then reactivate; exit 0; fi

# ------------------------------------------------------------------ 1. vérifications

step "1/8 Vérifications"
for f in app/pyproject.toml app/trxstation/__init__.py systeme/trx-remote.target; do
  [[ -f $HERE/$f ]] || fail "fichier manquant : $f. Décompresse tout le zip et lance install.sh depuis son dossier."
done
valid_version "$TRX_VERSION" || fail "version illisible dans app/pyproject.toml : $TRX_VERSION"
ok "openRemoteTRX version $TRX_VERSION"
# shellcheck disable=SC1091
. /etc/os-release
if [[ " ${ID:-} ${ID_LIKE:-} " != *" debian "* ]]; then
  fail "système non pris en charge : ${PRETTY_NAME:-inconnu}. Debian 12 ou 13 est nécessaire."
fi
if [[ -n ${VERSION_ID:-} && ${VERSION_ID%%.*} =~ ^[0-9]+$ && ${VERSION_ID%%.*} -lt 12 && $ID == debian ]]; then
  fail "${PRETTY_NAME} est trop ancien : Debian 12 ou plus récent est nécessaire."
fi
ok "${PRETTY_NAME:-Debian}"
PI_MODEL=$(tr -d '\0' </proc/device-tree/model 2>/dev/null || true)
if [[ $PI_MODEL == "Raspberry Pi"* ]]; then
  ok "$PI_MODEL"
  case $PI_MODEL in
    "Raspberry Pi 4"*|"Raspberry Pi 5"*|"Raspberry Pi 400"*) ;;
    *) warn "modèle jamais essayé, sans doute trop lent pour l'audio WebRTC : Raspberry Pi 4 (2 Go) au minimum" ;;
  esac
  MEM_MB=$(awk '/^MemTotal:/ {print int($2 / 1024)}' /proc/meminfo)
  [[ ${MEM_MB:-0} -ge 1800 ]] || warn "mémoire : ${MEM_MB:-?} Mo ; 2 Go au minimum sont conseillés"
  THROTTLED=$(vcgencmd get_throttled 2>/dev/null | sed -n 's/^throttled=//p' || true)
  if [[ $THROTTLED == 0x* ]] && (( THROTTLED & 0x10001 )); then
    warn "alimentation trop faible détectée (vcgencmd get_throttled = $THROTTLED) : bloc officiel 5,1 V 3 A conseillé"
  fi
fi
ARCH=$(dpkg --print-architecture)
case $ARCH in
  amd64|arm64) ok "architecture $ARCH" ;;
  *) warn "architecture $ARCH : certains modules seront compilés, l'installation sera beaucoup plus longue" ;;
esac
FREE_MB=$(df --output=avail -BM / | tail -n1 | tr -dc '0-9')
[[ ${FREE_MB:-0} -ge $MIN_FREE_MB ]] || fail "espace disque insuffisant : ${FREE_MB:-0} Mo libres, $MIN_FREE_MB Mo nécessaires."
ok "espace disque : ${FREE_MB} Mo libres"
for host in deb.debian.org pypi.org files.pythonhosted.org; do
  getent hosts "$host" >/dev/null || fail "pas d'accès à $host : vérifie la connexion Internet."
done
ok "connexion Internet"
if [[ $IMAGE -eq 1 ]]; then   # image : SUDO_USER est celui du PC de fabrication ; trx-firstboot règle le compte d'Imager
  TARGET_USER=""
  ok "image Raspberry Pi : droits du compte de l'opérateur donnés au premier démarrage"
elif [[ -z $TARGET_USER || $TARGET_USER == root ]]; then
  warn "lancé sans sudo depuis un compte utilisateur : aucun compte n'aura accès aux ports série pour les tests"
  TARGET_USER=""
else
  ok "compte utilisateur : $TARGET_USER"
fi
CURRENT_VERSION=$(release_of "$CURRENT_LINK")
if [[ -n $CURRENT_VERSION && $CURRENT_VERSION != "$TRX_VERSION" ]]; then
  ok "mise à jour : $CURRENT_VERSION -> $TRX_VERSION (la version $CURRENT_VERSION est gardée pour un retour arrière)"
elif legacy_layout; then
  ok "mise à jour d'une installation d'avant la 0.23.0 (pas de retour arrière possible vers elle)"
fi
stop_station && WAS_RUNNING=1 || true

# ------------------------------------------------------------------ 2. paquets Debian

step "2/8 Composants Debian (Hamlib, audio, Python)"
export DEBIAN_FRONTEND=noninteractive
apt-get update -q || fail "mise à jour de la liste des paquets impossible (apt-get update)."
apt-get install -y -q --no-install-recommends "${APT_PACKAGES[@]}" || fail "installation des paquets Debian impossible."
ok "paquets installés"
# Pictogrammes d'openRemoteTRX Console (écran plein) dans un terminal du BUREAU : police d'emoji en couleur, absente de Raspberry
# Pi OS (étape 302). Sans bureau, rien : la police est celle du terminal qui affiche (SSH) ; console texte = sans pictogramme.
if [[ $HAS_DESKTOP -eq 1 ]]; then
  if apt-get install -y -q --no-install-recommends fonts-noto-color-emoji >>"$LOG" 2>&1; then
    ok "police des pictogrammes d'openRemoteTRX Console installée (fonts-noto-color-emoji)"
  else
    warn "police des pictogrammes absente (fonts-noto-color-emoji) : openRemoteTRX Console sans pictogramme (TRX_CONSOLE_SANS_ICONES=1)"
  fi
fi
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' \
  || fail "Python 3.11 ou plus récent est nécessaire (Debian 12 et plus)."
hamlib_too_old() {   # vrai si le rigctld du PATH est antérieur à Hamlib 4.7 (IC-7300MK2 et postes récents absents)
  local v
  v=$(rigctld --version 2>/dev/null | grep -oE '[0-9]+\.[0-9]+' | head -n1 || true)
  [[ $v =~ ^([0-9]+)\.([0-9]+)$ ]] && (( BASH_REMATCH[1] < 4 || (BASH_REMATCH[1] == 4 && BASH_REMATCH[2] < 7) ))
}
# Debian 13 (et Raspberry Pi OS 13) : Hamlib 4.6 ; la 4.7 vient des backports OFFICIELS de Debian. Les backports
# ne remplacent rien d'autre : apt ne les prend que pour les paquets demandés avec -t.
if [[ ${VERSION_CODENAME:-} == trixie ]] && hamlib_too_old; then
  if ! grep -rqs 'trixie-backports' /etc/apt/sources.list /etc/apt/sources.list.d/; then
    KEYRING=""
    for k in /usr/share/keyrings/debian-archive-keyring.pgp /usr/share/keyrings/debian-archive-keyring.gpg; do
      [[ -f $k ]] && KEYRING=$k && break
    done
    { printf '# trx-remote : Hamlib récent (backports officiels de Debian)\nTypes: deb\nURIs: http://deb.debian.org/debian\n'
      printf 'Suites: trixie-backports\nComponents: main\n'
      [[ -n $KEYRING ]] && printf 'Signed-By: %s\n' "$KEYRING"
    } >"$BACKPORTS_SOURCES"
    apt-get update -q || fail "lecture des backports de Debian impossible (apt-get update)."
  fi
  apt-get install -y -q --no-install-recommends -t trixie-backports libhamlib-utils \
    && ok "Hamlib mis à jour depuis trixie-backports" || warn "Hamlib des backports non installé"
fi
ok "$(python3 --version) ; $(rigctld --version 2>/dev/null | head -n1 || echo 'rigctld présent')"
if hamlib_too_old; then
  warn "ce Hamlib ne connaît pas les postes récents (IC-7300MK2…). Si le tien manque dans « rigctl -l » : sudo bash compiler-hamlib.sh"
fi

# ------------------------------------------------------------------ 3. comptes

step "3/8 Comptes et droits"
if ! getent passwd "$SERVICE_USER" >/dev/null; then
  useradd --system --user-group --home-dir "$STATE_DIR" --no-create-home --shell /usr/sbin/nologin \
          --comment "Station openRemoteTRX" "$SERVICE_USER"
  ok "compte système $SERVICE_USER créé"
else
  ok "compte système $SERVICE_USER déjà présent"
fi
usermod -aG dialout,audio,plugdev "$SERVICE_USER"
ok "$SERVICE_USER : accès aux ports série, au son et aux clés RTL-SDR (plugdev)"
NEW_GROUPS=0          # droits AJOUTÉS au compte de l'opérateur : seuls eux demandent de se reconnecter (étape 424)
if [[ -n $TARGET_USER ]]; then
  groups_to_add=dialout,audio,$SERVICE_USER
  getent group systemd-journal >/dev/null && groups_to_add+=,systemd-journal
  current_groups=" $(id -nG "$TARGET_USER" 2>/dev/null) "
  for group in ${groups_to_add//,/ }; do [[ $current_groups == *" $group "* ]] || NEW_GROUPS=1; done
  usermod -aG "$groups_to_add" "$TARGET_USER"
  if [[ $NEW_GROUPS -eq 1 ]]; then
    ok "$TARGET_USER : ports série, son, configuration et journaux (actif après déconnexion et reconnexion)"
  else
    ok "$TARGET_USER : ports série, son, configuration et journaux (droits déjà en place)"
  fi
fi

# ------------------------------------------------------------------ 4. logiciel

step "4/8 Logiciel openRemoteTRX (environnement Python isolé)"
RELEASE=$RELEASES/$TRX_VERSION
install -d -m 0755 "$APP_DIR" "$RELEASES"
if [[ $HERE != "$RELEASE" ]]; then
  [[ $(release_of "$PREVIOUS_LINK") == "$TRX_VERSION" ]] && rm -f "$PREVIOUS_LINK"
  if [[ $TRX_VERSION != "$CURRENT_VERSION" ]]; then
    rm -rf "$RELEASE"
    BUILDING=1
  fi
  install -d -m 0755 "$RELEASE"
  rm -rf "$RELEASE/app" "$RELEASE/systeme"
  cp -r "$HERE/app" "$HERE/systeme" "$RELEASE/"
  install -m 0755 "$HERE/install.sh" "$RELEASE/install.sh"
  install -m 0644 "$HERE/releases.sh" "$RELEASE/releases.sh"
  install -m 0644 "$HERE/LISEZMOI.txt" "$RELEASE/LISEZMOI.txt"
fi
find "$RELEASE" -name '__pycache__' -prune -exec rm -rf {} +
REL_VENV=$RELEASE/venv
SYS_PY=$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')
VENV_PY=$("$REL_VENV/bin/python" -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)
if [[ $VENV_PY != "$SYS_PY" ]]; then
  python3 -m venv --clear "$REL_VENV"
  ok "environnement Python $SYS_PY créé dans $REL_VENV"
else
  ok "environnement Python $SYS_PY réutilisé"
fi
printf '  Téléchargement et installation des modules Python (de 2 à 10 minutes)...\n'
# Modules vérifiés par EMPREINTE (app/requirements.lock, fabriqué par scripts/build_lock.py et couvert par la signature
# du paquet) : un module différent de celui qui a été figé fait échouer l'installation. Puis l'application seule.
LOCK_FILE=$RELEASE/app/requirements.lock
[[ -f $LOCK_FILE ]] || fail "paquet sans empreintes des modules Python (app/requirements.lock) : refusé, demande un paquet récent."
# Échec : EMPREINTE DIFFÉRENTE (ORT-9311, critique : paquet altéré ou miroir compromis, ne jamais contourner) ou autre
# cause (ORT-9308 : Internet, proxy, module introuvable) ; pip écrit son compte-rendu complet dans PIP_LOG.
PIP_LOG=$(mktemp)
if ! "$REL_VENV/bin/python" -m pip install --quiet --disable-pip-version-check --log "$PIP_LOG" --require-hashes -r "$LOCK_FILE"; then
  cat "$PIP_LOG" >>"$LOG" 2>/dev/null || true
  if grep -q "DO NOT MATCH THE HASHES" "$PIP_LOG"; then
    rm -f "$PIP_LOG"
    fail "ORT-9311 EMPREINTE DIFFÉRENTE d'un module Python : installation arrêtée (fichier altéré, miroir ou proxy qui modifie les téléchargements). Ne pas contourner. https://bob56fr.github.io/openRemoteTRX/erreurs/ORT-9311/"
  fi
  rm -f "$PIP_LOG"
  fail "ORT-9308 installation des modules Python impossible : Internet, proxy ou module introuvable (détails dans $LOG). https://bob56fr.github.io/openRemoteTRX/erreurs/ORT-9308/"
fi
rm -f "$PIP_LOG"
"$REL_VENV/bin/python" -m pip install --quiet --disable-pip-version-check --no-deps --no-build-isolation "$RELEASE/app" \
  || fail "installation d'openRemoteTRX impossible (détails dans $LOG)."
"$REL_VENV/bin/python" -c 'import trxstation, aiohttp, aiortc, sounddevice, cryptography, serial' \
  || fail "modules Python incomplets après installation."
ok "modules Python installés (aiortc, aiohttp, sounddevice, textual, cryptography, pyserial)"
# Module SDR (docs/sdr-cahier-des-charges.md) : sdr-core compilé avec les pilotes disponibles : SDRplay si l'API du
# fabricant (propriétaire, installée à la main par l'utilisateur) est présente, clés RTL-SDR par librtlsdr de Debian
# (étape 197 ; GPL, sans exception de liaison) ; liquid-dsp vient de Debian. Échec : avertissement, la station marche
# sans SDR. Le pilote TV du noyau prendrait les clés RTL-SDR au branchement : il est écarté (liste noire).
SDR_SRC=$RELEASE/app/trxstation/sdr/core/sdr_core.c
if [[ -f $SDR_SRC ]]; then
  apt-get install -y -q --no-install-recommends libliquid-dev librtlsdr-dev rtl-sdr >>"$LOG" 2>&1 \
    || warn "paquets du module SDR (liquid-dsp, librtlsdr) non installés (détails dans $LOG)"
  printf '%s\n' "# openRemoteTRX : clés RTL-SDR réservées à la station (module SDR), pas au pilote TV du noyau" \
    "blacklist dvb_usb_rtl28xxu" "blacklist rtl2832_sdr" "blacklist rtl2832" "blacklist rtl2830" \
    > /etc/modprobe.d/trx-remote-rtlsdr.conf
  for m in rtl2832_sdr dvb_usb_rtl28xxu rtl2832; do modprobe -r "$m" >>"$LOG" 2>&1 || true; done   # clé déjà branchée : libérée
  # le module tourne sous le compte de service (jamais la session de bureau) : clés RTL-SDR ouvertes au groupe plugdev
  # (la règle du paquet Debian ne donne l'accès qu'à la personne connectée au bureau ; étape 198)
  printf '%s\n' "# openRemoteTRX : clés RTL-SDR (puce RTL2832U) lisibles par le compte de la station (groupe plugdev)" \
    'SUBSYSTEM=="usb", ATTRS{idVendor}=="0bda", ATTRS{idProduct}=="2838|2832", GROUP="plugdev", MODE="0660"' \
    > /etc/udev/rules.d/60-trx-remote-rtlsdr.rules
  udevadm control --reload-rules >>"$LOG" 2>&1 || true
  udevadm trigger --subsystem-match=usb --attr-match=idVendor=0bda >>"$LOG" 2>&1 || true
  SDR_FLAGS=() SDR_LIBS=() SDR_DRIVERS_FOUND=()
  if [[ -f /usr/local/include/sdrplay_api.h || -f /usr/include/sdrplay_api.h ]]; then
    SDR_LIBS+=(-lsdrplay_api); SDR_DRIVERS_FOUND+=(SDRplay)
  else
    SDR_FLAGS+=(-DSDR_NO_SDRPLAY)
  fi
  if [[ -f /usr/include/rtl-sdr.h ]]; then
    SDR_FLAGS+=(-DSDR_RTLSDR); SDR_LIBS+=(-lrtlsdr); SDR_DRIVERS_FOUND+=(RTL-SDR)
  fi
  if (( ${#SDR_DRIVERS_FOUND[@]} )); then
    if gcc -O2 "${SDR_FLAGS[@]}" -o "$REL_VENV/bin/sdr-core" "$SDR_SRC" -I/usr/local/include -L/usr/local/lib \
         -lliquid "${SDR_LIBS[@]}" -lm -lpthread -Wl,-rpath,/usr/local/lib >>"$LOG" 2>&1; then
      ok "sdr-core compilé (pilotes : ${SDR_DRIVERS_FOUND[*]}) ; openRemoteTRX Console menu 2.4 ou « trx-sdr --list » pour choisir le SDR"
    else
      warn "sdr-core non compilé (détails dans $LOG) : le module SDR restera indisponible."
    fi
  fi
fi
if [[ -n $CURRENT_VERSION && $CURRENT_VERSION != "$TRX_VERSION" ]]; then backup_config_for "$TRX_VERSION"; fi
activate_release "$TRX_VERSION" || fail "activation de la version $TRX_VERSION impossible."
BUILDING=0
PREVIOUS_VERSION=$(release_of "$PREVIOUS_LINK")
ok "version $TRX_VERSION active${PREVIOUS_VERSION:+ (version précédente gardée : $PREVIOUS_VERSION)}"
for cmd in "${COMMANDS[@]}"; do ln -sf "$VENV/bin/$cmd" "/usr/local/bin/$cmd"; done
ok "commandes disponibles : ${COMMANDS[*]}"

# ------------------------------------------------------------------ 5. configuration

step "5/8 Configuration"
install -d -m 0755 -o root -g "$SERVICE_USER" "$CONF_DIR"
install -d -m 0750 -o root -g "$SERVICE_USER" "$CONF_DIR/tls"
for f in "$CONF" "$CONF.bak" "$IMPORT"; do
  [[ -f $f ]] && chown root:"$SERVICE_USER" "$f" && chmod 0640 "$f"
done
find "$CONF_DIR/tls" -type f -exec chown root:"$SERVICE_USER" {} + -exec chmod 0640 {} +
# clé de l'AUTORITÉ de la station (étape 195) : administrateur seul, jamais lue par la passerelle
if [ -f "$CONF_DIR/tls/station-ca-key.pem" ]; then chown root:root "$CONF_DIR/tls/station-ca-key.pem"; chmod 0600 "$CONF_DIR/tls/station-ca-key.pem"; fi
if [[ -z $IMPORT_SOURCE && -f $HERE/station.toml ]]; then IMPORT_SOURCE=$HERE/station.toml; fi
if [[ -f $CONF ]]; then
  ok "configuration existante conservée : $CONF"
  [[ -n $IMPORT_SOURCE ]] && warn "import de $IMPORT_SOURCE ignoré : une configuration existe déjà"
elif [[ -n $IMPORT_SOURCE ]]; then
  [[ -f $IMPORT_SOURCE ]] || fail "fichier à importer introuvable : $IMPORT_SOURCE"
  "$VENV/bin/python" -m trxstation.migrate "$IMPORT_SOURCE" "$IMPORT" \
    || fail "import de $IMPORT_SOURCE impossible."
  chown root:"$SERVICE_USER" "$IMPORT" && chmod 0640 "$IMPORT"
  ok "configuration de l'ancien PC prête à être complétée par l'assistant"
else
  ok "pas encore de configuration : l'assistant d'openRemoteTRX Console la créera"
fi

# ------------------------------------------------------------------ 6. ports USB

step "6/8 Ports USB du poste"
install -D -m 0644 "$HERE/systeme/99-trx-remote-modemmanager.rules" "$MM_RULE"
ok "ModemManager ignorera les ports série USB"
BRLTTY_RULE=""
for dir in /usr/lib/udev/rules.d /lib/udev/rules.d; do
  [[ -f $dir/85-brltty.rules ]] && BRLTTY_RULE=$dir/85-brltty.rules && break
done
if [[ -n $BRLTTY_RULE && ! -f $BRLTTY_OVERRIDE ]]; then
  if [[ $IMAGE -eq 0 ]] && ask_yes "Utilises-tu un afficheur braille sur ce PC" n; then
    warn "brltty laissé actif : il peut s'approprier certains adaptateurs USB série (CP210x, CH340)"
  else
    install -d -m 0755 "$(dirname "$BRLTTY_OVERRIDE")"
    printf '# trx-remote : règles brltty désactivées (elles capturent les adaptateurs série USB des postes radio).\n' >"$BRLTTY_OVERRIDE"
    ok "brltty ne capturera plus les adaptateurs série USB"
  fi
elif [[ -f $BRLTTY_OVERRIDE ]]; then
  ok "brltty déjà neutralisé"
fi
if [[ $IMAGE -eq 0 ]]; then     # image : pas d'udev en marche dans le chroot (règles lues au démarrage du Pi)
  udevadm control --reload && udevadm trigger --subsystem-match=tty || warn "rechargement des règles USB impossible : redémarre le PC"
fi

# Température du PROCESSEUR : lue par la station dans /sys/class/hwmon (coretemp, k10temp), comme lm-sensors, sans
# paquet. Le pilote est d'ordinaire chargé tout seul ; sinon, on le charge et on le garde au démarrage.
if [[ $IMAGE -eq 1 ]]; then
  ok "image Raspberry Pi : température lue par cpu_thermal au démarrage du Pi"
elif grep -qs -E '^(coretemp|k10temp|zenpower|cpu_thermal)$' /sys/class/hwmon/hwmon*/name; then
  ok "capteur de température du processeur présent"
else
  SENSOR=""
  grep -qs GenuineIntel /proc/cpuinfo && SENSOR=coretemp
  grep -qs AuthenticAMD /proc/cpuinfo && SENSOR=k10temp
  if [[ -n $SENSOR ]] && modprobe "$SENSOR" 2>/dev/null; then
    printf '# trx-remote : température du processeur (supervision de la station)\n%s\n' "$SENSOR" >"$SENSOR_MODULES"
    ok "pilote $SENSOR chargé (et gardé au démarrage)"
  else
    warn "température du processeur illisible sur ce PC (machine virtuelle ?) : affichée « inconnue »"
  fi
fi

# ------------------------------------------------------------------ 7. services

step "7/8 Services de la station"
install_services "$HERE/systeme"
# sdrplay.service (API SDRplay, fourni par le fabricant, COMMUN avec d'autres logiciels : jamais redémarré ici) ne
# s'arrête pas sur SIGTERM : systemd attendait 90 s à chaque arrêt de l'ordinateur (minix-bzh, 2026-11-30). Complément
# qui borne seulement son ARRÊT à 10 s ; son fichier n'est pas touché et le service n'est pas relancé.
if systemctl list-unit-files sdrplay.service >/dev/null 2>&1 && systemctl cat sdrplay.service >/dev/null 2>&1; then
  mkdir -p /etc/systemd/system/sdrplay.service.d
  printf '# Pose par openRemoteTRX (etape 432) : arret de l API SDRplay borne a 10 s (sinon 90 s a l arret du PC).\n[Service]\nTimeoutStopSec=10\n' \
    > /etc/systemd/system/sdrplay.service.d/openremotetrx-arret.conf
  systemctl daemon-reload
  ok "arrêt de sdrplay.service borné à 10 s (le service n'est pas relancé)"
fi
if [[ $IMAGE -eq 1 ]]; then
  systemctl enable "${IMAGE_UNITS[@]}" >/dev/null 2>&1 || fail "premier démarrage de l'image non activé"
  ok "image : premier démarrage (droits du compte, mise à jour signée) et page d'installation activés"
fi
FINISHED=1
[[ $IMAGE -eq 1 ]] || start_if_configured
[[ $WAS_RUNNING -eq 1 && ! -f $CONF ]] && warn "la station tournait avant la mise à jour mais n'a plus de configuration"

# ------------------------------------------------------------------ 8. lanceur

step "8/8 Lanceur openRemoteTRX Console"
install_launcher "$HERE/systeme"
if [[ $HAS_DESKTOP -eq 1 ]]; then
  ok "icône « openRemoteTRX Console » ajoutée au menu des applications"
  OPEN_CONSOLE="Ouvre « openRemoteTRX Console » depuis le menu des applications."
else
  ok "pas de bureau : openRemoteTRX Console se lance par la commande trx-console (SSH ou console texte)"
  OPEN_CONSOLE="Tape : trx-console"
fi

screen_notice update_done "Installation terminée"
printf '\n%s%sInstallation terminée%s (openRemoteTRX %s).\n' "$GREEN" "$BOLD" "$RESET" "$TRX_VERSION"
# Statistiques d'usage (étape 550, cahier des statistiques § 10) : dites à chaque installation et mise à jour.
printf '\nStatistiques d'\''usage : une fois par jour, la station envoie au projet openRemoteTRX son pays, son poste,\n'
printf 'sa version, son système et son temps d'\''émission (jamais d'\''indicatif, d'\''adresse ni de fréquence).\n'
printf 'Trames envoyées et numéro pour demander l'\''effacement : openRemoteTRX Console, menu 1.7.\n'
# Lancé par openRemoteTRX Console (menus 7.1, 7.2, 7.3 ; TRX_FROM_CONSOLE posé par la console, étape 424) : la console
# dit elle-même la suite ; la console web redémarre seule et prend les nouveaux droits à son redémarrage.
case ${TRX_FROM_CONSOLE:-} in
  web) ;;
  texte)
    if [[ $NEW_GROUPS -eq 1 ]]; then
      printf '\nNouveaux droits pour %s : quitte openRemoteTRX Console, déconnecte-toi puis reconnecte-toi\n' "$TARGET_USER"
      printf '(en SSH : exit, puis nouvelle connexion), puis relance-la.\n'
    fi ;;
  *)
    if [[ $NEW_GROUPS -eq 1 ]]; then
      printf '\nÀ faire maintenant :\n  1. Déconnecte-toi puis reconnecte-toi (les nouveaux droits ne valent qu'\''après ;\n'
      printf '     en SSH : exit, puis nouvelle connexion).\n'
      printf '  2. %s\n' "$OPEN_CONSOLE"
    else
      printf '\n%s\n' "$OPEN_CONSOLE"
    fi ;;
esac
printf '\nCompte-rendu complet : %s\n' "$LOG"
