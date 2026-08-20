#!/usr/bin/env bash
# Bootstrap the Alpha Factory on the operator machine. Do not run this in a Cursor Cloud Agent.
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"

if [[ -d /opt/cursor/cloud-agent-tools ]]; then
  echo "This looks like a Cursor Cloud Agent VM. Stop. Open docs/LOCAL.md on your Mac." >&2
  exit 3
fi

if ! command -v poetry >/dev/null 2>&1; then
  echo "Install Poetry first: curl -sSL https://install.python-poetry.org | python3 -" >&2
  exit 1
fi

poetry install
if [[ ! -f .env && -f .env.example ]]; then
  cp .env.example .env
  echo "Wrote .env from .env.example — edit FINANCIAL_DATASETS_API_KEY and OLLAMA_FLEET before trading."
fi
poetry run python -m src.factory.local --bootstrap
echo "Next: edit .env, then poetry run python -m src.factory.local"
