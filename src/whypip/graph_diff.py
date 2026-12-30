from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple, Union, cast

from whypip.environment import EnvironmentTarget, environment_data
from whypip.graph import (
    DependencyEdge,
    DependencyGraph,
    DistributionLike,
    MissingDependency,
    PackageInfo,
    build_graph,
)
from whypip.versions import InvalidVersion, Version


class DependencyGraphDiffError(RuntimeError):
    """Raised when a safe graph snapshot comparison cannot be completed."""


@dataclass(frozen=True)
class PackageNodeChange:
    canonical_name: str
    left: PackageInfo
    right: PackageInfo
    changed_fields: Tuple[str, ...]


@dataclass(frozen=True)
class SharedDependencyChange:
    canonical_name: str
    left_parents: Tuple[str, ...]
    right_parents: Tuple[str, ...]
    added_parents: Tuple[str, ...]
    removed_parents: Tuple[str, ...]
    left_shared: bool
    right_shared: bool


@dataclass(frozen=True)
class DependencyGraphDiff:
    left_environment: Optional[EnvironmentTarget]
    right_environment: Optional[EnvironmentTarget]
    left_distribution_count: int
    right_distribution_count: int
    unchanged_distribution_count: int
    added_nodes: Tuple[PackageInfo, ...]
    removed_nodes: Tuple[PackageInfo, ...]
    changed_nodes: Tuple[PackageNodeChange, ...]
    added_active_edges: Tuple[DependencyEdge, ...]
    removed_active_edges: Tuple[DependencyEdge, ...]
    added_optional_edges: Tuple[DependencyEdge, ...]
    removed_optional_edges: Tuple[DependencyEdge, ...]
    added_missing_dependencies: Tuple[MissingDependency, ...]
    removed_missing_dependencies: Tuple[MissingDependency, ...]
    added_root_components: Tuple[Tuple[str, ...], ...]
    removed_root_components: Tuple[Tuple[str, ...], ...]
    shared_dependency_changes: Tuple[SharedDependencyChange, ...]
    warnings: Tuple[str, ...]
    marker_warnings: Tuple[str, ...]

    @property
    def has_differences(self) -> bool:
        return any(
            (
                self.added_nodes,
                self.removed_nodes,
                self.changed_nodes,
                self.added_active_edges,
                self.removed_active_edges,
                self.added_optional_edges,
                self.removed_optional_edges,
                self.added_missing_dependencies,
                self.removed_missing_dependencies,
                self.added_root_components,
                self.removed_root_components,
                self.shared_dependency_changes,
            )
        )

    @property
    def complete(self) -> bool:
        return not self.warnings


def _version_key(
    package: PackageInfo,
    side: str,
    warnings: List[str],
) -> Union[Version, str]:
    try:
        return Version(package.version)
    except InvalidVersion:
        warnings.append(
            "{0}: {1!r} has non-PEP 440 version {2!r}; exact text is used for comparison.".format(
                side, package.name, package.version
            )
        )
        return "raw:" + package.version


def _incoming_parents(graph: DependencyGraph) -> Dict[str, Tuple[str, ...]]:
    parents: Dict[str, List[str]] = {
        name: [] for name in graph.distributions
    }
    for edge in graph.active_edges:
        parents.setdefault(edge.target, []).append(edge.source)
    return {
        name: tuple(sorted(set(values)))
        for name, values in sorted(parents.items())
    }


