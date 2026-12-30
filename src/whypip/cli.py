from __future__ import annotations

import argparse
import importlib.metadata
import math
import sys
from pathlib import Path
from typing import Any, Optional, Sequence, Tuple, cast

from whypip import __version__, ast_sync
from whypip.comparison import (
    compare_venvs,
    comparison_data,
    render_comparison,
)
from whypip.doctor import DoctorReport, doctor_data, render_doctor, run_doctor
from whypip.environment import (
    EnvironmentTarget,
    distributions_for_environment,
    environment_data,
    resolve_venv,
)
from whypip.graph import build_graph, canonicalize_name
from whypip.graph_diff import (
    diff_venv_graphs,
    graph_diff_data,
    render_graph_diff,
)
from whypip.policy import Policy, load_policy
from whypip.policy_check import (
    check_policy,
    policy_report_data,
    render_policy_report,
)
from whypip.render import (
    dependency_graph_data,
    explanation_data,
    render_dependency_tree,
    render_explanation,
    render_graphviz,
    render_json,
    render_summary,
    summary_data,
)
from whypip.slim import (
    SlimDistribution,
    SlimReport,
    profile_imports,
    render_slim,
    run_slim,
    slim_data,
)


def _positive_integer(value: str) -> int:
    try:
        parsed = int(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be an integer") from error
    if parsed < 1:
        raise argparse.ArgumentTypeError("must be greater than zero")
    return parsed


def create_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whypip",
        description="Inspect Python distributions and explain dependency relationships.",
        epilog="Use graph, graph-diff, policy check, doctor, slim, imports or sync --check for project diagnostics.",
    )
    parser.add_argument(
        "package",
        nargs="?",
        help="installed distribution to explain; omit for an environment summary",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit deterministic machine-readable JSON",
    )
    parser.add_argument(
        "--max-paths",
        type=_positive_integer,
        default=None,
        help="maximum dependency paths to render (default: policy or 256)",
    )
    parser.add_argument("--venv", type=Path, help="inspect a foreign virtual environment without activation")
    parser.add_argument("--config", type=Path, help="read [tool.whypip] policy from this pyproject.toml")
    parser.add_argument(
        "--version",
        action="version",
        version="whypip {0}".format(__version__),
    )
    return parser


def _nonnegative_finite_float(value: str) -> float:
    try:
        parsed = float(value)
    except ValueError as error:
        raise argparse.ArgumentTypeError("must be a number") from error
    if not math.isfinite(parsed) or parsed < 0:
        raise argparse.ArgumentTypeError("must be a finite non-negative number")
    return parsed


def create_slim_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whypip slim",
        description="Estimate installed-file footprints and conservative transitive reclaimable size.",
    )
    parser.add_argument(
        "package",
        nargs="?",
        help="limit the report to one installed distribution",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit deterministic machine-readable JSON",
    )
    parser.add_argument(
        "--max-mb",
        type=_nonnegative_finite_float,
        help="fail when the unique RECORD footprint exceeds this decimal MB budget",
    )
    parser.add_argument("--venv", type=Path, help="inspect a foreign virtual environment without activation")
    parser.add_argument("--config", type=Path, help="read [tool.whypip] policy from this pyproject.toml")
    parser.add_argument(
        "--profile-imports",
        action="store_true",
        help="opt in to executing the target package in an isolated import-time profiler",
    )
    return parser


def create_doctor_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whypip doctor",
        description="Check installed metadata, dependencies and RECORD integrity.",
    )
    parser.add_argument(
        "package",
        nargs="?",
        help="limit the report to one installed distribution",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit deterministic machine-readable JSON",
    )
    strict_group = parser.add_mutually_exclusive_group()
    strict_group.add_argument(
        "--strict",
        dest="strict",
        action="store_true",
        help="return 1 when warnings are present as well as errors",
    )
    strict_group.add_argument(
        "--no-strict",
        dest="strict",
        action="store_false",
        help="do not fail on warnings, overriding policy configuration",
    )
    parser.set_defaults(strict=None)
    parser.add_argument("--venv", type=Path, help="inspect a foreign virtual environment without activation")
    parser.add_argument("--config", type=Path, help="read [tool.whypip] policy from this pyproject.toml")
    return parser



