import json
from email.message import Message
from pathlib import Path

import pytest

from whypip import check_policy
from whypip.cli import main
from whypip.graph import build_graph
from whypip.policy import (
    Policy,
    PolicyConfigurationError,
    _parse_string_array,
    load_policy,
)
from whypip.policy_check import PolicyReport, policy_report_data


class FakeDistribution:
    def __init__(self, name, version="1.0", requires=(), provides_extras=()):
        self.metadata = Message()
        self.metadata["Name"] = name
        for extra in provides_extras:
            self.metadata["Provides-Extra"] = extra
        self.version = version
        self.requires = list(requires)


def _graph(*distributions):
    return build_graph(distributions)


def _write_policy(path: Path, body: str) -> Path:
    path.write_text("[tool.whypip]\n" + body, encoding="utf-8")
    return path


def test_policy_parses_required_and_forbidden_requirement_arrays(tmp_path):
    _write_policy(
        tmp_path / "pyproject.toml",
        'required_distributions = ["requests>=2.31,<3", "idna>=3.6"]\n'
        'forbidden_distributions = ["pycrypto", "urllib3<1.26"]\n'
        'allowed_distributions = ["requests>=2.31,<3", "idna>=3.6"]\n',
    )

    policy = load_policy(tmp_path)

    assert policy.required_distributions == ("requests>=2.31,<3", "idna>=3.6")
    assert policy.forbidden_distributions == ("pycrypto", "urllib3<1.26")
    assert policy.allowed_distributions == ("requests>=2.31,<3", "idna>=3.6")


def test_policy_toml_strings_follow_literal_and_basic_escape_rules():
    assert _parse_string_array(r"['literal\\n']", "required_distributions") == (
        r"literal\\n",
    )
    assert _parse_string_array(r'["caf\u00e9"]', "required_distributions") == (
        "café",
    )
    assert _parse_string_array(r'["quote: \"ok\""]', "required_distributions") == (
        'quote: "ok"',
    )


@pytest.mark.parametrize(
    "value",
    [
        "[,]",
        '["one" "two"]',
        '["one",,]',
        "[1]",
        r'["python-only\x41"]',
        '["unterminated]',
    ],
)
def test_policy_toml_array_parser_rejects_malformed_or_non_toml_values(value):
    with pytest.raises(PolicyConfigurationError):
        _parse_string_array(value, "required_distributions")


def test_policy_parses_multiline_arrays_and_comments(tmp_path):
    _write_policy(
        tmp_path / "pyproject.toml",
        'required_distributions = [\n'
        '  "requests>=2.31,<3", # current requests\n'
        "  'idna>=3.6',\n"
        "]\n"
        'forbidden_distributions = [ "pycrypto" ] # legacy package\n',
    )

    policy = load_policy(tmp_path)

    assert policy.required_distributions == ("requests>=2.31,<3", "idna>=3.6")
    assert policy.forbidden_distributions == ("pycrypto",)


@pytest.mark.parametrize(
    "body",
    [
        'required_distributions = "requests>=2"\n',
        'required_distributions = [1, "requests>=2"]\n',
        'required_distributions = ["", "requests>=2"]\n',
        'required_distributions = [["requests>=2"]]\n',
        'required_distributions = ["requests[security]>=2"]\n',
        'allowed_distributions = ["requests @ https://example.invalid/pkg.whl"]\n',
        'allowed_distributions = []\n',
        'allowed_distributions = ["requests; extra == \\"docs\\""]\n',
        'required_distributions = ["requests @ https://example.invalid/request.whl"]\n',
        'required_distributions = ["requests; extra == \\"test\\""]\n',
        'required_distributions = ["requests>>2"]\n',
    ],
)
def test_policy_rejects_invalid_distribution_rules(tmp_path, body):
    config = tmp_path / "pyproject.toml"
    config.write_text("[tool.whypip]\n" + body, encoding="utf-8")

    with pytest.raises(PolicyConfigurationError):
        load_policy(tmp_path)


def test_public_policy_api_rejects_extra_marker_rules():
    graph = _graph(FakeDistribution("requests", "2.31.0"))

    with pytest.raises(PolicyConfigurationError, match="extra.*marker"):
        check_policy(
            Policy(
                required_distributions=("requests; extra == 'security'",)
            ),
            graph,
        )


