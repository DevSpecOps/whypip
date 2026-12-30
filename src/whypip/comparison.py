from __future__ import annotations

from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Dict, List, Optional, Sequence, Tuple, Union

from whypip.environment import EnvironmentTarget, environment_data
from whypip.graph import canonicalize_name
from whypip.versions import InvalidVersion, Version

if TYPE_CHECKING:
    from whypip.api import VenvInspection


class EnvironmentComparisonError(RuntimeError):
    """Raised when two environment snapshots cannot be compared safely."""


@dataclass(frozen=True)
class DistributionDelta:
    canonical_name: str
    left_name: Optional[str]
    right_name: Optional[str]
    left_versions: Tuple[str, ...]
    right_versions: Tuple[str, ...]


@dataclass(frozen=True)
class VenvComparison:
    left: EnvironmentTarget
    right: EnvironmentTarget
    left_distribution_count: int
    right_distribution_count: int
    unchanged_count: int
    added: Tuple[DistributionDelta, ...]
    removed: Tuple[DistributionDelta, ...]
    version_changed: Tuple[DistributionDelta, ...]
    warnings: Tuple[str, ...]
    marker_warnings: Tuple[str, ...]

    @property
    def has_differences(self) -> bool:
        return bool(self.added or self.removed or self.version_changed)

    @property
    def complete(self) -> bool:
        return not self.warnings


@dataclass(frozen=True)
class _DistributionRecord:
    name: str
    version: str
    comparison_key: Union[Version, str]


def _distribution_records(
    inspection: VenvInspection,
    label: str,
) -> Tuple[Dict[str, Tuple[str, Tuple[_DistributionRecord, ...]]], Tuple[str, ...]]:
    grouped: Dict[str, List[_DistributionRecord]] = {}
    warnings: List[str] = []

    for distribution in inspection.distributions:
        name = distribution.metadata.get("Name")
        if not isinstance(name, str) or not name.strip():
            raise EnvironmentComparisonError(
                "{0}: a distribution in {1} has no valid Name metadata.".format(
                    label, inspection.target.root
                )
            )
        try:
            canonical = canonicalize_name(name)
        except ValueError as error:
            raise EnvironmentComparisonError(
                "{0}: invalid distribution name {1!r}: {2}".format(label, name, error)
            ) from error

        try:
            raw_version = distribution.version
        except Exception as error:
            raise EnvironmentComparisonError(
                "{0}: cannot read version metadata for {1!r}: {2}".format(
                    label, name, error
                )
            ) from error

        comparison_key: Union[Version, str]
        try:
            comparison_key = Version(raw_version)
        except InvalidVersion:
            comparison_key = "raw:" + raw_version
            warnings.append(
                "{0}: {1!r} has non-PEP 440 version {2!r}; exact text is used for comparison.".format(
                    label, name, raw_version
                )
            )

        grouped.setdefault(canonical, []).append(
            _DistributionRecord(
                name=name,
                version=raw_version,
                comparison_key=comparison_key,
            )
        )

    result: Dict[str, Tuple[str, Tuple[_DistributionRecord, ...]]] = {}
    for canonical, records in grouped.items():
        ordered = tuple(
            sorted(
                records,
                key=lambda record: (record.version, record.name),
            )
        )
        display_name = sorted(record.name for record in records)[0]
        result[canonical] = (display_name, ordered)
    return result, tuple(sorted(set(warnings)))


def _versions(records: Sequence[_DistributionRecord]) -> Tuple[str, ...]:
    return tuple(record.version for record in records)


