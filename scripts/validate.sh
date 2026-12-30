#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="$(cd -- "$(dirname -- "$0")/.." && pwd)"
cd "$ROOT"

export TMPDIR=/tmp
export PYTHONPATH="$ROOT/src"

for tool in uv pytest ruff mypy bandit actionlint; do
  if ! command -v "$tool" >/dev/null 2>&1; then
    printf 'FAIL: required tool not found: %s\n' "$tool" >&2
    exit 127
  fi
done

TMP_ROOT="$(mktemp -d /tmp/whypip-validation.XXXXXX)"
cleanup() {
  rm -rf "$TMP_ROOT"
}
trap cleanup EXIT

printf '\n=== UNIT AND DIFFERENTIAL TESTS ===\n'
python -c 'import packaging, pytest; print("Development test oracles: available")'
python -m pytest -q

printf '\n=== STATIC QUALITY AND SECURITY ===\n'
ruff check src tests scripts
mypy src/whypip
bandit -q -r src/whypip
python -m compileall -q src/whypip
actionlint .github/workflows/*.yml

printf '\n=== SOURCE AND WHEEL BUILD ===\n'
mkdir -p "$TMP_ROOT/dist"
uv run --no-project --python 3.11 --with build python -m build --outdir "$TMP_ROOT/dist"
uv run --no-project --python 3.11 --with twine twine check "$TMP_ROOT/dist"/*
uv run --no-project --python 3.11 --with check-wheel-contents check-wheel-contents "$TMP_ROOT/dist"/*.whl

WHEEL="$(find "$TMP_ROOT/dist" -maxdepth 1 -name '*.whl' -print -quit)"
if [[ -z "$WHEEL" ]]; then
  printf 'FAIL: build did not produce a wheel.\n' >&2
  exit 1
fi

python - "$WHEEL" <<'PY'
from email.parser import Parser
from pathlib import Path
from zipfile import ZipFile
import sys

wheel = Path(sys.argv[1])
with ZipFile(wheel) as archive:
    metadata_name = next(
        name for name in archive.namelist()
        if name.endswith(".dist-info/METADATA")
    )
    metadata = Parser().parsestr(archive.read(metadata_name).decode("utf-8"))
    assert metadata.get("Name") == "whypip"
    assert metadata.get("Version") == "1.8.0"
    assert metadata.get("Requires-Python") == ">=3.9"
    assert metadata.get_all("Requires-Dist", []) == []
    names = set(archive.namelist())
    for expected in ("whypip/doctor.py", "whypip/versions.py", "whypip/slim.py", "whypip/ast_sync.py", "whypip/environment.py", "whypip/policy.py", "whypip/api.py", "whypip/comparison.py", "whypip/graph_diff.py", "whypip/policy_check.py"):
        assert expected in names, expected
    print("Wheel contains doctor, versions, slim, ast_sync, environment, policy, API, comparison, graph-diff and policy-check modules; runtime dependencies: []")
PY

printf '\n=== CLEAN WHEEL INSTALLATION ===\n'
uv venv --python "$(command -v python)" "$TMP_ROOT/wheel-venv"
(
  cd "$TMP_ROOT"
  unset PYTHONPATH
  uv pip install --python "$TMP_ROOT/wheel-venv/bin/python" --no-deps "$WHEEL"
  uv pip check --python "$TMP_ROOT/wheel-venv/bin/python"
  "$TMP_ROOT/wheel-venv/bin/whypip" --version
  "$TMP_ROOT/wheel-venv/bin/whypip" --json
  "$TMP_ROOT/wheel-venv/bin/whypip" slim --json > "$TMP_ROOT/slim.json"
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.slim.v1"; assert "summary" in d and "packages" in d; print("Slim JSON smoke check passed")' "$TMP_ROOT/slim.json"
  mkdir -p "$TMP_ROOT/import-smoke/src"
  printf '%s\n' '[project]' 'name = "whypip-import-smoke"' 'version = "0.0.0"' 'dependencies = []' '' '[dependency-groups]' 'dev = []' > "$TMP_ROOT/import-smoke/pyproject.toml"
  printf '%s\n' 'import json' > "$TMP_ROOT/import-smoke/src/app.py"
  "$TMP_ROOT/wheel-venv/bin/whypip" imports "$TMP_ROOT/import-smoke" --json > "$TMP_ROOT/imports.json"
  "$TMP_ROOT/wheel-venv/bin/whypip" sync --check "$TMP_ROOT/import-smoke" --json > "$TMP_ROOT/sync.json"
  python -c 'import json,sys; i=json.load(open(sys.argv[1], encoding="utf-8")); s=json.load(open(sys.argv[2], encoding="utf-8")); assert i["schema_version"] == "whypip.imports.v1"; assert s["schema_version"] == "whypip.sync.v1" and s["passed"]; print("Imports and sync clean-wheel smoke checks passed")' "$TMP_ROOT/imports.json" "$TMP_ROOT/sync.json"
  VENV_ROOT="$TMP_ROOT/foreign-venv"
  "$TMP_ROOT/wheel-venv/bin/python" -m venv --without-pip "$VENV_ROOT"
  "$TMP_ROOT/wheel-venv/bin/whypip" --venv "$VENV_ROOT" --json > "$TMP_ROOT/foreign-venv.json"
  "$TMP_ROOT/wheel-venv/bin/whypip" doctor --venv "$VENV_ROOT" --json > "$TMP_ROOT/foreign-doctor.json"
  "$TMP_ROOT/wheel-venv/bin/whypip" slim --venv "$VENV_ROOT" --json > "$TMP_ROOT/foreign-slim.json"
  python -c 'import json,sys; e=json.load(open(sys.argv[1], encoding="utf-8")); d=json.load(open(sys.argv[2], encoding="utf-8")); s=json.load(open(sys.argv[3], encoding="utf-8")); assert e["environment"]["kind"] == "venv" and not e["environment"]["activated"] and not e["environment"]["target_packages_imported"]; assert d["environment"]["root"] == e["environment"]["root"]; assert s["environment"]["root"] == e["environment"]["root"]; print("Foreign venv metadata-only wheel smoke checks passed")' "$TMP_ROOT/foreign-venv.json" "$TMP_ROOT/foreign-doctor.json" "$TMP_ROOT/foreign-slim.json"
  COMPARE_LEFT="$TMP_ROOT/compare-left"
  COMPARE_RIGHT="$TMP_ROOT/compare-right"
  "$TMP_ROOT/wheel-venv/bin/python" -m venv --without-pip "$COMPARE_LEFT"
  "$TMP_ROOT/wheel-venv/bin/python" -m venv --without-pip "$COMPARE_RIGHT"
  "$TMP_ROOT/wheel-venv/bin/whypip" compare "$COMPARE_LEFT" "$COMPARE_RIGHT" --json --fail-on-diff > "$TMP_ROOT/compare.json"
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.compare.v1" and not d["summary"]["has_differences"]; print("Clean-wheel comparison CLI smoke check passed")' "$TMP_ROOT/compare.json"
  "$TMP_ROOT/wheel-venv/bin/python" - "$COMPARE_RIGHT" <<'PY'
from whypip import inspect_venv
import sys
target = inspect_venv(sys.argv[1]).target
metadata = target.site_packages[0] / "whypip-wheel-smoke-1.0.dist-info"
metadata.mkdir()
(metadata / "METADATA").write_text(
    "Metadata-Version: 2.1" + chr(10) + "Name: whypip-wheel-smoke" + chr(10) + "Version: 1.0" + chr(10),
    encoding="utf-8",
)
PY
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" compare "$COMPARE_LEFT" "$COMPARE_RIGHT" --json --fail-on-diff > "$TMP_ROOT/compare-diff.json"
  COMPARE_STATUS=$?
  set -e
  test "$COMPARE_STATUS" -eq 1
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["summary"]["added_count"] == 1; assert d["added"][0]["canonical_name"] == "whypip-wheel-smoke"; print("Clean-wheel comparison diff and exit-code smoke checks passed")' "$TMP_ROOT/compare-diff.json"
  "$TMP_ROOT/wheel-venv/bin/python" - "$COMPARE_RIGHT" <<'PY'
from pathlib import Path
from whypip import inspect_venv
import sys
site_packages = inspect_venv(sys.argv[1]).target.site_packages[0]
metadata = site_packages / "whypip-wheel-smoke-1.0.dist-info" / "METADATA"
metadata.write_text(
    "Metadata-Version: 2.1" + chr(10)
    + "Name: whypip-wheel-smoke" + chr(10)
    + "Version: 1.0" + chr(10)
    + "Requires-Dist: whypip-wheel-dependency" + chr(10),
    encoding="utf-8",
)
dependency = site_packages / "whypip-wheel-dependency-1.0.dist-info"
dependency.mkdir()
(dependency / "METADATA").write_text(
    "Metadata-Version: 2.1" + chr(10)
    + "Name: whypip-wheel-dependency" + chr(10)
    + "Version: 1.0" + chr(10),
    encoding="utf-8",
)
PY
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" graph-diff "$COMPARE_LEFT" "$COMPARE_RIGHT" --json --fail-on-diff > "$TMP_ROOT/graph-diff.json"
  GRAPH_DIFF_STATUS=$?
  set -e
  test "$GRAPH_DIFF_STATUS" -eq 1
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.graph-diff.v1"; assert d["summary"]["added_node_count"] == 2; assert d["summary"]["added_active_edge_count"] == 1; assert d["added_active_edges"][0]["source"] == "whypip-wheel-smoke" and d["added_active_edges"][0]["target"] == "whypip-wheel-dependency"; print("Clean-wheel graph diff JSON and edge smoke check passed")' "$TMP_ROOT/graph-diff.json"
  "$TMP_ROOT/wheel-venv/bin/whypip" graph --root whypip --format json > "$TMP_ROOT/graph.json"
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.graph.v1" and d["found"] and any(n["canonical_name"] == "whypip" for n in d["nodes"]); print("Clean-wheel graph JSON smoke check passed")' "$TMP_ROOT/graph.json"
  "$TMP_ROOT/wheel-venv/bin/whypip" graph --root whypip --no-color > "$TMP_ROOT/graph-tree.txt"
  python -c 'from pathlib import Path; import sys; t=Path(sys.argv[1]).read_text(encoding="utf-8"); assert "whypip==" in t and chr(27) + "[" not in t; print("Clean-wheel graph tree smoke check passed")' "$TMP_ROOT/graph-tree.txt"
  "$TMP_ROOT/wheel-venv/bin/whypip" graph --root whypip --no-color --include-optional > "$TMP_ROOT/graph-tree-optional.txt"
  python -c 'from pathlib import Path; import sys; t=Path(sys.argv[1]).read_text(encoding="utf-8"); assert "whypip==" in t and chr(27) + "[" not in t; print("Clean-wheel expanded optional tree smoke check passed")' "$TMP_ROOT/graph-tree-optional.txt"
  "$TMP_ROOT/wheel-venv/bin/whypip" graph --root whypip --format json --include-optional > "$TMP_ROOT/graph-optional.json"
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.graph.v1" and d["found"]; print("Clean-wheel full JSON is independent of optional tree flag")' "$TMP_ROOT/graph-optional.json"
  POLICY_PASS="$TMP_ROOT/policy-pass.toml"
  cat > "$POLICY_PASS" <<'TOML'
[tool.whypip]
required_distributions = ["whypip>=1.8.0,<2"]
forbidden_distributions = ["whypip-wheel-never-installed"]
TOML
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$POLICY_PASS" --json > "$TMP_ROOT/policy-pass.json"
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.policy.v1" and d["summary"]["passed"] and not d["findings"]; print("Clean-wheel dependency policy pass smoke check passed")' "$TMP_ROOT/policy-pass.json"
  POLICY_FAIL="$TMP_ROOT/policy-fail.toml"
  cat > "$POLICY_FAIL" <<'TOML'
[tool.whypip]
required_distributions = ["whypip>=99"]
forbidden_distributions = ["whypip"]
TOML
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$POLICY_FAIL" --json > "$TMP_ROOT/policy-fail.json"
  POLICY_STATUS=$?
  set -e
  test "$POLICY_STATUS" -eq 1
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.policy.v1" and d["summary"]["finding_count"] == 2 and not d["summary"]["passed"]; print("Clean-wheel policy failure and exit-code smoke check passed")' "$TMP_ROOT/policy-fail.json"
  POLICY_EMPTY="$TMP_ROOT/policy-empty.toml"
  printf '[tool.whypip]\n' > "$POLICY_EMPTY"
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$POLICY_EMPTY" --json > "$TMP_ROOT/policy-empty.json"
  POLICY_EMPTY_STATUS=$?
  set -e
  test "$POLICY_EMPTY_STATUS" -eq 1
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.policy.v1" and not d["summary"]["passed"] and not d["summary"]["complete"]; print("Clean-wheel empty policy fails-closed smoke check passed")' "$TMP_ROOT/policy-empty.json"
  POLICY_ALLOW="$TMP_ROOT/policy-allow.toml"
  "$TMP_ROOT/wheel-venv/bin/python" - "$POLICY_ALLOW" <<'PY'
import json
import sys
from pathlib import Path
from importlib import metadata
rules = [
    "{0}==={1}".format(item.metadata["Name"], item.version)
    for item in metadata.distributions()
]
assert rules
Path(sys.argv[1]).write_text(
    "[tool.whypip]\nallowed_distributions = ["
    + ", ".join(json.dumps(rule) for rule in rules)
    + "]\n",
    encoding="utf-8",
)
PY
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$POLICY_ALLOW" --json > "$TMP_ROOT/policy-allow.json"
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.policy.v1" and d["summary"]["passed"] and d["summary"]["allowed_rule_count"] > 0; print("Clean-wheel exact-version allowlist smoke check passed")' "$TMP_ROOT/policy-allow.json"
  "$TMP_ROOT/wheel-venv/bin/python" - "$TMP_ROOT/wheel-venv" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1])
site = next((root / "lib").glob("python*/site-packages"))
metadata = site / "whypip-wheel-unlisted-1.0.dist-info"
metadata.mkdir()
(metadata / "METADATA").write_text(
    "Metadata-Version: 2.1\nName: whypip-wheel-unlisted\nVersion: 1.0\n",
    encoding="utf-8",
)
PY
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$POLICY_ALLOW" --json > "$TMP_ROOT/policy-allow-fail.json"
  POLICY_ALLOW_STATUS=$?
  set -e
  test "$POLICY_ALLOW_STATUS" -eq 1
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["schema_version"] == "whypip.policy.v1" and not d["summary"]["passed"] and any(f["code"] == "distribution-not-allowed" and f["canonical_name"] == "whypip-wheel-unlisted" for f in d["findings"]); print("Clean-wheel unlisted-distribution rejection smoke check passed")' "$TMP_ROOT/policy-allow-fail.json"
  "$TMP_ROOT/wheel-venv/bin/python" - <<'PY'