def test_allowed_policy_rules_cover_every_installed_distribution():
    graph = _graph(
        FakeDistribution("requests", "2.31.0"),
        FakeDistribution("idna", "3.7"),
        FakeDistribution("pycrypto", "2.6.1"),
    )

    report = check_policy(
        Policy(
            allowed_distributions=(
                "requests>=2.31,<3",
                "idna>=3.6",
            )
        ),
        graph,
    )

    assert report.allowed_rule_count == 2
    assert len(report.findings) == 1
    assert report.findings[0].code == "distribution-not-allowed"
    assert report.findings[0].canonical_name == "pycrypto"
    assert report.passed is False


def test_allowed_policy_rules_enforce_pep440_versions():
    graph = _graph(
        FakeDistribution("requests", "2.29.0"),
        FakeDistribution("idna", "3.7"),
    )

    report = check_policy(
        Policy(
            allowed_distributions=(
                "requests>=2.31,<3",
                "idna>=3.6",
            )
        ),
        graph,
    )

    assert len(report.findings) == 1
    assert report.findings[0].code == "allowed-version-mismatch"
    assert report.findings[0].canonical_name == "requests"
    assert report.findings[0].installed_version == "2.29.0"


def test_allowed_policy_rules_support_markers_and_skip_non_applicable_rules():
    graph = _graph(
        FakeDistribution("old-runtime", "1.0"),
        FakeDistribution("requests", "2.31.0"),
    )

    report = check_policy(
        Policy(
            allowed_distributions=(
                "old-runtime; python_version < '3.10'",
                "requests>=2.31; python_version >= '3.10'",
            )
        ),
        graph,
        environment={"python_version": "3.11"},
    )

    assert len(report.findings) == 1
    assert report.findings[0].code == "distribution-not-allowed"
    assert report.findings[0].canonical_name == "old-runtime"
    assert report.skipped_rule_count == 1
    assert report.passed is False


def test_allowed_policy_non_pep440_version_fails_closed_when_comparison_is_unknown():
    graph = _graph(FakeDistribution("legacy-package", "custom-build"))

    report = check_policy(
        Policy(allowed_distributions=("legacy-package>=1",)),
        graph,
    )

    assert report.findings == ()
    assert report.complete is False
    assert report.passed is False
    assert "Cannot evaluate allowed version rules" in report.warnings[0]


def test_allowed_policy_accepts_arbitrary_equality_for_non_pep440_versions():
    graph = _graph(FakeDistribution("legacy-package", "custom-build"))

    report = check_policy(
        Policy(allowed_distributions=("legacy-package===custom-build",)),
        graph,
    )

    assert report.findings == ()
    assert report.complete is True
    assert report.passed is True


def test_max_dependency_depth_uses_the_longest_branch_from_any_root():
    graph = _graph(
        FakeDistribution("root-a", requires=("shared",)),
        FakeDistribution("root-b", requires=("leaf-b",)),
        FakeDistribution("shared", requires=("leaf-a",)),
        FakeDistribution("leaf-a"),
        FakeDistribution("leaf-b"),
    )

    report = check_policy(Policy(max_dependency_depth=1), graph)

    assert report.maximum_dependency_depth == 2
    assert report.findings[0].code == "maximum-depth-exceeded"
    assert report.passed is False


@pytest.mark.parametrize("value", [0, -1, True, 1.5, "2"])
def test_public_policy_api_rejects_invalid_max_dependency_depth(value):
    graph = _graph(FakeDistribution("application"))

    with pytest.raises(PolicyConfigurationError, match="max_dependency_depth"):
        check_policy(Policy(max_dependency_depth=value), graph)


@pytest.mark.parametrize("value", [0, 1, "true", None])
def test_public_policy_api_rejects_non_boolean_cycle_policy(value):
    graph = _graph(FakeDistribution("application"))

    with pytest.raises(PolicyConfigurationError, match="forbid_dependency_cycles"):
        check_policy(Policy(forbid_dependency_cycles=value), graph)


