import json

import pytest

from whypip.environment import (
    EnvironmentResolutionError,
    distributions_for_environment,
    environment_data,
    resolve_venv,
)


def _make_venv(root, version="3.11.18", implementation="CPython", include_system=False):
    root.mkdir(parents=True, exist_ok=True)
    config = [
        "home = /opt/python",
        "include-system-site-packages = {0}".format(
            "true" if include_system else "false"
        ),
        "version = {0}".format(version),
        "implementation = {0}".format(implementation),
    ]
    (root / "pyvenv.cfg").write_text("\n".join(config) + "\n", encoding="utf-8")
    site_packages = root / "lib" / ("python{0}".format(".".join(version.split(".")[:2]))) / "site-packages"
    site_packages.mkdir(parents=True)
    return site_packages


def _write_distribution(site_packages, name, version="1.2.3", requires=()):
    canonical = name.replace("-", "_")
    metadata_dir = site_packages / "{0}-{1}.dist-info".format(canonical, version)
    metadata_dir.mkdir(parents=True)
    lines = [
        "Metadata-Version: 2.1",
        "Name: {0}".format(name),
        "Version: {0}".format(version),
    ]
    lines.extend("Requires-Dist: {0}".format(item) for item in requires)
    (metadata_dir / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")
    (metadata_dir / "RECORD").write_text(
        "{0}/METADATA,,{1}\n{0}/RECORD,,\n".format(
            metadata_dir.name, (metadata_dir / "METADATA").stat().st_size
        ),
        encoding="utf-8",
    )
    return metadata_dir


def test_resolve_venv_reads_version_and_paths_without_activation(tmp_path):
    root = tmp_path / "venv"
    site_packages = _make_venv(root)

    target = resolve_venv(root)

    assert target.root == root.resolve()
    assert target.site_packages == (site_packages.resolve(),)
    assert target.python_version == "3.11"
    assert target.python_full_version == "3.11.18"
    assert target.implementation == "CPython"
    assert target.marker_environment["python_version"] == "3.11"
    assert target.marker_environment["python_full_version"] == "3.11.18"
    assert target.marker_environment["platform_python_implementation"] == "CPython"


def test_foreign_distribution_metadata_is_enumerated_without_running_venv(tmp_path):
    root = tmp_path / "venv"
    site_packages = _make_venv(root)
    marker = tmp_path / "must-not-execute"
    _write_distribution(site_packages, "sample-package")
    executable_line = "import pathlib; pathlib.Path({0!r}).write_text('executed')".format(
        str(marker)
    )
    (site_packages / "hostile.pth").write_text(executable_line + "\n", encoding="utf-8")

    target = resolve_venv(root)
    distributions = distributions_for_environment(target)

    assert [item.metadata["Name"] for item in distributions] == ["sample-package"]
    assert not marker.exists()
    assert any("executable .pth line was not run" in warning for warning in target.warnings)


def test_safe_pth_paths_inside_venv_are_included_and_external_paths_excluded(tmp_path):
    root = tmp_path / "venv"
    site_packages = _make_venv(root)
    extra = root / "vendor"
    extra.mkdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (site_packages / "paths.pth").write_text(
        "../../.." + "/vendor\n" + str(outside) + "\n",
        encoding="utf-8",
    )

    target = resolve_venv(root)

    assert extra.resolve() in target.site_packages
    assert outside.resolve() not in target.site_packages
    assert any("external .pth path was excluded" in warning for warning in target.warnings)


def test_external_symlink_site_packages_is_not_followed(tmp_path):
    root = tmp_path / "venv"
    _make_venv(root)
    external = tmp_path / "external-site-packages"
    external.mkdir()
    link = root / "lib" / "python3.11" / "external"
    try:
        link.symlink_to(external, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    target = resolve_venv(root)
    assert external.resolve() not in target.site_packages


def test_include_system_site_packages_is_reported_but_not_added(tmp_path):
    root = tmp_path / "venv"
    site_packages = _make_venv(root, include_system=True)
    target = resolve_venv(root)

    assert target.include_system_site_packages is True
    assert target.site_packages == (site_packages.resolve(),)
    assert any("base-interpreter packages" in warning for warning in target.warnings)


def test_missing_or_invalid_venv_configuration_fails_closed(tmp_path):
    with pytest.raises(EnvironmentResolutionError, match="Venv path does not exist"):
        resolve_venv(tmp_path / "not-a-venv")

    root = tmp_path / "bad-version"
    root.mkdir()
    (root / "pyvenv.cfg").write_text("home = /opt/python\n", encoding="utf-8")
    with pytest.raises(EnvironmentResolutionError, match="Cannot determine"):
        resolve_venv(root)


def test_venv_without_site_packages_is_rejected(tmp_path):
    root = tmp_path / "venv"
    root.mkdir()
    (root / "pyvenv.cfg").write_text(
        "version = 3.11.8\ninclude-system-site-packages = false\n",
        encoding="utf-8",
    )
    with pytest.raises(EnvironmentResolutionError, match="No site-packages"):
        resolve_venv(root)


def test_environment_data_marks_inspection_as_inactive_and_metadata_only(tmp_path):
    root = tmp_path / "venv"
    _make_venv(root)
    target = resolve_venv(root)

    payload = environment_data(target)

    assert payload["kind"] == "venv"
    assert payload["activated"] is False
    assert payload["target_packages_imported"] is False
    json.dumps(payload)


def test_python_minor_version_is_used_when_patch_version_is_unavailable(tmp_path):
    root = tmp_path / "venv"
    _make_venv(root, version="3.9")
    target = resolve_venv(root)

    assert target.python_version == "3.9"
    assert target.python_full_version == "3.9.0"
    assert target.marker_warnings
    assert "patch version" in target.marker_warnings[0]



def test_missing_implementation_is_reported_as_marker_warning(tmp_path):
    root = tmp_path / "venv"
    _make_venv(root, version="3.11.18", implementation="")
    config_path = root / "pyvenv.cfg"
    config_path.write_text(
        "home = /opt/python\nversion = 3.11.18\ninclude-system-site-packages = false\n",
        encoding="utf-8",
    )

    target = resolve_venv(root)

    assert target.marker_warnings
    assert "does not identify the Python implementation" in target.marker_warnings[0]
    assert target.warnings == ()


def test_unknown_include_system_site_packages_value_fails_closed(tmp_path):
    root = tmp_path / "venv"
    _make_venv(root)
    config_path = root / "pyvenv.cfg"
    config_path.write_text(
        "home = /opt/python\nversion = 3.11.18\ninclude-system-site-packages = maybe\n",
        encoding="utf-8",
    )

    with pytest.raises(EnvironmentResolutionError, match="must be true or false"):
        resolve_venv(root)


def test_symlinked_pth_file_outside_venv_is_not_read(tmp_path):
    root = tmp_path / "venv"
    site_packages = _make_venv(root)
    marker = tmp_path / "pth-should-not-be-read"
    external_pth = tmp_path / "external.pth"
    external_pth.write_text(
        "import pathlib; pathlib.Path({0!r}).write_text('executed')\n".format(str(marker)),
        encoding="utf-8",
    )
    link = site_packages / "external.pth"
    try:
        link.symlink_to(external_pth)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable on this platform.")

    target = resolve_venv(root)

    assert not marker.exists()
    assert any("symlinked .pth file escapes" in warning for warning in target.warnings)


def test_external_distribution_metadata_symlink_is_excluded(tmp_path):
    root = tmp_path / "venv"
    site_packages = _make_venv(root)
    external = tmp_path / "external"
    metadata_dir = external / "external-package-9.9.dist-info"
    metadata_dir.mkdir(parents=True)
    (metadata_dir / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: external-package\nVersion: 9.9\n",
        encoding="utf-8",
    )
    (metadata_dir / "RECORD").write_text("", encoding="utf-8")
    link = site_packages / metadata_dir.name
    try:
        link.symlink_to(metadata_dir, target_is_directory=True)
    except (OSError, NotImplementedError):
        pytest.skip("Directory symlinks are unavailable on this platform.")

    target = resolve_venv(root)
    distributions = distributions_for_environment(target)

    assert not distributions
    assert any("metadata symlink escapes" in warning for warning in target.warnings)


def test_external_metadata_file_symlink_excludes_distribution(tmp_path):
    root = tmp_path / "venv"
    site_packages = _make_venv(root)
    metadata_dir = site_packages / "sample-1.0.dist-info"
    metadata_dir.mkdir()
    outside_metadata = tmp_path / "external-METADATA"
    outside_metadata.write_text(
        "Metadata-Version: 2.1\nName: escaped-package\nVersion: 8.8\n",
        encoding="utf-8",
    )
    try:
        (metadata_dir / "METADATA").symlink_to(outside_metadata)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable on this platform.")
    (metadata_dir / "RECORD").write_text("", encoding="utf-8")

    target = resolve_venv(root)
    distributions = distributions_for_environment(target)

    assert not distributions
    assert any("metadata contains a broken or external symlink" in warning for warning in target.warnings)


def test_external_record_file_symlink_is_not_opened_by_doctor_or_slim(tmp_path):
    from whypip.doctor import run_doctor
    from whypip.slim import run_slim

    root = tmp_path / "venv"
    site_packages = _make_venv(root)
    metadata_dir = site_packages / "sample-1.0.dist-info"
    metadata_dir.mkdir()
    metadata_text = "Metadata-Version: 2.1\nName: sample\nVersion: 1.0\n"
    (metadata_dir / "METADATA").write_text(metadata_text, encoding="utf-8")
    payload = tmp_path / "external-payload.bin"
    payload.write_bytes(b"do-not-read")
    link = site_packages / "payload.bin"
    try:
        link.symlink_to(payload)
    except (OSError, NotImplementedError):
        pytest.skip("File symlinks are unavailable on this platform.")
    (metadata_dir / "RECORD").write_text("payload.bin,,10\n", encoding="utf-8")

    target = resolve_venv(root)
    distributions = distributions_for_environment(target)
    doctor = run_doctor(distributions)
    slim = run_slim(distributions)

    assert any(item.code == "record_path_outside_environment" for item in doctor.findings)
    assert any("RECORD path escapes" in warning for warning in slim.warnings)
