# whypip

[![CI](https://github.com/DevSpecOps/whypip/actions/workflows/ci.yml/badge.svg)](https://github.com/DevSpecOps/whypip/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/whypip)](https://pypi.org/project/whypip/)
[![Python](https://img.shields.io/pypi/pyversions/whypip)](https://pypi.org/project/whypip/)
[![License](https://img.shields.io/pypi/l/whypip)](LICENSE)

**A zero-runtime-dependency Python dependency graph inspector and virtual-environment diagnostic CLI for Python 3.9+.**

`whypip` explains why a distribution is installed by tracing dependency paths from environment roots to the requested package. The roadmap adds environment health diagnostics, orphan detection, disk-footprint analysis and AST-based import synchronization.

> **Zero runtime dependencies are a release invariant.** The installed application uses only the Python standard library. Build, test, lint and security tools are development-only and are never declared as runtime dependencies.

## Status

The project is under active development. The first implementation milestone is `v0.1.0` (dependency graph, environment markers, deterministic JSON and CLI). Future milestones are described in [the roadmap](docs/architecture/roadmap.md).

## Planned installation

```bash
python -m pip install whypip
whypip --help
```

The PyPI distribution will be published after the v0.1.0 release gate has passed. Until then, install from a checked-out source tree using the development instructions in [CONTRIBUTING.md](CONTRIBUTING.md).

## Design principles

- Python 3.9+; standard-library-only runtime.
- Fully offline inspection of the active Python environment.
- Explainable dependency paths, not just a flat package list.
- Stable exit codes: `0` clean/success, `1` findings, `2` usage or inspection error.
- Deterministic, machine-readable JSON for CI and automation.
- Cross-platform testing on Linux, Windows and Intel macOS for every pull request.
- Changes reach `main` through reviewed pull requests.

## License

MIT. See [LICENSE](LICENSE).
