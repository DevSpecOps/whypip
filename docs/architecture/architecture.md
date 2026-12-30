# whypip architecture

## Product boundary

whypip is an offline-first CLI for inspecting Python distribution metadata and source imports. The installed runtime must depend only on the Python standard library. Build backends and development tools are intentionally separate from runtime requirements.

## Package boundaries

- `cli`: argument parsing, command routing, stable exit codes and process boundary.
- `graph`: installed distribution snapshot, PEP 503 name canonicalization, dependency edge extraction and root-to-target path discovery.
- `markers`: parser/evaluator for the PEP 508 environment-marker grammar. Environment-specific branches are evaluated against the active interpreter; `extra`-conditioned edges remain distinguishable from unconditional active edges.
- `render`: deterministic JSON, terminal trees with ANSI/Unicode/ASCII output, Graphviz DOT and existing human-readable reports; rendering does not mutate the graph.
- `versions`: standard-library PEP 440 version parsing, ordering and specifier matching.
- `doctor`: METADATA/RECORD validation, dependency health checks, and conservative root-evidence assessment.
- `slim`: RECORD-based logical file accounting, shared-file de-duplication, dependency-closure reclaimable estimates, optional isolated import-time profiling and a fail-closed footprint budget gate.
- ast_sync: AST-only source import inventory, module-to-distribution mapping, and read-only dependency declaration checks.
- environment: metadata-only foreign-venv discovery, safe site-packages path expansion, and target marker environment construction.
- policy: validated stdlib-only parsing of the supported `[tool.whypip]` policy keys.
- api: stable programmatic inspection entry points for graph, doctor, slim and foreign venv metadata.

## Dependency graph semantics

Edges point from a requiring distribution to its dependency. A root is a source strongly-connected component in the condensed graph (not merely a node with zero in-degree); this permits environments containing dependency cycles. A reported explanation is a simple path from a source component to the requested distribution. Paths are deterministic and bounded to protect users from combinatorial output; truncation is reported explicitly rather than silently.

PEP 503 canonicalization collapses runs of separators and lowercases names. PyYAML and pyyaml are equivalent; py_yaml canonicalizes to py-yaml. When an installed requirement explicitly requests a package extra, whypip propagates that context. Otherwise, install-time extra selection is unknown and extra-conditioned requirements remain separate conditional references. The tool does not infer selected extras or invent multi-hop paths from them.

## Graph rendering contract

The `graph` command consumes the existing `DependencyGraph` snapshot. Edges remain directed from requiring distributions to dependencies. The terminal renderer walks source SCC roots iteratively, expands a shared node once, labels subsequent references as shared, marks cycle-closing edges, and does not recursively expand conditional extra edges. Missing required references are visible individually in the default tree. Optional installed and missing references are aggregated by extra unless --include-optional is selected; they are never represented as unconditional active dependencies. The selected-root view is the active dependency closure plus conditional references declared by nodes in that closure.

Automatic ANSI color is restricted to TTY output and is disabled by `NO_COLOR`; callers can force or disable color. Unicode connectors are used only when `sys.stdout.encoding` can encode them; legacy console encodings fall back to ASCII automatically, and callers can also force ASCII. JSON output uses the deterministic `whypip.graph.v1` schema. Graphviz DOT is emitted directly from that same graph data and has no Graphviz runtime dependency.

## Optional graph presentation contract

The in-memory `DependencyGraph` and versioned JSON/DOT graph outputs always retain the full optional-edge and missing-optional data. Only the human-readable terminal tree is compact by default. Per source distribution, optional installed edges and missing optional requirements are counted by extra and rendered as one summary line. `--include-optional` expands these into individual references. The header reports installed optional references, missing required dependencies and missing optional dependencies separately; absence of a package required only by an unselected extra must not be presented as an ordinary environment error.

## Dependency graph diff contract

Graph diff operates on two immutable `DependencyGraph` snapshots. It compares canonical package nodes, PEP 440-normalized versions, declared extras, active edges, conditional extra edges, missing requirement records and source SCC roots independently. Added/removed active edges are kept separate from optional and unresolved references. Shared dependency relationships are computed from each graph's incoming active-parent sets and report parent additions/removals plus whether the node is shared on either side. The `diff_venv_graphs` entry point resolves both foreign environments and builds each graph with its own marker environment; it never activates or executes either target interpreter. The `whypip.graph-diff.v1` output is deterministic and preserves side-specific environment and marker warnings.