def _load_inspection_context(
    venv_path: Optional[Path],
    config_path: Optional[Path],
) -> Tuple[Policy, Optional[EnvironmentTarget], Optional[Tuple[Any, ...]]]:
    policy = load_policy(config_file=config_path)
    if venv_path is None:
        return policy, None, None
    target = resolve_venv(venv_path)
    distributions = distributions_for_environment(target)
    return policy, target, distributions


def _environment_banner(target: EnvironmentTarget) -> str:
    lines = [
        "Target venv: {0}".format(target.root),
        "Python: {0} ({1})".format(target.python_full_version, target.implementation),
        "Inspection mode: metadata-only; environment was not activated and target packages were not imported.",
    ]
    lines.extend("Warning: {0}".format(item) for item in target.warnings)
    lines.extend("Marker warning: {0}".format(item) for item in target.marker_warnings)
    return "\n".join(lines)



def create_policy_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whypip policy",
        description="Validate installed distributions against dependency policy rules.",
    )
    subparsers = parser.add_subparsers(dest="policy_command", required=True)
    check_parser = subparsers.add_parser(
        "check",
        help="check required, forbidden and allowlist distribution rules",
        description="Check [tool.whypip] required_distributions, forbidden_distributions and allowed_distributions.",
    )
    check_parser.add_argument(
        "--venv",
        type=Path,
        help="inspect a foreign virtual environment without activating it",
    )
    check_parser.add_argument(
        "--config",
        type=Path,
        help="read [tool.whypip] policy from this pyproject.toml",
    )
    check_parser.add_argument(
        "--json",
        action="store_true",
        help="emit deterministic whypip.policy.v1 JSON",
    )
    return parser


def _policy_main(argv: Sequence[str]) -> int:
    parser = create_policy_parser()
    arguments = parser.parse_args(argv)
    try:
        policy, environment_target, distributions = _load_inspection_context(
            arguments.venv, arguments.config
        )
        if environment_target is None:
            graph = build_graph()
        else:
            graph = build_graph(
                distributions=distributions,
                environment=environment_target.marker_environment,
            )
        report = check_policy(
            policy,
            graph,
            environment=(
                environment_target.marker_environment
                if environment_target is not None
                else None
            ),
            environment_target=environment_target,
        )
    except Exception as error:
        print("whypip: policy inspection failed: {0}".format(error), file=sys.stderr)
        return 2

    if arguments.json:
        sys.stdout.write(render_json(policy_report_data(report)))
    else:
        if environment_target is not None:
            print(_environment_banner(environment_target))
        print(render_policy_report(report))
    return 0 if report.passed else 1


def create_graph_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whypip graph",
        description="Render the installed dependency graph as a terminal tree, JSON or Graphviz DOT.",
    )
    parser.add_argument(
        "--root",
        help="render the active dependency closure of one installed distribution",
    )
    parser.add_argument(
        "--venv",
        type=Path,
        help="inspect a foreign virtual environment without activating it",
    )
    parser.add_argument(
        "--format",
        choices=("tree", "dot", "json"),
        default="tree",
        help="output format (default: tree)",
    )
    color_group = parser.add_mutually_exclusive_group()
    color_group.add_argument(
        "--color",
        dest="color",
        action="store_true",
        help="force ANSI color in tree output",
    )
    color_group.add_argument(
        "--no-color",
        dest="color",
        action="store_false",
        help="disable ANSI color in tree output",
    )
    parser.set_defaults(color=None)
    parser.add_argument(
        "--ascii",
        action="store_true",
        help="use ASCII tree connectors instead of Unicode characters",
    )
    parser.add_argument(
        "--include-optional",
        action="store_true",
        help="expand optional extra-conditioned requirements in terminal tree output",
    )
    return parser


