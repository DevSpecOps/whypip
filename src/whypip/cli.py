from __future__ import annotations

import argparse
import sys
from typing import Optional, Sequence

from whypip import __version__
from whypip.doctor import DoctorReport, doctor_data, render_doctor, run_doctor
from whypip.graph import build_graph, canonicalize_name
from whypip.render import (
    explanation_data,
    render_explanation,
    render_json,
    render_summary,
    summary_data,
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
        epilog="Run `whypip doctor --help` for environment health diagnostics.",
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


def main(argv: Optional[Sequence[str]] = None) -> int:
    values = list(sys.argv[1:] if argv is None else argv)
    if values and values[0] == "doctor":
        return _doctor_main(values[1:])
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


if __name__ == "__main__":
    raise SystemExit(main())
