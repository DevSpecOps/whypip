from email.message import Message

import pytest

from whypip.graph import (
    GraphBuildError,
    build_graph,
    canonicalize_name,
    parse_requirement,
)


class FakeDistribution:
    def __init__(self, name, version="1.0", requires=(), extras=()):
        self.metadata = Message()
        self.metadata["Name"] = name
        for extra in extras:
            self.metadata["Provides-Extra"] = extra
        self.version = version
        self.requires = list(requires)


def test_pep503_name_canonicalization():
    assert canonicalize_name("PyYAML") == "pyyaml"
    assert canonicalize_name("my_package.name") == "my-package-name"
    assert canonicalize_name("PyYAML") == canonicalize_name("pyyaml")
    assert canonicalize_name("py_yaml") == "py-yaml"
    assert canonicalize_name("a---b") == "a-b"


def test_parse_requirement_preserves_marker():
    requirement = parse_requirement('PyYAML>=6; python_version >= "3.9"')
    assert requirement.name == "PyYAML"
    assert requirement.canonical_name == "pyyaml"
    assert requirement.marker == 'python_version >= "3.9"'


def test_parse_requirement_handles_extras_and_direct_urls():
    requirement = parse_requirement("requests[socks] @ https://example.invalid/pkg.whl")
    assert requirement.name == "requests"
    assert requirement.canonical_name == "requests"
    assert requirement.extras == ("socks",)
    assert requirement.url == "https://example.invalid/pkg.whl"
    assert parse_requirement("foo[bar,baz]>=1").name == "foo"


def test_parse_requirement_preserves_pep440_specifier_sets():
    requirement = parse_requirement("foo[bar]>=1.2,<2.0,!=1.5")
    assert requirement.specifier == ">=1.2,<2.0,!=1.5"
    assert requirement.extras == ("bar",)


def test_graph_finds_all_root_to_target_paths_deterministically():
    packages = [
        FakeDistribution("application", requires=["framework>=1"]),
        FakeDistribution("analytics", requires=["urllib3"]),
        FakeDistribution("framework", requires=["urllib3"]),
        FakeDistribution("urllib3"),
    ]
    graph = build_graph(packages)
    active, optional, truncated = graph.find_paths("urllib3")
    assert not optional
    assert not truncated
    assert [path.packages for path in active] == [
        ("analytics", "urllib3"),
        ("application", "framework", "urllib3"),
    ]
    assert graph.root_packages == ("analytics", "application")


def test_environment_specific_requirement_is_filtered():
    packages = [
        FakeDistribution(
            "application",
            requires=[
                'colorama; sys_platform == "win32"',
                'urllib3; sys_platform == "linux"',
            ],
        ),
        FakeDistribution("colorama"),
        FakeDistribution("urllib3"),
    ]
    graph = build_graph(packages, {"sys_platform": "linux"})
    assert [(edge.source, edge.target) for edge in graph.active_edges] == [
        ("application", "urllib3")
    ]
    assert ("application", "colorama") not in {
        (edge.source, edge.target) for edge in graph.active_edges
    }


def test_extra_conditioned_dependency_is_reported_separately():
    packages = [
        FakeDistribution("application", requires=["widget"]),
        FakeDistribution(
            "widget",
            requires=['colorama; extra == "cli"'],
            extras=["cli"],
        ),
        FakeDistribution("colorama"),
    ]
    graph = build_graph(packages)
    active, optional, truncated = graph.find_paths("colorama")
    assert not truncated
    assert [path.packages for path in active] == [("colorama",)]
    assert len(optional) == 1
    assert optional[0].packages == ("widget", "colorama")
    assert optional[0].extra_edges == (("widget", "colorama", "cli"),)


def test_explicitly_requested_extra_is_part_of_active_graph():
    graph = build_graph(
        [
            FakeDistribution("application", requires=["widget[cli]"]),
            FakeDistribution(
                "widget", requires=['colorama; extra == "cli"'], extras=["cli"]
            ),
            FakeDistribution("colorama"),
        ]
    )
    active, optional, truncated = graph.find_paths("colorama")
    assert not optional
    assert not truncated
    assert any(path.packages == ("application", "widget", "colorama") for path in active)


def test_missing_dependencies_are_retained_for_future_doctor():
    graph = build_graph([FakeDistribution("application", requires=["not-installed>=1"])])
    assert len(graph.missing_dependencies) == 1
    assert graph.missing_dependencies[0].target == "not-installed"


def test_cycle_is_a_root_component_and_paths_terminate():
    graph = build_graph(
        [
            FakeDistribution("alpha", requires=["beta"]),
            FakeDistribution("beta", requires=["alpha", "target"]),
            FakeDistribution("target"),
        ]
    )
    assert graph.root_components[0] == ("alpha", "beta")
    active, optional, truncated = graph.find_paths("target")
    assert not optional
    assert not truncated
    assert any(path.packages == ("beta", "target") for path in active)


def test_duplicate_distribution_names_are_rejected_as_ambiguous():
    with pytest.raises(GraphBuildError, match="Duplicate installed"):
        build_graph(
            [
                FakeDistribution("PyYAML", "6.0"),
                FakeDistribution("pyyaml", "6.1"),
            ]
        )


def test_path_limit_is_explicitly_reported():
    graph = build_graph(
        [
            FakeDistribution("root-a", requires=["target"]),
            FakeDistribution("root-b", requires=["target"]),
            FakeDistribution("target"),
        ]
    )
    active, optional, truncated = graph.find_paths("target", max_paths=1)
    assert len(active) == 1
    assert not optional
    assert truncated
