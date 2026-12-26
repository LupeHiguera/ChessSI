#!/usr/bin/env bash
# Build dashboard/data from the repo's result files and serve the page.
set -euo pipefail
cd "$(dirname "$0")/.."
VENV="dashboard/.venv"
if [[ ! -x "$VENV/bin/python" ]]; then
  if ! python3 -m venv "$VENV"; then
    echo "python3 -m venv failed. Install python3-venv, then run this script again." >&2
    exit 1
  fi
fi
if ! "$VENV/bin/python" -c "import chess" >/dev/null 2>&1; then
  "$VENV/bin/python" -m pip install -q -r dashboard/requirements.txt
fi
"$VENV/bin/python" dashboard/ingest.py
exec "$VENV/bin/python" dashboard/serve.py "$@"
