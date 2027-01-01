#!/usr/bin/env bash
# Refresh the vendored shared-navigation snapshot in site/assets/ from the
# canonical source in Crest-IDE/Crest-IDE.github.io/shared/.
# Usage: scripts/sync-shared-nav.sh [git-ref-or-sha]   (default: main)
# After syncing, run scripts/build_registry.py + the test suite and review
# the diff before committing. The deployed site never fetches this at
# runtime; the committed copies in site/assets/ are what Pages publishes.
set -euo pipefail

REF="${1:-main}"
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
BASE="https://raw.githubusercontent.com/Crest-IDE/Crest-IDE.github.io/${REF}/shared"

for f in nav.js nav.css; do
  curl -fsSL "${BASE}/${f}" -o "${ROOT}/site/assets/${f}"
  echo "synced site/assets/${f} @ ${REF}"
done