def _diff_graphs(
    left: DependencyGraph,
    right: DependencyGraph,
    left_environment: Optional[EnvironmentTarget] = None,
    right_environment: Optional[EnvironmentTarget] = None,
    warnings: Sequence[str] = (),
    marker_warnings: Sequence[str] = (),
) -> DependencyGraphDiff:
    metadata_warnings = list(warnings)
    left_packages = left.distributions
    right_packages = right.distributions

    added_nodes = tuple(
        right_packages[name]
        for name in sorted(set(right_packages) - set(left_packages))
    )
    removed_nodes = tuple(
        left_packages[name]
        for name in sorted(set(left_packages) - set(right_packages))
    )
    changed_nodes: List[PackageNodeChange] = []
    unchanged_count = 0

    for canonical in sorted(set(left_packages).intersection(right_packages)):
        left_package = left_packages[canonical]
        right_package = right_packages[canonical]
        changed_fields: List[str] = []
        left_version = _version_key(left_package, "left", metadata_warnings)
        right_version = _version_key(right_package, "right", metadata_warnings)
        if left_version != right_version:
            changed_fields.append("version")
        if left_package.provided_extras != right_package.provided_extras:
            changed_fields.append("provided_extras")
        if changed_fields:
            changed_nodes.append(
                PackageNodeChange(
                    canonical_name=canonical,
                    left=left_package,
                    right=right_package,
                    changed_fields=tuple(changed_fields),
                )
            )
        else:
            unchanged_count += 1

    left_active = set(left.active_edges)
    right_active = set(right.active_edges)
    left_optional = set(left.optional_edges)
    right_optional = set(right.optional_edges)
    left_missing = set(left.missing_dependencies)
    right_missing = set(right.missing_dependencies)
    left_roots = set(left.root_components)
    right_roots = set(right.root_components)

    left_parents = _incoming_parents(left)
    right_parents = _incoming_parents(right)
    shared_changes: List[SharedDependencyChange] = []
    for canonical in sorted(set(left_parents).union(right_parents)):
        before = left_parents.get(canonical, ())
        after = right_parents.get(canonical, ())
        if before == after or (len(before) <= 1 and len(after) <= 1):
            continue
        shared_changes.append(
            SharedDependencyChange(
                canonical_name=canonical,
                left_parents=before,
                right_parents=after,
                added_parents=tuple(sorted(set(after) - set(before))),
                removed_parents=tuple(sorted(set(before) - set(after))),
                left_shared=len(before) > 1,
                right_shared=len(after) > 1,
            )
        )

    if left_environment is not None:
        metadata_warnings.extend(
            "left: " + warning for warning in left_environment.warnings
        )
        marker_warnings = tuple(marker_warnings) + tuple(
            "left: " + warning for warning in left_environment.marker_warnings
        )
    if right_environment is not None:
        metadata_warnings.extend(
            "right: " + warning for warning in right_environment.warnings
        )
        marker_warnings = tuple(marker_warnings) + tuple(
            "right: " + warning for warning in right_environment.marker_warnings
        )

    return DependencyGraphDiff(
        left_environment=left_environment,
        right_environment=right_environment,
        left_distribution_count=len(left_packages),
        right_distribution_count=len(right_packages),
        unchanged_distribution_count=unchanged_count,
        added_nodes=added_nodes,
        removed_nodes=removed_nodes,
        changed_nodes=tuple(changed_nodes),
        added_active_edges=tuple(
            sorted(right_active - left_active, key=lambda item: (item.source, item.target))
        ),
        removed_active_edges=tuple(
            sorted(left_active - right_active, key=lambda item: (item.source, item.target))
        ),
        added_optional_edges=tuple(
            sorted(
                right_optional - left_optional,
                key=lambda item: (item.source, item.target, item.extra or ""),
            )
        ),
        removed_optional_edges=tuple(
            sorted(
                left_optional - right_optional,
                key=lambda item: (item.source, item.target, item.extra or ""),
            )
        ),
        added_missing_dependencies=tuple(
            sorted(
                right_missing - left_missing,
                key=lambda item: (item.source, item.target, item.extra or ""),
            )
        ),
        removed_missing_dependencies=tuple(
            sorted(
                left_missing - right_missing,
                key=lambda item: (item.source, item.target, item.extra or ""),
            )
        ),
        added_root_components=tuple(sorted(right_roots - left_roots)),
        removed_root_components=tuple(sorted(left_roots - right_roots)),
        shared_dependency_changes=tuple(shared_changes),
        warnings=tuple(sorted(set(metadata_warnings))),
        marker_warnings=tuple(sorted(set(marker_warnings))),
    )