def _graph_main(argv: Sequence[str]) -> int:
    parser = create_graph_parser()
    arguments = parser.parse_args(argv)
    root: Optional[str] = None
    if arguments.root is not None:
        try:
            root = canonicalize_name(arguments.root)
        except ValueError as error:
            parser.error(str(error))

    try:
        _, environment_target, distributions = _load_inspection_context(
            arguments.venv, None
        )
        if environment_target is None:
            graph = build_graph()
        else:
            graph = build_graph(
                distributions=distributions,
                environment=environment_target.marker_environment,
            )
    except Exception as error:
        print("whypip: graph inspection failed: {0}".format(error), file=sys.stderr)
        return 2

    found = root is None or root in graph.distributions
    if arguments.format == "json":
        payload = dependency_graph_data(graph, root)
        payload["found"] = found
        if environment_target is not None:
            payload["environment"] = environment_data(environment_target)
        sys.stdout.write(render_json(payload))
        return 0 if found else 1

    if not found:
        print(
            "Package {0!r} is not installed in this environment.".format(root)
        )
        return 1

    if arguments.format == "dot":
        sys.stdout.write(render_graphviz(graph, root))
        return 0

    if environment_target is not None:
        print(_environment_banner(environment_target))
    print(
        render_dependency_tree(
            graph,
            root=root,
            color=arguments.color,
            ascii_only=arguments.ascii,
            include_optional=arguments.include_optional,
        )
    )
    return 0


def create_compare_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whypip compare",
        description="Compare two foreign virtual environments using metadata only.",
    )
    parser.add_argument("left", type=Path, help="left/baseline virtual environment")
    parser.add_argument("right", type=Path, help="right/target virtual environment")
    parser.add_argument("--json", action="store_true", help="emit versioned machine-readable JSON")
    parser.add_argument(
        "--fail-on-diff",
        action="store_true",
        help="return 1 when distributions differ or the comparison is incomplete",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="return 1 when metadata or marker warnings are present",
    )
    return parser



def create_graph_diff_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whypip graph-diff",
        description="Compare dependency graph structure across two foreign virtual environments.",
    )
    parser.add_argument("left", type=Path, help="left/baseline virtual environment")
    parser.add_argument("right", type=Path, help="right/target virtual environment")
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit deterministic whypip.graph-diff.v1 JSON",
    )
    parser.add_argument(
        "--fail-on-diff",
        action="store_true",
        help="return 1 when graph structure differs or metadata coverage is incomplete",
    )
    parser.add_argument(
        "--strict",
        action="store_true",
        help="return 1 when metadata or marker warnings are present",
    )
    return parser


def _graph_diff_main(argv: Sequence[str]) -> int:
    parser = create_graph_diff_parser()
    arguments = parser.parse_args(argv)
    try:
        report = diff_venv_graphs(arguments.left, arguments.right)
    except Exception as error:
        print("whypip: dependency graph comparison failed: {0}".format(error), file=sys.stderr)
        return 2

    if arguments.json:
        sys.stdout.write(render_json(graph_diff_data(report)))
    else:
        print(render_graph_diff(report))

    if arguments.fail_on_diff and (report.has_differences or not report.complete):
        return 1
    if arguments.strict and (report.warnings or report.marker_warnings):
        return 1
    return 0


def _compare_main(argv: Sequence[str]) -> int:
    parser = create_compare_parser()
    arguments = parser.parse_args(argv)
    try:
        report = compare_venvs(arguments.left, arguments.right)
    except Exception as error:
        print("whypip: environment comparison failed: {0}".format(error), file=sys.stderr)
        return 2

    if arguments.json:
        sys.stdout.write(render_json(comparison_data(report)))
    else:
        print(render_comparison(report))

    if arguments.fail_on_diff and (report.has_differences or not report.complete):
        return 1
    if arguments.strict and (report.warnings or report.marker_warnings):
        return 1
    return 0


