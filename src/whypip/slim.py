from __future__ import annotations

import csv
import importlib.metadata
import io
import os
import re
import subprocess  # nosec B404
import sys
from collections import defaultdict, deque
from dataclasses import dataclass
from pathlib import Path
from typing import (
    Any,
    Deque,
    Dict,
    Iterable,
    List,
    Mapping,
    Optional,
    Protocol,
    Sequence,
    Set,
    Tuple,
    cast,
)

from whypip.doctor import DoctorDistribution, assess_root_evidence
from whypip.graph import (
    DistributionLike,
    GraphBuildError,
    build_graph,
    canonicalize_name,
)


class SlimInspectionError(RuntimeError):
    pass


class SlimDistribution(Protocol):
    @property
    def metadata(self) -> Any:
        ...

    @property
    def requires(self) -> Optional[Sequence[str]]:
        ...

    @property
    def version(self) -> str:
        ...

    def read_text(self, filename: str) -> Optional[str]:
        ...

    def locate_file(self, path: str) -> Optional[Any]:
        ...


@dataclass(frozen=True)
class SlimPackage:
    name: str
    canonical_name: str
    version: str
    status: str
    recorded_bytes: int
    exclusive_bytes: int
    shared_bytes: int
    transitive_reclaimable_bytes: int
    reclaimable_distribution_count: int
    blockers: Tuple[str, ...]


@dataclass(frozen=True)
class ImportTimeEvent:
    module: str
    self_us: int
    cumulative_us: int


@dataclass(frozen=True)
class ImportProfile:
    status: str
    modules: Tuple[str, ...]
    events: Tuple[ImportTimeEvent, ...]
    error: Optional[str] = None


@dataclass(frozen=True)
class SlimReport:
    distribution_count: int
    total_unique_bytes: int
    total_claimed_bytes: int
    exclusive_bytes: int
    shared_bytes: int
    estimated_reclaimable_bytes: int
    packages: Tuple[SlimPackage, ...]
    warnings: Tuple[str, ...]
    profile: Optional[ImportProfile] = None


@dataclass
class _FileRecord:
    size: int
    owners: Set[str]


_IMPORT_TIME_PATTERN = re.compile(
    r"^import time:\s+(\d+)\s+\|\s+(\d+)\s+\|\s+(.*?)\s*$"
)


def _file_identity(path: Path, stat_result: os.stat_result) -> str:
    if getattr(stat_result, "st_ino", 0):
        return "inode:{0}:{1}".format(stat_result.st_dev, stat_result.st_ino)
    return "path:{0}".format(os.path.normcase(str(path.resolve())))


def _collect_record_files(
    distributions: Sequence[SlimDistribution],
    names_by_distribution: Mapping[int, str],
) -> Tuple[Dict[str, _FileRecord], Tuple[str, ...]]:
    files: Dict[str, _FileRecord] = {}
    warnings: Set[str] = set()

    for distribution in distributions:
        canonical = names_by_distribution[id(distribution)]
        try:
            record_text = distribution.read_text("RECORD")
        except (OSError, UnicodeError, ValueError):
            record_text = None
        if record_text is None:
            warnings.add(
                "{0}: RECORD is unavailable; its installed-file footprint is incomplete.".format(
                    canonical
                )
            )
            continue

        try:
            rows = csv.reader(io.StringIO(record_text, newline=""), strict=True)
            seen_for_distribution: Set[str] = set()
            row_count = 0
            for line_number, row in enumerate(rows, 1):
                row_count += 1
                if len(row) != 3 or not row[0]:
                    warnings.add(
                        "{0}: malformed RECORD row {1} was skipped.".format(
                            canonical, line_number
                        )
                    )
                    continue
                relative_path = row[0]
                if relative_path in seen_for_distribution:
                    warnings.add(
                        "{0}: duplicate RECORD path was counted once.".format(canonical)
                    )
                    continue
                seen_for_distribution.add(relative_path)
                try:
                    located = distribution.locate_file(relative_path)
                    if located is None:
                        warnings.add(
                            "{0}: a RECORD path escapes the selected inspection root and was excluded.".format(
                                canonical
                            )
                        )
                        continue
                    path = Path(str(located))
                    if not path.is_file():
                        if Path(relative_path).suffix.lower() not in {".pyc", ".pyo"} and "__pycache__" not in Path(relative_path).parts:
                            warnings.add(
                                "{0}: a file listed in RECORD is missing.".format(canonical)
                            )
                        continue
                    stat_result = path.stat()
                    identity = _file_identity(path, stat_result)
                except (OSError, RuntimeError, TypeError, ValueError):
                    warnings.add(
                        "{0}: an unreadable RECORD file was omitted from the estimate.".format(
                            canonical
                        )
                    )
                    continue

                existing = files.get(identity)
                if existing is None:
                    files[identity] = _FileRecord(
                        size=stat_result.st_size,
                        owners={canonical},
                    )
                else:
                    existing.owners.add(canonical)
                    if existing.size != stat_result.st_size:
                        warnings.add(
                            "Shared file identity reported inconsistent sizes; the first size was used."
                        )
            if row_count == 0:
                warnings.add("{0}: RECORD contains no file entries.".format(canonical))
        except (csv.Error, UnicodeError, ValueError) as error:
            warnings.add(
                "{0}: RECORD could not be fully parsed ({1}).".format(canonical, error)
            )

    return files, tuple(sorted(warnings))


