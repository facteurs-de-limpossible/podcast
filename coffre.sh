#!/usr/bin/env bash
# Le dépôt est public : les chapitres pas encore sortis y sont chiffrés, dans coffre/.
# Le robot les ouvre chaque jour avec le secret CLE_COFFRE, et ne met en ligne que ce qui est sorti.
#   bash coffre.sh fermer   chiffre audio/, fonds/ et les textes
#   bash coffre.sh ouvrir   fait l'inverse
set -euo pipefail
cd "$(dirname "$0")"
if [ -z "${CLE_COFFRE:-}" ]; then
  echo "::warning::Coffre fermé : le secret CLE_COFFRE manque. Seule la bande-annonce peut être publiée."
  exit 0
fi
export CLE_COFFRE
un() { # sens, entrée, sortie
  mkdir -p "$(dirname "$3")"
  openssl enc $1 -aes-256-cbc -pbkdf2 -iter 200000 -pass env:CLE_COFFRE -in "$2" -out "$3"
}
export -f un
case "$1" in
  fermer) find -L audio fonds donnees/chapitres.json donnees/extraits.json donnees/arcs.json ressources/arc_*.jpg -type f -print0 | xargs -0 -P4 -I{} bash -c 'un -e "$1" "coffre/$1.bin"' _ {} ;;
  ouvrir) (cd coffre && find . -name '*.bin' -printf '%P\0') | xargs -0 -P4 -I{} bash -c 'un -d "coffre/$1" "${1%.bin}"' _ {} ;;
esac