def _doctor_main(argv: Sequence[str]) -> int:
    parser = create_doctor_parser()
    arguments = parser.parse_args(argv)
    target: Optional[str] = None
    if arguments.package is not None:
        try:
            target = canonicalize_name(arguments.package)
        except ValueError as error:
            parser.error(str(error))

    try:
        policy, environment_target, distributions = _load_inspection_context(
            arguments.venv, arguments.config
        )
        if environment_target is None:
            report = run_doctor()
        else:
            report = run_doctor(
                distributions=distributions,
                environment=environment_target.marker_environment,
            )
    except Exception as error:
        print("whypip: doctor inspection failed: {0}".format(error), file=sys.stderr)
        return 2
    strict = policy.doctor_strict if arguments.strict is None else arguments.strict

    if target is not None:
        matched = any(
            item.canonical_name == target for item in report.orphan_assessments
        )
        if not matched:
            if arguments.json:
                payload = doctor_data(report)
                if environment_target is not None:
                    payload["environment"] = environment_data(environment_target)
                payload["target"] = target
                payload["found"] = False
                sys.stdout.write(render_json(payload))
            else:
                print("{0} is not installed.".format(target))
            return 1
        report = DoctorReport(
            distribution_count=report.distribution_count,
            findings=tuple(
                item
                for item in report.findings
                if item.distribution is not None
                and _canonical_or_none(item.distribution) == target
            ),
            orphan_assessments=tuple(
                item for item in report.orphan_assessments if item.canonical_name == target
            ),
        )

    if arguments.json:
        payload = doctor_data(report)
        if environment_target is not None:
            payload["environment"] = environment_data(environment_target)
        if target is not None:
            payload["target"] = target
            payload["found"] = True
        sys.stdout.write(render_json(payload))
    else:
        if environment_target is not None:
            print(_environment_banner(environment_target))
        print(render_doctor(report))

    environment_warning = bool(
        environment_target and (environment_target.warnings or environment_target.marker_warnings)
    )
    if report.error_count or (strict and (report.warning_count or environment_warning)):
        return 1
    return 0


def _canonical_or_none(value: str) -> Optional[str]:
    try:
        return canonicalize_name(value)
    except ValueError:
        return None