def _reachable(start: str, adjacency: Mapping[str, Sequence[str]]) -> Set[str]:
    reached = {start}
    pending: Deque[str] = deque((start,))
    while pending:
        current = pending.popleft()
        for neighbour in adjacency.get(current, ()):
            if neighbour not in reached:
                reached.add(neighbour)
                pending.append(neighbour)
    return reached


def _root_blockers(
    target: str,
    root_reachability: Mapping[Tuple[str, ...], Set[str]],
) -> Tuple[str, ...]:
    blocked_by: Set[str] = set()
    for component, reached in root_reachability.items():
        if target in reached and target not in component:
            blocked_by.update(component)
    return tuple(sorted(blocked_by))


def run_slim(
    distributions: Optional[Iterable[SlimDistribution]] = None,
    environment: Optional[Mapping[str, str]] = None,
) -> SlimReport:
    try:
        source = list(
            cast(
                Iterable[SlimDistribution],
                importlib.metadata.distributions() if distributions is None else distributions,
            )
        )
    except (OSError, ValueError) as error:
        raise SlimInspectionError("Cannot enumerate installed distributions: {0}".format(error)) from error

    try:
        graph = build_graph(cast(Iterable[DistributionLike], source), environment)
    except (GraphBuildError, OSError, ValueError) as error:
        raise SlimInspectionError("Cannot build the installed dependency graph: {0}".format(error)) from error

    root_evidence = assess_root_evidence(
        cast(Iterable[DoctorDistribution], source), environment
    )
    evidence = {item.canonical_name: item.status for item in root_evidence}
    names_by_distribution: Dict[int, str] = {}
    for distribution in source:
        raw_name = distribution.metadata.get("Name")
        canonical = canonicalize_name(raw_name)
        names_by_distribution[id(distribution)] = canonical

    file_records, warnings = _collect_record_files(source, names_by_distribution)
    package_recorded: Dict[str, int] = defaultdict(int)
    package_exclusive: Dict[str, int] = defaultdict(int)
    package_shared: Dict[str, int] = defaultdict(int)
    unique_bytes = 0
    shared_unique_bytes = 0
    exclusive_unique_bytes = 0
    for file_record in file_records.values():
        unique_bytes += file_record.size
        if len(file_record.owners) == 1:
            exclusive_unique_bytes += file_record.size
        else:
            shared_unique_bytes += file_record.size
        for owner in file_record.owners:
            package_recorded[owner] += file_record.size
            if len(file_record.owners) == 1:
                package_exclusive[owner] += file_record.size
            else:
                package_shared[owner] += file_record.size

    adjacency: Dict[str, List[str]] = {name: [] for name in graph.distributions}
    for edge in graph.active_edges:
        adjacency[edge.source].append(edge.target)
    for values in adjacency.values():
        values.sort()

    root_reachability: Dict[Tuple[str, ...], Set[str]] = {
        component: set().union(*(_reachable(name, adjacency) for name in component))
        for component in graph.root_components
    }
    component_for = {
        name: component
        for component in graph.root_components
        for name in component
    }

    package_reclaimable: Dict[str, int] = defaultdict(int)
    package_reclaimable_count: Dict[str, int] = defaultdict(int)
    package_blockers: Dict[str, Tuple[str, ...]] = {}
    package_status: Dict[str, str] = {}

    for canonical in graph.distributions:
        status = evidence.get(canonical, "unknown")
        component = component_for.get(canonical)
        blockers = _root_blockers(canonical, root_reachability)
        package_blockers[canonical] = blockers
        if component is None:
            package_status[canonical] = status
            continue
        if len(component) > 1:
            package_status[canonical] = "cycle"
            continue
        if status != "requested":
            package_status[canonical] = "unknown"
            continue

        candidate_distributions = _reachable(canonical, adjacency)
        for other_component, reached in root_reachability.items():
            if other_component != component:
                candidate_distributions.difference_update(reached)
        package_status[canonical] = "requested"
        package_reclaimable_count[canonical] = len(candidate_distributions)
        for file_record in file_records.values():
            if file_record.owners.issubset(candidate_distributions):
                package_reclaimable[canonical] += file_record.size

    package_items = tuple(
        SlimPackage(
            name=info.name,
            canonical_name=canonical,
            version=info.version,
            status=package_status.get(canonical, "unknown"),
            recorded_bytes=package_recorded.get(canonical, 0),
            exclusive_bytes=package_exclusive.get(canonical, 0),
            shared_bytes=package_shared.get(canonical, 0),
            transitive_reclaimable_bytes=package_reclaimable.get(canonical, 0),
            reclaimable_distribution_count=package_reclaimable_count.get(canonical, 0),
            blockers=package_blockers.get(canonical, ()),
        )
        for canonical, info in sorted(graph.distributions.items())
    )

    return SlimReport(
        distribution_count=len(graph.distributions),
        total_unique_bytes=unique_bytes,
        total_claimed_bytes=sum(package_recorded.values()),
        exclusive_bytes=exclusive_unique_bytes,
        shared_bytes=shared_unique_bytes,
        estimated_reclaimable_bytes=sum(package_reclaimable.values()),
        packages=package_items,
        warnings=warnings,
    )


