from __future__ import annotations

import json
import platform
import sys
from typing import Dict, List, Mapping, Sequence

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
