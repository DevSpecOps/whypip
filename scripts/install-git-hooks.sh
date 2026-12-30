#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(git rev-parse --show-toplevel)"
cd "$ROOT"

HOOKS_DIR=".githooks"
HOOK="$ROOT/$HOOKS_DIR/pre-commit"
if [[ ! -x "$HOOK" ]]; then
  printf 'FAIL: executable hook not found: %s\n' "$HOOK" >&2
  exit 1
fi

CURRENT="$(git config --local --get core.hooksPath || true)"
if [[ -n "$CURRENT" && "$CURRENT" != "$HOOKS_DIR" ]]; then
  printf 'FAIL: core.hooksPath is already set to %s; refusing to overwrite it.\n' "$CURRENT" >&2
  exit 1
fi

git config --local core.hooksPath "$HOOKS_DIR"
printf 'Installed repository-local Git hooks: %s\n' "$HOOK"
printf '%s\n' 'Every commit now validates the exact staged index before Git creates the commit.'
