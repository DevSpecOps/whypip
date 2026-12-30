import csv
import io
import json
from email.message import Message
from pathlib import Path
from types import SimpleNamespace

import pytest

from whypip.cli import main
from whypip.slim import (
    SlimPackage,
    SlimReport,
    profile_imports,
    run_slim,
    slim_data,
)


class FakeDistribution:
    def __init__(
        self,
        root,
        name,
        version="1.0",
        requires=(),
        requested=False,
        files=None,
        shared_paths=None,
        top_level=None,
        record=True,
    ):
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)
        self.metadata = Message()
        self.metadata["Name"] = name
        self.metadata["Version"] = version
        for requirement in requires:
            self.metadata["Requires-Dist"] = requirement
        self.version = version
        self.requires = list(requires)
        self.requested = requested
        self.shared_paths = shared_paths or {}
        self.top_level = top_level
        self.record_enabled = record
        self.files = files or {}
        rows = []
        for relative, content in sorted(self.files.items()):
            path = self.root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(content)
            rows.append((relative, "", str(len(content))))
        rows.append(("demo.dist-info/RECORD", "", ""))
        stream = io.StringIO()
        csv.writer(stream, lineterminator="\n").writerows(rows)
        self.record_text = stream.getvalue()
        record_path = self.root / "demo.dist-info" / "RECORD"
        record_path.parent.mkdir(parents=True, exist_ok=True)
        record_path.write_text(self.record_text, encoding="utf-8")

    def read_text(self, filename):
        if filename == "METADATA":
            return self.metadata.as_string()
        if filename == "RECORD":
            return self.record_text if self.record_enabled else None
        if filename == "REQUESTED":
            return "" if self.requested else None
        if filename == "top_level.txt":
            return self.top_level
        return None

    def locate_file(self, path):
        if path in self.shared_paths:
            return self.shared_paths[path]
        return self.root / path


def _package(report, name):
    return next(item for item in report.packages if item.canonical_name == name)


def test_slim_counts_exclusive_and_shared_files_once(tmp_path):
    shared_file = tmp_path / "shared.bin"
    shared_file.write_bytes(b"shared-payload")
    first = FakeDistribution(
        tmp_path / "first",
        "first-app",
        requested=True,
        files={"first.py": b"a" * 10},
        shared_paths={"shared.bin": shared_file},
    )
    second = FakeDistribution(
        tmp_path / "second",
        "second-app",
        requested=True,
        files={"second.py": b"b" * 20},
        shared_paths={"shared.bin": shared_file},
    )
    first.record_text = "first.py,,10\nshared.bin,,14\ndemo.dist-info/RECORD,,\n"
    second.record_text = "second.py,,20\nshared.bin,,14\ndemo.dist-info/RECORD,,\n"

    report = run_slim([first, second])

    record_bytes = sum(
        (root / "demo.dist-info/RECORD").stat().st_size
        for root in (first.root, second.root)
    )
    assert report.total_unique_bytes == 10 + 20 + 14 + record_bytes
    assert report.total_claimed_bytes >= report.total_unique_bytes
    assert report.shared_bytes == 14
    assert report.exclusive_bytes == 30 + (
        (first.root / "demo.dist-info/RECORD").stat().st_size
        + (second.root / "demo.dist-info/RECORD").stat().st_size
    )
    assert _package(report, "first-app").shared_bytes == 14
    assert _package(report, "second-app").shared_bytes == 14


def test_slim_transitive_reclaimable_excludes_dependencies_used_by_other_roots(tmp_path):
    app = FakeDistribution(
        tmp_path / "app",
        "application",
        requested=True,
        requires=["framework", "shareddep"],
        files={"app.py": b"a" * 10},
    )
    framework = FakeDistribution(
        tmp_path / "framework",
        "framework",
        requires=["leaf"],
        files={"framework.py": b"f" * 20},
    )
    leaf = FakeDistribution(
        tmp_path / "leaf",
        "leaf",
        files={"leaf.py": b"l" * 30},
    )
    shared = FakeDistribution(
        tmp_path / "shared",
        "shareddep",
        files={"shared.py": b"s" * 40},
    )
    other = FakeDistribution(
        tmp_path / "other",
        "other-app",
        requested=True,
        requires=["shareddep"],
        files={"other.py": b"o" * 50},
    )

    report = run_slim([app, framework, leaf, shared, other])

    app_report = _package(report, "application")
    other_report = _package(report, "other-app")
    assert app_report.status == "requested"
    assert app_report.reclaimable_distribution_count == 3
    assert app_report.transitive_reclaimable_bytes == sum(
        (tmp_path / name / filename).stat().st_size
        for name, filename in (
            ("app", "app.py"),
            ("framework", "framework.py"),
            ("leaf", "leaf.py"),
            ("app", "demo.dist-info/RECORD"),
            ("framework", "demo.dist-info/RECORD"),
            ("leaf", "demo.dist-info/RECORD"),
        )
    )
    assert "other-app" not in app_report.blockers
    assert other_report.transitive_reclaimable_bytes > 0
    assert _package(report, "shareddep").transitive_reclaimable_bytes == 0


def test_slim_never_guesses_unknown_roots_or_cycles_as_reclaimable(tmp_path):
    unknown = FakeDistribution(
        tmp_path / "unknown", "unknown-root", files={"unknown.py": b"u" * 9}
    )
    first = FakeDistribution(
        tmp_path / "first", "cycle-a", requested=True, requires=["cycle-b"]
    )
    second = FakeDistribution(
        tmp_path / "second", "cycle-b", requested=True, requires=["cycle-a"]
    )

    report = run_slim([unknown, first, second])

    assert _package(report, "unknown-root").status == "unknown"
    assert _package(report, "unknown-root").transitive_reclaimable_bytes == 0
    assert _package(report, "cycle-a").status == "cycle"
    assert _package(report, "cycle-b").status == "cycle"
    assert report.estimated_reclaimable_bytes == 0


