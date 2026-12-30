#!/usr/bin/env python3
"""Run the same installed-package checks used by GitHub's OS/Python matrix."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from email.message import Message
from pathlib import Path
from typing import Sequence

from whypip import (
    Policy,
    PolicyConfigurationError,
    __version__,
    check_policy,
    compare_venvs,
    diff_venv_graphs,
    inspect_doctor,
    inspect_graph,
    inspect_slim,
    inspect_venv,
)


class PolicyContractDistribution:
    def __init__(
        self,
        name: str,
        requirements: Sequence[str] = (),
        provides_extras: Sequence[str] = (),
    ) -> None:
        self.metadata = Message()
        self.metadata["Name"] = name
        self.metadata["Version"] = "1.0"
        for extra in provides_extras:
            self.metadata["Provides-Extra"] = extra
        for requirement in requirements:
            self.metadata["Requires-Dist"] = requirement
        self.version = "1.0"
        self.requires = list(requirements)


def run(
    command: Sequence[str],
    *,
    allowed_codes: Sequence[int] = (0,),
    label: str,
) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        list(command),
        capture_output=True,
        text=True,
        check=False,
    )
    if result.returncode not in allowed_codes:
        raise RuntimeError(
            "{0} failed with exit code {1}\nCOMMAND: {2}\nSTDOUT:\n{3}\nSTDERR:\n{4}".format(
                label,
                result.returncode,
                " ".join(command),
                result.stdout,
                result.stderr,
            )
        )
    return result


def json_command(
    executable: Sequence[str],
    arguments: Sequence[str],
    schema: str,
    *,
    allowed_codes: Sequence[int] = (0,),
) -> dict:
    result = run(
        [*executable, *arguments],
        allowed_codes=allowed_codes,
        label=" ".join(arguments),
    )
    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as error:
        raise RuntimeError(
            "Command did not produce valid JSON: {0}\n{1}".format(arguments, result.stdout)
        ) from error
    if payload.get("schema_version") != schema:
        raise RuntimeError(
            "Unexpected JSON schema for {0}: {1!r}".format(
                arguments, payload.get("schema_version")
            )
        )
    return payload


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    if os.name == "nt":
        temporary_directory = tempfile.gettempdir()
        os.environ["TEMP"] = temporary_directory
        os.environ["TMP"] = temporary_directory
    else:
        os.environ["TMPDIR"] = "/tmp"

    print("Project root:", root)
    print("Python:", sys.version.replace("\n", " "))
    print("Interpreter:", sys.executable)
    print("whypip:", __version__)

    distribution = __import__("importlib.metadata", fromlist=["distribution"]).distribution(
        "whypip"
    )
    requirements = distribution.requires or []
    print("Runtime requirements:", requirements)
    if requirements:
        raise RuntimeError("whypip must have zero runtime dependencies.")
    run([sys.executable, "-m", "pip", "check"], label="pip check")

    run([sys.executable, "-m", "pytest", "-q"], label="unit and differential tests")
    print("PASS: unit and differential tests")

    module_cli = [sys.executable, "-m", "whypip"]
    console_path = shutil.which("whypip")
    if console_path is None:
        raise RuntimeError("Installed whypip console entry point was not found on PATH.")
    console_cli = [console_path]

    expected_version = "whypip {0}".format(__version__)
    for executable, label in (
        (module_cli, "python -m whypip"),
        (console_cli, "whypip console entry point"),
    ):
        result = run([*executable, "--version"], label=label)
        if result.stdout.strip() != expected_version:
            raise RuntimeError(
                "{0} version mismatch: {1!r}".format(label, result.stdout.strip())
            )
        json_command(executable, ["--json"], "whypip.summary.v1")
        print("PASS:", label)

    json_command(
        module_cli,
        ["doctor", "--json"],
        "whypip.doctor.v1",
        allowed_codes=(0, 1),
    )
    json_command(module_cli, ["slim", "--json"], "whypip.slim.v1")
    json_command(
        module_cli,
        ["imports", ".", "--json"],
        "whypip.imports.v1",
    )
    sync = json_command(
        module_cli,
        ["sync", "--check", ".", "--json"],
        "whypip.sync.v1",
    )
    if sync.get("passed") is not True:
        raise RuntimeError("Repository dependency synchronization did not pass.")

    graph_json = json_command(
        module_cli,
        ["graph", "--root", "whypip", "--format", "json"],
        "whypip.graph.v1",
    )
    if graph_json.get("found") is not True or graph_json.get("selected_root") != "whypip":
        raise RuntimeError("Dependency graph JSON did not resolve the installed whypip root.")
    tree = run(
        [*module_cli, "graph", "--root", "whypip", "--no-color"],
        label="dependency graph tree",
    )
    if "whypip==" not in tree.stdout or chr(27) + "[" in tree.stdout:
        raise RuntimeError("Dependency graph tree output is missing or unexpectedly colored.")
    optional_tree = run(
        [
            *module_cli,
            "graph",
            "--root",
            "whypip",
            "--no-color",
            "--include-optional",
        ],
        label="dependency graph expanded optional tree",
    )
    if "whypip==" not in optional_tree.stdout:
        raise RuntimeError("Expanded optional dependency graph tree output is missing.")
    full_graph_json = json_command(
        module_cli,
        ["graph", "--root", "whypip", "--format", "json", "--include-optional"],
        "whypip.graph.v1",
    )
    if full_graph_json != graph_json:
        raise RuntimeError("--include-optional must not change the complete JSON graph.")
    dot = run(
        [*module_cli, "graph", "--root", "whypip", "--format", "dot"],
        label="dependency graph DOT",
    )
    if not dot.stdout.startswith("digraph whypip {") or not dot.stdout.endswith("}" + chr(10)):
        raise RuntimeError("Dependency graph DOT output is malformed.")
    print("PASS: doctor, slim, imports, sync and versioned JSON schemas")
    print("PASS: compact/expanded tree, complete JSON and DOT dependency graph renderers")

    public_graph = inspect_graph()
    if not public_graph.distributions:
        raise RuntimeError("Public inspect_graph() returned an empty environment.")
    policy_report = check_policy(
        Policy(required_distributions=("whypip>=1.8.0,<2",)),
        public_graph,
    )
    if not policy_report.passed:
        raise RuntimeError("Public check_policy() did not pass a satisfied policy.")
    allow_rules = tuple(
        "{0}==={1}".format(item.name, item.version)
        for item in public_graph.distributions.values()
    )
    allowlist_report = check_policy(
        Policy(allowed_distributions=allow_rules),
        public_graph,
    )
    if not allowlist_report.passed:
        raise RuntimeError("Public check_policy() did not pass an exact-version allowlist.")
    first_distribution = next(iter(public_graph.distributions.values()))
    partial_allowlist = check_policy(
        Policy(
            allowed_distributions=(
                "{0}==={1}".format(first_distribution.name, first_distribution.version),
            )
        ),
        public_graph,
    )
    if not any(
        finding.code == "distribution-not-allowed"
        for finding in partial_allowlist.findings
    ):
        raise RuntimeError("Public check_policy() did not reject unlisted installed distributions.")

    structural_graph = inspect_graph(
        [
            PolicyContractDistribution("whypip-policy-root", ["whypip-policy-middle"]),
            PolicyContractDistribution("whypip-policy-middle", ["whypip-policy-leaf"]),
            PolicyContractDistribution("whypip-policy-leaf"),
            PolicyContractDistribution("whypip-policy-cycle-a", ["whypip-policy-cycle-b"]),
            PolicyContractDistribution("whypip-policy-cycle-b", ["whypip-policy-cycle-a"]),
        ]
    )
    structural_pass = check_policy(
        Policy(max_dependency_depth=2),
        structural_graph,
    )
    if not structural_pass.passed or structural_pass.maximum_dependency_depth != 2:
        raise RuntimeError("Public check_policy() did not enforce SCC-condensed maximum depth.")
    structural_depth_failure = check_policy(
        Policy(max_dependency_depth=1),
        structural_graph,
    )
    if not any(
        finding.code == "maximum-depth-exceeded"
        for finding in structural_depth_failure.findings
    ):
        raise RuntimeError("Public check_policy() did not reject excessive dependency depth.")
    structural_cycle_failure = check_policy(
        Policy(forbid_dependency_cycles=True),
        structural_graph,
    )
    if structural_cycle_failure.graph_cycle_count != 1 or not any(
        finding.code == "dependency-cycle"
        for finding in structural_cycle_failure.findings
    ):
        raise RuntimeError("Public check_policy() did not reject an active dependency cycle.")

    missing_graph = inspect_graph(
        [
            PolicyContractDistribution(
                "whypip-policy-missing-root",
                (
                    "whypip-policy-required-missing",
                    'whypip-policy-optional-missing; extra == "docs"',
                ),
                ("docs",),
            )
        ]
    )
    missing_inventory = check_policy(
        Policy(max_dependency_depth=1),
        missing_graph,
    )
    if (
        missing_inventory.missing_required_dependency_count != 1
        or missing_inventory.missing_optional_dependency_count != 1
        or not missing_inventory.passed
    ):
        raise RuntimeError("Public check_policy() did not count missing dependency categories independently.")
    missing_required_failure = check_policy(
        Policy(forbid_missing_required_dependencies=True),
        missing_graph,
    )
    if [item.code for item in missing_required_failure.findings] != [
        "missing-required-dependency"
    ]:
        raise RuntimeError("Public check_policy() did not isolate missing required dependencies.")
    missing_optional_failure = check_policy(
        Policy(forbid_missing_optional_dependencies=True),
        missing_graph,
    )
    if [item.code for item in missing_optional_failure.findings] != [
        "missing-optional-dependency"
    ]:
        raise RuntimeError("Public check_policy() did not isolate missing optional-extra references.")

    for invalid_policy in (
        Policy(max_dependency_depth=0),
        Policy(forbid_dependency_cycles=1),
    ):
        try:
            check_policy(invalid_policy, structural_graph)
        except PolicyConfigurationError:
            pass
        else:
            raise RuntimeError("Public check_policy() accepted invalid graph-policy configuration.")
    if inspect_doctor().distribution_count < 1:
        raise RuntimeError("Public inspect_doctor() did not inspect the active environment.")
    if inspect_slim().distribution_count < 1:
        raise RuntimeError("Public inspect_slim() did not inspect the active environment.")
    print("PASS: stable public Python API, dependency allowlists and graph-structure policies")

    with tempfile.TemporaryDirectory(prefix="whypip-policy-contract-") as temporary:
        policy_config = Path(temporary) / "policy.toml"
        policy_config.write_text(
            "[tool.whypip]" + chr(10)
            + "required_distributions = [\"whypip>=1.8.0,<2\"]" + chr(10)
            + "forbidden_distributions = [\"whypip-ci-never-installed\"]" + chr(10),
            encoding="utf-8",
        )
        policy = json_command(
            module_cli,
            ["policy", "check", "--config", str(policy_config), "--json"],
            "whypip.policy.v1",
        )
        if not policy["summary"]["passed"] or policy["findings"]:
            raise RuntimeError("Policy CLI did not pass a satisfied required/forbidden rule set.")

        policy_config.write_text(
            "[tool.whypip]" + chr(10)
            + "required_distributions = [\"whypip>=99\"]" + chr(10)
            + "forbidden_distributions = [\"whypip\"]" + chr(10),
            encoding="utf-8",
        )
        policy_failure = json_command(
            module_cli,
            ["policy", "check", "--config", str(policy_config), "--json"],
            "whypip.policy.v1",
            allowed_codes=(1,),
        )
        if policy_failure["summary"]["finding_count"] != 2:
            raise RuntimeError("Policy CLI did not report missing required and installed forbidden rules.")
        empty_config = Path(temporary) / "empty-policy.toml"
        empty_config.write_text("[tool.whypip]" + chr(10), encoding="utf-8")
        empty_policy = json_command(
            module_cli,
            ["policy", "check", "--config", str(empty_config), "--json"],
            "whypip.policy.v1",
            allowed_codes=(1,),
        )
        if empty_policy["summary"]["passed"] or empty_policy["summary"]["complete"]:
            raise RuntimeError("An empty dependency policy must fail closed.")
        print("PASS: dependency policy CLI, PEP 440 rules, fail-closed behavior and versioned JSON schema")

    with tempfile.TemporaryDirectory(prefix="whypip-ci-contract-") as temporary:
        foreign_venv = Path(temporary) / "foreign-venv"
        run(
            [sys.executable, "-m", "venv", "--without-pip", str(foreign_venv)],
            label="create metadata-only foreign virtual environment",
        )
        summary = json_command(
            module_cli,
            ["--venv", str(foreign_venv), "--json"],
            "whypip.summary.v1",
        )
        doctor = json_command(
            module_cli,
            ["doctor", "--venv", str(foreign_venv), "--json"],
            "whypip.doctor.v1",
        )
        slim = json_command(
            module_cli,
            ["slim", "--venv", str(foreign_venv), "--json"],
            "whypip.slim.v1",
        )
        expected_root = str(foreign_venv.resolve())
        for payload in (summary, doctor, slim):
            environment = payload.get("environment", {})
            if environment.get("root") != expected_root:
                raise RuntimeError("Foreign venv root was not preserved in JSON output.")
            if environment.get("activated") is not False:
                raise RuntimeError("Foreign venv inspection unexpectedly activated the target.")
            if environment.get("target_packages_imported") is not False:
                raise RuntimeError("Foreign venv inspection imported target packages.")
        snapshot = inspect_venv(str(foreign_venv))
        if snapshot.target.root != foreign_venv.resolve():
            raise RuntimeError("Public inspect_venv() resolved an unexpected target.")

        if not snapshot.target.site_packages:
            raise RuntimeError("Foreign venv has no environment-local site-packages.")
        missing_metadata = (
            snapshot.target.site_packages[0]
            / "whypip-policy-missing-1.0.dist-info"
        )
        missing_metadata.mkdir()
        (missing_metadata / "METADATA").write_text(
            "Metadata-Version: 2.1" + chr(10)
            + "Name: whypip-policy-missing" + chr(10)
            + "Version: 1.0" + chr(10)
            + "Provides-Extra: docs" + chr(10)
            + "Requires-Dist: whypip-policy-required-missing" + chr(10)
            + 'Requires-Dist: whypip-policy-optional-missing; extra == "docs"' + chr(10),
            encoding="utf-8",
        )
        missing_policy_file = Path(temporary) / "missing-dependency-policy.toml"
        missing_policy_file.write_text(
            "[tool.whypip]" + chr(10)
            + "forbid_missing_optional_dependencies = true" + chr(10),
            encoding="utf-8",
        )
        missing_cli_report = json_command(
            module_cli,
            [
                "policy",
                "check",
                "--venv",
                str(foreign_venv),
                "--config",
                str(missing_policy_file),
                "--json",
            ],
            "whypip.policy.v1",
            allowed_codes=(1,),
        )
        missing_summary = missing_cli_report["summary"]
        if (
            missing_summary["missing_required_dependency_count"] != 1
            or missing_summary["missing_optional_dependency_count"] != 1
            or missing_summary["passed"]
            or [item["code"] for item in missing_cli_report["findings"]]
            != ["missing-optional-dependency"]
        ):
            raise RuntimeError("Foreign-venv policy CLI did not isolate missing optional-extra references.")

        left_venv = Path(temporary) / "compare-left"
        right_venv = Path(temporary) / "compare-right"
        for target_venv in (left_venv, right_venv):
            run(
                [sys.executable, "-m", "venv", "--without-pip", str(target_venv)],
                label="create comparison virtual environment",
            )

        baseline = json_command(
            module_cli,
            ["compare", str(left_venv), str(right_venv), "--json", "--fail-on-diff"],
            "whypip.compare.v1",
        )
        if baseline["summary"]["has_differences"] or not baseline["summary"]["complete"]:
            raise RuntimeError("Identical foreign environments did not compare cleanly.")

        right_snapshot = inspect_venv(str(right_venv))
        if not right_snapshot.target.site_packages:
            raise RuntimeError("Comparison target has no environment-local site-packages.")
        added_metadata = (
            right_snapshot.target.site_packages[0]
            / "whypip-ci-added-1.0.dist-info"
        )
        added_metadata.mkdir()
        (added_metadata / "METADATA").write_text(
            "Metadata-Version: 2.1" + chr(10) + "Name: whypip-ci-added" + chr(10) + "Version: 1.0" + chr(10),
            encoding="utf-8",
        )

        difference = json_command(
            module_cli,
            [
                "compare",
                str(left_venv),
                str(right_venv),
                "--json",
                "--fail-on-diff",
            ],
            "whypip.compare.v1",
            allowed_codes=(1,),
        )
        if difference["summary"]["added_count"] != 1:
            raise RuntimeError("Comparison CLI did not report the injected distribution.")
        if difference["added"][0]["canonical_name"] != "whypip-ci-added":
            raise RuntimeError("Comparison CLI returned the wrong added distribution.")

        api_comparison = compare_venvs(left_venv, right_venv)
        if not api_comparison.has_differences or not api_comparison.complete:
            raise RuntimeError("Public compare_venvs() returned an unexpected result.")

        added_metadata_file = added_metadata / "METADATA"
        added_metadata_file.write_text(
            "Metadata-Version: 2.1" + chr(10)
            + "Name: whypip-ci-added" + chr(10)
            + "Version: 1.0" + chr(10)
            + "Requires-Dist: whypip-ci-dependency" + chr(10),
            encoding="utf-8",
        )
        dependency_metadata = (
            right_snapshot.target.site_packages[0]
            / "whypip-ci-dependency-1.0.dist-info"
        )
        dependency_metadata.mkdir()
        (dependency_metadata / "METADATA").write_text(
            "Metadata-Version: 2.1" + chr(10)
            + "Name: whypip-ci-dependency" + chr(10)
            + "Version: 1.0" + chr(10),
            encoding="utf-8",
        )

        graph_difference = json_command(
            module_cli,
            [
                "graph-diff",
                str(left_venv),
                str(right_venv),
                "--json",
                "--fail-on-diff",
            ],
            "whypip.graph-diff.v1",
            allowed_codes=(1,),
        )
        if graph_difference["summary"]["added_node_count"] != 2:
            raise RuntimeError("Graph diff did not report the added nodes.")
        if graph_difference["summary"]["added_active_edge_count"] != 1:
            raise RuntimeError("Graph diff did not report the added dependency edge.")
        if graph_difference["added_active_edges"][0] != {
            "source": "whypip-ci-added",
            "target": "whypip-ci-dependency",
            "extra": None,
        }:
            raise RuntimeError("Graph diff returned an unexpected added edge.")

        api_graph_difference = diff_venv_graphs(left_venv, right_venv)
        if not api_graph_difference.has_differences or not api_graph_difference.complete:
            raise RuntimeError("Public diff_venv_graphs() returned an unexpected result.")
        if len(api_graph_difference.added_active_edges) != 1:
            raise RuntimeError("Public diff_venv_graphs() lost an active edge change.")
        print("PASS: metadata-only foreign-venv inspection and comparison CLI/API")
        print("PASS: dependency graph diff CLI/API and shared-edge reporting")

    print("PASS: shared GitHub CI test contract")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
