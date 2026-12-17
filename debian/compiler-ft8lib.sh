#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 RF-DIY.COM
# Compile le décodeur FT8 utilisé par la station (docs/ft8-cahier-des-charges.md, lot W1a) : ft8_lib de Kārlis Goba
# (licence MIT), programmes decode_ft8 et gen_ft8 installés sous les noms trx-ft8-decode et trx-ft8-gen.
# Sources ÉPINGLÉES (commit complet vérifié) ; aucune dépendance hors du compilateur C.
#
#   sudo bash compiler-ft8lib.sh               compile et installe dans /usr/local/lib/trx-ft8 (liens dans
#                                               /usr/local/bin : la station les trouve sans rien régler)
#   sudo bash compiler-ft8lib.sh --force       recompile même si cette version est déjà installée
#   sudo bash compiler-ft8lib.sh --retirer     retire les programmes installés par ce script
#   bash compiler-ft8lib.sh --prefix DOSSIER   essai sans sudo : installe dans DOSSIER/lib/trx-ft8 et DOSSIER/bin
#   bash compiler-ft8lib.sh --windows DOSSIER  compilation croisée pour le paquet Windows (MinGW, depuis Debian) :
#                                               exécutables liés en statique, licence et SHA256SUMS dans DOSSIER
#
# Durée : moins d'une minute sur un PC récent, quelques minutes sur un Raspberry Pi.
set -Eeuo pipefail

# --- Version épinglée (lot W1a, 2026-12-17) ----------------------------------------------------------------------
FT8LIB_REPO=https://github.com/kgoba/ft8_lib.git
FT8LIB_COMMIT=9fec6ca39886edbf96f4f5e71edc76da5074e871          # ft8_lib, 2025-08-23 (indicatifs non standards)
FT8_BUILD_ID="ft8_lib ${FT8LIB_COMMIT:0:7}, trx-remote 1"

BUILD_PACKAGES=(build-essential git ca-certificates)
WIN_PACKAGES=(gcc-mingw-w64-x86-64-posix binutils-mingw-w64-x86-64)

fail() { printf '  [ERREUR] %s\n' "$1"; exit 1; }
ok()   { printf '  [OK] %s\n' "$1"; }
usage() { sed -n '8,14p' "$0" | sed 's/^# \{0,1\}//'; }