def diff_dependency_graphs(
    left: DependencyGraph,
    right: DependencyGraph,
) -> DependencyGraphDiff:
    """Compare two already-built dependency graph snapshots deterministically."""
    return _diff_graphs(left, right)


def diff_venv_graphs(
    left: Union[str, Path],
    right: Union[str, Path],
) -> DependencyGraphDiff:
    """Build and compare two foreign venv graphs using metadata only."""
    from whypip.api import inspect_venv

    try:
        left_snapshot = inspect_venv(left)
        right_snapshot = inspect_venv(right)
        left_graph = build_graph(
            distributions=cast(Iterable[DistributionLike], left_snapshot.distributions),
            environment=left_snapshot.target.marker_environment,
        )
        right_graph = build_graph(
            distributions=cast(Iterable[DistributionLike], right_snapshot.distributions),
            environment=right_snapshot.target.marker_environment,
        )
    except Exception as error:
        raise DependencyGraphDiffError(
            "Cannot build a complete graph comparison from the selected environments: {0}".format(
                error
            )
        ) from error

    return _diff_graphs(
        left_graph,
        right_graph,
        left_environment=left_snapshot.target,
        right_environment=right_snapshot.target,
    )


def _package_data(package: PackageInfo) -> Dict[str, object]:
    return {
        "name": package.name,
        "canonical_name": package.canonical_name,
        "version": package.version,
        "provided_extras": list(package.provided_extras),
    }


def _node_change_data(change: PackageNodeChange) -> Dict[str, object]:
    return {
        "canonical_name": change.canonical_name,
        "left": _package_data(change.left),
        "right": _package_data(change.right),
        "changed_fields": list(change.changed_fields),
    }


def _edge_data(edge: DependencyEdge) -> Dict[str, object]:
    return {
        "source": edge.source,
        "target": edge.target,
        "extra": edge.extra,
    }


def _missing_data(item: MissingDependency) -> Dict[str, object]:
    return {
        "source": item.source,
        "target": item.target,
        "extra": item.extra,
    }


def graph_diff_data(report: DependencyGraphDiff) -> Dict[str, object]:
    left_environment = (
        environment_data(report.left_environment)
        if report.left_environment is not None
        else None
    )
    right_environment = (
        environment_data(report.right_environment)
        if report.right_environment is not None
        else None
    )
    return {
        "schema_version": "whypip.graph-diff.v1",
        "left": left_environment,
        "right": right_environment,
        "summary": {
            "left_distribution_count": report.left_distribution_count,
            "right_distribution_count": report.right_distribution_count,
            "unchanged_distribution_count": report.unchanged_distribution_count,
            "added_node_count": len(report.added_nodes),
            "removed_node_count": len(report.removed_nodes),
            "changed_node_count": len(report.changed_nodes),
            "added_active_edge_count": len(report.added_active_edges),
            "removed_active_edge_count": len(report.removed_active_edges),
            "added_optional_edge_count": len(report.added_optional_edges),
            "removed_optional_edge_count": len(report.removed_optional_edges),
            "added_missing_dependency_count": len(report.added_missing_dependencies),
            "removed_missing_dependency_count": len(report.removed_missing_dependencies),
            "added_root_component_count": len(report.added_root_components),
            "removed_root_component_count": len(report.removed_root_components),
            "shared_dependency_change_count": len(report.shared_dependency_changes),
            "has_differences": report.has_differences,
            "complete": report.complete,
        },
        "added_nodes": [_package_data(item) for item in report.added_nodes],
        "removed_nodes": [_package_data(item) for item in report.removed_nodes],
        "changed_nodes": [_node_change_data(item) for item in report.changed_nodes],
        "added_active_edges": [_edge_data(item) for item in report.added_active_edges],
        "removed_active_edges": [_edge_data(item) for item in report.removed_active_edges],
        "added_optional_edges": [_edge_data(item) for item in report.added_optional_edges],
        "removed_optional_edges": [_edge_data(item) for item in report.removed_optional_edges],
        "added_missing_dependencies": [
            _missing_data(item) for item in report.added_missing_dependencies
        ],
        "removed_missing_dependencies": [
            _missing_data(item) for item in report.removed_missing_dependencies
        ],
        "added_root_components": [list(item) for item in report.added_root_components],
        "removed_root_components": [list(item) for item in report.removed_root_components],
        "shared_dependency_changes": [
            {
                "canonical_name": item.canonical_name,
                "left_parents": list(item.left_parents),
                "right_parents": list(item.right_parents),
                "added_parents": list(item.added_parents),
                "removed_parents": list(item.removed_parents),
                "left_shared": item.left_shared,
                "right_shared": item.right_shared,
            }
            for item in report.shared_dependency_changes
        ],
        "warnings": list(report.warnings),
        "marker_warnings": list(report.marker_warnings),
    }


