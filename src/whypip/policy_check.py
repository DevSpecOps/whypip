from __future__ import annotations

import heapq
from dataclasses import dataclass
from typing import Dict, List, Mapping, Optional, Set, Tuple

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
    graph_cycle_count: int = 0
    maximum_dependency_depth: int = 0
    maximum_dependency_depth_limit: Optional[int] = None
    forbid_dependency_cycles: bool = False
    missing_required_dependency_count: int = 0
    missing_optional_dependency_count: int = 0
    forbid_missing_required_dependencies: bool = False
    forbid_missing_optional_dependencies: bool = False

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



def _dependency_structure(
    graph: DependencyGraph,
) -> Tuple[Tuple[Tuple[str, ...], ...], int, Tuple[str, ...]]:
    names = tuple(sorted(graph.distributions))
    adjacency: Dict[str, List[str]] = {name: [] for name in names}
    reverse: Dict[str, List[str]] = {name: [] for name in names}
    self_loops: Set[str] = set()

    for edge in graph.active_edges:
        if edge.source not in adjacency or edge.target not in adjacency:
            continue
        adjacency[edge.source].append(edge.target)
        reverse[edge.target].append(edge.source)
        if edge.source == edge.target:
            self_loops.add(edge.source)

    for values in adjacency.values():
        values.sort()
    for values in reverse.values():
        values.sort()

    visited: Set[str] = set()
    finish_order: List[str] = []
    for start in names:
        if start in visited:
            continue
        visited.add(start)
        stack: List[Tuple[str, int]] = [(start, 0)]
        while stack:
            node, next_index = stack[-1]
            neighbours = adjacency[node]
            if next_index < len(neighbours):
                neighbour = neighbours[next_index]
                stack[-1] = (node, next_index + 1)
                if neighbour not in visited:
                    visited.add(neighbour)
                    stack.append((neighbour, 0))
            else:
                stack.pop()
                finish_order.append(node)

    visited.clear()
    components: List[Tuple[str, ...]] = []
    for start in reversed(finish_order):
        if start in visited:
            continue
        component: List[str] = []
        pending = [start]
        visited.add(start)
        while pending:
            node = pending.pop()
            component.append(node)
            for neighbour in reversed(reverse[node]):
                if neighbour not in visited:
                    visited.add(neighbour)
                    pending.append(neighbour)
        components.append(tuple(sorted(component)))

    ordered_components = tuple(sorted(components))
    component_index = {
        name: index
        for index, component in enumerate(ordered_components)
        for name in component
    }
    cycles = tuple(
        component
        for component in ordered_components
        if len(component) > 1 or component[0] in self_loops
    )

    component_adjacency: List[Set[int]] = [
        set() for _ in ordered_components
    ]
    indegree = [0 for _ in ordered_components]
    for edge in graph.active_edges:
        if edge.source not in component_index or edge.target not in component_index:
            continue
        source_index = component_index[edge.source]
        target_index = component_index[edge.target]
        if source_index == target_index:
            continue
        if target_index not in component_adjacency[source_index]:
            component_adjacency[source_index].add(target_index)
            indegree[target_index] += 1

    ready = [
        index for index, incoming in enumerate(indegree) if incoming == 0
    ]
    heapq.heapify(ready)
    depth = [0 for _ in ordered_components]
    visited_components = 0
    while ready:
        source_index = heapq.heappop(ready)
        visited_components += 1
        for target_index in sorted(component_adjacency[source_index]):
            depth[target_index] = max(
                depth[target_index],
                depth[source_index] + 1,
            )
            indegree[target_index] -= 1
            if indegree[target_index] == 0:
                heapq.heappush(ready, target_index)

    if visited_components != len(ordered_components):
        raise RuntimeError("Strongly-connected component condensation is not acyclic.")

    maximum_depth = max(depth, default=0)
    deepest_index = next(
        (
            index
            for index, value in enumerate(depth)
            if value == maximum_depth
        ),
        None,
    )
    deepest_component = (
        ordered_components[deepest_index]
        if deepest_index is not None
        else ()
    )
    return cycles, maximum_depth, deepest_component