def _slim_main(argv: Sequence[str]) -> int:
    parser = create_slim_parser()
    arguments = parser.parse_args(argv)
    target: Optional[str] = None
    if arguments.package is not None:
        try:
            target = canonicalize_name(arguments.package)
        except ValueError as error:
            parser.error(str(error))
    if arguments.profile_imports and target is None:
        parser.error("--profile-imports requires a package argument")
    if arguments.profile_imports and arguments.venv is not None:
        parser.error("--profile-imports is not supported for a foreign venv")

    try:
        policy, environment_target, distributions = _load_inspection_context(
            arguments.venv, arguments.config
        )
        if environment_target is None:
            report = run_slim()
        else:
            report = run_slim(
                distributions=distributions,
                environment=environment_target.marker_environment,
            )
    except Exception as error:
        print("whypip: slim inspection failed: {0}".format(error), file=sys.stderr)
        return 2

    max_mb = policy.slim_max_mb if arguments.max_mb is None else arguments.max_mb
    if environment_target is not None and environment_target.warnings:
        report = SlimReport(
            distribution_count=report.distribution_count,
            total_unique_bytes=report.total_unique_bytes,
            total_claimed_bytes=report.total_claimed_bytes,
            exclusive_bytes=report.exclusive_bytes,
            shared_bytes=report.shared_bytes,
            estimated_reclaimable_bytes=report.estimated_reclaimable_bytes,
            packages=report.packages,
            warnings=tuple(sorted(set(report.warnings).union(environment_target.warnings))),
            profile=report.profile,
        )

    selected = None
    if target is not None:
        selected = next(
            (item for item in report.packages if item.canonical_name == target),
            None,
        )
        if selected is None:
            if arguments.json:
                payload = slim_data(report)
                if environment_target is not None:
                    payload["environment"] = environment_data(environment_target)
                payload["target"] = target
                payload["found"] = False
                sys.stdout.write(render_json(payload))
            else:
                print("{0} is not installed.".format(target))
            return 1
        report = SlimReport(
            distribution_count=report.distribution_count,
            total_unique_bytes=report.total_unique_bytes,
            total_claimed_bytes=report.total_claimed_bytes,
            exclusive_bytes=report.exclusive_bytes,
            shared_bytes=report.shared_bytes,
            estimated_reclaimable_bytes=selected.transitive_reclaimable_bytes,
            packages=(selected,),
            warnings=report.warnings,
            profile=None,
        )

    if arguments.profile_imports and selected is not None:
        distribution = None
        try:
            for item in (
                distributions
                if distributions is not None
                else importlib.metadata.distributions()
            ):
                name = item.metadata["Name"]
                if name and canonicalize_name(name) == target:
                    distribution = item
                    break
        except Exception as error:
            print("whypip: cannot locate profile target: {0}".format(error), file=sys.stderr)
            return 2
        if distribution is None:
            print("whypip: profile target disappeared during inspection.", file=sys.stderr)
            return 2
        profile = profile_imports(cast(SlimDistribution, distribution))
        report = SlimReport(
            distribution_count=report.distribution_count,
            total_unique_bytes=report.total_unique_bytes,
            total_claimed_bytes=report.total_claimed_bytes,
            exclusive_bytes=report.exclusive_bytes,
            shared_bytes=report.shared_bytes,
            estimated_reclaimable_bytes=report.estimated_reclaimable_bytes,
            packages=report.packages,
            warnings=report.warnings,
            profile=profile,
        )

    payload = slim_data(report)
    if target is not None:
        payload["target"] = target
        payload["found"] = True
    budget_failed = False
    if max_mb is not None:
        actual_mb = report.total_unique_bytes / 1_000_000
        exceeded = actual_mb > max_mb
        complete = not report.warnings
        budget_failed = exceeded or not complete
        payload["budget"] = {
            "max_mb": max_mb,
            "actual_mb": actual_mb,
            "exceeded": exceeded,
            "accounting_complete": complete,
            "passed": not budget_failed,
        }

    if environment_target is not None:
        payload["environment"] = environment_data(environment_target)

    if arguments.json:
        sys.stdout.write(render_json(payload))
    else:
        if environment_target is not None:
            print(_environment_banner(environment_target))
        print(render_slim(report))
        if max_mb is not None:
            actual_mb = report.total_unique_bytes / 1_000_000
            if budget_failed:
                if actual_mb > max_mb:
                    print("Budget FAIL: {0:.3f} MB exceeds {1:.3f} MB.".format(
                        actual_mb, max_mb
                    ))
                else:
                    print("Budget FAIL: accounting is incomplete; observed {0:.3f} MB against {1:.3f} MB limit.".format(
                        actual_mb, max_mb
                    ))
            else:
                print("Budget PASS: {0:.3f} MB <= {1:.3f} MB.".format(
                    actual_mb, max_mb
                ))

    if budget_failed:
        return 1
    if report.profile is not None and report.profile.status != "ok":
        return 1
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    values = list(sys.argv[1:] if argv is None else argv)
    if values and values[0] == "policy":
        return _policy_main(values[1:])
    if values and values[0] == "graph":
        return _graph_main(values[1:])
    if values and values[0] == "graph-diff":
        return _graph_diff_main(values[1:])
    if values and values[0] == "compare":
        return _compare_main(values[1:])
    if values and values[0] == "doctor":
        return _doctor_main(values[1:])
    if values and values[0] == "slim":
        return _slim_main(values[1:])
    if values and values[0] == "imports":
        return _imports_main(values[1:])
    if values and values[0] == "sync":
        return _sync_main(values[1:])
    parser = create_parser()
    arguments = parser.parse_args(values)
    try:
        policy, environment_target, distributions = _load_inspection_context(
            arguments.venv, arguments.config
        )
    except Exception as error:
        print("whypip: inspection setup failed: {0}".format(error), file=sys.stderr)
        return 2
    max_paths = policy.max_paths if arguments.max_paths is None else arguments.max_paths
    target: Optional[str] = None
    if arguments.package is not None:
        try:
            target = canonicalize_name(arguments.package)
        except ValueError as error:
            parser.error(str(error))
    try:
        if environment_target is None:
            graph = build_graph()
        else:
            graph = build_graph(
                distributions=distributions,
                environment=environment_target.marker_environment,
            )
    except Exception as error:
        print("whypip: inspection failed: {0}".format(error), file=sys.stderr)
        return 2
    if target is None:
        if arguments.json:
            payload = summary_data(graph)
            if environment_target is not None:
                payload["environment"] = environment_data(environment_target)
            sys.stdout.write(render_json(payload))
        else:
            if environment_target is not None:
                print(_environment_banner(environment_target))
            print(render_summary(graph))
        return 0
    active, optional, truncated = graph.find_paths(target, max_paths)
    data = explanation_data(graph, target, active, optional, truncated)
    if environment_target is not None:
        data["environment"] = environment_data(environment_target)
    if arguments.json:
        sys.stdout.write(render_json(data))
    else:
        if environment_target is not None:
            print(_environment_banner(environment_target))
        print(render_explanation(graph, target, active, optional, truncated))
    return 0 if target in graph.distributions else 1


