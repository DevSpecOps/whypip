# Changelog

All notable changes to whypip are documented here.

## [Unreleased]

## [1.8.0] — 2026-12-31

### Added

- Add `forbid_missing_required_dependencies` and `forbid_missing_optional_dependencies` to `[tool.whypip]`.
- Count unresolved required dependency references and unresolved optional-extra references independently in policy reports.
- Report `missing-required-dependency` and `missing-optional-dependency` findings only when their corresponding policy is enabled.
- Extend the public API, foreign-venv CLI contract, shared CI and clean-wheel validation for both missing-reference categories.

### Changed

- Preserve positional `PolicyReport` construction compatibility by appending missing-reference counts and policy flags as defaulted fields.

## [1.7.0] — 2026-12-31

### Added

- Add `max_dependency_depth` and `forbid_dependency_cycles` to `[tool.whypip]` for active dependency-graph structure policy.
- Measure maximum dependency depth as dependency hops in the DAG formed by collapsing strongly connected components (SCCs); cycles are evaluated independently.
- Report cycle counts, measured depth, configured depth limit and graph-structure findings in `whypip.policy.v1`.
- Add unit, shared installed-package and clean-wheel checks for long dependency chains, multi-node cycles and self-loops.

### Changed

- Extend the existing read-only policy evaluator; runtime dependencies remain empty.

## [1.6.0] — 2026-12-30

### Added

- Add `allowed_distributions` to `[tool.whypip]` as a PEP 508 requirement array with PEP 440 version constraints and environment markers.
- Enforce the allowlist against every installed distribution: each installed package must match at least one active rule; matching rules for the same package are combined as alternatives.
- Report unlisted distributions and allowed-version mismatches in `whypip.policy.v1`, including an additive `allowed_rule_count` summary field.
- Extend shared CI and clean-wheel checks to prove exact-version allowlist success and rejection of an injected unlisted distribution.

### Changed

- Preserve positional construction compatibility for the public `PolicyReport` dataclass by adding `allowed_rule_count` as a trailing defaulted field.

## [1.5.0] — 2026-12-30

### Added

- Add `whypip policy check` with `whypip.policy.v1` deterministic JSON and text reporting.
- Add `required_distributions` and `forbidden_distributions` PEP 508 requirement arrays to `[tool.whypip]`, including PEP 440 version constraints and environment markers.
- Support metadata-only policy checks against foreign virtual environments, with fail-closed results when environment or version metadata is incomplete.
- Export `check_policy`, `Policy`, `PolicyFinding`, `PolicyReport` and `PolicyConfigurationError` from the stable Python API.
- Extend shared CI and clean-wheel validation for policy pass/fail, JSON schema and exit-code behavior.

### Changed

- Treat an empty policy as unconfigured and fail closed instead of reporting a vacuous PASS.
- Extend the Python 3.9-compatible standard-library policy parser to validated TOML string arrays without adding runtime dependencies.

## [1.4.0] — 2026-12-30

### Changed

- Compact optional extra-conditioned requirements into per-package/per-extra summaries in the default terminal graph tree, instead of expanding every optional and missing optional reference.
- Split terminal graph statistics into installed optional references, missing required dependencies and missing optional dependencies.

### Added

- Add `--include-optional` to expand optional installed and missing requirements in human-readable tree output.
- Keep JSON and Graphviz DOT fully detailed regardless of `--include-optional`; the flag changes only terminal tree presentation.

## [1.3.0] — 2026-12-30

### Added

- `whypip graph-diff LEFT RIGHT` and public `diff_venv_graphs` / `diff_dependency_graphs` APIs for metadata-only environment and in-memory graph comparison.
- `whypip.graph-diff.v1` JSON with node, active-edge, optional-edge, missing-requirement, source-SCC and shared-dependency relationship differences.
- PEP 440-aware node version comparison, explicit non-PEP 440 completeness warnings, marker-context warnings, and `--fail-on-diff` / `--strict` automation controls.
- Cross-platform shared CI and clean-wheel smoke tests for newly added graph nodes and dependency edges.

## [1.2.0] — 2026-12-30

### Added

