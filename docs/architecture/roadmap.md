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

## v1.0.0 — Stable API and policy (released)

- Stable public API and versioned JSON schema.
- `[tool.whypip]` policy configuration.
- Foreign-venv inspection without activation or importing target packages.
- Compatibility audit and documented backwards-compatibility policy.
- CPython 3.9–3.13 runtime support with no runtime dependencies.

## v1.1.0 — Virtual-environment comparison (released)

- Compare two foreign virtual environments using installed metadata only.
- Report added, removed, version-changed and unchanged distribution groups.
- Apply canonical package names and PEP 440 version equality; preserve duplicate metadata counts.
- Expose compare_venvs and the versioned whypip.compare.v1 JSON schema.
- Provide --fail-on-diff and --strict for automation.

## v1.2.0 — Dependency graph rendering (released)

- Build on the existing dependency graph model rather than a tree-only representation.
- Render readable Unicode trees with optional ANSI color, with plain-text output for logs and NO_COLOR environments.
- Preserve shared nodes and identify cycles rather than duplicating or hiding dependency relationships.
- Expose deterministic JSON and Graphviz/DOT renderers from the same graph model.
- Report conditional/extras edges with their evaluation status instead of presenting uncertain dependencies as definite.

## v1.3.0 — Dependency graph diff (released)

- Compare graph structure across environments or snapshots.
- Identify added, removed and rewired dependency edges and changed shared-dependency relationships.
- Keep graph-diff output deterministic and machine-readable.

## v1.4.0 — Optional dependency graph views (released)

- Keep complete optional-edge and missing-optional information in graph JSON and DOT.
- Compact terminal optional requirements into per-extra summaries by default.
- Add --include-optional to expand all conditional installed/missing requirements.
- Separate missing required and missing optional counts in terminal graph statistics.

## v1.5.0 — Dependency policy enforcement (released)

- Configure required and forbidden distributions in `[tool.whypip]` using PEP 508 requirement strings.
- Evaluate PEP 440 version constraints and environment markers against current or metadata-only foreign environments.
- Add deterministic `whypip.policy.v1` JSON and text reports plus non-zero exit status on findings or incomplete evaluation.
- Fail closed on absent rules, unavailable marker context and non-PEP 440 versions when a constrained rule requires comparison.
- Keep the runtime dependency set empty and expose the read-only evaluator through the public Python API.

## v1.6.0 — Installed-distribution allowlists (released)

- Add `allowed_distributions` PEP 508 requirement arrays to `[tool.whypip]`.
- Require every installed distribution to match at least one active allowlist rule when an allowlist is configured.
- Combine multiple rules for the same package as alternatives and evaluate PEP 440 versions plus PEP 508 markers against the target environment.
- Report unlisted distributions, version mismatches and indeterminate version metadata without false PASS results.
- Add an additive `allowed_rule_count` to `whypip.policy.v1`, keeping `PolicyReport` constructor compatibility.

## v1.7.0 — Dependency graph structural policies (in development)

- Configure max_dependency_depth as a positive maximum number of dependency hops.
- Configure forbid_dependency_cycles to reject multi-node cycles and self-loops.
- Measure depth on the DAG produced by collapsing SCCs; report cycle count independently.
- Keep SCC and topological analysis iterative, deterministic and standard-library-only.
- Extend whypip.policy.v1 with graph metrics and exercise the rules through API, CLI, CI and clean-wheel validation.

## v1.8.0 — Missing dependency integrity policies (in development)

- Report missing required and optional-extra references as separate counts.
- Add independent boolean controls to fail on missing required dependencies or missing optional-extra references.
- Preserve non-blocking visibility when the corresponding enforcement flag is disabled.
- Cover current and foreign environments through public API, CLI, CI and clean-wheel smoke tests.
- Extend `whypip.policy.v1` with additive summary fields and retain `PolicyReport` constructor compatibility.
