from email.message import Message

from whypip import inspect_doctor, inspect_graph, inspect_slim, inspect_venv
from whypip.environment import EnvironmentResolutionError


class FakeDistribution:
    def __init__(self, root, name, version="1.0", requires=(), requested=False):
        from pathlib import Path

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

    def read_text(self, filename):
        if filename == "METADATA":
            return self.metadata.as_string()
        if filename == "RECORD":
            return "demo.py,,0\ndemo.dist-info/RECORD,,\n"
        if filename == "REQUESTED":
            return "" if self.requested else None
        return None

    def locate_file(self, path):
        return self.root / path


def test_public_inspection_api_accepts_explicit_distributions(tmp_path):
    app = FakeDistribution(
        tmp_path / "app", "application", requires=["dependency"], requested=True
    )
    dependency = FakeDistribution(tmp_path / "dependency", "dependency")

    graph = inspect_graph([app, dependency])
    doctor = inspect_doctor([app, dependency])
    slim = inspect_slim([app, dependency])

    assert "application" in graph.distributions
    assert graph.active_edges
    assert doctor.distribution_count == 2
    assert slim.distribution_count == 2


def test_public_inspection_api_accepts_marker_environment(tmp_path):
    app = FakeDistribution(
        tmp_path / "app", "application", requires=["old-runtime; python_version < '3.10'"]
    )

    current_graph = inspect_graph([app], environment={"python_version": "3.11"})
    old_graph = inspect_graph([app], environment={"python_version": "3.9"})

    assert not current_graph.missing_dependencies
    assert old_graph.missing_dependencies[0].target == "old-runtime"


def test_inspect_venv_returns_metadata_only_snapshot(tmp_path):
    root = tmp_path / "venv"
    site_packages = root / "lib" / "python3.11" / "site-packages"
    site_packages.mkdir(parents=True)
    (root / "pyvenv.cfg").write_text(
        "version = 3.11.18\ninclude-system-site-packages = false\n",
        encoding="utf-8",
    )
    metadata_dir = site_packages / "sample_package-1.2.3.dist-info"
    metadata_dir.mkdir()
    (metadata_dir / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: sample-package\nVersion: 1.2.3\n",
        encoding="utf-8",
    )
    (metadata_dir / "RECORD").write_text("", encoding="utf-8")

    inspection = inspect_venv(str(root))

    assert inspection.target.root == root.resolve()
    assert [item.metadata["Name"] for item in inspection.distributions] == [
        "sample-package"
    ]


def test_inspect_venv_rejects_non_venv_directory(tmp_path):
    try:
        inspect_venv(tmp_path)
    except EnvironmentResolutionError:
        pass
    else:
        raise AssertionError("inspect_venv accepted a directory without pyvenv.cfg")


def test_documented_public_api_and_exceptions_are_exported():
    import whypip

    expected = {
        "inspect_graph",
        "Policy",
        "PolicyConfigurationError",
        "PolicyFinding",
        "PolicyReport",
        "check_policy",
        "inspect_doctor",
        "inspect_slim",
        "inspect_venv",
        "VenvInspection",
        "GraphBuildError",
        "DoctorInspectionError",
        "SlimInspectionError",
        "EnvironmentResolutionError",
        "DoctorReport",
        "SlimReport",
        "EnvironmentTarget",
    }
    assert expected.issubset(set(whypip.__all__))
    assert all(hasattr(whypip, name) for name in expected)
