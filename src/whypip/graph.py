from __future__ import annotations

import re
from dataclasses import dataclass
from email.message import Message
from importlib import metadata
from typing import (
    Dict,
    Iterable,
    Iterator,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
    cast,
)

from whypip.markers import default_environment, evaluate_marker, parse_marker
from whypip.versions import InvalidSpecifier, SpecifierSet


class GraphBuildError(RuntimeError):
    pass


class DistributionLike(Protocol):
    metadata: Message

    @property
    def version(self) -> str:
        ...

    @property
    def requires(self) -> Optional[Sequence[str]]:
        ...


@dataclass(frozen=True)
class RequirementSpec:
    name: str
    canonical_name: str
    extras: Tuple[str, ...]
    marker: Optional[str]
    specifier: str = ""
    url: Optional[str] = None


@dataclass(frozen=True)
class PackageInfo:
    name: str
    canonical_name: str
    version: str
    provided_extras: Tuple[str, ...]


@dataclass(frozen=True)
class DependencyEdge:
    source: str
    target: str
    extra: Optional[str] = None


@dataclass(frozen=True)
class MissingDependency:
    source: str
    target: str
    extra: Optional[str] = None


@dataclass(frozen=True)
class ExplanationPath:
    packages: Tuple[str, ...]
    extra_edges: Tuple[Tuple[str, str, str], ...] = ()


@dataclass(frozen=True)
class DependencyGraph:
    distributions: Mapping[str, PackageInfo]
    active_edges: Tuple[DependencyEdge, ...]
    optional_edges: Tuple[DependencyEdge, ...]
    missing_dependencies: Tuple[MissingDependency, ...]
    root_components: Tuple[Tuple[str, ...], ...]

    @property
    def root_packages(self) -> Tuple[str, ...]:
        return tuple(
            sorted(package for component in self.root_components for package in component)
        )

    def find_paths(
        self,
        target: str,
        max_paths: int = 256,
    ) -> Tuple[Tuple[ExplanationPath, ...], Tuple[ExplanationPath, ...], bool]:
        if max_paths < 1:
            raise ValueError("max_paths must be positive")
        if target not in self.distributions:
            return (), (), False
        adjacency: Dict[str, List[str]] = {
            name: [] for name in self.distributions
        }
        reverse: Dict[str, List[str]] = {
            name: [] for name in self.distributions
        }
        for edge in self.active_edges:
            adjacency[edge.source].append(edge.target)
            reverse[edge.target].append(edge.source)
        for neighbours in adjacency.values():
            neighbours.sort()
        for neighbours in reverse.values():
            neighbours.sort()
        can_reach_target = {target}
        pending = [target]
        while pending:
            current = pending.pop()
            for parent in reverse[current]:
                if parent not in can_reach_target:
                    can_reach_target.add(parent)
                    pending.append(parent)
        component_sizes = {
            package: len(component)
            for component in self.root_components
            for package in component
        }
        active_paths: List[ExplanationPath] = []
        active_seen = set()
        truncated = False
        for root in self.root_packages:
            if root not in can_reach_target:
                continue
            stack: List[Tuple[str, Tuple[str, ...], frozenset[str]]] = [
                (root, (root,), frozenset((root,)))
            ]
            while stack:
                current, path, visited = stack.pop()
                if current == target:
                    if len(path) > 1 or component_sizes.get(root, 1) == 1:
                        if path not in active_seen:
                            active_seen.add(path)
                            active_paths.append(ExplanationPath(path))
                            if len(active_paths) > max_paths:
                                truncated = True
                                break
                    continue
                for neighbour in reversed(adjacency[current]):
                    if neighbour in can_reach_target and neighbour not in visited:
                        stack.append(
                            (
                                neighbour,
                                path + (neighbour,),
                                visited.union((neighbour,)),
                            )
                        )
            if truncated:
                break
        active_selected = active_paths[:max_paths]
        remaining = max(0, max_paths - len(active_selected))
        optional_candidates = [
            ExplanationPath(
                (edge.source, edge.target),
                ((edge.source, edge.target, cast(str, edge.extra)),),
            )
            for edge in self.optional_edges
            if edge.target == target
        ]
        optional_candidates.sort(
            key=lambda path: (path.packages[0], path.extra_edges[0][2])
        )
        optional_selected = optional_candidates[:remaining]
        if len(optional_candidates) > remaining:
            truncated = True
        return tuple(active_selected), tuple(optional_selected), truncated


_NAME_PATTERN = re.compile(
    r"^\s*([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[\s*([^\]]+)\s*\])?\s*(.*)$",
    re.DOTALL,
)


def canonicalize_name(name: str) -> str:
    if not isinstance(name, str) or not name.strip():
        raise ValueError("Distribution name must be a non-empty string")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", name.strip()):
        raise ValueError("Invalid distribution name: {0}".format(name))
    return re.sub(r"[-_.]+", "-", name).lower()


