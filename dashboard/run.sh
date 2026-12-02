#!/usr/bin/env bash
# Build dashboard/data from the repo's result files and serve the page.
set -euo pipefail
cd "$(dirname "$0")/.."
if ! python3 -c "import chess" >/dev/null 2>&1; then
  python3 -m pip install -q -r dashboard/requirements.txt
fi
python3 dashboard/ingest.py
exec python3 dashboard/serve.py "$@"
