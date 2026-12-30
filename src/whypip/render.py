from __future__ import annotations

import json
import os
import platform
import sys
from typing import Dict, List, Mapping, Optional, Sequence, Set, Tuple

from whypip.graph import DependencyGraph, ExplanationPath


def _package_record(graph: DependencyGraph, canonical_name: str) -> Dict[str, str]:
    package = graph.distributions[canonical_name]
    return {
        "name": package.name,
        "canonical_name": package.canonical_name,
        "version": package.version,
    }


def summary_data(graph: DependencyGraph) -> Dict[str, object]:
    roots = [_package_record(graph, name) for name in graph.root_packages]
    return {
        "schema_version": "whypip.summary.v1",
        "python_version": platform.python_version(),
        "python_executable": sys.executable,
        "environment_prefix": sys.prefix,
        "distribution_count": len(graph.distributions),
        "root_packages": roots,
    }


def explanation_data(
    graph: DependencyGraph,
    target: str,
    active_paths: Sequence[ExplanationPath],
    optional_paths: Sequence[ExplanationPath],
    truncated: bool,
) -> Dict[str, object]:
    package = graph.distributions.get(target)
    active_records = [
        {
            "packages": [_package_record(graph, name) for name in path.packages],
            "conditions": [],
        }
        for path in active_paths
    ]
    optional_records = [
        {
            "packages": [_package_record(graph, name) for name in path.packages],
            "conditions": [
                {"source": source, "target": destination, "extra": extra}
                for source, destination, extra in path.extra_edges
            ],
        }
        for path in optional_paths
    ]
    missing = [
        {
            "source": item.source,
            "target": item.target,
            "extra": item.extra,
        }
        for item in graph.missing_dependencies
    ]
    return {
        "schema_version": "whypip.explanation.v1",
        "target": target,
        "found": package is not None,
        "distribution": _package_record(graph, target) if package is not None else None,
        "is_environment_root": any(
            component == (target,) for component in graph.root_components
        ),
        "active_paths": active_records,
        "optional_references": optional_records,
        "optional_reference_count": sum(
            1 for edge in graph.optional_edges if edge.target == target
        ),
        "missing_dependencies": missing,
        "truncated": truncated,
        "path_count": len(active_paths) + len(optional_paths),
    }



def _reachable_nodes(graph: DependencyGraph, root: Optional[str]) -> Set[str]:
    if root is None:
        return set(graph.distributions)
    if root not in graph.distributions:
        return set()
    adjacency: Dict[str, List[str]] = {
        name: [] for name in graph.distributions
    }
    for edge in graph.active_edges:
        adjacency[edge.source].append(edge.target)
    for neighbours in adjacency.values():
        neighbours.sort()
    reachable = {root}
    pending = [root]
    while pending:
        current = pending.pop()
        for neighbour in adjacency[current]:
            if neighbour not in reachable:
                reachable.add(neighbour)
                pending.append(neighbour)
    return reachable


def dependency_graph_data(
    graph: DependencyGraph,
    root: Optional[str] = None,
) -> Dict[str, object]:
    included = _reachable_nodes(graph, root)
    optional_edges = tuple(
        edge for edge in graph.optional_edges if edge.source in included
    )
    visible_nodes = included.union(edge.target for edge in optional_edges)
    missing = tuple(
        item for item in graph.missing_dependencies if item.source in included
    )
    nodes = [
        {
            "name": graph.distributions[name].name,
            "canonical_name": name,
            "version": graph.distributions[name].version,
            "provided_extras": list(graph.distributions[name].provided_extras),
        }
        for name in sorted(visible_nodes)
    ]
    active_edges = [
        {"source": edge.source, "target": edge.target}
        for edge in graph.active_edges
        if edge.source in included and edge.target in included
    ]
    optional_records = [
        {"source": edge.source, "target": edge.target, "extra": edge.extra}
        for edge in optional_edges
    ]
    missing_records = [
        {"source": item.source, "target": item.target, "extra": item.extra}
        for item in missing
    ]
    if root is None:
        root_components = [
            list(component) for component in graph.root_components
        ]
    else:
        root_components = [[root]]
    return {
        "schema_version": "whypip.graph.v1",
        "selected_root": root,
        "distribution_count": len(nodes),
        "active_edge_count": len(active_edges),
        "optional_edge_count": len(optional_records),
        "missing_dependency_count": len(missing_records),
        "root_components": root_components,
        "nodes": nodes,
        "active_edges": active_edges,
        "optional_edges": optional_records,
        "missing_dependencies": missing_records,
    }


