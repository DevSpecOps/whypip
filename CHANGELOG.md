# Changelog

All notable changes to whypip are documented here.

## [Unreleased]

## [0.2.0] — 2026-12-29

### Added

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
