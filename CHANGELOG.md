# Changelog

All notable changes to whypip are documented here.

## [0.1.0] — Unreleased

### Added

- Standard-library-only runtime package for Python 3.9+ and the whypip console entry point.
- PEP 503 distribution-name canonicalization.
- PEP 508 environment-marker tokenizer, parser and evaluator, including version-operator behavior and extra contexts.
- Development-only differential tests against packaging; no packaging runtime dependency.
- Deterministic dependency graph, strongly connected component root detection, active dependency paths and optional-extra references.
- Human-readable environment summary and explanations with versioned JSON output.
- Stable CLI exit codes and both console-script and python -m invocation.
- CI matrix for Linux, Windows and Intel macOS across Python 3.9–3.13.
- Wheel/sdist validation, clean wheel installation, and PyPI Trusted Publishing workflow.