def _paint(value: str, code: str, enabled: bool) -> str:
    if not enabled:
        return value
    return "\x1b[{0}m{1}\x1b[0m".format(code, value)


def _supports_unicode_tree() -> bool:
    encoding = getattr(sys.stdout, "encoding", None)
    if encoding is None:
        return True
    try:
        "├── └── │   →".encode(encoding)
    except (LookupError, UnicodeEncodeError):
        return False
    return True


def render_dependency_tree(
    graph: DependencyGraph,
    root: Optional[str] = None,
    color: Optional[bool] = None,
    ascii_only: bool = False,
    include_optional: bool = False,
) -> str:
    if root is not None and root not in graph.distributions:
        return "Package {0!r} is not installed in this environment.".format(root)
    use_color = (
        sys.stdout.isatty() and "NO_COLOR" not in os.environ
        if color is None
        else color
    )
    ascii_only = ascii_only or not _supports_unicode_tree()
    included = _reachable_nodes(graph, root)
    active_by_source: Dict[str, List[str]] = {
        name: [] for name in included
    }
    optional_by_source: Dict[str, List[Tuple[str, Optional[str]]]] = {
        name: [] for name in included
    }
    missing_by_source: Dict[str, List[Tuple[str, Optional[str]]]] = {
        name: [] for name in included
    }
    active_edges = [
        edge for edge in graph.active_edges
        if edge.source in included and edge.target in included
    ]
    optional_edges = [
        edge for edge in graph.optional_edges if edge.source in included
    ]
    missing_edges = [
        item for item in graph.missing_dependencies if item.source in included
    ]
    for edge in active_edges:
        active_by_source[edge.source].append(edge.target)
    for edge in optional_edges:
        optional_by_source[edge.source].append((edge.target, edge.extra))
    for item in missing_edges:
        missing_by_source[item.source].append((item.target, item.extra))
    for active_values in active_by_source.values():
        active_values.sort()
    for optional_values in optional_by_source.values():
        optional_values.sort(key=lambda item: (item[0], item[1] or ""))
    for missing_values in missing_by_source.values():
        missing_values.sort(key=lambda item: (item[0], item[1] or ""))

    optional_targets = {edge.target for edge in optional_edges}
    visible_nodes = (
        included.union(optional_targets) if include_optional else set(included)
    )
    missing_required = [item for item in missing_edges if item.extra is None]
    missing_optional = [item for item in missing_edges if item.extra is not None]
    roots = (
        [(root, (root,))]
        if root is not None
        else [(component[0], component) for component in graph.root_components]
    )
    lines = [
        "whypip dependency graph",
        "Direction: requiring package -> dependency",
        "Packages: {0} | active edges: {1} | optional references: {2} | missing required: {3} | missing optional: {4}".format(
            len(visible_nodes),
            len(active_edges),
            len(optional_edges),
            len(missing_required),
            len(missing_optional),
        ),
    ]
    if not roots:
        lines.append("  (no installed distributions)")
        return "\n".join(lines)

    branch_last = "└── " if not ascii_only else "\\-- "
    branch_more = "├── " if not ascii_only else "|-- "
    continuation_last = "    "
    continuation_more = "│   " if not ascii_only else "|   "
    cycle_arrow = "→" if not ascii_only else "->"
    expanded: Set[str] = set()
    stack: List[Tuple[str, str, bool, frozenset[str], str, Optional[str], Tuple[str, ...]]] = []
    for index in range(len(roots) - 1, -1, -1):
        name, component = roots[index]
        stack.append(
            (
                name,
                "",
                index == len(roots) - 1,
                frozenset(),
                "root",
                None,
                component,
            )
        )

    while stack:
        name, prefix, is_last, ancestors, relation, extra, component = stack.pop()
        connector = branch_last if is_last else branch_more
        package = graph.distributions.get(name)
        if relation == "optional-summary":
            lines.append(prefix + connector + _paint(name, "33", use_color))
            continue
        if relation == "missing":
            label = "{0} [missing required]".format(name)
            if extra is not None:
                label = "{0} [missing optional, extra={1}]".format(name, extra)
            lines.append(prefix + connector + _paint(label, "31", use_color))
            continue
        if package is None:
            continue
        label = "{0}=={1}".format(package.name, package.version)
        if relation == "root" and root is not None:
            label += " [selected root]"
        elif relation == "root" and len(component) > 1:
            label += " [root cycle component: {0}]".format(", ".join(component))
        elif relation == "optional":
            label += " [optional, extra={0}]".format(extra or "unknown")
            lines.append(prefix + connector + _paint(label, "33", use_color))
            continue
        elif name in ancestors:
            label += " [cycle {0} {1}]".format(cycle_arrow, package.name)
            lines.append(prefix + connector + _paint(label, "35", use_color))
            continue
        elif name in expanded:
            label += " [shared; already expanded]"
            lines.append(prefix + connector + _paint(label, "2", use_color))
            continue
        if relation == "root":
            label = _paint(label, "1;36", use_color)
        lines.append(prefix + connector + label)
        expanded.add(name)
        next_prefix = prefix + (
            continuation_last if is_last else continuation_more
        )
        children: List[Tuple[str, str, Optional[str]]] = []
        children.extend(
            ("active", target, None) for target in active_by_source.get(name, [])
        )
        optional_children = optional_by_source.get(name, [])
        missing_children = missing_by_source.get(name, [])
        if include_optional:
            children.extend(
                ("optional", target, child_extra)
                for target, child_extra in optional_children
            )
            children.extend(
                ("missing", target, child_extra)
                for target, child_extra in missing_children
            )
        else:
            extra_counts: Dict[str, int] = {}
            for _, child_extra in optional_children:
                extra_name = child_extra or "unknown"
                extra_counts[extra_name] = extra_counts.get(extra_name, 0) + 1
            for _, child_extra in missing_children:
                if child_extra is not None:
                    extra_counts[child_extra] = extra_counts.get(child_extra, 0) + 1
            if extra_counts:
                details = ", ".join(
                    "{0} ({1} optional requirements)".format(extra, extra_counts[extra])
                    for extra in sorted(extra_counts)
                )
                children.append(
                    ("optional-summary", "Optional extras: " + details, None)
                )
            children.extend(
                ("missing", target, None)
                for target, child_extra in missing_children
                if child_extra is None
            )
        for child_index in range(len(children) - 1, -1, -1):
            child_kind, child_name, child_extra = children[child_index]
            stack.append(
                (
                    child_name,
                    next_prefix,
                    child_index == len(children) - 1,
                    ancestors.union((name,)),
                    child_kind,
                    child_extra,
                    (child_name,),
                )
            )
    return "\n".join(lines)