def test_slim_keeps_requested_evidence_for_a_distribution_also_used_as_dependency(tmp_path):
    app = FakeDistribution(
        tmp_path / "app", "application", requested=True, requires=["framework"]
    )
    framework = FakeDistribution(
        tmp_path / "framework", "framework", requested=True, files={"framework.py": b"x" * 12}
    )

    report = run_slim([app, framework])

    framework_report = _package(report, "framework")
    assert framework_report.status == "requested"
    assert framework_report.transitive_reclaimable_bytes == 0
    assert framework_report.blockers == ("application",)


def test_slim_marks_incomplete_record_accounting(tmp_path):
    package = FakeDistribution(tmp_path / "package", "package", requested=True, record=False)
    report = run_slim([package])
    assert report.total_unique_bytes == 0
    assert any("RECORD is unavailable" in warning for warning in report.warnings)


def test_slim_json_schema_is_versioned_and_deterministic(tmp_path):
    package = FakeDistribution(
        tmp_path / "package", "package", requested=True, files={"module.py": b"payload"}
    )
    report = run_slim([package])
    first = slim_data(report)
    second = slim_data(run_slim([package]))
    assert first == second
    assert first["schema_version"] == "whypip.slim.v1"
    assert first["safety"] == {
        "modifies_environment": False,
        "generates_uninstall_commands": False,
        "reclaimable_is_estimate": True,
    }
    json.dumps(first)


def test_profile_imports_runs_an_isolated_interpreter_and_parses_importtime(
    monkeypatch, tmp_path
):
    package = FakeDistribution(
        tmp_path / "package", "example-package", top_level="example\n"
    )
    captured = {}

    def fake_run(command, **kwargs):
        captured["command"] = command
        captured["kwargs"] = kwargs
        return SimpleNamespace(
            returncode=0,
            stderr=(
                "import time: self [us] | cumulative | imported package\n"
                "import time:       120 |       450 | example\n"
                "import time:        40 |        50 | example.submodule\n"
            ),
        )

    monkeypatch.setattr("whypip.slim.subprocess.run", fake_run)
    result = profile_imports(package)

    assert result.status == "ok"
    assert result.modules == ("example",)
    assert result.events[0].module == "example"
    assert result.events[0].self_us == 120
    assert "-I" in captured["command"]
    assert "-X" in captured["command"]
    assert "importtime" in captured["command"]
    assert captured["kwargs"]["timeout"] == 30


def test_profile_imports_requires_import_metadata(tmp_path):
    package = FakeDistribution(tmp_path / "package", "empty-package")
    result = profile_imports(package)
    assert result.status == "unavailable"
    assert result.error is not None


def _slim_report(total_bytes=2_000_000, warnings=()):
    package = SlimPackage(
        name="example",
        canonical_name="example",
        version="1.0",
        status="requested",
        recorded_bytes=total_bytes,
        exclusive_bytes=total_bytes,
        shared_bytes=0,
        transitive_reclaimable_bytes=total_bytes,
        reclaimable_distribution_count=1,
        blockers=(),
    )
    return SlimReport(
        distribution_count=1,
        total_unique_bytes=total_bytes,
        total_claimed_bytes=total_bytes,
        exclusive_bytes=total_bytes,
        shared_bytes=0,
        estimated_reclaimable_bytes=total_bytes,
        packages=(package,),
        warnings=tuple(warnings),
    )


def test_slim_cli_budget_gate_passes_and_fails(monkeypatch, capsys):
    monkeypatch.setattr("whypip.cli.run_slim", lambda: _slim_report(2_000_000))
    assert main(["slim", "--json", "--max-mb", "2.0"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["budget"]["passed"] is True

    assert main(["slim", "--json", "--max-mb", "1.0"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["budget"]["exceeded"] is True


def test_slim_cli_budget_fails_closed_when_accounting_is_incomplete(monkeypatch, capsys):
    monkeypatch.setattr(
        "whypip.cli.run_slim", lambda: _slim_report(100, warnings=("RECORD missing",))
    )
    assert main(["slim", "--json", "--max-mb", "5"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["budget"]["accounting_complete"] is False
    assert payload["budget"]["passed"] is False


def test_slim_cli_missing_target_returns_one(monkeypatch, capsys):
    monkeypatch.setattr("whypip.cli.run_slim", lambda: _slim_report())
    assert main(["slim", "not-installed", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.slim.v1"
    assert payload["target"] == "not-installed"
    assert payload["found"] is False


def test_slim_cli_requires_target_for_import_profile():
    with pytest.raises(SystemExit) as error:
        main(["slim", "--profile-imports"])
    assert error.value.code == 2


def test_slim_uses_foreign_python_marker_environment_for_dependency_closure(tmp_path):
    application = FakeDistribution(
        tmp_path / "application",
        "application",
        requested=True,
        requires=["legacy-runtime; python_version < '3.10'"],
        files={"application.py": b"a"},
    )
    dependency = FakeDistribution(
        tmp_path / "legacy",
        "legacy-runtime",
        files={"legacy.py": b"l"},
    )

    foreign = run_slim(
        [application, dependency],
        environment={"python_version": "3.9", "python_full_version": "3.9.18"},
    )
    modern = run_slim(
        [application, dependency],
        environment={"python_version": "3.11", "python_full_version": "3.11.18"},
    )

    foreign_dependency = _package(foreign, "legacy-runtime")
    modern_dependency = _package(modern, "legacy-runtime")
    assert foreign_dependency.status == "dependency"
    assert modern_dependency.status == "unknown"