def test_max_dependency_depth_counts_condensed_dependency_hops():
    graph = _graph(
        FakeDistribution("application", requires=("framework",)),
        FakeDistribution("framework", requires=("runtime",)),
        FakeDistribution("runtime"),
    )

    passing = check_policy(Policy(max_dependency_depth=2), graph)
    failing = check_policy(Policy(max_dependency_depth=1), graph)

    assert passing.maximum_dependency_depth == 2
    assert passing.maximum_dependency_depth_limit == 2
    assert passing.graph_cycle_count == 0
    assert passing.findings == ()
    assert passing.passed is True

    assert failing.maximum_dependency_depth == 2
    assert failing.maximum_dependency_depth_limit == 1
    assert len(failing.findings) == 1
    assert failing.findings[0].code == "maximum-depth-exceeded"
    assert failing.findings[0].rule_type == "graph"
    assert failing.passed is False


def test_dependency_depth_analysis_handles_long_chains_without_recursion():
    count = 1200
    distributions = [
        FakeDistribution(
            "policy-chain-{0:04d}".format(index),
            requires=(
                ("policy-chain-{0:04d}".format(index + 1),)
                if index + 1 < count
                else ()
            ),
        )
        for index in range(count)
    ]
    graph = _graph(*distributions)

    report = check_policy(Policy(max_dependency_depth=count - 1), graph)

    assert report.maximum_dependency_depth == count - 1
    assert report.graph_cycle_count == 0
    assert report.findings == ()
    assert report.passed is True


def test_dependency_cycle_policy_detects_multi_node_cycles():
    graph = _graph(
        FakeDistribution("alpha", requires=("beta",)),
        FakeDistribution("beta", requires=("alpha",)),
    )

    report = check_policy(Policy(forbid_dependency_cycles=True), graph)

    assert report.graph_cycle_count == 1
    assert report.maximum_dependency_depth == 0
    assert len(report.findings) == 1
    assert report.findings[0].code == "dependency-cycle"
    assert report.findings[0].canonical_name == "alpha"
    assert "alpha, beta" in report.findings[0].message
    assert report.passed is False


def test_dependency_cycle_policy_detects_self_loops():
    graph = _graph(FakeDistribution("self-referential", requires=("self-referential",)))

    report = check_policy(Policy(forbid_dependency_cycles=True), graph)

    assert report.graph_cycle_count == 1
    assert report.findings[0].code == "dependency-cycle"
    assert report.findings[0].canonical_name == "self-referential"
    assert report.passed is False


def test_dependency_cycles_are_collapsed_for_depth_when_not_forbidden():
    graph = _graph(
        FakeDistribution("alpha", requires=("beta",)),
        FakeDistribution("beta", requires=("alpha",)),
        FakeDistribution("application", requires=("alpha",)),
    )

    report = check_policy(Policy(max_dependency_depth=1), graph)

    assert report.graph_cycle_count == 1
    assert report.maximum_dependency_depth == 1
    assert report.findings == ()
    assert report.passed is True


def test_graph_only_policy_is_configured_and_does_not_fail_as_empty():
    graph = _graph(FakeDistribution("application"), FakeDistribution("library"))

    report = check_policy(Policy(max_dependency_depth=2), graph)

    assert report.passed is True
    assert report.complete is True
    assert report.warnings == ()


def _missing_reference_graph():
    return _graph(
        FakeDistribution(
            "application",
            requires=(
                "missing-required-package",
                'missing-optional-package; extra == "docs"',
            ),
            provides_extras=("docs",),
        )
    )


def test_missing_dependency_references_are_counted_without_blocking_by_default():
    graph = _missing_reference_graph()

    report = check_policy(Policy(max_dependency_depth=1), graph)

    assert report.missing_required_dependency_count == 1
    assert report.missing_optional_dependency_count == 1
    assert report.findings == ()
    assert report.passed is True