def _dot_quote(value: str) -> str:
    escaped = (
        value.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
    )
    return '"{0}"'.format(escaped)


def render_graphviz(
    graph: DependencyGraph,
    root: Optional[str] = None,
) -> str:
    data = dependency_graph_data(graph, root)
    node_records = data["nodes"]
    active_edges = data["active_edges"]
    optional_edges = data["optional_edges"]
    missing_records = data["missing_dependencies"]
    if not isinstance(node_records, list):
        raise TypeError("Graph node records must be a list")
    if not isinstance(active_edges, list):
        raise TypeError("Graph active edges must be a list")
    if not isinstance(optional_edges, list):
        raise TypeError("Graph optional edges must be a list")
    if not isinstance(missing_records, list):
        raise TypeError("Graph missing dependency records must be a list")

    root_names = (
        {root}
        if root is not None
        else {
            name
            for component in graph.root_components
            for name in component
        }
    )
    lines = [
        "digraph whypip {",
        '  graph [rankdir="LR"];',
        '  node [shape="box"];',
    ]
    for record in node_records:
        if not isinstance(record, dict):
            continue
        canonical_name = str(record["canonical_name"])
        label = "{0}=={1}".format(record["name"], record["version"])
        attributes = ["label={0}".format(_dot_quote(label))]
        if canonical_name in root_names:
            attributes.append('shape="doubleoctagon"')
        lines.append(
            "  {0} [{1}];".format(
                _dot_quote(canonical_name), ", ".join(attributes)
            )
        )

    missing_names = sorted(
        {str(record["target"]) for record in missing_records if isinstance(record, dict)}
    )
    for name in missing_names:
        lines.append(
            "  {0} [label={1}, color=\"red\", style=\"dashed\"];".format(
                _dot_quote(name),
                _dot_quote("{0} (missing)".format(name)),
            )
        )

    for edge in active_edges:
        if isinstance(edge, dict):
            lines.append(
                "  {0} -> {1};".format(
                    _dot_quote(str(edge["source"])),
                    _dot_quote(str(edge["target"])),
                )
            )
    for edge in optional_edges:
        if isinstance(edge, dict):
            label = "optional extra={0}".format(edge["extra"] or "unknown")
            lines.append(
                "  {0} -> {1} [style=\"dashed\", color=\"orange\", label={2}];".format(
                    _dot_quote(str(edge["source"])),
                    _dot_quote(str(edge["target"])),
                    _dot_quote(label),
                )
            )
    for item in missing_records:
        if not isinstance(item, dict):
            continue
        label = "missing"
        if item["extra"] is not None:
            label = "missing optional extra={0}".format(item["extra"])
        lines.append(
            "  {0} -> {1} [style=\"dashed\", color=\"red\", label={2}];".format(
                _dot_quote(str(item["source"])),
                _dot_quote(str(item["target"])),
                _dot_quote(label),
            )
        )
    lines.append("}")
    return "\n".join(lines) + "\n"

