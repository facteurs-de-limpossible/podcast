#!/usr/bin/env bash
# Garde la trace de ce qui est publié, pour ne jamais publier deux fois.
set -euo pipefail
git config user.name "Robot des Facteurs"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add donnees/etat.json
git diff --cached --quiet && exit 0
git commit -qm "$1"
for i in 1 2 3 4; do
  git push -q && exit 0
  git pull -q --rebase || true
  sleep $((i * 5))
done
exit 1