MODE=system FORCE=0 PREFIX=/usr/local OUT=""
while [[ $# -gt 0 ]]; do
  case $1 in
    --force) FORCE=1 ;;
    --retirer) MODE=remove ;;
    --prefix) [[ $# -ge 2 ]] || { usage; exit 2; }; MODE=prefix PREFIX=$(realpath -m "$2"); shift ;;
    --windows) [[ $# -ge 2 ]] || { usage; exit 2; }; MODE=windows OUT=$(realpath -m "$2"); shift ;;
    -h|--help) usage; exit 0 ;;
    *) printf 'Option inconnue : %s\n' "$1"; usage; exit 2 ;;
  esac
  shift
done
DEST=$PREFIX/lib/trx-ft8
BIN=$PREFIX/bin
PROGRAMS=(trx-ft8-decode trx-ft8-gen)

if [[ $MODE == system || $MODE == remove ]]; then
  [[ $EUID -eq 0 ]] || { printf 'Droits administrateur nécessaires. Tape :\n\n    sudo bash compiler-ft8lib.sh\n\n'; exit 1; }
fi

remove_installed() {
  for name in "${PROGRAMS[@]}"; do
    if [[ -L $BIN/$name && $(readlink "$BIN/$name") == "$DEST/$name" ]]; then rm -f "$BIN/$name"; fi
  done
  rm -rf "$DEST" "$DEST.new" "$DEST.old"
}

if [[ $MODE == remove ]]; then
  remove_installed
  ok "décodeur FT8 retiré de $DEST"
  exit 0
fi

if [[ $MODE != windows && $FORCE -eq 0 && -f $DEST/VERSION && $(head -n1 "$DEST/VERSION") == "$FT8_BUILD_ID" ]]; then
  ok "décodeur FT8 déjà installé dans $DEST ($FT8_BUILD_ID)"
  exit 0
fi

# --- Outils de compilation --------------------------------------------------------------------------------------
need=("${BUILD_PACKAGES[@]}")
[[ $MODE == windows ]] && need+=("${WIN_PACKAGES[@]}")
if [[ $MODE == system ]]; then
  printf '== Composants de compilation ==\n'
  apt-get update -q || fail "mise à jour de la liste des paquets impossible"
  DEBIAN_FRONTEND=noninteractive apt-get install -y -q --no-install-recommends "${need[@]}" \
    || fail "installation des composants de compilation impossible"
else
  missing=()
  for pkg in "${need[@]}"; do
    dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed" || missing+=("$pkg")
  done
  [[ ${#missing[@]} -eq 0 ]] || fail "paquets manquants : sudo apt-get install ${missing[*]}"
fi

WORK=$(mktemp -d /tmp/trx-ft8-XXXXXX)
trap 'rm -rf "$WORK"' EXIT
cd "$WORK"

printf '== Sources de ft8_lib (%s) ==\n' "${FT8LIB_COMMIT:0:7}"
git clone -q "$FT8LIB_REPO" ft8_lib || fail "téléchargement impossible : $FT8LIB_REPO"
git -C ft8_lib -c advice.detachedHead=false checkout -q "$FT8LIB_COMMIT" || fail "commit $FT8LIB_COMMIT introuvable"
[[ $(git -C ft8_lib rev-parse HEAD) == "$FT8LIB_COMMIT" ]] || fail "ft8_lib : commit inattendu, rien n'est compilé"
ok "sources vérifiées"

cd ft8_lib
printf '== Compilation ==\n'
if [[ $MODE == windows ]]; then
  # MinGW n'a pas stpcpy (utilisé par ft8/message.c) : fourni par un en-tête inclus partout. gmtime_r et
  # clock_gettime (chemin « carte son » de decode_ft8, jamais pris par la station) viennent de winpthreads, lié en
  # statique. decode_ft8 garde 15 s de son SUR LA PILE (tableau de taille variable) : pile de 16 Mo.
  cat > trx_compat.h <<'EOF'
#ifndef TRX_COMPAT_H
#define TRX_COMPAT_H
#include <string.h>
static inline char *trx_stpcpy(char *dst, const char *src) { size_t n = strlen(src); memcpy(dst, src, n + 1); return dst + n; }
#define stpcpy trx_stpcpy
#endif
EOF
  # objets seulement : les règles de liaison du Makefile ne reprennent pas LDFLAGS (liaison faite ci-dessous)
  make -s CC=x86_64-w64-mingw32-gcc AR=x86_64-w64-mingw32-ar \
       CFLAGS="-O3 -I. -include trx_compat.h -D_POSIX_THREAD_SAFE_FUNCTIONS" \
       libft8.a .build/demo/decode_ft8.o .build/demo/gen_ft8.o .build/fft/kiss_fft.o .build/fft/kiss_fftr.o >/dev/null \
    || fail "compilation pour Windows impossible"
  for prog in decode_ft8 gen_ft8; do
    extra=""; [[ $prog == decode_ft8 ]] && extra=".build/fft/kiss_fft.o .build/fft/kiss_fftr.o"
    x86_64-w64-mingw32-gcc -O3 -o "$prog.exe" ".build/demo/$prog.o" $extra -L. -lft8 -lm \
      -static -Wl,-Bstatic -lpthread -Wl,--stack,16777216 || fail "liaison de $prog.exe impossible"
  done
  mkdir -p "$OUT"
  rm -f "$OUT"/trx-ft8-*.exe
  cp decode_ft8.exe "$OUT/trx-ft8-decode.exe"
  cp gen_ft8.exe "$OUT/trx-ft8-gen.exe"
  cp LICENSE "$OUT/LICENSE-ft8_lib.txt"
  printf '%s\n' "$FT8_BUILD_ID" > "$OUT/VERSION"
  (cd "$OUT" && sha256sum trx-ft8-decode.exe trx-ft8-gen.exe > SHA256SUMS)
  ok "programmes Windows dans $OUT ($FT8_BUILD_ID)"
  exit 0
fi

make -s decode_ft8 gen_ft8 test_ft8 >/dev/null || fail "compilation impossible"
./test_ft8 >/dev/null 2>&1 || fail "les essais de ft8_lib (test_ft8) échouent : rien n'est installé"
ok "compilé, essais de ft8_lib réussis"

printf '== Installation dans %s ==\n' "$DEST"
mkdir -p "$BIN"
rm -rf "$DEST.new"
mkdir -p "$DEST.new"
install -m 755 decode_ft8 "$DEST.new/trx-ft8-decode"
install -m 755 gen_ft8 "$DEST.new/trx-ft8-gen"
install -m 644 LICENSE "$DEST.new/LICENSE-ft8_lib.txt"
printf '%s\n' "$FT8_BUILD_ID" > "$DEST.new/VERSION"
rm -rf "$DEST.old"
[[ -d $DEST ]] && mv "$DEST" "$DEST.old"
mv "$DEST.new" "$DEST"
rm -rf "$DEST.old"
for name in "${PROGRAMS[@]}"; do ln -sfn "$DEST/$name" "$BIN/$name"; done
"$BIN/trx-ft8-gen" "CQ F4AAA JN18" "$WORK/essai.wav" 1500 >/dev/null || fail "trx-ft8-gen ne fonctionne pas"
"$BIN/trx-ft8-decode" "$WORK/essai.wav" | grep -q "CQ F4AAA JN18" || fail "trx-ft8-decode ne relit pas un signal d'essai"
ok "décodeur FT8 installé ($FT8_BUILD_ID) : trx-ft8-decode, trx-ft8-gen"