def render_json(data: Mapping[str, object]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"


def render_summary(graph: DependencyGraph) -> str:
    roots = [_package_record(graph, name) for name in graph.root_packages]
    lines = [
        "whypip environment summary",
        "Python: {0}".format(platform.python_version()),
        "Interpreter: {0}".format(sys.executable),
        "Environment: {0}".format(sys.prefix),
        "Installed distributions: {0}".format(len(graph.distributions)),
        "Root packages ({0}):".format(len(roots)),
    ]
    if roots:
        for record in roots:
            lines.append("  {0}=={1}".format(record["name"], record["version"]))
    else:
        lines.append("  (none)")
    return "\n".join(lines)


def _render_path(
    graph: DependencyGraph,
    path: ExplanationPath,
    path_number: int,
) -> List[str]:
    lines = ["  Path {0}:".format(path_number)]
    extra_edges = {
        (source, target): extra for source, target, extra in path.extra_edges
    }
    for index, canonical_name in enumerate(path.packages):
        package = graph.distributions[canonical_name]
        prefix = "    " if index == 0 else "    " + "  " * (index - 1) + "└── "
        label = "{0}=={1}".format(package.name, package.version)
        if index > 0:
            source = path.packages[index - 1]
            extra = extra_edges.get((source, canonical_name))
            if extra is not None:
                label += " [conditional: extra == {0!r}]".format(extra)
        lines.append(prefix + label)
    return lines


def render_explanation(
    graph: DependencyGraph,
    target: str,
    active_paths: Sequence[ExplanationPath],
    optional_paths: Sequence[ExplanationPath],
    truncated: bool,
) -> str:
    package = graph.distributions.get(target)
    if package is None:
        return "Package {0!r} is not installed in this environment.".format(target)
    lines = [
        "Why is {0}=={1} installed?".format(package.name, package.version),
    ]
    if active_paths:
        lines.append("Unconditional dependency path(s): {0}".format(len(active_paths)))
        for index, path in enumerate(active_paths, 1):
            lines.extend(_render_path(graph, path, index))
    elif optional_paths:
        lines.append("No unconditional dependency path was found.")
    else:
        lines.append("No dependency path from an environment root was found.")
    optional_count = sum(
        1 for edge in graph.optional_edges if edge.target == target
    )
    if optional_count:
        standalone_root = (
            len(active_paths) == 1 and active_paths[0].packages == (target,)
        )
        if standalone_root:
            lines.append(
                "Environment root: no unconditional installed distribution requires this package."
            )
            lines.append(
                "Also referenced by {0} optional extra declaration(s); selection at install time is unknown.".format(
                    optional_count
                )
            )
        else:
            lines.append(
                "Direct optional reference(s) through declared extras: {0}".format(
                    len(optional_paths)
                )
            )
            offset = len(active_paths)
            for index, path in enumerate(optional_paths, 1):
                lines.extend(_render_path(graph, path, offset + index))
            lines.append(
                "These are conditional metadata references, not proof that an extra was selected at install time."
            )
    if truncated:
        lines.append("Path output truncated at the configured --max-paths limit.")
    return "\n".join(lines)