def _split_marker(requirement: str) -> Tuple[str, Optional[str]]:
    quote: Optional[str] = None
    escaped = False
    for index, character in enumerate(requirement):
        if escaped:
            escaped = False
            continue
        if character == "\\" and quote is not None:
            escaped = True
            continue
        if character in ("'", '"'):
            if quote is None:
                quote = character
            elif quote == character:
                quote = None
        elif character == ";" and quote is None:
            return requirement[:index].strip(), requirement[index + 1 :].strip()
    return requirement.strip(), None


def parse_requirement(requirement: str) -> RequirementSpec:
    if not isinstance(requirement, str) or not requirement.strip():
        raise GraphBuildError("Installed metadata contains an empty requirement")
    requirement_part, marker = _split_marker(requirement)
    match = _NAME_PATTERN.match(requirement_part)
    if match is None:
        raise GraphBuildError(
            "Cannot read distribution name from requirement: {0}".format(requirement)
        )
    name = match.group(1)
    raw_extras = match.group(2)
    tail = match.group(3).strip()
    extras: Tuple[str, ...] = ()
    if raw_extras is not None:
        values = [value.strip() for value in raw_extras.split(",")]
        if not values or any(not value for value in values):
            raise GraphBuildError("Invalid empty extra in requirement: {0}".format(requirement))
        try:
            extras = tuple(sorted({canonicalize_name(value) for value in values}))
        except ValueError as error:
            raise GraphBuildError(str(error)) from error

    specifier = ""
    url: Optional[str] = None
    if tail.startswith("@"):
        url = tail[1:].strip()
        if not url:
            raise GraphBuildError("Direct URL requirement has no URL: {0}".format(requirement))
    elif tail:
        if tail.startswith("(") and tail.endswith(")"):
            tail = tail[1:-1].strip()
        try:
            specifier = str(SpecifierSet(tail))
        except InvalidSpecifier as error:
            raise GraphBuildError(
                "Invalid version specifier in requirement {0!r}: {1}".format(
                    requirement, error
                )
            ) from error

    try:
        canonical = canonicalize_name(name)
        if marker:
            parse_marker(marker)
    except ValueError as error:
        raise GraphBuildError(str(error)) from error
    return RequirementSpec(
        name=name,
        canonical_name=canonical,
        extras=extras,
        marker=marker,
        specifier=specifier,
        url=url,
    )


def _source_components(
    names: Iterable[str],
    edges: Sequence[DependencyEdge],
) -> Tuple[Tuple[str, ...], ...]:
    ordered_names = tuple(sorted(names))
    adjacency: Dict[str, List[str]] = {name: [] for name in ordered_names}
    reverse: Dict[str, List[str]] = {name: [] for name in ordered_names}
    for edge in edges:
        adjacency[edge.source].append(edge.target)
        reverse[edge.target].append(edge.source)
    for neighbours in adjacency.values():
        neighbours.sort()
    for neighbours in reverse.values():
        neighbours.sort()
    visited: Set[str] = set()
    finish_order: List[str] = []
    for start in ordered_names:
        if start in visited:
            continue
        visited.add(start)
        stack: List[Tuple[str, Iterator[str]]] = [(start, iter(adjacency[start]))]
        while stack:
            node, iterator = stack[-1]
            try:
                neighbour = next(iterator)
            except StopIteration:
                stack.pop()
                finish_order.append(node)
                continue
            if neighbour not in visited:
                visited.add(neighbour)
                stack.append((neighbour, iter(adjacency[neighbour])))
    visited.clear()
    components: List[Tuple[str, ...]] = []
    for start in reversed(finish_order):
        if start in visited:
            continue
        component = []
        stack_nodes = [start]
        visited.add(start)
        while stack_nodes:
            node = stack_nodes.pop()
            component.append(node)
            for neighbour in reversed(reverse[node]):
                if neighbour not in visited:
                    visited.add(neighbour)
                    stack_nodes.append(neighbour)
        components.append(tuple(sorted(component)))
    component_index = {
        package: index
        for index, component in enumerate(components)
        for package in component
    }
    incoming = [0 for _ in components]
    seen_component_edges = set()
    for edge in edges:
        source_index = component_index[edge.source]
        target_index = component_index[edge.target]
        if source_index != target_index and (source_index, target_index) not in seen_component_edges:
            seen_component_edges.add((source_index, target_index))
            incoming[target_index] += 1
    roots = [
        component
        for index, component in enumerate(components)
        if incoming[index] == 0
    ]
    return tuple(sorted(roots))


