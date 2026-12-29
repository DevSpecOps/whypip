from __future__ import annotations

import argparse
import importlib.metadata
import math
import sys
from pathlib import Path
from typing import Optional, Sequence, cast

from whypip import __version__, ast_sync
from whypip.doctor import DoctorReport, doctor_data, render_doctor, run_doctor
from whypip.graph import build_graph, canonicalize_name
from whypip.render import (
    explanation_data,
    render_explanation,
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
        epilog="Use doctor, slim, imports or sync --check for project diagnostics.",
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
        default=256,
        help="maximum dependency paths to render (default: 256)",
    )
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
    parser.add_argument(
        "--strict",
        action="store_true",
        help="return 1 when warnings are present as well as errors",
    )
    return parser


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
        report = run_doctor()
    except Exception as error:
        print("whypip: doctor inspection failed: {0}".format(error), file=sys.stderr)
        return 2

    if target is not None:
        matched = any(
            item.canonical_name == target for item in report.orphan_assessments
        )
        if not matched:
            if arguments.json:
                payload = doctor_data(report)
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
        if target is not None:
            payload["target"] = target
            payload["found"] = True
        sys.stdout.write(render_json(payload))
    else:
        print(render_doctor(report))

    if report.error_count or (arguments.strict and report.warning_count):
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

    try:
        report = run_slim()
    except Exception as error:
        print("whypip: slim inspection failed: {0}".format(error), file=sys.stderr)
        return 2

    selected = None
    if target is not None:
        selected = next(
            (item for item in report.packages if item.canonical_name == target),
            None,
        )
        if selected is None:
            if arguments.json:
                payload = slim_data(report)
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
            for item in importlib.metadata.distributions():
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
    if arguments.max_mb is not None:
        actual_mb = report.total_unique_bytes / 1_000_000
        exceeded = actual_mb > arguments.max_mb
        complete = not report.warnings
        budget_failed = exceeded or not complete
        payload["budget"] = {
            "max_mb": arguments.max_mb,
            "actual_mb": actual_mb,
            "exceeded": exceeded,
            "accounting_complete": complete,
            "passed": not budget_failed,
        }

    if arguments.json:
        sys.stdout.write(render_json(payload))
    else:
        print(render_slim(report))
        if arguments.max_mb is not None:
            actual_mb = report.total_unique_bytes / 1_000_000
            if budget_failed:
                if actual_mb > arguments.max_mb:
                    print("Budget FAIL: {0:.3f} MB exceeds {1:.3f} MB.".format(
                        actual_mb, arguments.max_mb
                    ))
                else:
                    print("Budget FAIL: accounting is incomplete; observed {0:.3f} MB against {1:.3f} MB limit.".format(
                        actual_mb, arguments.max_mb
                    ))
            else:
                print("Budget PASS: {0:.3f} MB <= {1:.3f} MB.".format(
                    actual_mb, arguments.max_mb
                ))

    if budget_failed:
        return 1
    if report.profile is not None and report.profile.status != "ok":
        return 1
    return 0


def main(argv: Optional[Sequence[str]] = None) -> int:
    values = list(sys.argv[1:] if argv is None else argv)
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
    target: Optional[str] = None
    if arguments.package is not None:
        try:
            target = canonicalize_name(arguments.package)
        except ValueError as error:
            parser.error(str(error))
    try:
        graph = build_graph()
    except Exception as error:
        print("whypip: inspection failed: {0}".format(error), file=sys.stderr)
        return 2
    if target is None:
        if arguments.json:
            sys.stdout.write(render_json(summary_data(graph)))
        else:
            print(render_summary(graph))
        return 0
    active, optional, truncated = graph.find_paths(target, arguments.max_paths)
    data = explanation_data(graph, target, active, optional, truncated)
    if arguments.json:
        sys.stdout.write(render_json(data))
    else:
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