## Doctor and root-evidence contract

`doctor` reads installed distribution metadata and RECORD entries without importing third-party packages or modifying the environment. It checks active `Requires-Dist` entries against installed names and PEP 440 versions, reports duplicate metadata, and validates recorded file existence, size and hashes. Diagnostic results use the independent `whypip.doctor.v1` JSON schema.

A present `*.dist-info/REQUESTED` file is positive evidence that a distribution was explicitly requested. Active dependencies reachable from such a root are classified as dependencies. Absence or unreadability of the marker does not prove orphan status: the result is `unknown`. No package is automatically removed and the diagnostic does not generate a removal command from unknown evidence.

## Error and exit contract

- `0`: graph/environment inspection succeeded; import inventory has no source-scan issues; doctor found no errors; or sync --check passed completely.
- `1`: a requested distribution is not installed, doctor reports errors (or strict mode finds warnings), slim fails its budget/completeness gate, imports finds source-scan issues, or sync --check finds missing/ambiguous/unmapped dependencies or unresolved analysis.
- `2`: invalid CLI input or an inspection failure.

The JSON contract includes a schema version and stable ordering. It excludes nondeterministic timestamps and absolute file ordering where they are not part of the requested result.

## Compatibility

The source targets Python 3.9. Newer standard-library APIs must have explicit fallbacks when the project supports 3.9. The active environment is inspected without importing third-party distributions.


## Disk footprint semantics

`slim` counts the current logical byte size of files referenced by installed `RECORD` entries. File identity is de-duplicated by filesystem device/inode where available, with a normalized resolved-path fallback. Per-distribution exclusive and shared claims are reported separately; environment-wide unique footprint counts each file identity once.

Transitive reclaimable estimates are emitted only for packages with positive `REQUESTED` evidence that are singleton source components. The target dependency closure is reduced by every other source component's reachable set. A file contributes only when every distribution claiming that file belongs to the reduced closure. This deliberately excludes ambiguous roots, dependency cycles, and files still claimed outside the candidate closure. Estimates do not imply that removal is safe and are not converted into package-manager commands.

The `--max-mb` gate applies to the environment-wide unique RECORD footprint. Any coverage warning makes accounting incomplete and fails the gate, even when the observed byte count is below the requested limit.

Import-time profiling runs recorded top-level modules in a separate `sys.executable -I -X importtime` process. This prevents the profiler from inheriting `PYTHONPATH` and user-site settings, but it is not a security sandbox: the imported package's code executes with the current user's permissions.

## Import inventory and dependency synchronization

The import scanner parses source files with ast.parse and does not import or execute the project being inspected. Each reference retains its file, line, runtime/development area, and TYPE_CHECKING context. Literal dynamic-import calls are recorded as import references; dynamic expressions that cannot be resolved statically are reported separately.

Module-to-distribution mapping uses importlib.metadata.packages_distributions when available. Python 3.9 uses a fallback based on top_level.txt and RECORD paths. Multiple distributions providing one top-level namespace are reported as ambiguous, and unmapped imports are never assigned a guessed distribution name.

The sync check compares runtime-source imports with project.dependencies and development/test plus TYPE_CHECKING imports with dependency-groups.dev. A runtime declaration also satisfies development imports; build and lint dependencies that are only invoked by shell/CI are not considered stale merely because Python source does not import them. The operation is read-only and never rewrites pyproject.toml.

The dependency declaration reader supports string arrays for project.dependencies and dependency-groups.dev. Unsupported group-include entries, dynamically declared runtime dependencies, or malformed arrays are reported as declaration issues. Unresolved dynamic imports, unmapped/ambiguous modules, and source scan issues make the check incomplete and cause a non-zero result rather than a false pass.


## Public API and policy configuration

The supported programmatic entry points are exported from the `whypip` package: `inspect_graph`, `inspect_doctor`, `inspect_slim`, `inspect_venv` and `check_policy`. They accept explicit distribution snapshots and marker-environment overrides where applicable. Inspection functions are read-only and do not uninstall or modify packages.

