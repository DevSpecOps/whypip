# whypip architecture

## Product boundary

whypip is an offline-first CLI for inspecting Python distribution metadata and source imports. The installed runtime must depend only on the Python standard library. Build backends and development tools are intentionally separate from runtime requirements.

## Package boundaries

- `cli`: argument parsing, command routing, stable exit codes and process boundary.
- `graph`: installed distribution snapshot, PEP 503 name canonicalization, dependency edge extraction and root-to-target path discovery.
- `markers`: parser/evaluator for the PEP 508 environment-marker grammar. Environment-specific branches are evaluated against the active interpreter; `extra`-conditioned edges remain distinguishable from unconditional active edges.
- `render`: deterministic JSON and human-readable output; rendering does not mutate the graph.
- Future modules: `versions` (PEP 440), `doctor`, `disk`, and `ast_sync`.

## Dependency graph semantics

Edges point from a requiring distribution to its dependency. A root is a source strongly-connected component in the condensed graph (not merely a node with zero in-degree); this permits environments containing dependency cycles. A reported explanation is a simple path from a source component to the requested distribution. Paths are deterministic and bounded to protect users from combinatorial output; truncation is reported explicitly rather than silently.

Installed metadata does not record which extras a user originally selected. Therefore, an `extra == "name"` requirement must not be presented as an unconditional installed dependency. Extra-conditioned requirements are retained as optional metadata and reported separately.

## Error and exit contract

- `0`: successful inspection; requested distribution exists and output is complete, or environment summary succeeded.
- `1`: requested distribution is not installed or a future diagnostic finding is present.
- `2`: invalid CLI input, malformed/unreadable installed metadata, or inspection failure.

The JSON contract includes a schema version and stable ordering. It excludes nondeterministic timestamps and absolute file ordering where they are not part of the requested result.

## Compatibility

The source targets Python 3.9. Newer standard-library APIs must have explicit fallbacks when the project supports 3.9. The active environment is inspected without importing third-party distributions.
