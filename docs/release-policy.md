# Release and CI policy

## Pull requests

Every pull request targeting `main` must pass the complete OS/Python test matrix: Ubuntu, Windows and Intel macOS (`x86_64`) crossed with Python 3.9, 3.10, 3.11, 3.12 and 3.13. Native Apple Silicon runners are intentionally out of scope. Static quality/security checks, deterministic-output checks, build validation and a clean wheel-install smoke test are required on every PR.

No code change reaches `main` without a pull request and passing required checks. A maintainer review is required before merge.

## Releases

A release tag `vX.Y.Z` may be created only after its exact commit is merged into `main` and the PR matrix passed. The release workflow validates tag/metadata equality, rebuilds and verifies wheel and sdist, asserts there are no runtime `Requires-Dist` fields, and publishes with PyPI Trusted Publishing (OIDC). It then creates a GitHub Release with the distributions. No PyPI API token is stored in GitHub Secrets.

## Runtime dependency invariant

`project.dependencies` must remain empty. Development tools are installed only by CI/local validation and are not included as runtime or optional package dependencies.
