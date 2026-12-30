# Release and CI policy

## Pull requests

Every pull request targeting `main` must pass the mandatory Linux/Windows test matrix: Ubuntu and Windows crossed with Python 3.9, 3.10, 3.11, 3.12 and 3.13. Static quality/security checks, deterministic-output checks, build validation and a clean wheel-install smoke test are also required. The required branch-protection context is `PR Gate`.

Intel macOS (`x86_64`) compatibility is tested separately by `.github/workflows/macos-compat.yml` across Python 3.9–3.13. That workflow runs after updates to `main`, on release-tag pushes, weekly, and on manual dispatch. It is intentionally not a required PR check: hosted-runner capacity must not block ordinary development or merges. Its result remains visible as a separate compatibility signal; a queued or cancelled job is not a passing test.

No code change reaches main without a pull request and successful required checks. The OS/Python matrix calls the shared scripts/ci_test.py contract, also used by the local staged-index preflight. This keeps unit tests, installed CLI JSON schemas, dependency sync, stable API, and foreign-venv smoke checks in one executable test sequence.

## Releases

A release tag `vX.Y.Z` may be published only when its exact commit is merged into `main` and the mandatory Linux/Windows test matrix and release quality/security gate pass. The release workflow validates tag/metadata equality, verifies the tag commit is on main, runs the test matrix and quality/security gates, smoke-tests the stable public API (including `check_policy`), the graph and policy CLIs, metadata-only foreign-venv inspection, and the versioned `whypip.doctor.v1`, `whypip.slim.v1`, `whypip.imports.v1`, `whypip.sync.v1` and `whypip.policy.v1` JSON commands, including configured allowlist, graph-depth/cycle and missing-dependency integrity checks, rebuilds and verifies wheel and sdist, asserts there are no runtime `Requires-Dist` fields, and publishes with PyPI Trusted Publishing (OIDC). It then creates a GitHub Release with the distributions. No PyPI API token is stored in GitHub Secrets.

The release workflow supports both tag pushes and manual dispatch against an existing release tag. Manual dispatch is used to retry a release without moving or recreating its tag.

Intel macOS compatibility runs independently on release tags. It is not a publication prerequisite, so temporary macOS hosted-runner shortages cannot block a release after the mandatory checks pass. Any macOS test failure remains visible and must be triaged as a compatibility defect; infrastructure cancellation or lack of a runner must not be reported as a successful test.

## Runtime dependency invariant

`project.dependencies` must remain empty. Development tools are installed only by CI/local validation and are not included as runtime or optional package dependencies.
