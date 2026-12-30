import json
from email.message import Message

from whypip.cli import main
from whypip.graph import build_graph
from whypip.render import (
    dependency_graph_data,
    render_dependency_tree,
    render_graphviz,
)


class FakeDistribution:
    def __init__(self, name, version="1.0", requires=(), extras=()):
        self.metadata = Message()
        self.metadata["Name"] = name
        for extra in extras:
            self.metadata["Provides-Extra"] = extra
        self.version = version
        self.requires = list(requires)


def make_graph():
    return build_graph(
        [
            FakeDistribution(
                "application",
                requires=["framework", "shared", "missing-core>=1"],
            ),
            FakeDistribution(
                "framework",
                requires=[
                    "shared",
                    'doc-tool; extra == "docs"',
                    'missing-doc-tool; extra == "docs"',
                ],
                extras=["docs"],
            ),
            FakeDistribution("shared"),
            FakeDistribution("doc-tool"),
            FakeDistribution("alpha", requires=["beta"]),
            FakeDistribution("beta", requires=["alpha"]),
        ]
    )


def test_tree_renders_cycles_shared_nodes_and_required_missing_edges():
    output = render_dependency_tree(make_graph(), color=False)

    assert "alpha==1.0 [root cycle component: alpha, beta]" in output
    assert "[cycle → alpha]" in output
    assert "shared==1.0 [shared; already expanded]" in output
    assert "Optional extras: docs (2 optional requirements)" in output
    assert "doc-tool==1.0 [optional, extra=docs]" not in output
    assert "missing-core [missing required]" in output
    assert "missing-doc-tool [missing optional, extra=docs]" not in output
    assert "Packages: 6 | active edges: 5 | optional references: 1 | missing required: 1 | missing optional: 1" in output
    assert "Direction: requiring package -> dependency" in output


def test_tree_root_filters_to_active_dependency_closure():
    output = render_dependency_tree(
        make_graph(), root="application", color=False, include_optional=True
    )

    assert "application==1.0 [selected root]" in output
    assert "framework==1.0" in output
    assert "shared==1.0" in output
    assert "doc-tool==1.0 [optional, extra=docs]" in output
    assert "alpha==1.0" not in output
    assert "beta==1.0" not in output


def test_tree_root_compacts_optional_references_without_hiding_active_packages():
    output = render_dependency_tree(
        make_graph(), root="application", color=False
    )

    assert "application==1.0 [selected root]" in output
    assert "framework==1.0" in output
    assert "Optional extras: docs (2 optional requirements)" in output
    assert "doc-tool==1.0 [optional, extra=docs]" not in output
    assert "missing-doc-tool [missing optional, extra=docs]" not in output
    assert "Packages: 3 | active edges: 3 | optional references: 1 | missing required: 1 | missing optional: 1" in output


def test_tree_include_optional_expands_installed_and_missing_extras():
    output = render_dependency_tree(
        make_graph(), root="application", color=False, include_optional=True
    )

    assert "doc-tool==1.0 [optional, extra=docs]" in output
    assert "missing-doc-tool [missing optional, extra=docs]" in output
    assert "Optional extras:" not in output
    assert "missing required: 1 | missing optional: 1" in output


def test_tree_compacts_optional_requirements_per_extra():
    graph = build_graph(
        [
            FakeDistribution(
                "setuptools",
                requires=[
                    'pytest; extra == "testing"',
                    'wheel; extra == "testing"',
                    'build; extra == "testing"',
                    'sphinx; extra == "docs"',
                    'furo; extra == "docs"',
                ],
                extras=["testing", "docs"],
            ),
            FakeDistribution("pytest"),
            FakeDistribution("wheel"),
        ]
    )

    output = render_dependency_tree(graph, color=False)

    assert "Optional extras: docs (2 optional requirements), testing (3 optional requirements)" in output
    assert "pytest==1.0 [optional" not in output
    assert "build [missing optional" not in output
    assert "Packages: 3 | active edges: 0 | optional references: 2 | missing required: 0 | missing optional: 3" in output

    expanded = render_dependency_tree(graph, color=False, include_optional=True)
    assert "pytest==1.0 [optional, extra=testing]" in expanded
    assert "build [missing optional, extra=testing]" in expanded
    assert "sphinx [missing optional, extra=docs]" in expanded


def test_tree_output_is_deterministic_and_supports_ascii_connectors():
    graph = make_graph()
    first = render_dependency_tree(graph, root="application", color=False, ascii_only=True)
    second = render_dependency_tree(graph, root="application", color=False, ascii_only=True)

    assert first == second
    assert "|-- " in first
    assert "\\-- " in first
    assert "→" not in first


def test_tree_falls_back_to_ascii_for_legacy_stdout_encoding(monkeypatch):
    class LegacyTerminal:
        encoding = "cp1252"

        def isatty(self):
            return False

    monkeypatch.setattr("whypip.render.sys.stdout", LegacyTerminal())
    output = render_dependency_tree(make_graph())

    assert "|-- " in output
    assert "\\-- " in output
    assert "├── " not in output
    assert "→" not in output


def test_tree_color_can_be_forced_and_disabled(monkeypatch):
    graph = make_graph()
    colored = render_dependency_tree(graph, root="application", color=True)
    plain = render_dependency_tree(graph, root="application", color=False)

    assert "\x1b[" in colored
    assert "\x1b[" not in plain
    assert "\x1b[31m" in colored
    assert "\x1b[33m" in colored