def compare_inspections(
    left: VenvInspection,
    right: VenvInspection,
) -> VenvComparison:
    left_records, left_warnings = _distribution_records(left, "left")
    right_records, right_warnings = _distribution_records(right, "right")

    added: List[DistributionDelta] = []
    removed: List[DistributionDelta] = []
    version_changed: List[DistributionDelta] = []
    unchanged_count = 0

    for canonical in sorted(set(left_records).union(right_records)):
        left_group = left_records.get(canonical)
        right_group = right_records.get(canonical)

        if left_group is None:
            if right_group is None:
                raise EnvironmentComparisonError(
                    "Internal comparison state lost a distribution group."
                )
            right_name, right_versions = right_group
            added.append(
                DistributionDelta(
                    canonical_name=canonical,
                    left_name=None,
                    right_name=right_name,
                    left_versions=(),
                    right_versions=_versions(right_versions),
                )
            )
            continue

        if right_group is None:
            left_name, left_versions = left_group
            removed.append(
                DistributionDelta(
                    canonical_name=canonical,
                    left_name=left_name,
                    right_name=None,
                    left_versions=_versions(left_versions),
                    right_versions=(),
                )
            )
            continue

        left_name, left_versions = left_group
        right_name, right_versions = right_group
        left_keys = Counter(record.comparison_key for record in left_versions)
        right_keys = Counter(record.comparison_key for record in right_versions)
        if left_keys == right_keys:
            unchanged_count += 1
            continue

        version_changed.append(
            DistributionDelta(
                canonical_name=canonical,
                left_name=left_name,
                right_name=right_name,
                left_versions=_versions(left_versions),
                right_versions=_versions(right_versions),
            )
        )

    warnings = tuple(
        sorted(
            set(
                ["left: " + item for item in left.target.warnings]
                + ["right: " + item for item in right.target.warnings]
                + list(left_warnings)
                + list(right_warnings)
            )
        )
    )
    marker_warnings = tuple(
        sorted(
            set(
                ["left: " + item for item in left.target.marker_warnings]
                + ["right: " + item for item in right.target.marker_warnings]
            )
        )
    )

    return VenvComparison(
        left=left.target,
        right=right.target,
        left_distribution_count=len(left.distributions),
        right_distribution_count=len(right.distributions),
        unchanged_count=unchanged_count,
        added=tuple(added),
        removed=tuple(removed),
        version_changed=tuple(version_changed),
        warnings=warnings,
        marker_warnings=marker_warnings,
    )


def compare_venvs(
    left: Union[str, Path],
    right: Union[str, Path],
) -> VenvComparison:
    """Compare installed distribution metadata from two foreign venvs without activation."""
    from whypip.api import inspect_venv

    return compare_inspections(inspect_venv(left), inspect_venv(right))


def _delta_data(delta: DistributionDelta, kind: str) -> Dict[str, object]:
    return {
        "kind": kind,
        "canonical_name": delta.canonical_name,
        "left_name": delta.left_name,
        "right_name": delta.right_name,
        "left_versions": list(delta.left_versions),
        "right_versions": list(delta.right_versions),
    }


def comparison_data(report: VenvComparison) -> Dict[str, object]:
    return {
        "schema_version": "whypip.compare.v1",
        "left": environment_data(report.left),
        "right": environment_data(report.right),
        "summary": {
            "left_distribution_count": report.left_distribution_count,
            "right_distribution_count": report.right_distribution_count,
            "unchanged_count": report.unchanged_count,
            "added_count": len(report.added),
            "removed_count": len(report.removed),
            "version_changed_count": len(report.version_changed),
            "has_differences": report.has_differences,
            "complete": report.complete,
        },
        "added": [_delta_data(item, "added") for item in report.added],
        "removed": [_delta_data(item, "removed") for item in report.removed],
        "version_changed": [
            _delta_data(item, "version_changed") for item in report.version_changed
        ],
        "warnings": list(report.warnings),
        "marker_warnings": list(report.marker_warnings),
    }


def render_comparison(report: VenvComparison) -> str:
    lines = [
        "whypip virtual-environment comparison",
        "Left: {0} (Python {1}; {2} distributions)".format(
            report.left.root,
            report.left.python_full_version,
            report.left_distribution_count,
        ),
        "Right: {0} (Python {1}; {2} distributions)".format(
            report.right.root,
            report.right.python_full_version,
            report.right_distribution_count,
        ),
        "Unchanged distributions: {0}".format(report.unchanged_count),
        "Added on right: {0}".format(len(report.added)),
    ]
    for item in report.added:
        lines.append(
            "  + {0}=={1}".format(item.right_name, ", ".join(item.right_versions))
        )
    lines.append("Removed from right: {0}".format(len(report.removed)))
    for item in report.removed:
        lines.append(
            "  - {0}=={1}".format(item.left_name, ", ".join(item.left_versions))
        )
    lines.append("Version changes: {0}".format(len(report.version_changed)))
    for item in report.version_changed:
        lines.append(
            "  ~ {0}: [{1}] -> [{2}]".format(
                item.canonical_name,
                ", ".join(item.left_versions),
                ", ".join(item.right_versions),
            )
        )
    lines.append("Comparison complete: {0}".format("yes" if report.complete else "no"))
    for warning in report.warnings:
        lines.append("Warning: {0}".format(warning))
    for warning in report.marker_warnings:
        lines.append("Marker warning: {0}".format(warning))
    return "\n".join(lines)
