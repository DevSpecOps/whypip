# Contributing

1. Start from an up-to-date `main`.
2. Create a focused branch (`feature/...`, `fix/...`, or `docs/...`).
3. Keep runtime code standard-library-only and Python 3.9 compatible.
4. Add tests for behavior and failure cases; use external packages only as development/test oracles, never as runtime imports.
5. Run `bash scripts/validate.sh` before pushing.
6. Push the branch and open a pull request into `main`.
7. Do not merge until all required CI checks pass and the PR has been reviewed.

Do not commit credentials, local environment files, generated build artifacts or `.workstate/` evidence.
