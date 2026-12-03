#!/usr/bin/env bash
# Build the Control Centre into backend/jarvis/static/ (committed, so installs don't need Node).
#   scripts/build_frontend.sh          # install exact dependencies, type-check, build
#   scripts/build_frontend.sh --test   # ...then run the browser smoke test
set -euo pipefail
cd "$(dirname "$0")/../frontend"
command -v node >/dev/null || { echo "Node.js 20+ is needed to build the Control Centre." >&2; exit 1; }
npm ci --no-audit --no-fund
npm run build
if [[ "${1:-}" == "--test" ]]; then
  npm run e2e
fi
echo "Built into backend/jarvis/static/"
