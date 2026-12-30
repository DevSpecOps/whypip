from __future__ import annotations

import json
from pathlib import Path

import pytest

from whypip import EnvironmentComparisonError, compare_venvs
from whypip.cli import main


def _make_venv(root: Path, version: str = "3.11.8", include_implementation: bool = True) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    site_packages = root / "lib" / ("python" + ".".join(version.split(".")[:2])) / "site-packages"
    site_packages.mkdir(parents=True)
    config = [
        "home = /opt/python",
        "version = {0}".format(version),
        "include-system-site-packages = false",
    ]
    if include_implementation:
        config.append("implementation = CPython")
    (root / "pyvenv.cfg").write_text("\n".join(config) + "\n", encoding="utf-8")
    return site_packages


def _write_distribution(
    site_packages: Path,
    directory_name: str,
    name: str,
    version: str,
) -> Path:
    metadata_dir = site_packages / (directory_name + ".dist-info")
    metadata_dir.mkdir()
    (metadata_dir / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: {0}\nVersion: {1}\n".format(name, version),
        encoding="utf-8",
    )
    return metadata_dir


def test_compare_venvs_reports_added_removed_changed_and_unchanged(tmp_path):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _make_venv(left_root)
    right = _make_venv(right_root)

    _write_distribution(left, "requests-2.31.0", "requests", "2.31.0")
    _write_distribution(left, "numpy-1.26.0", "numpy", "1.26.0")
    _write_distribution(left, "old-only-0.9", "old-only", "0.9")

    _write_distribution(right, "requests-2.32.0", "requests", "2.32.0")
    _write_distribution(right, "numpy-1.26", "numpy", "1.26")
    _write_distribution(right, "new-only-1.0", "new-only", "1.0")

    report = compare_venvs(left_root, right_root)

    assert report.unchanged_count == 1
    assert [item.canonical_name for item in report.added] == ["new-only"]
    assert [item.canonical_name for item in report.removed] == ["old-only"]
    assert [item.canonical_name for item in report.version_changed] == ["requests"]
    assert report.version_changed[0].left_versions == ("2.31.0",)
    assert report.version_changed[0].right_versions == ("2.32.0",)
    assert report.has_differences is True
    assert report.complete is True


def test_compare_venvs_uses_pep440_equivalence_for_versions(tmp_path):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _make_venv(left_root)
    right = _make_venv(right_root)
    _write_distribution(left, "demo-a-1.0", "demo-a", "1.0")
    _write_distribution(right, "demo_a-1.0.0", "demo_a", "1.0.0")

    report = compare_venvs(left_root, right_root)

    assert report.unchanged_count == 1
    assert not report.has_differences


def test_compare_venvs_detects_duplicate_metadata_count_drift(tmp_path):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _make_venv(left_root)
    right = _make_venv(right_root)

    _write_distribution(left, "duplicate-a-1.0", "duplicate", "1.0")
    _write_distribution(left, "duplicate-b-1.0", "duplicate", "1.0")
    _write_distribution(right, "duplicate-1.0", "duplicate", "1.0")

    report = compare_venvs(left_root, right_root)

    assert report.version_changed[0].canonical_name == "duplicate"
    assert report.version_changed[0].left_versions == ("1.0", "1.0")
    assert report.version_changed[0].right_versions == ("1.0",)


def test_compare_venvs_uses_exact_text_for_invalid_pep440_versions(tmp_path):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _make_venv(left_root)
    right = _make_venv(right_root)
    _write_distribution(left, "legacy-a", "legacy", "custom-build")
    _write_distribution(right, "legacy-b", "legacy", "custom-build")

    report = compare_venvs(left_root, right_root)

    assert report.unchanged_count == 1
    assert report.complete is False
    assert any("non-PEP 440 version" in warning for warning in report.warnings)


def test_compare_venvs_marks_metadata_coverage_warnings_incomplete(tmp_path):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _make_venv(left_root)
    right = _make_venv(right_root)
    _write_distribution(left, "sample-1.0", "sample", "1.0")
    _write_distribution(right, "sample-1.0", "sample", "1.0")
    (left / "executable.pth").write_text(
        "import pathlib; pathlib.Path('must-not-run').touch()\n",
        encoding="utf-8",
    )

    report = compare_venvs(left_root, right_root)

    assert report.has_differences is False
    assert report.complete is False
    assert any("executable .pth line was not run" in warning for warning in report.warnings)


def test_compare_venvs_keeps_marker_warnings_separate_from_completeness(tmp_path):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _make_venv(left_root, include_implementation=False)
    right = _make_venv(right_root, include_implementation=False)
    _write_distribution(left, "sample-1.0", "sample", "1.0")
    _write_distribution(right, "sample-1.0", "sample", "1.0")

    report = compare_venvs(left_root, right_root)

    assert report.complete is True
    assert report.marker_warnings
    assert report.warnings == ()


def test_compare_venvs_fails_closed_when_distribution_name_is_missing(tmp_path):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _make_venv(left_root)
    _make_venv(right_root)
    malformed = left / "broken-1.0.dist-info"
    malformed.mkdir()
    (malformed / "METADATA").write_text(
        "Metadata-Version: 2.1\nVersion: 1.0\n",
        encoding="utf-8",
    )

    with pytest.raises(EnvironmentComparisonError, match="no valid Name"):
        compare_venvs(left_root, right_root)


def test_compare_cli_emits_versioned_json_and_optional_diff_exit_code(tmp_path, capsys):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _make_venv(left_root)
    right = _make_venv(right_root)
    _write_distribution(left, "old-1.0", "old", "1.0")
    _write_distribution(right, "new-1.0", "new", "1.0")

    assert main(["compare", str(left_root), str(right_root), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.compare.v1"
    assert payload["summary"]["has_differences"] is True
    assert payload["added"][0]["canonical_name"] == "new"
    assert payload["removed"][0]["canonical_name"] == "old"

    assert main(
        ["compare", str(left_root), str(right_root), "--json", "--fail-on-diff"]
    ) == 1
    assert json.loads(capsys.readouterr().out)["summary"]["has_differences"] is True


def test_compare_cli_strict_fails_on_warnings_and_text_displays_changes(tmp_path, capsys):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left = _make_venv(left_root)
    right = _make_venv(right_root)
    _write_distribution(left, "sample-1.0", "sample", "1.0")
    _write_distribution(right, "sample-1.0", "sample", "1.1")
    (left / "executable.pth").write_text("import os\n", encoding="utf-8")

    assert main(["compare", str(left_root), str(right_root)]) == 0
    output = capsys.readouterr().out
    assert "Version changes: 1" in output
    assert "sample" in output

    assert main(["compare", str(left_root), str(right_root), "--strict"]) == 1
    assert "schema_version" not in capsys.readouterr().out