def test_policy_can_forbid_missing_required_dependencies_independently():
    report = check_policy(
        Policy(forbid_missing_required_dependencies=True),
        _missing_reference_graph(),
    )

    assert report.missing_required_dependency_count == 1
    assert report.missing_optional_dependency_count == 1
    assert len(report.findings) == 1
    finding = report.findings[0]
    assert finding.code == "missing-required-dependency"
    assert finding.rule_type == "graph"
    assert finding.canonical_name == "missing-required-package"
    assert finding.requirement == "application -> missing-required-package"
    assert report.passed is False


def test_policy_can_forbid_missing_optional_extra_references_independently():
    report = check_policy(
        Policy(forbid_missing_optional_dependencies=True),
        _missing_reference_graph(),
    )

    assert report.missing_required_dependency_count == 1
    assert report.missing_optional_dependency_count == 1
    assert len(report.findings) == 1
    finding = report.findings[0]
    assert finding.code == "missing-optional-dependency"
    assert finding.rule_type == "graph"
    assert finding.canonical_name == "missing-optional-package"
    assert finding.requirement == "application -> missing-optional-package [extra=docs]"
    assert report.passed is False


def test_policy_can_forbid_both_missing_dependency_categories():
    report = check_policy(
        Policy(
            forbid_missing_required_dependencies=True,
            forbid_missing_optional_dependencies=True,
        ),
        _missing_reference_graph(),
    )

    assert {finding.code for finding in report.findings} == {
        "missing-required-dependency",
        "missing-optional-dependency",
    }
    assert len(report.findings) == 2
    assert report.passed is False


def test_missing_dependency_policy_reports_counts_and_rules_in_json():
    report = policy_report_data(
        check_policy(
            Policy(
                forbid_missing_required_dependencies=True,
                forbid_missing_optional_dependencies=False,
            ),
            _missing_reference_graph(),
        )
    )

    summary = report["summary"]
    assert summary["missing_required_dependency_count"] == 1
    assert summary["missing_optional_dependency_count"] == 1
    assert summary["forbid_missing_required_dependencies"] is True
    assert summary["forbid_missing_optional_dependencies"] is False
    assert [finding["code"] for finding in report["findings"]] == [
        "missing-required-dependency"
    ]


def test_missing_dependency_policy_is_a_valid_graph_only_policy():
    report = check_policy(
        Policy(forbid_missing_optional_dependencies=True),
        _missing_reference_graph(),
    )

    assert report.warnings == ()
    assert report.complete is True
    assert report.passed is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("forbid_missing_required_dependencies", 1),
        ("forbid_missing_required_dependencies", None),
        ("forbid_missing_optional_dependencies", "true"),
        ("forbid_missing_optional_dependencies", 0),
    ],
)
def test_public_policy_api_rejects_non_boolean_missing_dependency_flags(field, value):
    graph = _missing_reference_graph()

    with pytest.raises(PolicyConfigurationError, match=field):
        check_policy(Policy(**{field: value}), graph)


