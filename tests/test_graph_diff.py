import json
from email.message import Message
from pathlib import Path

from whypip import diff_dependency_graphs, diff_venv_graphs
from whypip.cli import main
from whypip.graph import build_graph
from whypip.graph_diff import graph_diff_data


class FakeDistribution:
    def __init__(self, name, version="1.0", requires=(), extras=()):
        self.metadata = Message()
        self.metadata["Name"] = name
        for extra in extras:
            self.metadata["Provides-Extra"] = extra
        self.version = version
        self.requires = list(requires)


def _left_graph():
    return build_graph(
        [
            FakeDistribution(
                "app",
                requires=[
                    "common",
                    'docs-helper; extra == "docs"',
                    "missing-left>=1",
                ],
                extras=["docs"],
            ),
            FakeDistribution("worker", requires=["common"]),
            FakeDistribution("common", "1.0"),
            FakeDistribution("docs-helper"),
            FakeDistribution("removed"),
            FakeDistribution("tool", "1.0", extras=["docs"]),
            FakeDistribution("cycle-a", requires=["cycle-b"]),
            FakeDistribution("cycle-b", requires=["cycle-a"]),
        ]
    )


def _right_graph():
    return build_graph(
        [
            FakeDistribution(
                "app",
                requires=["plugin", "missing-right>=1"],
                extras=["test"],
            ),
            FakeDistribution("worker", requires=["common"]),
            FakeDistribution("common", "1.0.0"),
            FakeDistribution("plugin"),
            FakeDistribution("docs-helper"),
            FakeDistribution("tool", "2.0", extras=["test"]),
            FakeDistribution("cycle-a", requires=["cycle-b"]),
            FakeDistribution("cycle-b"),
        ]
    )


def _make_venv(root: Path, implementation: bool = True) -> Path:
    site_packages = root / "lib" / "python3.11" / "site-packages"
    site_packages.mkdir(parents=True)
    config = [
        "home = /opt/python",
        "version = 3.11.8",
        "include-system-site-packages = false",
    ]
    if implementation:
        config.append("implementation = CPython")
    (root / "pyvenv.cfg").write_text("\n".join(config) + "\n", encoding="utf-8")
    return site_packages


def _write_dist(site_packages, name, version="1.0", requires=()):
    metadata = site_packages / (name + "-" + version + ".dist-info")
    metadata.mkdir()
    lines = ["Metadata-Version: 2.1", "Name: " + name, "Version: " + version]
    lines.extend("Requires-Dist: " + item for item in requires)
    (metadata / "METADATA").write_text("\n".join(lines) + "\n", encoding="utf-8")
    return metadata


def test_graph_diff_reports_nodes_edges_missing_optional_and_shared_changes():
    report = diff_dependency_graphs(_left_graph(), _right_graph())

    assert report.has_differences
    assert report.complete
    assert [item.canonical_name for item in report.added_nodes] == ["plugin"]
    assert [item.canonical_name for item in report.removed_nodes] == ["removed"]
    assert [item.canonical_name for item in report.changed_nodes] == ["app", "tool"]
    assert report.changed_nodes[0].changed_fields == ("provided_extras",)
    assert report.changed_nodes[1].changed_fields == ("version", "provided_extras")
    assert report.unchanged_distribution_count == 5

    assert [(edge.source, edge.target) for edge in report.added_active_edges] == [
        ("app", "plugin")
    ]
    assert [(edge.source, edge.target) for edge in report.removed_active_edges] == [
        ("app", "common"),
        ("cycle-b", "cycle-a"),
    ]
    assert [
        (edge.source, edge.target, edge.extra)
        for edge in report.removed_optional_edges
    ] == [("app", "docs-helper", "docs")]
    assert [
        (item.source, item.target) for item in report.added_missing_dependencies
    ] == [("app", "missing-right")]
    assert [
        (item.source, item.target) for item in report.removed_missing_dependencies
    ] == [("app", "missing-left")]

    assert len(report.shared_dependency_changes) == 1
    shared = report.shared_dependency_changes[0]
    assert shared.canonical_name == "common"
    assert shared.left_parents == ("app", "worker")
    assert shared.right_parents == ("worker",)
    assert shared.removed_parents == ("app",)
    assert shared.left_shared is True
    assert shared.right_shared is False

    assert ("cycle-a", "cycle-b") in report.removed_root_components
    assert ("cycle-a",) in report.added_root_components