def render_graph_diff(report: DependencyGraphDiff) -> str:
    lines = [
        "whypip dependency graph diff",
        "Left: {0} distributions".format(report.left_distribution_count),
        "Right: {0} distributions".format(report.right_distribution_count),
        "Nodes: +{0} -{1} changed={2} unchanged={3}".format(
            len(report.added_nodes),
            len(report.removed_nodes),
            len(report.changed_nodes),
            report.unchanged_distribution_count,
        ),
        "Active edges: +{0} -{1}".format(
            len(report.added_active_edges), len(report.removed_active_edges)
        ),
        "Optional edges: +{0} -{1}".format(
            len(report.added_optional_edges), len(report.removed_optional_edges)
        ),
        "Missing references: +{0} -{1}".format(
            len(report.added_missing_dependencies),
            len(report.removed_missing_dependencies),
        ),
        "Shared dependency relationships changed: {0}".format(
            len(report.shared_dependency_changes)
        ),
    ]
    if report.left_environment is not None:
        lines.insert(
            1,
            "Left environment: {0} (Python {1})".format(
                report.left_environment.root,
                report.left_environment.python_full_version,
            ),
        )
    if report.right_environment is not None:
        lines.insert(
            2,
            "Right environment: {0} (Python {1})".format(
                report.right_environment.root,
                report.right_environment.python_full_version,
            ),
        )
    for package in report.added_nodes:
        lines.append("  + node {0}=={1}".format(package.name, package.version))
    for package in report.removed_nodes:
        lines.append("  - node {0}=={1}".format(package.name, package.version))
    for node_change in report.changed_nodes:
        lines.append(
            "  ~ node {0}: {1} -> {2} ({3})".format(
                node_change.canonical_name,
                node_change.left.version,
                node_change.right.version,
                ", ".join(node_change.changed_fields),
            )
        )
    for edge in report.added_active_edges:
        lines.append("  + edge {0} -> {1}".format(edge.source, edge.target))
    for edge in report.removed_active_edges:
        lines.append("  - edge {0} -> {1}".format(edge.source, edge.target))
    for edge in report.added_optional_edges:
        lines.append(
            "  + optional edge {0} -> {1} [extra={2}]".format(
                edge.source, edge.target, edge.extra or "unknown"
            )
        )
    for edge in report.removed_optional_edges:
        lines.append(
            "  - optional edge {0} -> {1} [extra={2}]".format(
                edge.source, edge.target, edge.extra or "unknown"
            )
        )
    for item in report.added_missing_dependencies:
        lines.append("  + missing {0} -> {1}".format(item.source, item.target))
    for item in report.removed_missing_dependencies:
        lines.append("  - missing {0} -> {1}".format(item.source, item.target))
    for component in report.added_root_components:
        lines.append("  + root component [{0}]".format(", ".join(component)))
    for component in report.removed_root_components:
        lines.append("  - root component [{0}]".format(", ".join(component)))
    for shared_change in report.shared_dependency_changes:
        lines.append(
            "  ~ shared {0}: [{1}] -> [{2}]".format(
                shared_change.canonical_name,
                ", ".join(shared_change.left_parents),
                ", ".join(shared_change.right_parents),
            )
        )
    for warning in report.warnings:
        lines.append("Warning: {0}".format(warning))
    for warning in report.marker_warnings:
        lines.append("Marker warning: {0}".format(warning))
    return "\n".join(lines)
