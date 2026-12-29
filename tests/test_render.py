import json
from email.message import Message

from whypip.graph import build_graph
from whypip.render import explanation_data, render_json, summary_data


class FakeDistribution:
    def __init__(self, name, version="1.0", requires=(), extras=()):
        self.metadata = Message()
        self.metadata["Name"] = name
        for extra in extras:
            self.metadata["Provides-Extra"] = extra
        self.version = version
        self.requires = list(requires)


def test_json_is_deterministic_and_versioned():
    graph = build_graph(
        [
            FakeDistribution("zeta"),
            FakeDistribution("application", requires=["zeta"]),
        ]
    )
    first = render_json(summary_data(graph))
    second = render_json(summary_data(graph))
    assert first == second
    assert json.loads(first)["schema_version"] == "whypip.summary.v1"


def test_explanation_marks_optional_path_condition():
    graph = build_graph(
        [
            FakeDistribution("application", requires=["widget"]),
            FakeDistribution("widget", requires=['target; extra == "cli"'], extras=["cli"]),
            FakeDistribution("target"),
        ]
    )
    active, optional, truncated = graph.find_paths("target")
    data = explanation_data(graph, "target", active, optional, truncated)
    assert data["optional_references"][0]["conditions"][0]["extra"] == "cli"
    assert data["optional_references"][0]["packages"][0]["name"] == "widget"
    assert data["optional_reference_count"] == 1
    assert data["is_environment_root"] is True