- `whypip graph` terminal dependency graph renderer with Unicode/ASCII trees, automatic or forced ANSI color, `NO_COLOR` support, legacy-console ASCII fallback and selected-root filtering.
- Explicit visual markers for shared dependencies, strongly-connected root cycles, conditional extra references and missing required/optional dependencies.
- `whypip.graph.v1` deterministic JSON and Graphviz DOT output generated from the existing dependency graph model without adding runtime dependencies.
- Cross-platform shared CI and clean-wheel smoke coverage for terminal, JSON and DOT graph outputs.

## [1.1.0] — 2026-12-30

### Added

- Metadata-only `whypip compare LEFT RIGHT` and stable `compare_venvs` API for comparing two foreign virtual environments without activation or target-interpreter execution.
- `whypip.compare.v1` JSON output with added, removed, version-changed and unchanged distribution groups, duplicate metadata accounting, PEP 440 version equivalence, and explicit coverage/marker warnings.
- `--fail-on-diff` and `--strict` exit-code controls for environment comparisons.
- Shared CI and clean-wheel smoke coverage for identical environments, introduced distribution metadata, JSON schema, and comparison exit codes.

## [1.0.0] — 2026-12-30

### Added

- Stable top-level Python API: `inspect_graph`, `inspect_doctor`, `inspect_slim` and `inspect_venv`, with documented result objects and inspection exceptions.
- Validated `[tool.whypip]` policy configuration for `max_paths`, `doctor_strict` and `slim_max_mb`; explicit CLI arguments take precedence.
- Metadata-only inspection of foreign virtual environments through `--venv` and `inspect_venv`, without activation, target-interpreter execution or target-package imports.
- Safe handling of venv-local `.pth` paths and symlink boundaries; executable `.pth` lines and paths outside the selected environment are excluded and reported.
- Explicit environment and marker warnings, including missing interpreter details and omitted system-site packages.
- Compatibility and public API stability policy for CPython 3.9–3.13.

### Changed

- Added optional foreign-environment metadata to graph, doctor and slim JSON output without changing the meaning of existing schema fields.
- Promoted the documented Python API and CLI behavior to the v1.0 compatibility baseline.
- Updated CI and release validation with foreign-venv smoke coverage and checks for the stable API.

## [0.2.0] — 2026-12-29

### Added

- `whypip slim` for RECORD-based logical file-size accounting, shared-file de-duplication and conservative transitive reclaimable-footprint estimates.
- Versioned `whypip.slim.v1` JSON output, a fail-closed decimal-MB `--max-mb` budget gate, and opt-in isolated `-I -X importtime` profiling with a timeout.
- AST-based `whypip imports` inventory with source locations, runtime/development and TYPE_CHECKING classification, literal dynamic-import resolution, and explicit unresolved dynamic-import reporting.
- Read-only `whypip sync --check` for runtime/dev dependency verification, versioned `whypip.imports.v1` and `whypip.sync.v1` JSON, and Python 3.9 distribution-metadata fallback.
- Standard-library PEP 440 version parsing, ordering and specifier-set evaluation with development-only differential tests against `packaging`.
- `whypip doctor` for dependency health, duplicate metadata, METADATA/legacy PKG-INFO parsing defects and RECORD file/hash/size integrity checks.
- Versioned `whypip.doctor.v1` JSON output, package-scoped diagnostics and a strict warning gate.
- Conservative root/dependency assessment from explicit `*.dist-info/REQUESTED` evidence; packages without positive evidence remain `UNKNOWN`.

### Changed

- Separate mandatory Linux/Windows PR and release checks from the Intel macOS compatibility matrix.
- Run Intel macOS compatibility checks after updates to main, on release tags, weekly, and on manual dispatch without making hosted macOS runner availability a development or publication blocker.
- Allow the release workflow to be manually dispatched against an existing tag, so a release can be retried without moving or recreating its tag.

## [0.1.0] — 2026-12-29

### Added

- Standard-library-only runtime package for Python 3.9+ and the whypip console entry point.
- PEP 503 distribution-name canonicalization.
- PEP 508 environment-marker tokenizer, parser and evaluator, including version-operator behavior and extra contexts.
- Development-only differential tests against packaging; no packaging runtime dependency.
- Deterministic dependency graph, strongly connected component root detection, active dependency paths and optional-extra references.
- Human-readable environment summary and explanations with versioned JSON output.
- Stable CLI exit codes and both console-script and python -m invocation.
- Mandatory Linux/Windows CI matrix across Python 3.9–3.13, with separate Intel macOS compatibility validation.
- Wheel/sdist validation, clean wheel installation, and PyPI Trusted Publishing workflow.
