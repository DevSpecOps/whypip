# whypip

[![CI](https://github.com/DevSpecOps/whypip/actions/workflows/ci.yml/badge.svg)](https://github.com/DevSpecOps/whypip/actions/workflows/ci.yml)
[![Intel macOS Compatibility](https://github.com/DevSpecOps/whypip/actions/workflows/macos-compat.yml/badge.svg)](https://github.com/DevSpecOps/whypip/actions/workflows/macos-compat.yml)
[![PyPI](https://img.shields.io/pypi/v/whypip)](https://pypi.org/project/whypip/)
[![Python](https://img.shields.io/pypi/pyversions/whypip)](https://pypi.org/project/whypip/)
[![License](https://img.shields.io/pypi/l/whypip)](LICENSE)

**A zero-runtime-dependency Python dependency graph inspector and virtual-environment diagnostic CLI for Python 3.9+.**

whypip explains why a distribution is installed by tracing dependency paths from environment roots to a requested package. It also provides environment diagnostics and RECORD-based disk-footprint estimates; AST-based import inventory and dependency synchronization are the next development milestone.

> **Zero runtime dependencies are a release invariant.** The installed application uses only the Python standard library. Build, test, lint and security tools are development-only and are never declared as runtime dependencies.

## Status

The current PyPI release is v0.1.0; install it with `python -m pip install whypip`. The `main` branch contains the v0.2 feature set (environment diagnostics through `whypip doctor`, PEP 440 version/specifier evaluation and conservative root-evidence assessment) and the v0.3 feature set (`whypip slim` disk-footprint analysis). Merging features into `main` does not publish a PyPI release: versioned releases are tagged and published separately after the release verification gates pass.

## CI and release validation

Pull requests and PyPI publication require the Ubuntu and Windows test matrix on Python 3.9–3.13, plus the quality/security and wheel-validation gate. Intel macOS (x86_64) compatibility is checked separately on updates to main, on release tags, weekly, and on manual dispatch. The macOS workflow covers Python 3.9–3.13 but does not block pull-request merges or publication when hosted runners are unavailable. A queued or cancelled macOS job is an infrastructure outcome, not a passing test. See the [release policy](docs/release-policy.md).

## Installation

Requires Python 3.9 or newer. Install the published package from PyPI:

```bash
python -m pip install whypip
```

## Development setup

Clone the repository and synchronize its development environment:

```bash
git clone https://github.com/DevSpecOps/whypip.git
cd whypip
uv sync --group dev
uv run bash scripts/validate.sh
```

`uv sync` creates `.venv` when it does not exist, installs whypip as an editable project, and installs the `dev` dependency group from `pyproject.toml` / `uv.lock`.

## Usage

    # Summarize the active Python environment
    whypip

    # Explain why an installed distribution is present
    whypip numpy

    # Emit deterministic, versioned JSON
    whypip numpy --json

    # Bound the number of dependency paths
    whypip numpy --max-paths 32

    # Diagnose dependencies, installed metadata and RECORD file integrity
    whypip doctor

    # Emit the versioned diagnostic report; --strict also fails on warnings
    whypip doctor --json
    whypip doctor --strict

    # Limit diagnostic findings to one distribution
    whypip doctor requests

    # Inspect RECORD-based disk footprint and shared files
    whypip slim
    whypip slim requests
    whypip slim --json

    # Enforce a 500 decimal-MB environment footprint budget
    whypip slim --max-mb 500

    # Explicitly profile import time for a trusted installed package
    whypip slim requests --profile-imports

    # Inventory imports without executing project code
    whypip imports .
    whypip imports . --json

    # Check runtime and development dependency declarations
    whypip sync --check .
    whypip sync --check . --json

    # Module invocation
    python -m whypip numpy

The graph JSON output uses a versioned schema identifier, stable key ordering and deterministic package/path ordering. `whypip doctor --json` uses the independent `whypip.doctor.v1` schema; `whypip slim --json` uses `whypip.slim.v1`. The reports do not include a wall-clock timestamp.

## Dependency and extras semantics

A root is a source strongly connected component in the condensed dependency graph. This also handles dependency cycles. whypip reports simple root-to-target paths and makes path truncation explicit.

PEP 503 canonicalization collapses runs of separators into a single hyphen and lowercases the result. For example, PyYAML and pyyaml are equivalent; py_yaml canonicalizes to py-yaml.

When an installed requirement explicitly requests a package extra, whypip propagates that extra context through the graph. Otherwise, installed metadata cannot reliably prove which extras were selected at installation time. Those conditional references are shown separately rather than presented as certain active dependency paths.

## Import inventory and dependency synchronization

**whypip imports** scans Python source with the AST and reports import locations, runtime/development area, and module-to-distribution mappings. It never imports or executes project source files. Literal calls to dynamic import functions are resolved when possible; expressions whose module names depend on runtime values are listed separately as unresolved dynamic imports.

The mapping uses Python's installed module-to-distribution metadata where available. On Python 3.9, where that API is unavailable, whypip falls back to distribution top-level metadata and RECORD paths. Namespace packages may map to multiple distributions; ambiguous and unmapped names remain explicit rather than being guessed.

**whypip sync --check** compares imports from runtime source with project dependencies and imports from tests/scripts or TYPE_CHECKING blocks with the dev dependency group. Runtime dependencies also satisfy development imports, so they do not need to be duplicated in the dev group. Declared dependencies that are not directly imported are not treated as errors because build, lint and CI tools may be invoked from shell scripts.

The check is read-only. It returns a failure when a statically discovered dependency is undeclared, a module cannot be mapped unambiguously, the source scan has errors, a non-literal dynamic import prevents a complete result, or runtime dependencies are declared dynamically and therefore cannot be verified. It does not rewrite pyproject.toml or install packages. JSON output uses the whypip.imports.v1 and whypip.sync.v1 schemas.

## Environment diagnostics and orphan evidence

`whypip doctor` validates installed METADATA and RECORD entries, checks active requirements for missing or incompatible distributions, detects duplicate distribution metadata, and compares recorded file sizes and hashes with installed files. It does not modify the environment or uninstall anything.

Orphan assessment deliberately treats `*.dist-info/REQUESTED` as positive evidence that an installer explicitly requested a distribution. Packages reachable from those roots through active requirements are reported as dependencies. A missing marker is not proof of an orphan: such packages are reported as `unknown`, not as safe removal candidates. The assessment is conservative because installers other than pip may not preserve this marker or may represent installation intent differently.

The default exit code is `1` for diagnostic errors; warnings are non-fatal unless `--strict` is set. A requested package that is not installed also returns `1`; inspection failures return `2`.

## Disk footprint and import-time profiling

`whypip slim` reads installed `RECORD` entries and measures the current logical size of each referenced file. A shared file is counted once in the environment-wide unique footprint, while per-distribution output separates exclusive and shared claims. These are logical file sizes, not allocated filesystem blocks; files absent from `RECORD`, generated caches, and untracked files are outside the estimate. Missing or malformed `RECORD` data is reported as a coverage warning.

The transitive reclaimable estimate is deliberately conservative. A package must have positive `REQUESTED` root evidence and be a singleton source component. Dependencies reachable from another graph root are excluded, and shared files are reclaimable only when every distribution claiming them is inside the candidate dependency closure. Unknown roots and dependency cycles receive no transitive reclaimable estimate. This is an estimate, not an uninstall recommendation; whypip never removes packages or generates uninstall commands.

`--max-mb` compares the environment-wide unique `RECORD` footprint against a decimal-megabyte budget (1 MB = 1,000,000 bytes). It returns exit code `1` when the limit is exceeded or when accounting is incomplete, so an incomplete scan cannot pass a budget gate.

`--profile-imports` requires a package argument and explicitly runs its recorded top-level import modules in a separate interpreter using `-I -X importtime`, with a 30-second timeout. Importing a package executes its code. Isolated mode is not a sandbox: use this option only for packages and environments you trust.

## Exit codes

- `0`: the requested graph query or environment summary succeeded; `doctor` found no errors (warnings are non-fatal by default).
- `1`: a requested distribution is not installed, doctor reports errors, strict doctor finds warnings, slim exceeds or cannot complete its budget gate, imports finds source-scan issues, or sync --check finds a mismatch/incomplete analysis.
- `2`: invalid CLI input or an environment inspection failure.

## Runtime contract

The wheel declares Requires-Python >=3.9 and an empty Requires-Dist set. Tests use packaging as a development-only oracle for PEP 508 marker behavior; it is not imported by the runtime package and is never installed as a whypip dependency.

## Roadmap

- v0.1.0 — dependency graph, PEP 503 names, PEP 508 markers, JSON and CLI (published on PyPI).
- v0.2.0 — PEP 440, doctor, metadata/RECORD integrity and conservative REQUESTED-based dependency assessment (implemented on `main`).
- v0.3.0 — `slim` RECORD disk accounting, shared-file handling, conservative transitive estimates, import-time profiling and a fail-closed `--max-mb` gate (implemented on `main`).
- v0.4.0 — AST import inventory and dependency synchronization (in development).
- v1.0.0 — stable API, JSON schema, policy configuration and foreign-venv inspection.

See the detailed roadmap, architecture and release policy in docs/.

## License

MIT. See LICENSE.
