#!/usr/bin/env python3
"""Run the same installed-package checks used by GitHub's OS/Python matrix."""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Sequence

from whypip import __version__, inspect_doctor, inspect_graph, inspect_slim, inspect_venv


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
    print("PASS: doctor, slim, imports, sync and versioned JSON schemas")

    if not inspect_graph().distributions:
        raise RuntimeError("Public inspect_graph() returned an empty environment.")
    if inspect_doctor().distribution_count < 1:
        raise RuntimeError("Public inspect_doctor() did not inspect the active environment.")
    if inspect_slim().distribution_count < 1:
        raise RuntimeError("Public inspect_slim() did not inspect the active environment.")
    print("PASS: stable public Python API")

    with tempfile.TemporaryDirectory(prefix="whypip-ci-contract-") as temporary:
        foreign_venv = Path(temporary) / "foreign-venv"
        run(
            [sys.executable, "-m", "venv", str(foreign_venv)],
            label="create foreign virtual environment",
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
        print("PASS: metadata-only foreign-venv CLI and API")

    print("PASS: shared GitHub CI test contract")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
