#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT"

export UV_PYTHON_PREFERENCE=only-managed

for tool in uv actionlint; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    printf 'FAIL: required preflight tool not found: %s\n' "$tool" >&2
    exit 127
  fi
done

printf '\n=== LOCKFILE CONSISTENCY ===\n'
uv lock --check

TMP_BASE="$(printenv TMPDIR || printf '/tmp')"
TMP_ROOT="$(mktemp -d "$TMP_BASE/whypip-preflight.XXXXXX")"
cleanup() {
  rm -rf "$TMP_ROOT"
}
trap cleanup EXIT

for version in 3.9 3.10 3.11 3.12 3.13; do
  printf '\n=== SHARED GITHUB CI CONTRACT: CPython %s ===\n' "$version"
  ENV_ROOT="$TMP_ROOT/python-$version"
  uv venv --seed --python "$version" "$ENV_ROOT"
  if [[ -x "$ENV_ROOT/bin/python" ]]; then
    PYTHON="$ENV_ROOT/bin/python"
    BIN_DIR="$ENV_ROOT/bin"
  else
    PYTHON="$ENV_ROOT/Scripts/python.exe"
    BIN_DIR="$ENV_ROOT/Scripts"
  fi
  uv pip install --python "$PYTHON" --no-deps .
  uv pip install --python "$PYTHON" "pytest>=8,<9" "packaging>=24.1"
  (
    export PATH="$BIN_DIR:$PATH"
    "$PYTHON" scripts/ci_test.py
  )
done

printf '\n=== STATIC QUALITY, SECURITY, BUILD AND CLEAN-WHEEL VALIDATION ===\n'
QUALITY_ROOT="$TMP_ROOT/quality-python-3.12"
uv venv --seed --python 3.12 "$QUALITY_ROOT"
if [[ -x "$QUALITY_ROOT/bin/python" ]]; then
  QUALITY_PYTHON="$QUALITY_ROOT/bin/python"
  QUALITY_BIN="$QUALITY_ROOT/bin"
else
  QUALITY_PYTHON="$QUALITY_ROOT/Scripts/python.exe"
  QUALITY_BIN="$QUALITY_ROOT/Scripts"
fi
uv pip install --python "$QUALITY_PYTHON" --no-deps .
uv pip install --python "$QUALITY_PYTHON" "pytest>=8,<9" "packaging>=24.1" ruff mypy bandit build twine check-wheel-contents
(
  export PATH="$QUALITY_BIN:$PATH"
  bash scripts/validate.sh
)

printf '\nPASS: local preflight matches the shared GitHub CI and quality scripts.\n'
printf '%s\n' 'Native Windows and Intel macOS jobs remain on their corresponding GitHub runners.'
