from __future__ import annotations

import argparse
import sys
from typing import Optional, Sequence

from whypip import __version__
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
        description="Explain why a Python distribution is installed.",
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


def main(argv: Optional[Sequence[str]] = None) -> int:
    parser = create_parser()
    arguments = parser.parse_args(argv)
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
