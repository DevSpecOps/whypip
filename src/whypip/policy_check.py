from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Tuple

from whypip.environment import EnvironmentTarget, environment_data
from whypip.graph import (
    DependencyGraph,
    GraphBuildError,
    RequirementSpec,
    parse_requirement,
)
from whypip.markers import (
    MarkerSyntaxError,
    evaluate_marker,
    marker_references_extra,
    parse_marker,
)
from whypip.policy import Policy, PolicyConfigurationError
from whypip.versions import InvalidVersion, SpecifierSet, Version


@dataclass(frozen=True)
class PolicyFinding:
    code: str
    rule_type: str
    requirement: str
    canonical_name: str
    installed_version: Optional[str]
    specifier: str
    message: str


@dataclass(frozen=True)
class PolicyReport:
    distribution_count: int
    required_rule_count: int
    forbidden_rule_count: int
    skipped_rule_count: int
    findings: Tuple[PolicyFinding, ...]
    warnings: Tuple[str, ...]
    marker_warnings: Tuple[str, ...]
    environment: Optional[EnvironmentTarget]
    allowed_rule_count: int = 0

    @property
    def complete(self) -> bool:
        return not self.warnings and not self.marker_warnings

    @property
    def passed(self) -> bool:
        return self.complete and not self.findings


def _parse_policy_rule(raw_rule: str, rule_type: str) -> RequirementSpec:
    try:
        requirement = parse_requirement(raw_rule)
    except (GraphBuildError, TypeError, ValueError) as error:
        raise PolicyConfigurationError(
            "Invalid {0} policy rule {1!r}: {2}".format(
                rule_type, raw_rule, error
            )
        ) from error
    if requirement.extras or requirement.url is not None:
        raise PolicyConfigurationError(
            "Policy rule {0!r} must name a distribution without extras or a direct URL.".format(
                raw_rule
            )
        )
    if requirement.marker is not None and marker_references_extra(
        parse_marker(requirement.marker)
    ):
        raise PolicyConfigurationError(
            "Policy rule {0!r} may not reference the 'extra' marker because selected extras are unknown.".format(
                raw_rule
            )
        )
    return requirement


def _rule_applies(
    requirement: RequirementSpec,
    environment: Optional[Mapping[str, str]],
) -> bool:
    if requirement.marker is None:
        return True
    return evaluate_marker(requirement.marker, environment)


def _matches_version(specifier: str, installed_version: str) -> bool:
    constraints = SpecifierSet(specifier)
    if not constraints.specifiers:
        return True
    if not all(item.operator == "===" for item in constraints.specifiers):
        Version(installed_version)
    return constraints.contains(installed_version)


