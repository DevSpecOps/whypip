# whypip

[![CI](https://github.com/DevSpecOps/whypip/actions/workflows/ci.yml/badge.svg)](https://github.com/DevSpecOps/whypip/actions/workflows/ci.yml)
[![Intel macOS Compatibility](https://github.com/DevSpecOps/whypip/actions/workflows/macos-compat.yml/badge.svg)](https://github.com/DevSpecOps/whypip/actions/workflows/macos-compat.yml)
[![PyPI](https://img.shields.io/pypi/v/whypip)](https://pypi.org/project/whypip/)
[![Python](https://img.shields.io/pypi/pyversions/whypip)](https://pypi.org/project/whypip/)
[![License](https://img.shields.io/pypi/l/whypip)](LICENSE)

**A zero-runtime-dependency Python dependency graph inspector and virtual-environment diagnostic CLI for Python 3.9+.**

whypip explains why a distribution is installed by tracing dependency paths from environment roots to a requested package. The roadmap adds environment health diagnostics, orphan detection, disk-footprint analysis and AST-based import synchronization.

> **Zero runtime dependencies are a release invariant.** The installed application uses only the Python standard library. Build, test, lint and security tools are development-only and are never declared as runtime dependencies.

## Status

The project is under active development. The first implementation milestone is v0.1.0 (dependency graph, environment markers, deterministic JSON and CLI). The v0.1.0 release is prepared for publication through the PyPI Trusted Publishing workflow.

## CI and release validation

Pull requests and PyPI publication require the Ubuntu and Windows test matrix on Python 3.9–3.13, plus the quality/security and wheel-validation gate. Intel macOS (x86_64) compatibility is checked separately on updates to main, on release tags, weekly, and on manual dispatch. The macOS workflow covers Python 3.9–3.13 but does not block pull-request merges or publication when hosted runners are unavailable. A queued or cancelled macOS job is an infrastructure outcome, not a passing test. See the [release policy](docs/release-policy.md).

## Development install

    git clone https://github.com/DevSpecOps/whypip.git
    cd whypip
    uv sync --group dev
    uv run bash scripts/validate.sh

For a local package install before the first PyPI publication:

    python -m pip install --no-deps .

## Usage

    # Summarize the active Python environment
    whypip

    # Explain why an installed distribution is present
    whypip numpy

    # Emit deterministic, versioned JSON
    whypip numpy --json

    # Bound the number of dependency paths
    whypip numpy --max-paths 32

    # Module invocation
    python -m whypip numpy

The JSON output uses a versioned schema identifier, stable key ordering and deterministic package/path ordering. It does not include a wall-clock timestamp.

## Dependency and extras semantics

A root is a source strongly connected component in the condensed dependency graph. This also handles dependency cycles. whypip reports simple root-to-target paths and makes path truncation explicit.

PEP 503 canonicalization collapses runs of separators into a single hyphen and lowercases the result. For example, PyYAML and pyyaml are equivalent; py_yaml canonicalizes to py-yaml.

When an installed requirement explicitly requests a package extra, whypip propagates that extra context through the graph. Otherwise, installed metadata cannot reliably prove which extras were selected at installation time. Those conditional references are shown separately rather than presented as certain active dependency paths.

## Exit codes

- 0: environment summary succeeded or the requested distribution is installed.
- 1: the requested distribution is not installed (future diagnostic findings also use this code).
- 2: invalid CLI input or an environment inspection error.

## Runtime contract

The wheel declares Requires-Python >=3.9 and an empty Requires-Dist set. Tests use packaging as a development-only oracle for PEP 508 marker behavior; it is not imported by the runtime package and is never installed as a whypip dependency.

## Roadmap

- v0.1.0 — dependency graph, PEP 503 names, PEP 508 markers, JSON and CLI.
- v0.2.0 — PEP 440, doctor, metadata/RECORD integrity and orphan detection.
- v0.3.0 — RECORD disk accounting and import-time profiling.
- v0.4.0 — AST import inventory and dependency synchronization.
- v1.0.0 — stable API, JSON schema, policy configuration and foreign-venv inspection.

See the detailed roadmap, architecture and release policy in docs/.

## License

MIT. See LICENSE.
