import json
from email.message import Message

from whypip.cli import main
from whypip.graph import build_graph


class FakeDistribution:
    def __init__(self, name, version="1.0", requires=()):
        self.metadata = Message()
        self.metadata["Name"] = name
        self.version = version
        self.requires = list(requires)


def test_cli_summary_json_is_machine_readable(monkeypatch, capsys):
    graph = build_graph([FakeDistribution("application")])
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)
    assert main(["--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.summary.v1"
    assert payload["distribution_count"] == 1


def test_cli_package_explanation_json(monkeypatch, capsys):
    graph = build_graph(
        [
            FakeDistribution("application", requires=["target"]),
            FakeDistribution("target", "2.0"),
        ]
    )
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)
    assert main(["Target", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["target"] == "target"
    assert payload["distribution"]["version"] == "2.0"
    assert payload["active_paths"][0]["packages"][0]["name"] == "application"


def test_cli_missing_target_returns_one(monkeypatch, capsys):
    graph = build_graph([FakeDistribution("application")])
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)
    assert main(["missing-package"]) == 1
    assert "not installed" in capsys.readouterr().out


def test_cli_inspection_error_returns_two(monkeypatch, capsys):
    def fail():
        raise RuntimeError("unexpected")

    monkeypatch.setattr("whypip.cli.build_graph", fail)
    assert main([]) == 2
    assert "inspection failed" in capsys.readouterr().err


def test_cli_rejects_invalid_package_name():
    try:
        main(["not a valid name"])
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("argparse did not reject an invalid package name")