def check_policy(
    policy: Policy,
    graph: DependencyGraph,
    environment: Optional[Mapping[str, str]] = None,
    environment_target: Optional[EnvironmentTarget] = None,
) -> PolicyReport:
    """Evaluate read-only distribution rules against an installed metadata snapshot."""
    findings: List[PolicyFinding] = []
    warnings: List[str] = []
    marker_warnings: List[str] = []
    skipped_rule_count = 0

    marker_environment = environment
    if marker_environment is None and environment_target is not None:
        marker_environment = environment_target.marker_environment

    parsed_rules: List[Tuple[str, str, RequirementSpec]] = []
    for rule_type, rules in (
        ("required", policy.required_distributions),
        ("forbidden", policy.forbidden_distributions),
        ("allowed", policy.allowed_distributions),
    ):
        parsed_rules.extend(
            (rule_type, raw_rule, _parse_policy_rule(raw_rule, rule_type))
            for raw_rule in rules
        )

    marker_rules_configured = any(
        requirement.marker is not None
        for _, _, requirement in parsed_rules
    )
    if environment_target is not None:
        warnings.extend(environment_target.warnings)
        if marker_rules_configured:
            marker_warnings.extend(environment_target.marker_warnings)
    if not parsed_rules:
        warnings.append(
            "No required_distributions, forbidden_distributions or allowed_distributions rules are configured."
        )

    active_allowed_rules: Dict[str, List[Tuple[str, RequirementSpec]]] = {}
    for rule_type, raw_rule, requirement in parsed_rules:
        try:
            applies = _rule_applies(requirement, marker_environment)
        except MarkerSyntaxError as error:
            marker_warnings.append(
                "{0} rule {1!r} could not be evaluated: {2}".format(
                    rule_type, raw_rule, error
                )
            )
            continue

        if not applies:
            skipped_rule_count += 1
            continue

        installed = graph.distributions.get(requirement.canonical_name)
        if rule_type == "allowed":
            active_allowed_rules.setdefault(requirement.canonical_name, []).append(
                (raw_rule, requirement)
            )
            continue

        if rule_type == "required":
            if installed is None:
                findings.append(
                    PolicyFinding(
                        code="required-missing",
                        rule_type=rule_type,
                        requirement=raw_rule,
                        canonical_name=requirement.canonical_name,
                        installed_version=None,
                        specifier=requirement.specifier,
                        message="Required distribution is not installed.",
                    )
                )
                continue
            if requirement.specifier:
                try:
                    matches = _matches_version(
                        requirement.specifier,
                        installed.version,
                    )
                except InvalidVersion:
                    warnings.append(
                        "Cannot evaluate required version rule {0!r}: installed version {1!r} is not PEP 440.".format(
                            raw_rule, installed.version
                        )
                    )
                    continue
                if not matches:
                    findings.append(
                        PolicyFinding(
                            code="required-version-mismatch",
                            rule_type=rule_type,
                            requirement=raw_rule,
                            canonical_name=requirement.canonical_name,
                            installed_version=installed.version,
                            specifier=requirement.specifier,
                            message="Installed version does not satisfy the required version constraint.",
                        )
                    )
        else:
            if installed is None:
                continue
            matches = True
            if requirement.specifier:
                try:
                    matches = _matches_version(
                        requirement.specifier,
                        installed.version,
                    )
                except InvalidVersion:
                    warnings.append(
                        "Cannot evaluate forbidden version rule {0!r}: installed version {1!r} is not PEP 440.".format(
                            raw_rule, installed.version
                        )
                    )
                    continue
            if matches:
                findings.append(
                    PolicyFinding(
                        code="forbidden-installed",
                        rule_type=rule_type,
                        requirement=raw_rule,
                        canonical_name=requirement.canonical_name,
                        installed_version=installed.version,
                        specifier=requirement.specifier,
                        message="Forbidden distribution matching this rule is installed.",
                    )
                )

    if policy.allowed_distributions:
        for canonical_name, installed in sorted(graph.distributions.items()):
            candidates = active_allowed_rules.get(canonical_name, [])
            if not candidates:
                findings.append(
                    PolicyFinding(
                        code="distribution-not-allowed",
                        rule_type="allowed",
                        requirement=installed.name,
                        canonical_name=canonical_name,
                        installed_version=installed.version,
                        specifier="",
                        message="Installed distribution is not covered by an active allowed_distributions rule.",
                    )
                )
                continue

            matching_rule = False
            uncertain_rules: List[str] = []
            for raw_rule, requirement in candidates:
                if not requirement.specifier:
                    matching_rule = True
                    break
                try:
                    if _matches_version(requirement.specifier, installed.version):
                        matching_rule = True
                        break
                except InvalidVersion:
                    uncertain_rules.append(raw_rule)

            if matching_rule:
                continue
            if uncertain_rules:
                warnings.append(
                    "Cannot evaluate allowed version rules {0!r}: installed version {1!r} for {2!r} is not PEP 440.".format(
                        uncertain_rules,
                        installed.version,
                        canonical_name,
                    )
                )
                continue
            findings.append(
                PolicyFinding(
                    code="allowed-version-mismatch",
                    rule_type="allowed",
                    requirement=" OR ".join(raw_rule for raw_rule, _ in candidates),
                    canonical_name=canonical_name,
                    installed_version=installed.version,
                    specifier=" OR ".join(
                        requirement.specifier
                        for _, requirement in candidates
                        if requirement.specifier
                    ),
                    message="Installed version does not match any active allowed_distributions rule.",
                )
            )

    findings.sort(
        key=lambda item: (
            item.rule_type,
            item.canonical_name,
            item.code,
            item.requirement,
        )
    )
    return PolicyReport(
        distribution_count=len(graph.distributions),
        required_rule_count=len(policy.required_distributions),
        forbidden_rule_count=len(policy.forbidden_distributions),
        allowed_rule_count=len(policy.allowed_distributions),
        skipped_rule_count=skipped_rule_count,
        findings=tuple(findings),
        warnings=tuple(sorted(set(warnings))),
        marker_warnings=tuple(sorted(set(marker_warnings))),
        environment=environment_target,
    )


def policy_report_data(report: PolicyReport) -> Dict[str, object]:
    return {
        "schema_version": "whypip.policy.v1",
        "environment": (
            environment_data(report.environment)
            if report.environment is not None
            else None
        ),
        "summary": {
            "distribution_count": report.distribution_count,
            "required_rule_count": report.required_rule_count,
            "forbidden_rule_count": report.forbidden_rule_count,
            "allowed_rule_count": report.allowed_rule_count,
            "skipped_rule_count": report.skipped_rule_count,
            "finding_count": len(report.findings),
            "warning_count": len(report.warnings),
            "marker_warning_count": len(report.marker_warnings),
            "complete": report.complete,
            "passed": report.passed,
        },
        "findings": [
            {
                "code": item.code,
                "rule_type": item.rule_type,
                "requirement": item.requirement,
                "canonical_name": item.canonical_name,
                "installed_version": item.installed_version,
                "specifier": item.specifier,
                "message": item.message,
            }
            for item in report.findings
        ],
        "warnings": list(report.warnings),
        "marker_warnings": list(report.marker_warnings),
    }


def render_policy_report(report: PolicyReport) -> str:
    lines = [
        "whypip dependency policy",
        "Distributions inspected: {0}".format(report.distribution_count),
        "Rules: required={0}, forbidden={1}, allowed={2}, skipped={3}".format(
            report.required_rule_count,
            report.forbidden_rule_count,
            report.allowed_rule_count,
            report.skipped_rule_count,
        ),
        "Findings: {0} | warnings: {1} | marker warnings: {2}".format(
            len(report.findings),
            len(report.warnings),
            len(report.marker_warnings),
        ),
    ]
    for finding in report.findings:
        version = (
            " (installed {0})".format(finding.installed_version)
            if finding.installed_version is not None
            else ""
        )
        lines.append(
            "  FAIL [{0}] {1}{2}: {3}".format(
                finding.code,
                finding.requirement,
                version,
                finding.message,
            )
        )
    for warning in report.warnings:
        lines.append("Warning: {0}".format(warning))
    for warning in report.marker_warnings:
        lines.append("Marker warning: {0}".format(warning))
    lines.append("Policy result: {0}".format("PASS" if report.passed else "FAIL"))
    return "\n".join(lines)
