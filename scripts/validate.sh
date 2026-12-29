#!/usr/bin/env bash
set -Eeuo pipefail
ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
python -m pytest -q
ruff check src tests scripts
mypy src/whypip
bandit -q -r src/whypip
python -m compileall -q src/whypip