def test_no_color_environment_disables_auto_color(monkeypatch):
    class Terminal:
        def isatty(self):
            return True

    monkeypatch.setattr("whypip.render.sys.stdout", Terminal())
    monkeypatch.setenv("NO_COLOR", "")
    output = render_dependency_tree(make_graph())

    assert "\x1b[" not in output


def test_graph_json_contains_stable_nodes_and_separate_edge_classes():
    data = dependency_graph_data(make_graph(), root="application")

    assert data["schema_version"] == "whypip.graph.v1"
    assert data["selected_root"] == "application"
    assert data["root_components"] == [["application"]]
    assert data["distribution_count"] == 4
    assert data["active_edge_count"] == 3
    assert data["optional_edge_count"] == 1
    assert data["missing_dependency_count"] == 2
    assert {node["canonical_name"] for node in data["nodes"]} == {
        "application",
        "framework",
        "shared",
        "doc-tool",
    }
    assert data["optional_edges"] == [
        {"source": "framework", "target": "doc-tool", "extra": "docs"}
    ]
    assert data["missing_dependencies"] == [
        {"source": "application", "target": "missing-core", "extra": None},
        {"source": "framework", "target": "missing-doc-tool", "extra": "docs"},
    ]


def test_graphviz_dot_includes_active_optional_missing_and_cycle_nodes():
    output = render_graphviz(make_graph())

    assert output.startswith("digraph whypip {")
    assert '"application" -> "framework";' in output
    assert '"application" -> "shared";' in output
    assert '"framework" -> "doc-tool" [style="dashed", color="orange"' in output
    assert '"application" -> "missing-core" [style="dashed", color="red"' in output
    assert '"alpha" [label="alpha==1.0", shape="doubleoctagon"];' in output
    assert '"beta" -> "alpha";' in output
    assert output.endswith("}\n")


def test_graphviz_dot_root_filter_excludes_unrelated_components():
    output = render_graphviz(make_graph(), root="application")

    assert '"application" -> "framework";' in output
    assert '"alpha"' not in output
    assert '"beta"' not in output


def test_missing_root_has_no_silent_empty_graph():
    graph = make_graph()

    assert "is not installed" in render_dependency_tree(
        graph, root="absent", color=False
    )
    assert dependency_graph_data(graph, root="absent")["nodes"] == []


def test_cli_graph_supports_tree_json_and_dot(monkeypatch, capsys):
    graph = make_graph()
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)

    assert main(["graph", "--root", "application", "--no-color"]) == 0
    tree = capsys.readouterr().out
    assert "application==1.0 [selected root]" in tree
    assert "Optional extras: docs (2 optional requirements)" in tree
    assert "\x1b[" not in tree

    assert main(
        ["graph", "--root", "application", "--no-color", "--include-optional"]
    ) == 0
    expanded_tree = capsys.readouterr().out
    assert "doc-tool==1.0 [optional, extra=docs]" in expanded_tree
    assert "missing-doc-tool [missing optional, extra=docs]" in expanded_tree
    assert "Optional extras:" not in expanded_tree

    assert main(["graph", "--root", "application", "--format", "json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.graph.v1"
    assert payload["found"] is True

    assert main(
        [
            "graph",
            "--root",
            "application",
            "--format",
            "json",
            "--include-optional",
        ]
    ) == 0
    payload_with_optional_flag = json.loads(capsys.readouterr().out)
    assert payload_with_optional_flag == payload

    assert main(["graph", "--root", "application", "--format", "dot"]) == 0
    assert capsys.readouterr().out.startswith("digraph whypip {")


def test_cli_graph_reports_unknown_root_with_nonzero_status(monkeypatch, capsys):
    monkeypatch.setattr("whypip.cli.build_graph", lambda: make_graph())

    assert main(["graph", "--root", "not-installed"]) == 1
    assert "not installed" in capsys.readouterr().out

    assert main(["graph", "--root", "not-installed", "--format", "json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["found"] is False
    assert payload["nodes"] == []


def test_cli_graph_foreign_venv_uses_target_marker_environment(
    monkeypatch, tmp_path, capsys
):
    root = tmp_path / "foreign-venv"
    site_packages = root / "lib" / "python3.9" / "site-packages"
    site_packages.mkdir(parents=True)
    (root / "pyvenv.cfg").write_text(
        "version = 3.9.18\nimplementation = CPython\ninclude-system-site-packages = false\n",
        encoding="utf-8",
    )
    captured = {}

    def capture_build(distributions=None, environment=None):
        captured["environment"] = dict(environment or {})
        return build_graph(distributions, environment)

    monkeypatch.setattr(
        "whypip.cli.distributions_for_environment",
        lambda target: (FakeDistribution("application"),),
    )
    monkeypatch.setattr("whypip.cli.build_graph", capture_build)

    assert main(
        ["graph", "--venv", str(root), "--format", "json", "--root", "application"]
    ) == 0
    payload = json.loads(capsys.readouterr().out)

    assert captured["environment"]["python_version"] == "3.9"
    assert payload["environment"]["kind"] == "venv"
    assert payload["environment"]["activated"] is False
    assert payload["environment"]["target_packages_imported"] is False
