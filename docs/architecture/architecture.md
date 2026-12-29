# whypip architecture

## Product boundary

whypip is an offline-first CLI for inspecting Python distribution metadata and source imports. The installed runtime must depend only on the Python standard library. Build backends and development tools are intentionally separate from runtime requirements.

## Package boundaries

- `cli`: argument parsing, command routing, stable exit codes and process boundary.
- `graph`: installed distribution snapshot, PEP 503 name canonicalization, dependency edge extraction and root-to-target path discovery.
- `markers`: parser/evaluator for the PEP 508 environment-marker grammar. Environment-specific branches are evaluated against the active interpreter; `extra`-conditioned edges remain distinguishable from unconditional active edges.
- `render`: deterministic JSON and human-readable output; rendering does not mutate the graph.
- `versions`: standard-library PEP 440 version parsing, ordering and specifier matching. `doctor`: METADATA/RECORD validation, dependency health checks, and conservative root-evidence assessment.
- `slim`: RECORD-based logical file accounting, shared-file de-duplication, dependency-closure reclaimable estimates, optional isolated import-time profiling and a fail-closed footprint budget gate.
- Future module: `ast_sync`.

## Dependency graph semantics

Edges point from a requiring distribution to its dependency. A root is a source strongly-connected component in the condensed graph (not merely a node with zero in-degree); this permits environments containing dependency cycles. A reported explanation is a simple path from a source component to the requested distribution. Paths are deterministic and bounded to protect users from combinatorial output; truncation is reported explicitly rather than silently.

PEP 503 canonicalization collapses runs of separators and lowercases names. PyYAML and pyyaml are equivalent; py_yaml canonicalizes to py-yaml. When an installed requirement explicitly requests a package extra, whypip propagates that context. Otherwise, install-time extra selection is unknown and extra-conditioned requirements remain separate conditional references. The tool does not infer selected extras or invent multi-hop paths from them.

## Doctor and root-evidence contract

`doctor` reads installed distribution metadata and RECORD entries without importing third-party packages or modifying the environment. It checks active `Requires-Dist` entries against installed names and PEP 440 versions, reports duplicate metadata, and validates recorded file existence, size and hashes. Diagnostic results use the independent `whypip.doctor.v1` JSON schema.

A present `*.dist-info/REQUESTED` file is positive evidence that a distribution was explicitly requested. Active dependencies reachable from such a root are classified as dependencies. Absence or unreadability of the marker does not prove orphan status: the result is `unknown`. No package is automatically removed and the diagnostic does not generate a removal command from unknown evidence.

## Error and exit contract

- `0`: successful inspection; requested distribution exists and output is complete, or environment summary succeeded.
- `1`: requested distribution is not installed or a future diagnostic finding is present.
- `2`: invalid CLI input, malformed/unreadable installed metadata, or inspection failure.

The JSON contract includes a schema version and stable ordering. It excludes nondeterministic timestamps and absolute file ordering where they are not part of the requested result.

## Compatibility

The source targets Python 3.9. Newer standard-library APIs must have explicit fallbacks when the project supports 3.9. The active environment is inspected without importing third-party distributions.


## Disk footprint semantics

`slim` counts the current logical byte size of files referenced by installed `RECORD` entries. File identity is de-duplicated by filesystem device/inode where available, with a normalized resolved-path fallback. Per-distribution exclusive and shared claims are reported separately; environment-wide unique footprint counts each file identity once.

Transitive reclaimable estimates are emitted only for packages with positive `REQUESTED` evidence that are singleton source components. The target dependency closure is reduced by every other source component's reachable set. A file contributes only when every distribution claiming that file belongs to the reduced closure. This deliberately excludes ambiguous roots, dependency cycles, and files still claimed outside the candidate closure. Estimates do not imply that removal is safe and are not converted into package-manager commands.

The `--max-mb` gate applies to the environment-wide unique RECORD footprint. Any coverage warning makes accounting incomplete and fails the gate, even when the observed byte count is below the requested limit.

Import-time profiling runs recorded top-level modules in a separate `sys.executable -I -X importtime` process. This prevents the profiler from inheriting `PYTHONPATH` and user-site settings, but it is not a security sandbox: the imported package's code executes with the current user's permissions.