The `[tool.whypip]` configuration supports `max_paths`, `doctor_strict`, `slim_max_mb`, `required_distributions`, `forbidden_distributions`, and `allowed_distributions`. The rule arrays contain PEP 508 requirement strings; version specifiers use the project's PEP 440 implementation and markers use the existing PEP 508 evaluator. Direct URL rules, package extras, and `extra` marker references are rejected because installed metadata cannot prove which extras were selected.

When an allowlist is configured, every installed distribution must match at least one active `allowed_distributions` rule. Multiple rules for one canonical distribution name are alternatives: an unconstrained rule allows any version; constrained rules allow versions satisfying at least one specifier. Marker-conditioned rules authorize a package only when their marker evaluates true for the inspected environment. A rule whose marker is false does not authorize the installed package; it is reported as not allowlisted unless another active rule covers it. An unparseable installed version under a constrained allowlist is an incomplete evaluation, never an implicit allow or deny.

`whypip policy check` evaluates the rules against the current environment, while `--venv` inspects a foreign environment using metadata only. `--config` selects an explicit policy file. The `whypip.policy.v1` report separates required, forbidden and allowlist findings, includes rule counts (including `allowed_rule_count` from v1.6.0), and keeps inspection warnings distinct from marker warnings. Exit status `1` is returned for rule violations, an empty/unconfigured policy, or incomplete evaluation; status `2` indicates an invalid configuration or inspection failure. An empty policy never reports PASS. The operation is read-only and never installs or removes packages.

The policy reader supports scalar values and one-dimensional string arrays using the standard library, preserving Python 3.9 compatibility without a TOML runtime dependency. Its supported TOML subset is deliberately explicit; unknown keys and unsupported values fail rather than being ignored.

## Dependency graph policy constraints

The policy engine can enforce max_dependency_depth and forbid_dependency_cycles against active unconditional dependency edges. Maximum depth is the number of edges in the DAG after every strongly connected component (SCC) is collapsed to a single vertex. This keeps the depth metric finite and deterministic even when the original graph contains cycles. A chain application → framework → runtime therefore has depth 2. The cycle count is reported independently whether or not cycles are forbidden; when forbid_dependency_cycles=true, every multi-node cyclic SCC and every singleton self-loop produces a finding.

The SCC algorithm and topological-depth pass are iterative and deterministic; they do not recurse or import a third-party graph library. Graph findings share the existing whypip.policy.v1 contract and fail the policy with exit status 1. The additive summary fields are graph_cycle_count, maximum_dependency_depth, maximum_dependency_depth_limit, and forbid_dependency_cycles.

## Missing dependency integrity policies

The graph records unresolved references as `MissingDependency(source, target, extra)`. A `None` extra denotes an unconditional required dependency; a non-empty extra identifies a reference which applies to a provided optional extra. Policy evaluation always counts these groups independently as `missing_required_dependency_count` and `missing_optional_dependency_count`. `forbid_missing_required_dependencies` and `forbid_missing_optional_dependencies` independently turn the corresponding group into `missing-required-dependency` or `missing-optional-dependency` findings. A policy which enables only the required flag may therefore pass with unresolved optional documentation/test extras while still exposing their count.

The two flags are available for current and metadata-only foreign environments. Installed metadata does not reveal which extras were selected by the installer; consequently, enabling `forbid_missing_optional_dependencies` evaluates every missing reference conditioned on a provided extra, not only extras known to have been requested. The optional rule is disabled by default and should be enabled only when every declared extra is in policy scope. The flags are strict booleans in TOML and the public Python API; direct non-boolean values fail with `PolicyConfigurationError`. The `whypip.policy.v1` summary adds the two counts and two configured flags without reinterpreting existing fields. `PolicyReport` appends these as defaulted fields to preserve positional construction compatibility.

## Foreign virtual-environment boundary

Foreign venv discovery reads `pyvenv.cfg` and distribution metadata from venv-local site-packages directories. It never activates or executes the target interpreter and never imports target packages. It reads path-only `.pth` entries only when they resolve inside the selected venv. Executable `.pth` lines and external paths are excluded and surfaced as warnings.

When system site-packages are enabled, they are not automatically added to the target scan. The report warns that the resulting snapshot omits base-interpreter distributions. Target Python marker values come from `pyvenv.cfg`; OS/platform marker values reflect the host on which whypip is running. Missing implementation or patch-version details are separated into marker warnings, so they do not falsely fail a RECORD byte-budget check. Unknown target details are not inferred by executing the target interpreter.