def check_policy(
    policy: Policy,
    graph: DependencyGraph,
    environment: Optional[Mapping[str, str]] = None,
    environment_target: Optional[EnvironmentTarget] = None,
) -> PolicyReport:
    """Evaluate read-only distribution rules against an installed metadata snapshot."""
    if policy.max_dependency_depth is not None and (
        isinstance(policy.max_dependency_depth, bool)
        or not isinstance(policy.max_dependency_depth, int)
        or policy.max_dependency_depth < 1
    ):
        raise PolicyConfigurationError(
            "max_dependency_depth must be a positive integer."
        )
    if not isinstance(policy.forbid_dependency_cycles, bool):
        raise PolicyConfigurationError(
            "forbid_dependency_cycles must be a boolean."
        )
    if not isinstance(policy.forbid_missing_required_dependencies, bool):
        raise PolicyConfigurationError(
            "forbid_missing_required_dependencies must be a boolean."
        )
    if not isinstance(policy.forbid_missing_optional_dependencies, bool):
        raise PolicyConfigurationError(
            "forbid_missing_optional_dependencies must be a boolean."
        )

    findings: List[PolicyFinding] = []
    warnings: List[str] = []
    marker_warnings: List[str] = []
    skipped_rule_count = 0
    graph_cycles, maximum_dependency_depth, deepest_component = (
        _dependency_structure(graph)
    )
    missing_required = tuple(
        item for item in graph.missing_dependencies if item.extra is None
    )
    missing_optional = tuple(
        item for item in graph.missing_dependencies if item.extra is not None
    )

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
    graph_policy_configured = (
        policy.max_dependency_depth is not None
        or policy.forbid_dependency_cycles
        or policy.forbid_missing_required_dependencies
        or policy.forbid_missing_optional_dependencies
    )
    if not parsed_rules and not graph_policy_configured:
        warnings.append(
            "No package or graph-structure policy rules are configured."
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

    if policy.forbid_dependency_cycles:
        for component in graph_cycles:
            representative = component[0]
            findings.append(
                PolicyFinding(
                    code="dependency-cycle",
                    rule_type="graph",
                    requirement="forbid_dependency_cycles=true",
                    canonical_name=representative,
                    installed_version=graph.distributions[representative].version,
                    specifier="",
                    message="Active dependency cycle detected in strongly connected component: {0}.".format(
                        ", ".join(component)
                    ),
                )
            )

    if (
        policy.max_dependency_depth is not None
        and maximum_dependency_depth > policy.max_dependency_depth
    ):
        representative = deepest_component[0] if deepest_component else ""
        package = graph.distributions.get(representative)
        findings.append(
            PolicyFinding(
                code="maximum-depth-exceeded",
                rule_type="graph",
                requirement="max_dependency_depth={0}".format(
                    policy.max_dependency_depth
                ),
                canonical_name=representative,
                installed_version=package.version if package is not None else None,
                specifier=str(policy.max_dependency_depth),
                message="Active dependency graph has SCC-condensed depth {0}, above configured limit {1}.".format(
                    maximum_dependency_depth,
                    policy.max_dependency_depth,
                ),
            )
        )

    if policy.forbid_missing_required_dependencies:
        for missing in missing_required:
            findings.append(
                PolicyFinding(
                    code="missing-required-dependency",
                    rule_type="graph",
                    requirement="{0} -> {1}".format(
                        missing.source, missing.target
                    ),
                    canonical_name=missing.target,
                    installed_version=None,
                    specifier="",
                    message="Required dependency declared by {0!r} is not installed.".format(
                        missing.source
                    ),
                )
            )

    if policy.forbid_missing_optional_dependencies:
        for missing in missing_optional:
            findings.append(
                PolicyFinding(
                    code="missing-optional-dependency",
                    rule_type="graph",
                    requirement="{0} -> {1} [extra={2}]".format(
                        missing.source, missing.target, missing.extra
                    ),
                    canonical_name=missing.target,
                    installed_version=None,
                    specifier="",
                    message="Optional dependency for extra {0!r} declared by {1!r} is not installed.".format(
                        missing.extra, missing.source
                    ),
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
        graph_cycle_count=len(graph_cycles),
        maximum_dependency_depth=maximum_dependency_depth,
        maximum_dependency_depth_limit=policy.max_dependency_depth,
        forbid_dependency_cycles=policy.forbid_dependency_cycles,
        missing_required_dependency_count=len(missing_required),
        missing_optional_dependency_count=len(missing_optional),
        forbid_missing_required_dependencies=policy.forbid_missing_required_dependencies,
        forbid_missing_optional_dependencies=policy.forbid_missing_optional_dependencies,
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
            "graph_cycle_count": report.graph_cycle_count,
            "maximum_dependency_depth": report.maximum_dependency_depth,
            "maximum_dependency_depth_limit": report.maximum_dependency_depth_limit,
            "forbid_dependency_cycles": report.forbid_dependency_cycles,
            "missing_required_dependency_count": report.missing_required_dependency_count,
            "missing_optional_dependency_count": report.missing_optional_dependency_count,
            "forbid_missing_required_dependencies": report.forbid_missing_required_dependencies,
            "forbid_missing_optional_dependencies": report.forbid_missing_optional_dependencies,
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
        "Rules: required={0}, forbidden={1}, allowed={2}, max_depth={3}, forbid_cycles={4}, skipped={5}".format(
            report.required_rule_count,
            report.forbidden_rule_count,
            report.allowed_rule_count,
            report.maximum_dependency_depth_limit,
            report.forbid_dependency_cycles,
            report.skipped_rule_count,
        ),
        "Graph: cycles={0} | SCC-condensed maximum depth={1}".format(
            report.graph_cycle_count,
            report.maximum_dependency_depth,
        ),
        "Missing dependencies: required={0} | optional={1}".format(
            report.missing_required_dependency_count,
            report.missing_optional_dependency_count,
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
