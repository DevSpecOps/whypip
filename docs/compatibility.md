# Compatibility and public API policy

## Supported interpreters

whypip supports CPython 3.9–3.13. The release test matrix exercises Linux and Windows on each supported minor version. Intel macOS x86_64 is covered by a separate compatibility workflow. Runtime dependencies remain empty; the package uses the Python standard library only.

## Public API

The v1.0.0 release establishes the compatibility baseline for these top-level functions, result objects, and documented exceptions. The foreign-venv API accepts either a string path or a `pathlib.Path`.

The v1.0.0 compatibility baseline remains the set below. v1.1.0 adds `compare_venvs(left, right)`, which returns `VenvComparison` and raises `EnvironmentComparisonError` when a safe comparison cannot be completed. This additive API and its result contract become part of the compatibility baseline with the v1.1.0 release; they do not alter the v1.0.0 entry points.

The compatibility baseline has grown additively since v1.0. `diff_dependency_graphs(left, right)` compares in-memory `DependencyGraph` snapshots; `diff_venv_graphs(left, right)` builds those snapshots from two foreign virtual environments and returns `DependencyGraphDiff`. Both APIs and `DependencyGraphDiffError` are introduced in v1.3.0.

The programmatic API exported from `whypip` is:

- `inspect_graph(distributions=None, environment=None)`
- `inspect_doctor(distributions=None, environment=None)`
- `inspect_slim(distributions=None, environment=None)`
- `inspect_venv(path)`
- `compare_venvs(left, right)` (introduced in v1.1.0)
- `diff_dependency_graphs(left, right)` (introduced in v1.3.0)
- `diff_venv_graphs(left, right)` (introduced in v1.3.0)

The v1.0.0 functions return `DependencyGraph`, `DoctorReport`, `SlimReport`, and `VenvInspection` data objects; `compare_venvs` returns `VenvComparison`; graph-diff APIs return `DependencyGraphDiff`. Expected exceptions are exported as `GraphBuildError`, `DoctorInspectionError`, `SlimInspectionError`, `EnvironmentResolutionError`, `EnvironmentComparisonError`, and `DependencyGraphDiffError`. The CLI and API share the same metadata and marker-evaluation implementations. The API never installs, removes, or modifies distributions. Public JSON output includes an explicit schema version and is the supported machine-readable interchange contract. Within a major release, existing schema fields retain their meaning; additive optional metadata may be introduced, but existing fields are not renamed or repurposed.

## Versioned CLI output

The `whypip.graph.v1` schema is introduced in v1.2.0 for `whypip graph --format json`. It represents installed nodes, unconditional active edges, optional extra-conditioned references, missing references, and source strongly-connected root components as separate fields. Ordering is deterministic. The existing `whypip.summary.v1` environment summary is unchanged.

## Graph-diff output

The `whypip.graph-diff.v1` schema is introduced in v1.3.0 by `whypip graph-diff LEFT RIGHT --json`. It separates node additions, removals and metadata changes from active-edge, optional-edge and missing-requirement changes. Source SCC changes and shared-dependency parent-set changes are derived from the same two graph snapshots. All lists are deterministically ordered. The `diff_dependency_graphs` API compares in-memory `DependencyGraph` values; `diff_venv_graphs` builds those graphs from metadata-only foreign-venv inspections.

## Foreign virtual environments

Foreign venv inspection is metadata-only. whypip reads configuration, distribution metadata, and RECORD entries from venv-local paths without activation, target interpreter execution, or target package imports. Executable .pth lines are never run. Path entries that escape the selected venv are excluded. System site-packages are not silently merged into the report.

The Python version marker values are read from pyvenv.cfg or inferred from the venv's site-packages directory. Platform marker values describe the current host process. Missing target implementation or patch-version details are reported in `marker_warnings`; path/metadata coverage limitations are reported in `warnings`. Where metadata is unavailable or the scan is incomplete, whypip reports a warning instead of silently assuming a complete environment. Strict doctor mode treats both warning classes as failures; slim budget completeness is affected by file/metadata coverage warnings, not marker-only warnings. Environment comparison exposes metadata coverage and marker warnings separately; its `complete` field tracks metadata coverage, `--strict` fails on either warning class, and `--fail-on-diff` fails closed for differences or incomplete metadata.

## Compatibility changes

Patch and minor releases preserve the documented public entry points and existing JSON field meanings. Breaking API changes or incompatible JSON schema changes require a major version. New report fields must be optional and deterministic. Runtime dependency additions require an explicit architecture decision and a compatibility update; the zero-runtime-dependency invariant remains the default project contract.

## Dependency policy output

The `whypip.policy.v1` schema is introduced in v1.5.0 by `whypip policy check --json`. It reports configured required and forbidden rules, skipped marker-conditioned rules, findings, metadata warnings, marker warnings and whether evaluation was complete. A policy only passes when at least one rule is configured, evaluation is complete, and no rule findings exist. The report does not modify the inspected environment. The `check_policy(policy, graph, environment=None, environment_target=None)` API returns `PolicyReport`; policy checks over a foreign environment use the metadata-only `EnvironmentTarget` snapshot.

## Allowlist extension

v1.6.0 adds `allowed_distributions` as a third policy-rule array. When non-empty, every installed distribution must match at least one active rule. Multiple rules with the same canonical distribution name are alternatives. Markers are evaluated against the inspected target environment; a false marker does not authorize the package. Constrained versions use PEP 440 matching, and an unparseable version produces an incomplete result rather than a false PASS. The `whypip.policy.v1` JSON schema gains an additive `summary.allowed_rule_count` field. `PolicyReport.allowed_rule_count` is appended as a defaulted field to preserve existing positional construction of the v1.5 public dataclass.

## Dependency graph structural policy extension

v1.7.0 adds max_dependency_depth and forbid_dependency_cycles to [tool.whypip]. Depth is measured as edge hops in the acyclic graph obtained by collapsing SCCs; cycle count remains independently observable. When cycles are forbidden, a cyclic SCC or self-loop is reported as a dependency-cycle finding. The whypip.policy.v1 JSON summary gains additive fields graph_cycle_count, maximum_dependency_depth, maximum_dependency_depth_limit, and forbid_dependency_cycles. Existing report fields and meanings are unchanged.

## Missing dependency integrity extension

v1.8.0 adds `forbid_missing_required_dependencies` and `forbid_missing_optional_dependencies` to `[tool.whypip]`. Missing required references (`extra is None`) and missing optional-extra references are counted separately. Each category only creates policy findings when its own boolean is enabled. Since installed metadata cannot identify which extras were selected at installation time, enabling the optional rule checks all missing references conditioned on provided extras. The `whypip.policy.v1` summary adds `missing_required_dependency_count`, `missing_optional_dependency_count`, `forbid_missing_required_dependencies`, and `forbid_missing_optional_dependencies`. `PolicyReport` appends the same metrics and flags as defaulted fields.
