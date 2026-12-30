# Product roadmap

## v0.1.0 — Dependency graph

- Environment summary via `whypip`.
- Root-to-target dependency explanations via `whypip <distribution>`.
- PEP 503 canonical project names.
- PEP 508 environment markers, with extras reported separately.
- Human-readable deterministic tree and versioned `--json` output.
- `python -m whypip` and `whypip` console entry point.

## v0.2.0 — Doctor and orphans (implemented)

- PEP 440 version parsing and specifier evaluation.
- Unsatisfied requirements, duplicate metadata, malformed METADATA and RECORD integrity checks.
- Conservative root/dependency assessment using `*.dist-info/REQUESTED` as positive evidence. Missing or unreadable markers remain `UNKNOWN`; no uninstall command is suggested from uncertain evidence and no package is ever removed automatically.

## v0.3.0 — Slim (implemented)

- RECORD-based installed-file accounting and shared-file handling.
- Exclusive and transitive reclaimable footprint estimates.
- Optional isolated `python -X importtime` profiling for trusted environments.
- `--max-mb` budget gate.

## v0.4.0 — Sync (implemented)

- AST-based import inventory and distribution mapping.
- Python 3.9 metadata mapping fallback.
- Main/development dependency separation and `sync --check`.
- Explicit reporting of dynamic imports that static analysis cannot resolve.

## v1.0.0 — Stable API and policy (feature complete; release gated)

- Stable public API and versioned JSON schema.
- `[tool.whypip]` policy configuration.
- Foreign-venv inspection without activation or importing target packages.
- Compatibility audit and documented backwards-compatibility policy.
- CPython 3.9–3.13 runtime support with no runtime dependencies.