def create_imports_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whypip imports",
        description="Inventory Python imports using AST without executing project source.",
    )
    parser.add_argument(
        "project_root",
        nargs="?",
        type=Path,
        default=Path("."),
        help="project directory to scan (default: current directory)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit versioned machine-readable JSON",
    )
    return parser


def create_sync_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="whypip sync",
        description="Compare statically discovered imports with project dependency declarations.",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        required=True,
        help="check runtime and development declarations without modifying files",
    )
    parser.add_argument(
        "project_root",
        nargs="?",
        type=Path,
        default=Path("."),
        help="project directory to inspect (default: current directory)",
    )
    parser.add_argument(
        "--json",
        action="store_true",
        help="emit versioned machine-readable JSON",
    )
    return parser


def _imports_main(argv: Sequence[str]) -> int:
    parser = create_imports_parser()
    arguments = parser.parse_args(argv)
    try:
        inventory = ast_sync.scan_project_imports(arguments.project_root)
        inventory = ast_sync.map_import_inventory(inventory, arguments.project_root)
    except Exception as error:
        print("whypip: import inventory failed: {0}".format(error), file=sys.stderr)
        return 2
    if arguments.json:
        sys.stdout.write(render_json(ast_sync.inventory_data(inventory)))
    else:
        print(ast_sync.render_import_inventory(inventory))
    return 1 if inventory.issues else 0


def _sync_main(argv: Sequence[str]) -> int:
    parser = create_sync_parser()
    arguments = parser.parse_args(argv)
    try:
        report = ast_sync.run_sync_check(arguments.project_root)
    except Exception as error:
        print("whypip: dependency sync check failed: {0}".format(error), file=sys.stderr)
        return 2
    if arguments.json:
        sys.stdout.write(render_json(ast_sync.sync_data(report)))
    else:
        print(ast_sync.render_sync_report(report))
    return 0 if report.passed else 1

if __name__ == "__main__":
    raise SystemExit(main())