import sysconfig
from pathlib import Path

site = Path(sysconfig.get_paths()["purelib"])
packages = {
    "whypip-policy-root": ("whypip-policy-middle",),
    "whypip-policy-middle": ("whypip-policy-leaf",),
    "whypip-policy-leaf": (),
    "whypip-policy-cycle-a": ("whypip-policy-cycle-b",),
    "whypip-policy-cycle-b": ("whypip-policy-cycle-a",),
}
for name, requirements in packages.items():
    directory = site / (name + "-1.0.dist-info")
    directory.mkdir()
    lines = [
        "Metadata-Version: 2.1",
        "Name: " + name,
        "Version: 1.0",
    ]
    lines.extend("Requires-Dist: " + requirement for requirement in requirements)
    (directory / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")
directory = site / "whypip-policy-missing-1.0.dist-info"
directory.mkdir()
lines = [
    "Metadata-Version: 2.1",
    "Name: whypip-policy-missing",
    "Version: 1.0",
    "Provides-Extra: docs",
    "Requires-Dist: whypip-policy-required-missing",
    'Requires-Dist: whypip-policy-optional-missing; extra == "docs"',
]
(directory / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")
PY
  GRAPH_POLICY_PASS="$TMP_ROOT/policy-graph-pass.toml"
  cat > "$GRAPH_POLICY_PASS" <<'TOML'
[tool.whypip]
max_dependency_depth = 2
forbid_dependency_cycles = false
TOML
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$GRAPH_POLICY_PASS" --json > "$TMP_ROOT/policy-graph-pass.json"
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["summary"]["passed"] and d["summary"]["maximum_dependency_depth"] == 2 and d["summary"]["graph_cycle_count"] == 1; print("Clean-wheel SCC-condensed depth and non-forbidden cycle metrics smoke check passed")' "$TMP_ROOT/policy-graph-pass.json"
  GRAPH_POLICY_DEPTH="$TMP_ROOT/policy-graph-depth.toml"
  printf '[tool.whypip]\nmax_dependency_depth = 1\n' > "$GRAPH_POLICY_DEPTH"
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$GRAPH_POLICY_DEPTH" --json > "$TMP_ROOT/policy-graph-depth.json"
  GRAPH_DEPTH_STATUS=$?
  set -e
  test "$GRAPH_DEPTH_STATUS" -eq 1
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert not d["summary"]["passed"] and any(f["code"] == "maximum-depth-exceeded" for f in d["findings"]); print("Clean-wheel maximum dependency depth rejection smoke check passed")' "$TMP_ROOT/policy-graph-depth.json"
  GRAPH_POLICY_CYCLES="$TMP_ROOT/policy-graph-cycles.toml"
  printf '[tool.whypip]\nforbid_dependency_cycles = true\n' > "$GRAPH_POLICY_CYCLES"
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$GRAPH_POLICY_CYCLES" --json > "$TMP_ROOT/policy-graph-cycles.json"
  GRAPH_CYCLE_STATUS=$?
  set -e
  test "$GRAPH_CYCLE_STATUS" -eq 1
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert not d["summary"]["passed"] and d["summary"]["graph_cycle_count"] == 1 and any(f["code"] == "dependency-cycle" for f in d["findings"]); print("Clean-wheel dependency cycle rejection smoke check passed")' "$TMP_ROOT/policy-graph-cycles.json"
  MISSING_POLICY_COUNTS="$TMP_ROOT/policy-missing-counts.toml"
  cat > "$MISSING_POLICY_COUNTS" <<'TOML'
[tool.whypip]
required_distributions = ["whypip>=1.8.0,<2"]
TOML
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$MISSING_POLICY_COUNTS" --json > "$TMP_ROOT/policy-missing-counts.json"
  python -c 'import json,sys; s=json.load(open(sys.argv[1], encoding="utf-8"))["summary"]; assert s["passed"] and s["missing_required_dependency_count"] == 1 and s["missing_optional_dependency_count"] == 1; print("Clean-wheel missing required/optional dependency counts smoke check passed")' "$TMP_ROOT/policy-missing-counts.json"
  MISSING_REQUIRED_POLICY="$TMP_ROOT/policy-missing-required.toml"
  printf '[tool.whypip]\nforbid_missing_required_dependencies = true\n' > "$MISSING_REQUIRED_POLICY"
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$MISSING_REQUIRED_POLICY" --json > "$TMP_ROOT/policy-missing-required.json"
  MISSING_REQUIRED_STATUS=$?
  set -e
  test "$MISSING_REQUIRED_STATUS" -eq 1
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["summary"]["missing_required_dependency_count"] == 1 and d["summary"]["missing_optional_dependency_count"] == 1 and [f["code"] for f in d["findings"]] == ["missing-required-dependency"]; print("Clean-wheel missing required dependency enforcement smoke check passed")' "$TMP_ROOT/policy-missing-required.json"
  MISSING_OPTIONAL_POLICY="$TMP_ROOT/policy-missing-optional.toml"
  printf '[tool.whypip]\nforbid_missing_optional_dependencies = true\n' > "$MISSING_OPTIONAL_POLICY"
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" policy check --config "$MISSING_OPTIONAL_POLICY" --json > "$TMP_ROOT/policy-missing-optional.json"
  MISSING_OPTIONAL_STATUS=$?
  set -e
  test "$MISSING_OPTIONAL_STATUS" -eq 1
  python -c 'import json,sys; d=json.load(open(sys.argv[1], encoding="utf-8")); assert d["summary"]["missing_required_dependency_count"] == 1 and d["summary"]["missing_optional_dependency_count"] == 1 and [f["code"] for f in d["findings"]] == ["missing-optional-dependency"]; print("Clean-wheel missing optional-extra dependency enforcement smoke check passed")' "$TMP_ROOT/policy-missing-optional.json"
  "$TMP_ROOT/wheel-venv/bin/whypip" graph --root whypip --format dot > "$TMP_ROOT/graph.dot"
  python -c 'from pathlib import Path; import sys; d=Path(sys.argv[1]).read_text(encoding="utf-8"); assert d.startswith("digraph whypip {") and d.endswith("}" + chr(10)); print("Clean-wheel Graphviz DOT smoke check passed")' "$TMP_ROOT/graph.dot"
  "$TMP_ROOT/wheel-venv/bin/python" - "$TMP_ROOT/wheel-venv" <<'PY'
from pathlib import Path
import sys
from whypip import Policy, check_policy, inspect_doctor, inspect_graph, inspect_slim, inspect_venv

graph = inspect_graph()
assert graph.distributions
assert check_policy(Policy(required_distributions=("whypip>=1.8.0,<2",)), graph).passed
assert inspect_doctor().distribution_count >= 1
assert inspect_slim().distribution_count >= 1
snapshot = inspect_venv(sys.argv[1])
assert snapshot.distributions
assert snapshot.target.root == Path(sys.argv[1]).resolve()
print("Stable public API, dependency policy and foreign-venv string-path smoke checks passed")
PY
  set +e
  "$TMP_ROOT/wheel-venv/bin/whypip" doctor --json > "$TMP_ROOT/doctor.json"
  DOCTOR_STATUS=$?
  set -e
  if [[ "$DOCTOR_STATUS" -gt 1 ]]; then
    printf 'FAIL: doctor returned inspection exit code %s.\n' "$DOCTOR_STATUS" >&2
    exit "$DOCTOR_STATUS"
  fi
  python - "$TMP_ROOT/doctor.json" <<'PY'
import json
import sys
from pathlib import Path
payload = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
assert payload["schema_version"] == "whypip.doctor.v1"
assert "summary" in payload and "findings" in payload
print("Doctor JSON smoke check passed; findings:", len(payload["findings"]))
PY
)
printf '\nPASS: local validation completed.\n'