def _import_names(distribution: SlimDistribution) -> Tuple[str, ...]:
    try:
        top_level = distribution.read_text("top_level.txt")
    except (OSError, UnicodeError, ValueError):
        top_level = None
    if top_level is not None:
        values = {
            line.strip()
            for line in top_level.splitlines()
            if line.strip() and line.strip().isidentifier()
        }
        return tuple(sorted(values))

    try:
        record_text = distribution.read_text("RECORD")
    except (OSError, UnicodeError, ValueError):
        record_text = None
    if record_text is None:
        return ()
    candidates: Set[str] = set()
    try:
        for row in csv.reader(io.StringIO(record_text, newline=""), strict=True):
            if len(row) != 3 or not row[0]:
                continue
            parts = Path(row[0]).parts
            if not parts:
                continue
            first = parts[0]
            if first.endswith(".dist-info") or first.endswith(".data"):
                continue
            if len(parts) == 1 and first.endswith(".py"):
                module = first[:-3]
            else:
                module = first
            if module != "__init__" and module.isidentifier():
                candidates.add(module)
    except (csv.Error, UnicodeError, ValueError):
        return ()
    return tuple(sorted(candidates))


def profile_imports(distribution: SlimDistribution, timeout_seconds: int = 30) -> ImportProfile:
    """Run opt-in imports in a separate process; imported package code is executed."""
    modules = _import_names(distribution)
    if not modules:
        return ImportProfile(
            status="unavailable",
            modules=(),
            events=(),
            error="No importable top-level module could be identified from installed metadata.",
        )

    import_statement = "\n".join(
        "import importlib; importlib.import_module({0!r})".format(module)
        for module in modules
    )
    try:
        # Use fixed argv without a shell; profiling is opt-in and time-bounded.
        completed = subprocess.run(  # nosec B603
            [sys.executable, "-I", "-X", "importtime", "-c", import_statement],
            check=False,
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
        )
    except subprocess.TimeoutExpired:
        return ImportProfile(
            status="timeout",
            modules=modules,
            events=(),
            error="Import profiling exceeded {0} seconds.".format(timeout_seconds),
        )
    except OSError as error:
        return ImportProfile(
            status="failed",
            modules=modules,
            events=(),
            error="Cannot start isolated import profiler: {0}".format(error),
        )

    events: List[ImportTimeEvent] = []
    for line in completed.stderr.splitlines():
        match = _IMPORT_TIME_PATTERN.match(line)
        if match is None:
            continue
        events.append(
            ImportTimeEvent(
                module=match.group(3),
                self_us=int(match.group(1)),
                cumulative_us=int(match.group(2)),
            )
        )
    if completed.returncode != 0:
        message = completed.stderr.strip()[-1200:] or "Import profiling process failed."
        return ImportProfile(
            status="failed",
            modules=modules,
            events=tuple(events[:500]),
            error=message,
        )
    return ImportProfile(
        status="ok",
        modules=modules,
        events=tuple(events[:500]),
    )