def test_policy_cli_counts_missing_references_and_enforces_required_flag(
    tmp_path, monkeypatch, capsys
):
    graph = _missing_reference_graph()
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)
    config = _write_policy(
        tmp_path / "missing-policy.toml",
        'required_distributions = ["application"]\n'
        'forbid_missing_required_dependencies = true\n',
    )

    assert main(["policy", "check", "--config", str(config), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["missing_required_dependency_count"] == 1
    assert payload["summary"]["missing_optional_dependency_count"] == 1
    assert any(
        item["code"] == "missing-required-dependency"
        for item in payload["findings"]
    )
    assert not any(
        item["code"] == "missing-optional-dependency"
        for item in payload["findings"]
    )


def test_policy_cli_can_fail_on_missing_optional_references_only(
    tmp_path, monkeypatch, capsys
):
    graph = _missing_reference_graph()
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)
    config = _write_policy(
        tmp_path / "optional-policy.toml",
        'required_distributions = ["application"]\n'
        'forbid_missing_optional_dependencies = true\n',
    )

    assert main(["policy", "check", "--config", str(config), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["missing_required_dependency_count"] == 1
    assert payload["summary"]["missing_optional_dependency_count"] == 1
    assert [item["code"] for item in payload["findings"]] == [
        "missing-optional-dependency"
    ]


def test_required_policy_rules_check_presence_and_pep440_versions():
    graph = _graph(
        FakeDistribution("requests", "2.31.0"),
        FakeDistribution("idna", "3.7"),
    )
    policy = Policy(
        required_distributions=(
            "requests>=2.31,<3",
            "idna>=3.6",
            "missing-package>=1",
        )
    )

    report = check_policy(policy, graph)

    assert report.distribution_count == 2
    assert report.required_rule_count == 3
    assert report.forbidden_rule_count == 0
    assert [item.code for item in report.findings] == ["required-missing"]
    assert report.findings[0].canonical_name == "missing-package"
    assert report.passed is False
    assert report.complete is True


def test_required_policy_rule_reports_version_mismatch():
    graph = _graph(FakeDistribution("requests", "2.29.0"))

    report = check_policy(
        Policy(required_distributions=("requests>=2.31,<3",)),
        graph,
    )

    assert len(report.findings) == 1
    assert report.findings[0].code == "required-version-mismatch"
    assert report.findings[0].installed_version == "2.29.0"


def test_forbidden_policy_rules_support_any_version_and_specifiers():
    graph = _graph(
        FakeDistribution("pycrypto", "2.6.1"),
        FakeDistribution("urllib3", "1.25.11"),
        FakeDistribution("requests", "2.31.0"),
    )
    policy = Policy(
        forbidden_distributions=("pycrypto", "urllib3<1.26", "requests<2"),
    )

    report = check_policy(policy, graph)

    assert [item.canonical_name for item in report.findings] == [
        "pycrypto",
        "urllib3",
    ]
    assert all(item.code == "forbidden-installed" for item in report.findings)
    assert not report.warnings
    assert not report.passed


def test_forbidden_specifier_does_not_reject_non_matching_installed_version():
    graph = _graph(FakeDistribution("urllib3", "2.2.0"))

    report = check_policy(
        Policy(forbidden_distributions=("urllib3<2",)),
        graph,
    )

    assert report.findings == ()
    assert report.passed is True


def test_environment_markers_skip_inactive_policy_rules():
    graph = _graph(FakeDistribution("old-runtime", "1.0"))
    policy = Policy(
        required_distributions=(
            "missing-modern; python_version >= '3.10'",
            "old-runtime; python_version < '3.10'",
        ),
        forbidden_distributions=("old-runtime; python_version >= '3.10'",),
    )

    report = check_policy(
        policy,
        graph,
        environment={"python_version": "3.9"},
    )

    assert report.findings == ()
    assert report.skipped_rule_count == 2
    assert report.passed is True


def test_pep440_arbitrary_equality_supports_non_version_strings():
    graph = _graph(FakeDistribution("legacy-package", "custom-build"))

    matching = check_policy(
        Policy(required_distributions=("legacy-package===custom-build",)),
        graph,
    )
    non_matching = check_policy(
        Policy(forbidden_distributions=("legacy-package===other-build",)),
        graph,
    )

    assert matching.passed is True
    assert non_matching.passed is True
    assert matching.warnings == ()
    assert non_matching.warnings == ()


def test_non_pep440_installed_version_makes_constrained_policy_incomplete():
    graph = _graph(FakeDistribution("legacy-package", "custom-build"))

    report = check_policy(
        Policy(
            required_distributions=("legacy-package>=1",),
            forbidden_distributions=("legacy-package<2",),
        ),
        graph,
    )

    assert report.findings == ()
    assert len(report.warnings) == 2
    assert report.complete is False
    assert report.passed is False


def test_empty_policy_fails_closed_instead_of_reporting_a_vacuous_pass():
    report = check_policy(Policy(), _graph(FakeDistribution("requests", "2.31.0")))

    assert report.passed is False
    assert report.complete is False
    assert report.findings == ()
    assert report.warnings == (
        "No package or graph-structure policy rules are configured.",
    )


def test_policy_uses_foreign_environment_marker_values_by_default():
    from types import SimpleNamespace

    graph = _graph(FakeDistribution("old-runtime", "1.0"))
    target = SimpleNamespace(
        warnings=(),
        marker_warnings=(),
        marker_environment={"python_version": "3.9"},
    )

    report = check_policy(
        Policy(
            required_distributions=(
                "old-runtime; python_version < '3.10'",
                "missing-modern; python_version >= '3.10'",
            )
        ),
        graph,
        environment_target=target,
    )

    assert report.skipped_rule_count == 1
    assert len(report.findings) == 0
    assert report.passed is True


def test_foreign_marker_warnings_only_gate_rules_that_use_environment_markers():
    from types import SimpleNamespace

    graph = _graph(FakeDistribution("pip", "26.0"))

    unconditioned = check_policy(
        Policy(required_distributions=("pip",)),
        graph,
        environment_target=SimpleNamespace(
            warnings=(),
            marker_warnings=("target implementation is unknown",),
            marker_environment={},
        ),
    )
    conditioned = check_policy(
        Policy(required_distributions=("pip; python_version >= '3.9'",)),
        graph,
        environment={"python_version": "3.11"},
        environment_target=SimpleNamespace(
            warnings=(),
            marker_warnings=("target implementation is unknown",),
            marker_environment={},
        ),
    )
    incomplete_inventory = check_policy(
        Policy(required_distributions=("pip",)),
        graph,
        environment_target=SimpleNamespace(
            warnings=("an executable .pth line was excluded",),
            marker_warnings=(),
            marker_environment={},
        ),
    )

    assert unconditioned.passed is True
    assert unconditioned.marker_warnings == ()
    assert conditioned.passed is False
    assert conditioned.marker_warnings == ("target implementation is unknown",)
    assert incomplete_inventory.passed is False
    assert incomplete_inventory.warnings == (
        "an executable .pth line was excluded",
    )


def test_policy_report_keeps_v15_positional_constructor_compatibility():
    report = PolicyReport(1, 0, 0, 0, (), (), (), None)

    assert report.allowed_rule_count == 0
    assert report.graph_cycle_count == 0
    assert report.maximum_dependency_depth == 0
    assert report.forbid_dependency_cycles is False
    assert report.missing_required_dependency_count == 0
    assert report.missing_optional_dependency_count == 0
    assert report.forbid_missing_required_dependencies is False
    assert report.forbid_missing_optional_dependencies is False
    assert report.complete is True
    assert report.passed is True


def test_graph_metrics_are_reported_even_when_cycle_policy_is_not_enabled():
    graph = _graph(
        FakeDistribution("alpha", requires=("beta",)),
        FakeDistribution("beta", requires=("alpha",)),
    )

    report = check_policy(Policy(max_dependency_depth=1), graph)
    payload = policy_report_data(report)

    assert report.graph_cycle_count == 1
    assert report.forbid_dependency_cycles is False
    assert report.maximum_dependency_depth == 0
    assert report.passed is True
    assert payload["summary"]["graph_cycle_count"] == 1
    assert payload["summary"]["forbid_dependency_cycles"] is False


def test_policy_json_exposes_graph_metrics_and_configured_graph_rules():
    graph = _graph(
        FakeDistribution("alpha", requires=("beta",)),
        FakeDistribution("beta", requires=("alpha",)),
        FakeDistribution("application", requires=("alpha",)),
    )

    report = policy_report_data(
        check_policy(
            Policy(max_dependency_depth=1, forbid_dependency_cycles=True),
            graph,
        )
    )

    assert report["schema_version"] == "whypip.policy.v1"
    assert report["summary"]["graph_cycle_count"] == 1
    assert report["summary"]["maximum_dependency_depth"] == 1
    assert report["summary"]["maximum_dependency_depth_limit"] == 1
    assert report["summary"]["forbid_dependency_cycles"] is True
    assert [item["code"] for item in report["findings"]] == ["dependency-cycle"]


def test_policy_report_json_is_deterministic_and_versioned():
    graph = _graph(FakeDistribution("legacy-package", "1.0"))
    policy = Policy(
        required_distributions=("requests>=2",),
        forbidden_distributions=("legacy-package",),
        allowed_distributions=("legacy-package>=1",),
    )

    first = policy_report_data(check_policy(policy, graph))
    second = policy_report_data(check_policy(policy, graph))

    assert first == second
    assert first["schema_version"] == "whypip.policy.v1"
    assert first["summary"]["finding_count"] == 2
    assert first["summary"]["allowed_rule_count"] == 1
    assert first["summary"]["passed"] is False


def test_policy_cli_json_failure_and_text_success(tmp_path, monkeypatch, capsys):
    graph = _graph(FakeDistribution("requests", "2.31.0"))
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)

    failing_config = _write_policy(
        tmp_path / "failing.toml",
        'required_distributions = ["requests>=2.31,<3", "idna>=3"]\n'
        'forbidden_distributions = ["requests<3"]\n',
    )
    assert main(["policy", "check", "--config", str(failing_config), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.policy.v1"
    assert payload["summary"]["finding_count"] == 2
    assert payload["findings"][0]["code"] in {
        "forbidden-installed",
        "required-missing",
    }

    passing_config = _write_policy(
        tmp_path / "passing.toml",
        'required_distributions = ["requests>=2.31,<3"]\n'
        'forbidden_distributions = ["pycrypto"]\n',
    )
    assert main(["policy", "check", "--config", str(passing_config)]) == 0
    output = capsys.readouterr().out
    assert "Policy result: PASS" in output


def test_policy_cli_empty_config_fails_closed(tmp_path, monkeypatch, capsys):
    graph = _graph(FakeDistribution("requests", "2.31.0"))
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)
    config = _write_policy(tmp_path / "empty.toml", "")

    assert main(
        ["policy", "check", "--config", str(config), "--json"]
    ) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["passed"] is False
    assert payload["summary"]["complete"] is False
    assert payload["summary"]["finding_count"] == 0
    assert "No package or graph-structure policy rules are configured." in payload["warnings"]


def test_policy_cli_enforces_graph_depth_and_reports_graph_metrics(tmp_path, monkeypatch, capsys):
    graph = _graph(
        FakeDistribution("application", requires=("framework",)),
        FakeDistribution("framework", requires=("runtime",)),
        FakeDistribution("runtime"),
    )
    monkeypatch.setattr("whypip.cli.build_graph", lambda: graph)
    config = _write_policy(
        tmp_path / "graph-policy.toml",
        "max_dependency_depth = 1\nforbid_dependency_cycles = true\n",
    )

    assert main(["policy", "check", "--config", str(config), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.policy.v1"
    assert payload["summary"]["maximum_dependency_depth"] == 2
    assert payload["summary"]["maximum_dependency_depth_limit"] == 1
    assert payload["summary"]["graph_cycle_count"] == 0
    assert any(item["code"] == "maximum-depth-exceeded" for item in payload["findings"])


def test_policy_cli_reports_missing_config_as_inspection_error(tmp_path, capsys):
    assert main(
        [
            "policy",
            "check",
            "--config",
            str(tmp_path / "missing.toml"),
        ]
    ) == 2
    assert "policy inspection failed" in capsys.readouterr().err


def test_policy_cli_uses_foreign_venv_metadata_only(tmp_path, monkeypatch, capsys):
    root = tmp_path / "foreign"
    site_packages = root / "lib" / "python3.11" / "site-packages"
    site_packages.mkdir(parents=True)
    (root / "pyvenv.cfg").write_text(
        "version = 3.11.8\nimplementation = CPython\n"
        "include-system-site-packages = false\n",
        encoding="utf-8",
    )
    metadata = site_packages / "requests-2.31.0.dist-info"
    metadata.mkdir()
    (metadata / "METADATA").write_text(
        "Metadata-Version: 2.1\nName: requests\nVersion: 2.31.0\n",
        encoding="utf-8",
    )
    (metadata / "RECORD").write_text("", encoding="utf-8")
    config = _write_policy(
        tmp_path / "foreign-policy.toml",
        'required_distributions = ["requests>=2.31,<3"]\n'
        'forbidden_distributions = ["pycrypto"]\n',
    )

    assert main(
        [
            "policy",
            "check",
            "--venv",
            str(root),
            "--config",
            str(config),
            "--json",
        ]
    ) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["summary"]["passed"] is True
    assert payload["environment"]["activated"] is False
    assert payload["environment"]["target_packages_imported"] is False
    assert payload["environment"]["root"] == str(root.resolve())
