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


def test_cli_doctor_json_uses_versioned_schema(monkeypatch, capsys):
    from whypip.doctor import DoctorReport, OrphanAssessment

    report = DoctorReport(
        distribution_count=1,
        findings=(),
        orphan_assessments=(
            OrphanAssessment("application", "application", "1.0", "requested", "marker"),
        ),
    )
    monkeypatch.setattr("whypip.cli.run_doctor", lambda: report)
    assert main(["doctor", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.doctor.v1"
    assert payload["distribution_count"] == 1


def test_cli_doctor_strict_returns_one_for_warnings(monkeypatch, capsys):
    from whypip.doctor import DoctorReport, Finding

    report = DoctorReport(
        distribution_count=1,
        findings=(Finding("record_missing", "warning", "demo", "missing"),),
        orphan_assessments=(),
    )
    monkeypatch.setattr("whypip.cli.run_doctor", lambda: report)
    assert main(["doctor", "--strict"]) == 1
    assert "warning(s)" in capsys.readouterr().out


def test_cli_doctor_filters_distribution(monkeypatch, capsys):
    from whypip.doctor import DoctorReport, Finding, OrphanAssessment

    report = DoctorReport(
        distribution_count=2,
        findings=(
            Finding("metadata_missing", "error", "alpha", "broken"),
            Finding("record_missing", "warning", "beta", "unknown"),
        ),
        orphan_assessments=(
            OrphanAssessment("alpha", "alpha", "1.0", "requested", "marker"),
            OrphanAssessment("beta", "beta", "1.0", "unknown", "no evidence"),
        ),
    )
    monkeypatch.setattr("whypip.cli.run_doctor", lambda: report)
    assert main(["doctor", "ALPHA"]) == 1
    output = capsys.readouterr().out
    assert "alpha" in output
    assert "beta" not in output


def test_cli_doctor_missing_target_returns_one(monkeypatch, capsys):
    from whypip.doctor import DoctorReport

    monkeypatch.setattr(
        "whypip.cli.run_doctor",
        lambda: DoctorReport(0, (), ()),
    )
    assert main(["doctor", "missing", "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.doctor.v1"
    assert payload["target"] == "missing"
    assert payload["found"] is False