def test_graph_diff_uses_pep440_equivalence_for_node_versions():
    left = build_graph([FakeDistribution("sample", "1.0")])
    right = build_graph([FakeDistribution("sample", "1.0.0")])

    report = diff_dependency_graphs(left, right)

    assert report.unchanged_distribution_count == 1
    assert not report.changed_nodes
    assert not report.has_differences
    assert report.complete


def test_graph_diff_marks_non_pep440_versions_incomplete():
    left = build_graph([FakeDistribution("legacy", "custom-build")])
    right = build_graph([FakeDistribution("legacy", "custom-build")])

    report = diff_dependency_graphs(left, right)

    assert not report.has_differences
    assert report.complete is False
    assert len(report.warnings) == 2
    assert all("non-PEP 440 version" in item for item in report.warnings)


def test_graph_diff_is_deterministic_and_json_schema_is_versioned():
    first = graph_diff_data(diff_dependency_graphs(_left_graph(), _right_graph()))
    second = graph_diff_data(diff_dependency_graphs(_left_graph(), _right_graph()))

    assert first == second
    assert first["schema_version"] == "whypip.graph-diff.v1"
    assert first["summary"]["has_differences"] is True
    assert first["summary"]["shared_dependency_change_count"] == 1
    assert first["shared_dependency_changes"][0]["canonical_name"] == "common"


def test_empty_graph_diff_is_clean():
    graph = build_graph([])
    report = diff_dependency_graphs(graph, graph)

    assert report.complete
    assert not report.has_differences
    assert report.left_distribution_count == 0
    assert report.right_distribution_count == 0


def test_diff_venv_graphs_and_cli_report_structure(tmp_path, capsys):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left_site = _make_venv(left_root)
    right_site = _make_venv(right_root)

    _write_dist(left_site, "app", requires=["common"])
    _write_dist(left_site, "common")
    _write_dist(right_site, "app", requires=["plugin"])
    _write_dist(right_site, "plugin")
    _write_dist(right_site, "common")

    api_report = diff_venv_graphs(left_root, right_root)
    assert api_report.has_differences
    assert api_report.complete
    assert api_report.left_environment is not None
    assert api_report.right_environment is not None

    status = main(
        [
            "graph-diff",
            str(left_root),
            str(right_root),
            "--json",
            "--fail-on-diff",
        ]
    )
    assert status == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.graph-diff.v1"
    assert payload["left"]["root"] == str(left_root.resolve())
    assert payload["right"]["root"] == str(right_root.resolve())
    assert payload["summary"]["added_node_count"] == 1
    assert payload["summary"]["added_active_edge_count"] == 1
    assert payload["added_active_edges"] == [
        {"source": "app", "target": "plugin", "extra": None}
    ]
    assert payload["removed_active_edges"] == [
        {"source": "app", "target": "common", "extra": None}
    ]


def test_graph_diff_cli_text_and_clean_exit_code(tmp_path, capsys):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left_site = _make_venv(left_root)
    right_site = _make_venv(right_root)
    _write_dist(left_site, "sample")
    _write_dist(right_site, "sample")

    assert main(["graph-diff", str(left_root), str(right_root)]) == 0
    output = capsys.readouterr().out
    assert "whypip dependency graph diff" in output
    assert "Nodes: +0 -0 changed=0 unchanged=1" in output


def test_graph_diff_strict_fails_on_marker_warnings(tmp_path, capsys):
    left_root = tmp_path / "left"
    right_root = tmp_path / "right"
    left_site = _make_venv(left_root, implementation=False)
    right_site = _make_venv(right_root, implementation=False)
    _write_dist(left_site, "sample")
    _write_dist(right_site, "sample")

    assert main(
        ["graph-diff", str(left_root), str(right_root), "--strict", "--json"]
    ) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["complete"] is True
    assert payload["marker_warnings"]


def test_graph_diff_rejects_unresolvable_environment(tmp_path, capsys):
    missing = tmp_path / "missing"
    other = tmp_path / "other"
    _make_venv(other)

    assert main(["graph-diff", str(missing), str(other)]) == 2
    assert "dependency graph comparison failed" in capsys.readouterr().err