def slim_data(report: SlimReport) -> Dict[str, object]:
    payload: Dict[str, object] = {
        "schema_version": "whypip.slim.v1",
        "distribution_count": report.distribution_count,
        "summary": {
            "total_unique_bytes": report.total_unique_bytes,
            "total_claimed_bytes": report.total_claimed_bytes,
            "exclusive_bytes": report.exclusive_bytes,
            "shared_bytes": report.shared_bytes,
            "estimated_reclaimable_bytes": report.estimated_reclaimable_bytes,
        },
        "packages": [
            {
                "name": item.name,
                "canonical_name": item.canonical_name,
                "version": item.version,
                "status": item.status,
                "recorded_bytes": item.recorded_bytes,
                "exclusive_bytes": item.exclusive_bytes,
                "shared_bytes": item.shared_bytes,
                "transitive_reclaimable_bytes": item.transitive_reclaimable_bytes,
                "reclaimable_distribution_count": item.reclaimable_distribution_count,
                "blockers": list(item.blockers),
            }
            for item in report.packages
        ],
        "warnings": list(report.warnings),
        "safety": {
            "modifies_environment": False,
            "generates_uninstall_commands": False,
            "reclaimable_is_estimate": True,
        },
    }
    if report.profile is not None:
        payload["import_profile"] = {
            "status": report.profile.status,
            "modules": list(report.profile.modules),
            "events": [
                {
                    "module": item.module,
                    "self_us": item.self_us,
                    "cumulative_us": item.cumulative_us,
                }
                for item in report.profile.events
            ],
            "error": report.profile.error,
        }
    return payload


def render_slim(report: SlimReport) -> str:
    mib = 1024 * 1024
    lines = [
        "whypip slim",
        "Distributions scanned: {0}".format(report.distribution_count),
        "Unique RECORD footprint: {0:.2f} MiB ({1} bytes)".format(
            report.total_unique_bytes / mib, report.total_unique_bytes
        ),
        "Per-distribution claims: {0:.2f} MiB (shared files are counted per owner)".format(
            report.total_claimed_bytes / mib
        ),
        "Exclusive files: {0:.2f} MiB; shared files: {1:.2f} MiB".format(
            report.exclusive_bytes / mib, report.shared_bytes / mib
        ),
        "Estimated transitive reclaimable footprint: {0:.2f} MiB".format(
            report.estimated_reclaimable_bytes / mib
        ),
        "",
        "Package footprint (MiB):",
        "PACKAGE                         STATUS       EXCLUSIVE     SHARED  TRANSITIVE",
    ]
    ordered = sorted(
        report.packages,
        key=lambda item: (
            -item.transitive_reclaimable_bytes,
            -item.exclusive_bytes,
            item.canonical_name,
        ),
    )
    for item in ordered:
        lines.append(
            "{0:<30} {1:<10} {2:>10.2f} {3:>10.2f} {4:>12.2f}".format(
                item.canonical_name[:30],
                item.status,
                item.exclusive_bytes / mib,
                item.shared_bytes / mib,
                item.transitive_reclaimable_bytes / mib,
            )
        )
        if item.blockers:
            lines.append("  required by: {0}".format(", ".join(item.blockers)))
    if report.warnings:
        lines.extend(("", "Coverage warnings:"))
        lines.extend("- {0}".format(item) for item in report.warnings)
    lines.extend(
        (
            "",
            "Estimates use installed RECORD file sizes, not allocated filesystem blocks.",
            "No package is removed and no uninstall command is generated.",
        )
    )
    if report.profile is not None:
        lines.extend(("", "Import-time profile: {0}".format(report.profile.status)))
        if report.profile.modules:
            lines.append("Modules: {0}".format(", ".join(report.profile.modules)))
        for event in sorted(
            report.profile.events,
            key=lambda entry: (-entry.cumulative_us, entry.module),
        )[:20]:
            lines.append(
                "  {0:<48} self={1:>8} us cumulative={2:>8} us".format(
                    event.module[:48], event.self_us, event.cumulative_us
                )
            )
        if report.profile.error:
            lines.append("  {0}".format(report.profile.error))
        lines.append(
            "Import profiling executes package code in a separate interpreter; -I is not a sandbox."
        )
    return "\n".join(lines)