def build_graph(
    distributions: Optional[Iterable[DistributionLike]] = None,
    environment: Optional[Mapping[str, str]] = None,
) -> DependencyGraph:
    try:
        source_distributions = (
            metadata.distributions() if distributions is None else distributions
        )
        installed: List[DistributionLike] = list(
            cast(Iterable[DistributionLike], source_distributions)
        )
    except (OSError, metadata.PackageNotFoundError) as error:
        raise GraphBuildError("Cannot enumerate installed distributions: {0}".format(error)) from error
    installed.sort(
        key=lambda distribution: (
            distribution.metadata.get("Name", "").lower(),
            distribution.version,
        )
    )
    packages: Dict[str, PackageInfo] = {}
    raw_by_name: Dict[str, str] = {}
    distribution_by_name: Dict[str, DistributionLike] = {}
    for distribution in installed:
        raw_name = distribution.metadata.get("Name")
        if not raw_name:
            raise GraphBuildError("Installed distribution metadata has no Name field")
        try:
            canonical = canonicalize_name(raw_name)
        except ValueError as error:
            raise GraphBuildError(str(error)) from error
        if canonical in packages:
            raise GraphBuildError(
                "Duplicate installed distribution metadata for {0!r}: {1!r} and {2!r}".format(
                    canonical, raw_by_name[canonical], raw_name
                )
            )
        extras = distribution.metadata.get_all("Provides-Extra", [])
        normalized_extras = tuple(
            sorted({canonicalize_name(value) for value in extras or []})
        )
        try:
            version = distribution.version
        except (OSError, ValueError, metadata.PackageNotFoundError) as error:
            raise GraphBuildError(
                "Cannot read metadata for {0!r}: {1}".format(raw_name, error)
            ) from error
        packages[canonical] = PackageInfo(
            name=raw_name,
            canonical_name=canonical,
            version=version,
            provided_extras=normalized_extras,
        )
        raw_by_name[canonical] = raw_name
        distribution_by_name[canonical] = distribution
    parsed_requirements: Dict[str, List[RequirementSpec]] = {}
    for source in sorted(distribution_by_name):
        try:
            raw_requirements = distribution_by_name[source].requires or []
        except (OSError, ValueError, metadata.PackageNotFoundError) as error:
            raise GraphBuildError(
                "Cannot read requirements for {0!r}: {1}".format(source, error)
            ) from error
        parsed_requirements[source] = [
            parse_requirement(requirement) for requirement in raw_requirements
        ]
    base_environment = default_environment()
    if environment is not None:
        base_environment.update(environment)
    requested_extras: Dict[str, Set[str]] = {
        name: set() for name in packages
    }
    active_requirements: Set[Tuple[str, int]] = set()
    changed = True
    while changed:
        changed = False
        for source in sorted(parsed_requirements):
            contexts = ("",) + tuple(sorted(requested_extras[source]))
            for index, requirement in enumerate(parsed_requirements[source]):
                identity = (source, index)
                if identity in active_requirements:
                    continue
                active = requirement.marker is None
                if requirement.marker is not None:
                    for extra in contexts:
                        marker_environment = dict(base_environment)
                        marker_environment["extra"] = extra
                        if evaluate_marker(requirement.marker, marker_environment):
                            active = True
                            break
                if not active:
                    continue
                active_requirements.add(identity)
                target_extras = requested_extras.get(requirement.canonical_name)
                if target_extras is not None:
                    before = len(target_extras)
                    target_extras.update(requirement.extras)
                    changed = changed or len(target_extras) != before
    active_edges: Set[DependencyEdge] = set()
    optional_edges: Set[DependencyEdge] = set()
    missing: Set[MissingDependency] = set()
    for source in sorted(parsed_requirements):
        for index, requirement in enumerate(parsed_requirements[source]):
            active = (source, index) in active_requirements
            if active:
                if requirement.canonical_name in packages:
                    active_edges.add(
                        DependencyEdge(source, requirement.canonical_name)
                    )
                else:
                    missing.add(
                        MissingDependency(source, requirement.canonical_name)
                    )
                continue
            if requirement.marker is None:
                continue
            for extra in packages[source].provided_extras:
                if extra in requested_extras[source]:
                    continue
                marker_environment = dict(base_environment)
                marker_environment["extra"] = extra
                if not evaluate_marker(requirement.marker, marker_environment):
                    continue
                if requirement.canonical_name in packages:
                    optional_edges.add(
                        DependencyEdge(source, requirement.canonical_name, extra)
                    )
                else:
                    missing.add(
                        MissingDependency(source, requirement.canonical_name, extra)
                    )
    ordered_active = tuple(
        sorted(active_edges, key=lambda edge: (edge.source, edge.target))
    )
    ordered_optional = tuple(
        sorted(
            optional_edges,
            key=lambda edge: (edge.source, edge.target, edge.extra or ""),
        )
    )
    root_components = _source_components(packages, ordered_active)
    return DependencyGraph(
        distributions=dict(sorted(packages.items())),
        active_edges=ordered_active,
        optional_edges=ordered_optional,
        missing_dependencies=tuple(
            sorted(
                missing,
                key=lambda item: (item.source, item.target, item.extra or ""),
            )
        ),
        root_components=root_components,
    )
