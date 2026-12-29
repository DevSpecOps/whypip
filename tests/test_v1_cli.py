from __future__ import annotations

import json
from email.message import Message
from pathlib import Path
from typing import Dict, List

from whypip.cli import main
from whypip.doctor import DoctorReport, Finding, OrphanAssessment
from whypip.graph import DependencyGraph, build_graph
from whypip.slim import SlimPackage, SlimReport


class FakeDistribution:
    def __init__(self, name, version="1.0", requires=()):
        self.metadata = Message()
        self.metadata["Name"] = name
        self.metadata["Version"] = version
        self.version = version
        self.requires = list(requires)


def _make_venv(root: Path, version: str = "3.9.18") -> Path:
    site_packages = root / "lib" / "python{0}".format(".".join(version.split(".")[:2])) / "site-packages"
    site_packages.mkdir(parents=True)
    (root / "pyvenv.cfg").write_text(
        "version = {0}\nimplementation = CPython\ninclude-system-site-packages = false\n".format(version),
        encoding="utf-8",
    )
    return site_packages


def _write_policy(path: Path, content: str) -> Path:
    path.write_text("[tool.whypip]\n" + content, encoding="utf-8")
    return path


def test_graph_cli_inspects_foreign_venv_and_uses_target_python_markers(
    monkeypatch, tmp_path, capsys
):
    root = tmp_path / "foreign-venv"
    _make_venv(root)
    distribution = FakeDistribution(
        "application",
        requires=["old-runtime; python_version < '3.10'"],
    )
    captured: Dict[str, object] = {}
    real_build = build_graph

    def fake_distributions(target):
        assert target.root == root.resolve()
        return (distribution,)

    def capture_build(distributions=None, environment=None):
        captured["distribution_names"] = tuple(item.metadata["Name"] for item in distributions)
        captured["environment"] = dict(environment or {})
        return real_build(distributions, environment)

    monkeypatch.setattr("whypip.cli.distributions_for_environment", fake_distributions)
    monkeypatch.setattr("whypip.cli.build_graph", capture_build)

    assert main(["--venv", str(root), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert captured["distribution_names"] == ("application",)
    assert captured["environment"]["python_version"] == "3.9"
    assert payload["environment"]["python_full_version"] == "3.9.18"
    assert payload["environment"]["activated"] is False
    assert payload["environment"]["target_packages_imported"] is False
    assert "marker_warnings" in payload["environment"]


def test_doctor_cli_inspects_foreign_venv_and_includes_environment_metadata(
    monkeypatch, tmp_path, capsys
):
    root = tmp_path / "foreign-venv"
    _make_venv(root)
    distribution = FakeDistribution("application")
    report = DoctorReport(
        distribution_count=1,
        findings=(),
        orphan_assessments=(
            OrphanAssessment("application", "application", "1.0", "requested", "marker"),
        ),
    )
    captured: Dict[str, object] = {}

    monkeypatch.setattr("whypip.cli.distributions_for_environment", lambda target: (distribution,))

    def fake_doctor(distributions=None, environment=None):
        captured["distributions"] = tuple(distributions)
        captured["environment"] = dict(environment or {})
        return report

    monkeypatch.setattr("whypip.cli.run_doctor", fake_doctor)

    assert main(["doctor", "--venv", str(root), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)

    assert captured["distributions"] == (distribution,)
    assert captured["environment"]["python_version"] == "3.9"
    assert payload["schema_version"] == "whypip.doctor.v1"
    assert payload["environment"]["kind"] == "venv"


def test_slim_cli_inspects_foreign_venv_and_propagates_environment_warnings(
    monkeypatch, tmp_path, capsys
):
    root = tmp_path / "foreign-venv"
    site_packages = _make_venv(root)
    (site_packages / "custom.pth").write_text("import pathlib; pathlib.Path('bad').touch()\n", encoding="utf-8")
    distribution = FakeDistribution("application")
    report = SlimReport(
        distribution_count=1,
        total_unique_bytes=100,
        total_claimed_bytes=100,
        exclusive_bytes=100,
        shared_bytes=0,
        estimated_reclaimable_bytes=0,
        packages=(
            SlimPackage(
                name="application",
                canonical_name="application",
                version="1.0",
                status="requested",
                recorded_bytes=100,
                exclusive_bytes=100,
                shared_bytes=0,
                transitive_reclaimable_bytes=0,
                reclaimable_distribution_count=0,
                blockers=(),
            ),
        ),
        warnings=(),
    )
    monkeypatch.setattr("whypip.cli.distributions_for_environment", lambda target: (distribution,))
    monkeypatch.setattr("whypip.cli.run_slim", lambda distributions=None, environment=None: report)

    assert main(["slim", "--venv", str(root), "--max-mb", "1", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)

    assert payload["environment"]["activated"] is False
    assert payload["budget"]["accounting_complete"] is False
    assert any("executable .pth line was not run" in warning for warning in payload["environment"]["warnings"])


def test_slim_cli_rejects_import_profiling_for_foreign_venv(tmp_path):
    root = tmp_path / "foreign-venv"
    _make_venv(root)
    try:
        main(["slim", "application", "--venv", str(root), "--profile-imports"])
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("foreign venv import profiling should be rejected")


def test_policy_max_paths_applies_and_cli_override_wins(monkeypatch, tmp_path, capsys):
    policy_file = _write_policy(tmp_path / "pyproject.toml", "max_paths = 17\n")
    graph = build_graph(
        [
            FakeDistribution("application", requires=["target"]),
            FakeDistribution("target"),
        ]
    )
    recorded: List[int] = []
    original_find_paths = DependencyGraph.find_paths

    def fake_find_paths(self, target, max_paths=256):
        recorded.append(max_paths)
        return original_find_paths(self, target, max_paths)

    monkeypatch.setattr(DependencyGraph, "find_paths", fake_find_paths)
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)

    assert main(["target", "--config", str(policy_file), "--json"]) == 0
    capsys.readouterr()
    assert recorded[-1] == 17

    assert main(
        ["target", "--config", str(policy_file), "--max-paths", "5", "--json"]
    ) == 0
    capsys.readouterr()
    assert recorded[-1] == 5


def test_doctor_policy_strict_default_and_cli_override(monkeypatch, tmp_path, capsys):
    policy_file = _write_policy(tmp_path / "pyproject.toml", "doctor_strict = true\n")
    report = DoctorReport(
        distribution_count=1,
        findings=(Finding("record_missing", "warning", "demo", "missing"),),
        orphan_assessments=(),
    )
    monkeypatch.setattr("whypip.cli.run_doctor", lambda: report)

    assert main(["doctor", "--config", str(policy_file)]) == 1
    capsys.readouterr()
    assert main(["doctor", "--config", str(policy_file), "--no-strict"]) == 0
    capsys.readouterr()
    assert main(["doctor", "--config", str(policy_file), "--strict"]) == 1
    capsys.readouterr()


def test_slim_policy_budget_default_and_cli_override(monkeypatch, tmp_path, capsys):
    policy_file = _write_policy(tmp_path / "pyproject.toml", "slim_max_mb = 1.0\n")
    report = SlimReport(
        distribution_count=1,
        total_unique_bytes=2_000_000,
        total_claimed_bytes=2_000_000,
        exclusive_bytes=2_000_000,
        shared_bytes=0,
        estimated_reclaimable_bytes=0,
        packages=(),
        warnings=(),
    )
    monkeypatch.setattr("whypip.cli.run_slim", lambda: report)

    assert main(["slim", "--config", str(policy_file), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["budget"]["max_mb"] == 1.0

    assert main(["slim", "--config", str(policy_file), "--max-mb", "3", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["budget"]["max_mb"] == 3.0


def test_invalid_policy_configuration_returns_cli_error(tmp_path, capsys):
    policy_file = _write_policy(tmp_path / "pyproject.toml", "unknown_key = true\n")
    assert main(["--config", str(policy_file), "--json"]) == 2
    assert "Unknown [tool.whypip] key" in capsys.readouterr().err


def test_slim_budget_gate_ignores_marker_only_foreign_venv_warnings(
    monkeypatch, tmp_path, capsys
):
    root = tmp_path / "foreign-venv"
    _make_venv(root)
    (root / "pyvenv.cfg").write_text(
        "version = 3.9.18\ninclude-system-site-packages = false\n",
        encoding="utf-8",
    )
    report = SlimReport(
        distribution_count=1,
        total_unique_bytes=100,
        total_claimed_bytes=100,
        exclusive_bytes=100,
        shared_bytes=0,
        estimated_reclaimable_bytes=0,
        packages=(),
        warnings=(),
    )
    monkeypatch.setattr("whypip.cli.distributions_for_environment", lambda target: ())
    monkeypatch.setattr("whypip.cli.run_slim", lambda distributions=None, environment=None: report)

    assert main(["slim", "--venv", str(root), "--max-mb", "1", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["budget"]["accounting_complete"] is True
    assert payload["environment"]["marker_warnings"]
