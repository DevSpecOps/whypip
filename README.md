# whypip

[![CI](https://github.com/DevSpecOps/whypip/actions/workflows/ci.yml/badge.svg)](https://github.com/DevSpecOps/whypip/actions/workflows/ci.yml)
[![Intel macOS Compatibility](https://github.com/DevSpecOps/whypip/actions/workflows/macos-compat.yml/badge.svg)](https://github.com/DevSpecOps/whypip/actions/workflows/macos-compat.yml)
[![PyPI](https://img.shields.io/pypi/v/whypip)](https://pypi.org/project/whypip/)
[![Python](https://img.shields.io/pypi/pyversions/whypip)](https://pypi.org/project/whypip/)
[![License](https://img.shields.io/pypi/l/whypip)](LICENSE)

**A zero-runtime-dependency Python dependency and environment inspector with a stable CLI and Python API for Python 3.9+.**

whypip explains why a distribution is installed by tracing dependency paths from environment roots to a requested package. It also renders the full dependency graph as Unicode/ANSI trees or Graphviz DOT, compares foreign virtual environments, provides environment-health diagnostics, RECORD-based disk-footprint estimates, and AST-based import inventory with dependency synchronization and policy enforcement, including installed-distribution allowlists and missing-dependency integrity checks.

> **Zero runtime dependencies are a release invariant.** The installed application uses only the Python standard library. Build, test, lint and security tools are development-only and are never declared as runtime dependencies.

## Status

Install the latest stable release from PyPI with `python -m pip install whypip`. The stable CLI and top-level Python API provide dependency-graph inspection and visualization, foreign-environment comparison, PEP 440 and environment-health diagnostics, RECORD-based disk-footprint analysis, AST-based import inventory, dependency synchronization, required/forbidden dependency policy, installed-distribution allowlists and missing-reference integrity rules, and metadata-only inspection of foreign virtual environments. Runtime dependencies remain empty.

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
bash scripts/install-git-hooks.sh
uv run bash scripts/validate.sh
```

The development sync command creates .venv when absent, installs whypip as an editable project, and installs the dev dependency group from pyproject.toml / uv.lock. The hook installer configures the repository-local pre-commit hook. It validates the exact staged index in a temporary checkout, runs the shared GitHub CI contract on CPython 3.9–3.13, then runs the full quality/build/wheel validator. It requires uv and actionlint; the first run also provisions the supported Python interpreters.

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

    # Inspect another virtual environment without activating it
    whypip --venv /path/to/.venv --json
    whypip doctor --venv /path/to/.venv --json
    whypip slim --venv /path/to/.venv --json

    # Visualize the installed dependency graph
    whypip graph
    whypip graph --root fastapi
    whypip graph --root fastapi --no-color
    whypip graph --root fastapi --ascii
    whypip graph --root setuptools
    whypip graph --root setuptools --include-optional
    whypip graph --root fastapi --format dot > dependencies.dot
    whypip graph --format json
    whypip graph --venv /path/to/.venv --root fastapi

    # Check dependency policy against the current environment
    whypip policy check
    whypip policy check --json
    whypip policy check --venv /path/to/.venv --config /path/to/pyproject.toml

    # Compare dependency graph structure in two environments
    whypip graph-diff /path/to/.venv-dev /path/to/.venv-prod
    whypip graph-diff /path/to/.venv-dev /path/to/.venv-prod --json
    whypip graph-diff /path/to/.venv-dev /path/to/.venv-prod --fail-on-diff

    # Compare two virtual environments using metadata only
    whypip compare /path/to/.venv-dev /path/to/.venv-prod
    whypip compare /path/to/.venv-dev /path/to/.venv-prod --json
    whypip compare /path/to/.venv-dev /path/to/.venv-prod --fail-on-diff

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

The environment summary uses `whypip.summary.v1`; `whypip graph --format json` uses `whypip.graph.v1`; doctor, slim and comparison use `whypip.doctor.v1`, `whypip.slim.v1` and `whypip.compare.v1`. These reports use deterministic ordering and do not include a wall-clock timestamp.

## Dependency graph visualization

`whypip graph` renders the installed graph using the same `DependencyGraph` model as dependency explanations. Edges point from the package that declares a requirement to the required package. `--root PACKAGE` limits the view to that package and its active dependency closure.

The default tree uses Unicode connectors when the output encoding supports them and falls back to ASCII automatically on legacy consoles. ANSI color is enabled automatically only for an interactive terminal; `NO_COLOR` disables it. Use `--color` or `--no-color` to override detection, and `--ascii` for terminals or logs that cannot display tree characters. Shared dependencies are marked as already expanded, cycles are explicitly identified, and source strongly-connected components are retained as graph roots.

By default, optional extra-conditioned requirements are compacted per owning package into an `Optional extras` summary, for example `docs (12 optional requirements)`. They are not expanded into dozens of speculative missing-package lines. The tree summary separates installed optional references, missing required dependencies and missing optional dependencies so that extras do not make an otherwise healthy environment look broken.

Use `--include-optional` to expand every optional installed and missing requirement in the terminal tree. This flag affects only the human-readable tree: JSON and Graphviz DOT always retain the complete graph, including optional and missing optional edges, regardless of the flag. Extras remain conditional because installed metadata cannot prove which extras were selected during installation.

Use `--format json` for the versioned `whypip.graph.v1` interchange schema or `--format dot` to export Graphviz DOT. Both formats are generated from the same graph model; Graphviz is not a runtime dependency.

## Dependency graph diff

`whypip graph-diff LEFT RIGHT` compares two foreign virtual environments by building a metadata-only graph for each side. It reports added, removed and changed package nodes; added and removed active edges; conditional extra edges; and added or resolved missing requirements. Node versions use PEP 440 equality, package names use canonical distribution names, and non-PEP 440 versions are compared as exact text with an explicit completeness warning.

The report also compares source strongly-connected components and incoming parent sets for shared dependencies. A change from two requiring packages to one is therefore visible as a shared-relationship change as well as an edge removal. Platform and Python marker evaluation is performed independently using each target environment's recorded marker context; marker warnings are retained in the report.

`--format` is intentionally unnecessary: use `--json` for the deterministic `whypip.graph-diff.v1` schema. `--fail-on-diff` returns 1 for structural changes or incomplete metadata coverage; `--strict` additionally treats marker warnings as failures. The command inspects foreign environments without activation or target-interpreter execution.

## Dependency and extras semantics

A root is a source strongly connected component in the condensed dependency graph. This also handles dependency cycles. whypip reports simple root-to-target paths and makes path truncation explicit.

PEP 503 canonicalization collapses runs of separators into a single hyphen and lowercases the result. For example, PyYAML and pyyaml are equivalent; py_yaml canonicalizes to py-yaml.

When an installed requirement explicitly requests a package extra, whypip propagates that extra context through the graph. Otherwise, installed metadata cannot reliably prove which extras were selected at installation time. Those conditional references are shown separately rather than presented as certain active dependency paths.

## Python API

The stable programmatic entry points are exported from the top-level `whypip` package:

```python
from whypip import (
    Policy,
    check_policy,
    compare_venvs,
    diff_dependency_graphs,
    diff_venv_graphs,
    inspect_doctor,
    inspect_graph,
    inspect_slim,
    inspect_venv,
)

# Inspect the active interpreter (metadata only)
graph = inspect_graph()
doctor = inspect_doctor()
slim = inspect_slim()

# Inspect another venv without activation or target-package imports
snapshot = inspect_venv("/path/to/.venv")
comparison = compare_venvs("/path/to/.venv-dev", "/path/to/.venv-prod")
graph_diff = diff_venv_graphs("/path/to/.venv-dev", "/path/to/.venv-prod")
policy_report = check_policy(
    Policy(
        required_distributions=("requests>=2.31,<3",),
        forbidden_distributions=("pycrypto",),
        allowed_distributions=("requests>=2.31,<3", "idna>=3.6"),
    ),
    graph,
)
foreign_graph = inspect_graph(
    distributions=snapshot.distributions,
    environment=snapshot.target.marker_environment,
)
in_memory_diff = diff_dependency_graphs(graph, foreign_graph)
```

The inspection functions return `DependencyGraph`, `DoctorReport`, `SlimReport`, `VenvInspection` objects; `compare_venvs` returns `VenvComparison`; `diff_dependency_graphs` / `diff_venv_graphs` return `DependencyGraphDiff`; and `check_policy` returns `PolicyReport`.

## Policy configuration

whypip reads the optional `[tool.whypip]` table from the current project's `pyproject.toml`. Explicit CLI arguments override configured defaults. An alternate file can be selected with `--config`.

```toml
[tool.whypip]
max_paths = 128
doctor_strict = true
slim_max_mb = 500.0
required_distributions = [
  "requests>=2.31,<3",
  "idna>=3.6",
]
forbidden_distributions = [
  "pycrypto",
  "urllib3<1.26",
]
allowed_distributions = [
  "requests>=2.31,<3",
  "idna>=3.6",
  "certifi===2026.11.20",
]
max_dependency_depth = 8
forbid_dependency_cycles = true
forbid_missing_required_dependencies = true
forbid_missing_optional_dependencies = false
```

Supported settings are `max_paths` (positive integer), `doctor_strict` (boolean), `slim_max_mb` (finite non-negative decimal MB budget), `max_dependency_depth` (positive integer), `forbid_dependency_cycles`, `forbid_missing_required_dependencies`, and `forbid_missing_optional_dependencies` (booleans), plus `required_distributions`, `forbidden_distributions`, and `allowed_distributions`. All three rule arrays accept PEP 508 requirement strings, including PEP 440 version constraints and environment markers. Direct URLs, package extras and `extra` markers in policy rules are rejected because selected extras cannot be inferred from installed metadata.

When `allowed_distributions` is configured, every installed distribution must match at least one applicable rule. Multiple rules for the same package are alternatives; version specifiers constrain the installed version. A marker-conditioned rule only authorizes the package when that marker is true for the inspected environment. Inactive rules do not allow the package.

`max_dependency_depth` limits dependency hops after strongly connected components (SCCs) are collapsed into one node. For example, `application → framework → runtime` has depth 2. `forbid_dependency_cycles = true` rejects each cyclic SCC, including self-loops. Cycle count is reported independently; SCC condensation keeps depth finite even when cycles are present.

`missing_required_dependency_count` and `missing_optional_dependency_count` are always reported separately. `forbid_missing_required_dependencies = true` rejects unresolved unconditional requirements; `forbid_missing_optional_dependencies = true` rejects unresolved references declared for a provided extra (for example `extra == "docs"`). Installed METADATA does not record which extras were selected at installation time, so enabling the optional flag checks every extra declared by each installed distribution. Enable it only when all of those extras are in scope for the policy. The flags are independent, so optional documentation/test extras do not have to block a policy that only protects runtime dependencies.

Run `whypip policy check` to evaluate these rules against the current environment, or use `--venv PATH` to inspect another virtual environment without activating it. `--config PATH` selects an alternate project policy file and `--json` emits `whypip.policy.v1`. Exit status `1` means a package, allowlist, graph-structure or enabled missing-reference rule failed, no rules are configured, or evaluation was incomplete; status `2` means configuration or inspection failed. An empty policy never produces a vacuous PASS. The evaluator is read-only and never installs or removes packages. The reader uses the standard library and supports Python 3.9; it does not add a TOML parsing runtime dependency.

## Foreign virtual environments

The `--venv PATH` option is available for graph, `policy check`, `doctor`, and `slim` commands. `whypip compare LEFT RIGHT` inspects two virtual environments and reports added, removed, version-changed, and unchanged distributions. The comparison uses canonical package names and PEP 440 version equality; duplicate metadata records are counted rather than silently discarded. whypip reads `pyvenv.cfg`, environment-local `site-packages`, distribution metadata and RECORD entries directly. It does not activate the target, execute its Python interpreter, import target packages, or run executable lines from `.pth` files.

Path-only `.pth` entries are included only when they resolve inside the selected venv. External paths, symlink escapes, and executable `.pth` lines are excluded and reported as warnings. When `include-system-site-packages = true`, base-interpreter packages are not silently mixed into the report; the target is marked incomplete with a warning. Import-time profiling is not available for a foreign venv because that feature intentionally executes package code.

Python-version marker variables are derived from `pyvenv.cfg`; platform markers describe the current host running the inspection. If implementation or patch-version metadata is unavailable, it is listed separately as a marker warning in JSON and text output. The target interpreter is never executed to fill in missing values. Comparison completeness reflects metadata-coverage warnings; marker warnings are reported separately because marker evaluation does not determine whether installed distribution inventories are equal. `--strict` fails on either warning class, while `--fail-on-diff` fails when distributions differ or metadata coverage is incomplete.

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
- `1`: a requested distribution is not installed, doctor reports errors, strict doctor finds warnings, slim exceeds or cannot complete its budget gate, imports finds source-scan issues, sync --check finds a mismatch/incomplete analysis, or `compare --fail-on-diff` detects differences/incomplete metadata (`compare --strict` also fails on warnings); `graph-diff --fail-on-diff` detects structural changes/incomplete metadata and `graph-diff --strict` also fails on marker warnings.
- `2`: invalid CLI input or an environment inspection failure.

## Runtime contract

The wheel declares Requires-Python >=3.9 and an empty Requires-Dist set. Tests use packaging as a development-only oracle for PEP 508 marker behavior; it is not imported by the runtime package and is never installed as a whypip dependency.

## Roadmap

- v0.1.0 — dependency graph, PEP 503 names, PEP 508 markers, JSON and CLI (published on PyPI).
- v0.2.0 — PEP 440, doctor, metadata/RECORD integrity and conservative REQUESTED-based dependency assessment (implemented on `main`).
- v0.3.0 — `slim` RECORD disk accounting, shared-file handling, conservative transitive estimates, import-time profiling and a fail-closed `--max-mb` gate (implemented on `main`).
- v0.4.0 — AST import inventory and dependency synchronization (implemented on `main`).
- v1.0.0 — stable Python API, policy configuration, metadata-only foreign-venv inspection and compatibility guarantees (published on PyPI).
- v1.1.0 — metadata-only virtual-environment comparison, PEP 440-aware version matching and `whypip.compare.v1` JSON output (published on PyPI).
- v1.2.0 — dependency graph rendering in ANSI/Unicode terminals, plain text and Graphviz/DOT export (published on PyPI).
- v1.3.0 — structural dependency-graph comparison, shared-relationship reporting and `whypip.graph-diff.v1` output (published on PyPI).
- v1.4.0 — compact optional-extra graph summaries, `--include-optional` expansion and separate required/optional missing counts (published on PyPI).
- v1.5.0 — required/forbidden dependency policy checks, PEP 440 constraints, PEP 508 markers and `whypip.policy.v1` JSON (published on PyPI).
- v1.6.0 — installed-distribution allowlists with per-package version constraints and marker-aware authorization (published on PyPI).
- v1.7.0 — dependency graph maximum-depth and cycle policies using SCC-condensed graph structure (in development).
- v1.8.0 — separate required/optional missing-dependency counts and opt-in integrity enforcement (in development).

See the [detailed roadmap](docs/architecture/roadmap.md), [architecture](docs/architecture/architecture.md), [compatibility policy](docs/compatibility.md) and [release policy](docs/release-policy.md).

## License

MIT. See LICENSE.
