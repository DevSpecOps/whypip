from __future__ import annotations

import base64
import csv
import hashlib
import importlib.metadata
import io
from collections import Counter, defaultdict, deque
from dataclasses import dataclass
from email.message import Message
from email.parser import Parser
from pathlib import Path
from typing import (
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

from whypip.graph import GraphBuildError, RequirementSpec, canonicalize_name, parse_requirement
from whypip.markers import default_environment, evaluate_marker
from whypip.versions import InvalidVersion, SpecifierSet, Version


class DoctorInspectionError(RuntimeError):
    pass


class DoctorDistribution(Protocol):
    metadata: Message

    @property
    def version(self) -> str:
        ...

    def read_text(self, filename: str) -> Optional[str]:
        ...

    def locate_file(self, path: str) -> Optional[Path]:
        ...


@dataclass(frozen=True)
class Finding:
    code: str
    severity: str
    distribution: Optional[str]
    message: str
    path: Optional[str] = None
    requirement: Optional[str] = None


@dataclass(frozen=True)
class OrphanAssessment:
    name: str
    canonical_name: str
    version: str
    status: str
    reason: str


@dataclass(frozen=True)
class DoctorReport:
    distribution_count: int
    findings: Tuple[Finding, ...]
    orphan_assessments: Tuple[OrphanAssessment, ...]

    @property
    def error_count(self) -> int:
        return sum(item.severity == "error" for item in self.findings)

    @property
    def warning_count(self) -> int:
        return sum(item.severity == "warning" for item in self.findings)

    @property
    def orphan_counts(self) -> Mapping[str, int]:
        counts = Counter(item.status for item in self.orphan_assessments)
        return {
            "requested": counts.get("requested", 0),
            "dependency": counts.get("dependency", 0),
            "unknown": counts.get("unknown", 0),
        }


@dataclass
class _DistributionRecord:
    distribution: DoctorDistribution
    name: str
    canonical_name: Optional[str]
    version: str
    parsed_version: Optional[Version]
    metadata: Message
    requirements: List[Tuple[str, RequirementSpec]]
    requested_marker: Optional[bool]


def _read_text(distribution: DoctorDistribution, filename: str) -> Optional[str]:
    try:
        return distribution.read_text(filename)
    except (OSError, UnicodeError, ValueError):
        return None


def _add_finding(
    findings: List[Finding],
    code: str,
    severity: str,
    distribution: Optional[str],
    message: str,
    path: Optional[str] = None,
    requirement: Optional[str] = None,
) -> None:
    findings.append(
        Finding(
            code=code,
            severity=severity,
            distribution=distribution,
            message=message,
            path=path,
            requirement=requirement,
        )
    )


def _scan_record(
    distribution: DoctorDistribution,
    name: str,
    findings: List[Finding],
) -> None:
    record_text = _read_text(distribution, "RECORD")
    if record_text is None:
        _add_finding(
            findings,
            "record_missing",
            "warning",
            name,
            "RECORD is unavailable; installed-file integrity could not be checked.",
        )
        return

    try:
        rows = list(csv.reader(io.StringIO(record_text, newline=""), strict=True))
    except (csv.Error, ValueError) as error:
        _add_finding(
            findings,
            "record_malformed",
            "error",
            name,
            "Cannot parse RECORD: {0}".format(error),
        )
        return

    if not rows:
        _add_finding(
            findings, "record_empty", "warning", name, "RECORD contains no file entries."
        )
        return

    seen_paths: Set[str] = set()
    for line_number, row in enumerate(rows, 1):
        if len(row) != 3:
            _add_finding(
                findings,
                "record_invalid_row",
                "error",
                name,
                "RECORD row {0} must contain exactly three columns.".format(line_number),
            )
            continue

        relative_path, hash_entry, size_entry = row
        if not relative_path:
            _add_finding(
                findings,
                "record_empty_path",
                "error",
                name,
                "RECORD row {0} has an empty path.".format(line_number),
            )
            continue
        if relative_path in seen_paths:
            _add_finding(
                findings,
                "record_duplicate_path",
                "warning",
                name,
                "RECORD contains a duplicate path entry.",
                path=relative_path,
            )
            continue
        seen_paths.add(relative_path)

        if Path(relative_path).suffix.lower() in {".pyc", ".pyo"} or "__pycache__" in Path(relative_path).parts:
            continue

        try:
            file_path = distribution.locate_file(relative_path)
        except (OSError, TypeError, ValueError) as error:
            _add_finding(
                findings,
                "record_path_invalid",
                "error",
                name,
                "Cannot resolve RECORD path: {0}".format(error),
                path=relative_path,
            )
            continue
        if file_path is None:
            _add_finding(
                findings,
                "record_path_outside_environment",
                "warning",
                name,
                "A RECORD path resolves outside the selected inspection root and was excluded.",
                path=relative_path,
            )
            continue

        try:
            exists = file_path.is_file()
        except OSError:
            exists = False
        if not exists:
            _add_finding(
                findings,
                "record_file_missing",
                "error",
                name,
                "A file listed in RECORD is missing.",
                path=relative_path,
            )
            continue

        if size_entry:
            try:
                expected_size = int(size_entry)
                if expected_size < 0:
                    raise ValueError("negative size")
            except ValueError:
                _add_finding(
                    findings,
                    "record_invalid_size",
                    "error",
                    name,
                    "RECORD contains an invalid file size.",
                    path=relative_path,
                )
            else:
                try:
                    actual_size = file_path.stat().st_size
                except OSError as error:
                    _add_finding(
                        findings,
                        "record_file_unreadable",
                        "warning",
                        name,
                        "Cannot read file size: {0}".format(error),
                        path=relative_path,
                    )
                else:
                    if actual_size != expected_size:
                        _add_finding(
                            findings,
                            "record_size_mismatch",
                            "error",
                            name,
                            "RECORD size does not match the installed file.",
                            path=relative_path,
                        )

        if not hash_entry:
            if Path(relative_path).name != "RECORD":
                _add_finding(
                    findings,
                    "record_unhashed_file",
                    "warning",
                    name,
                    "RECORD has no hash for this installed file.",
                    path=relative_path,
                )
            continue

        algorithm, separator, expected_digest = hash_entry.partition("=")
        normalized_algorithm = algorithm.lower()
        if (
            not separator
            or not expected_digest
            or normalized_algorithm in {"md5", "sha1"}
        ):
            _add_finding(
                findings,
                "record_unsupported_hash",
                "warning",
                name,
                "RECORD uses an unsupported or malformed hash entry.",
                path=relative_path,
            )
            continue
        try:
            digest = hashlib.new(normalized_algorithm)
            digest.digest()
        except (TypeError, ValueError) as error:
            _add_finding(
                findings,
                "record_unsupported_hash",
                "warning",
                name,
                "RECORD uses an unsupported hash algorithm: {0}.".format(error),
                path=relative_path,
            )
            continue
        try:
            with file_path.open("rb") as stream:
                for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                    digest.update(chunk)
        except (OSError, ValueError) as error:
            _add_finding(
                findings,
                "record_file_unreadable",
                "warning",
                name,
                "Cannot hash installed file: {0}".format(error),
                path=relative_path,
            )
            continue

        actual_digest = base64.urlsafe_b64encode(digest.digest()).decode("ascii").rstrip("=")
        if actual_digest != expected_digest:
            _add_finding(
                findings,
                "record_hash_mismatch",
                "error",
                name,
                "RECORD hash does not match the installed file.",
                path=relative_path,
            )


def _load_distribution_records(
    distributions: Iterable[DoctorDistribution],
    findings: List[Finding],
    validate_record: bool = True,
) -> List[_DistributionRecord]:
    records: List[_DistributionRecord] = []
    for distribution in distributions:
        metadata_text = _read_text(distribution, "METADATA")
        if metadata_text is None:
            metadata_text = _read_text(distribution, "PKG-INFO")
        if metadata_text is None:
            _add_finding(
                findings,
                "metadata_missing",
                "error",
                None,
                "METADATA and legacy PKG-INFO are unavailable or unreadable.",
            )
            message = distribution.metadata
        else:
            message = Parser().parsestr(metadata_text)
            if message.defects:
                defects = ", ".join(
                    sorted({type(defect).__name__ for defect in message.defects})
                )
                _add_finding(
                    findings,
                    "metadata_malformed",
                    "warning",
                    message.get("Name"),
                    "METADATA contains parser defects: {0}.".format(defects),
                )

        names = message.get_all("Name", []) or []
        versions = message.get_all("Version", []) or []
        name = names[0].strip() if names else ""
        raw_version = versions[0].strip() if versions else ""
        if len(names) > 1:
            _add_finding(
                findings,
                "metadata_duplicate_name",
                "error",
                name or None,
                "METADATA contains more than one Name field.",
            )
        if len(versions) > 1:
            _add_finding(
                findings,
                "metadata_duplicate_version",
                "error",
                name or None,
                "METADATA contains more than one Version field.",
            )
        if not name:
            _add_finding(
                findings,
                "metadata_name_missing",
                "error",
                None,
                "METADATA has no Name field.",
            )
        try:
            canonical = canonicalize_name(name) if name else None
        except ValueError as error:
            canonical = None
            _add_finding(
                findings,
                "metadata_name_invalid",
                "error",
                name or None,
                str(error),
            )

        parsed_version: Optional[Version] = None
        if not raw_version:
            _add_finding(
                findings,
                "metadata_version_missing",
                "error",
                name or None,
                "METADATA has no Version field.",
            )
        else:
            try:
                parsed_version = Version(raw_version)
            except InvalidVersion as error:
                _add_finding(
                    findings,
                    "metadata_version_invalid",
                    "error",
                    name or None,
                    str(error),
                )

        parsed_requirements: List[Tuple[str, RequirementSpec]] = []
        for raw_requirement in message.get_all("Requires-Dist", []) or []:
            try:
                parsed_requirements.append(
                    (raw_requirement, parse_requirement(raw_requirement))
                )
            except (GraphBuildError, ValueError) as error:
                _add_finding(
                    findings,
                    "requirement_invalid",
                    "error",
                    name or None,
                    "Invalid Requires-Dist entry: {0}".format(error),
                    requirement=raw_requirement,
                )

        try:
            requested_text = distribution.read_text("REQUESTED")
            requested_marker: Optional[bool] = requested_text is not None
        except (OSError, UnicodeError, ValueError):
            requested_marker = None
        records.append(
            _DistributionRecord(
                distribution=distribution,
                name=name or "<unknown>",
                canonical_name=canonical,
                version=raw_version or "<unknown>",
                parsed_version=parsed_version,
                metadata=message,
                requirements=parsed_requirements,
                requested_marker=requested_marker,
            )
        )
        if validate_record:
            _scan_record(distribution, name or "<unknown>", findings)
    return records


def _check_dependency_health(
    records: Sequence[_DistributionRecord],
    findings: List[Finding],
    marker_environment: Optional[Mapping[str, str]] = None,
) -> Dict[str, List[_DistributionRecord]]:
    by_name: Dict[str, List[_DistributionRecord]] = defaultdict(list)
    for record in records:
        if record.canonical_name is not None:
            by_name[record.canonical_name].append(record)

    for canonical, duplicates in sorted(by_name.items()):
        if len(duplicates) > 1:
            versions = ", ".join(
                "{0} ({1})".format(item.name, item.version)
                for item in sorted(duplicates, key=lambda item: (item.version, item.name))
            )
            _add_finding(
                findings,
                "metadata_duplicate_distribution",
                "error",
                canonical,
                "Multiple installed metadata records canonicalize to this distribution: {0}.".format(
                    versions
                ),
            )

    requested_extras: Dict[str, Set[str]] = {name: set() for name in by_name}
    active: Set[Tuple[int, int]] = set()
    environment = default_environment()
    if marker_environment is not None:
        environment.update(marker_environment)
    changed = True
    while changed:
        changed = False
        ordered_records = sorted(
            records, key=lambda item: (item.canonical_name or "", item.version)
        )
        for record in ordered_records:
            source = record.canonical_name
            if source is None:
                continue
            contexts = ("",) + tuple(sorted(requested_extras[source]))
            for index, (raw_requirement, requirement) in enumerate(record.requirements):
                identity = (id(record), index)
                if identity in active:
                    continue
                is_active = requirement.marker is None
                if requirement.marker is not None:
                    try:
                        is_active = any(
                            evaluate_marker(
                                requirement.marker,
                                {**environment, "extra": extra},
                            )
                            for extra in contexts
                        )
                    except (ValueError, KeyError) as error:
                        _add_finding(
                            findings,
                            "requirement_marker_invalid",
                            "error",
                            record.name,
                            "Cannot evaluate requirement marker: {0}".format(error),
                            requirement=raw_requirement,
                        )
                        continue
                if not is_active:
                    continue
                active.add(identity)
                extras = requested_extras.get(requirement.canonical_name)
                if extras is not None:
                    previous_count = len(extras)
                    extras.update(requirement.extras)
                    changed = changed or len(extras) != previous_count

    for record in records:
        source = record.canonical_name
        if source is None:
            continue
        for index, (raw_requirement, requirement) in enumerate(record.requirements):
            if (id(record), index) not in active:
                continue
            targets = by_name.get(requirement.canonical_name, [])
            if not targets:
                _add_finding(
                    findings,
                    "dependency_missing",
                    "error",
                    record.name,
                    "An active requirement is not installed: {0}.".format(
                        requirement.canonical_name
                    ),
                    requirement=raw_requirement,
                )
                continue
            if len(targets) > 1:
                _add_finding(
                    findings,
                    "dependency_target_ambiguous",
                    "error",
                    record.name,
                    "An active requirement resolves to duplicate installed metadata.",
                    requirement=raw_requirement,
                )
                continue
            target = targets[0]
            if requirement.specifier and target.parsed_version is not None:
                if not SpecifierSet(requirement.specifier).contains(target.parsed_version):
                    _add_finding(
                        findings,
                        "dependency_version_mismatch",
                        "error",
                        record.name,
                        "Installed {0}=={1} does not satisfy {2}.".format(
                            target.name, target.version, requirement.specifier
                        ),
                        requirement=raw_requirement,
                    )
    return by_name


def _assess_orphans(
    records: Sequence[_DistributionRecord],
    by_name: Mapping[str, Sequence[_DistributionRecord]],
    marker_environment: Optional[Mapping[str, str]] = None,
) -> Tuple[OrphanAssessment, ...]:
    unique_records: Dict[str, _DistributionRecord] = {
        name: values[0]
        for name, values in by_name.items()
        if len(values) == 1
    }
    reachable: Set[str] = set()
    seen_contexts: Set[Tuple[str, str]] = set()
    pending: Deque[Tuple[str, str]] = deque()
    for record in records:
        name = record.canonical_name
        if (
            name is not None
            and record.requested_marker is True
            and name in unique_records
        ):
            reachable.add(name)
            pending.append((name, ""))
            seen_contexts.add((name, ""))

    environment = default_environment()
    if marker_environment is not None:
        environment.update(marker_environment)
    while pending:
        source, extra_context = pending.popleft()
        record = unique_records[source]
        for _raw_requirement, requirement in record.requirements:
            if requirement.marker is not None:
                try:
                    is_active = evaluate_marker(
                        requirement.marker,
                        {**environment, "extra": extra_context},
                    )
                except (ValueError, KeyError):
                    continue
                if not is_active:
                    continue
            target = requirement.canonical_name
            if target not in unique_records:
                continue
            reachable.add(target)
            for context in ("",) + requirement.extras:
                state = (target, context)
                if state not in seen_contexts:
                    seen_contexts.add(state)
                    pending.append(state)

    assessments: List[OrphanAssessment] = []
    for record in sorted(
        records, key=lambda item: (item.canonical_name or "", item.version)
    ):
        canonical = record.canonical_name
        if canonical is None or len(by_name.get(canonical, ())) > 1:
            status = "unknown"
            reason = "Distribution identity is missing or ambiguous."
        elif record.requested_marker is True:
            status = "requested"
            reason = "The dist-info REQUESTED marker is present."
        elif record.requested_marker is None:
            status = "unknown"
            reason = "REQUESTED could not be read; explicit installation intent is unknown."
        elif canonical in reachable:
            status = "dependency"
            reason = "Reachable from a distribution with a REQUESTED marker."
        else:
            status = "unknown"
            reason = (
                "No REQUESTED marker and no path from a marked root; this is not proof "
                "that the distribution is safe to remove."
            )
        assessments.append(
            OrphanAssessment(
                name=record.name,
                canonical_name=canonical or "",
                version=record.version,
                status=status,
                reason=reason,
            )
        )
    return tuple(assessments)


def assess_root_evidence(
    distributions: Optional[Iterable[DoctorDistribution]] = None,
    environment: Optional[Mapping[str, str]] = None,
) -> Tuple[OrphanAssessment, ...]:
    try:
        source = list(
            cast(
                Iterable[DoctorDistribution],
                importlib.metadata.distributions()
                if distributions is None
                else distributions,
            )
        )
    except (OSError, ValueError) as error:
        raise DoctorInspectionError(
            "Cannot enumerate installed distributions: {0}".format(error)
        ) from error

    records = _load_distribution_records(source, [], validate_record=False)
    by_name: Dict[str, List[_DistributionRecord]] = defaultdict(list)
    for record in records:
        if record.canonical_name is not None:
            by_name[record.canonical_name].append(record)
    return _assess_orphans(records, by_name, environment)


def run_doctor(
    distributions: Optional[Iterable[DoctorDistribution]] = None,
    environment: Optional[Mapping[str, str]] = None,
) -> DoctorReport:
    try:
        source = list(
            cast(
                Iterable[DoctorDistribution],
                importlib.metadata.distributions()
                if distributions is None
                else distributions,
            )
        )
    except (OSError, ValueError) as error:
        raise DoctorInspectionError(
            "Cannot enumerate installed distributions: {0}".format(error)
        ) from error

    findings: List[Finding] = []
    records = _load_distribution_records(source, findings)
    by_name = _check_dependency_health(records, findings, environment)
    orphan_assessments = _assess_orphans(records, by_name, environment)
    severity_order = {"error": 0, "warning": 1, "info": 2}
    ordered_findings = tuple(
        sorted(
            findings,
            key=lambda item: (
                severity_order.get(item.severity, 3),
                item.code,
                item.distribution or "",
                item.path or "",
                item.requirement or "",
                item.message,
            ),
        )
    )
    return DoctorReport(
        distribution_count=len(records),
        findings=ordered_findings,
        orphan_assessments=orphan_assessments,
    )


def doctor_data(report: DoctorReport) -> Dict[str, object]:
    return {
        "schema_version": "whypip.doctor.v1",
        "distribution_count": report.distribution_count,
        "summary": {
            "errors": report.error_count,
            "warnings": report.warning_count,
            "orphan_status": dict(report.orphan_counts),
        },
        "findings": [
            {
                "code": item.code,
                "severity": item.severity,
                "distribution": item.distribution,
                "message": item.message,
                "path": item.path,
                "requirement": item.requirement,
            }
            for item in report.findings
        ],
        "orphan_assessments": [
            {
                "name": item.name,
                "canonical_name": item.canonical_name,
                "version": item.version,
                "status": item.status,
                "reason": item.reason,
            }
            for item in report.orphan_assessments
        ],
    }


def render_doctor(report: DoctorReport, max_unknown: int = 20) -> str:
    counts = report.orphan_counts
    lines = [
        "whypip doctor",
        "Distributions scanned: {0}".format(report.distribution_count),
        "Findings: {0} error(s), {1} warning(s)".format(
            report.error_count, report.warning_count
        ),
        "Root evidence: {requested} requested, {dependency} dependency, {unknown} unknown".format(
            **counts
        ),
    ]
    if report.findings:
        lines.append("")
        lines.append("Findings:")
        for finding in report.findings:
            subject = finding.distribution or "environment"
            detail = "[{0}] {1}: {2}".format(finding.severity.upper(), subject, finding.message)
            if finding.path:
                detail += " (path: {0})".format(finding.path)
            if finding.requirement:
                detail += " (requirement: {0})".format(finding.requirement)
            lines.append("  " + detail)
    unknown = [item for item in report.orphan_assessments if item.status == "unknown"]
    if unknown:
        lines.append("")
        lines.append("Orphan status UNKNOWN (not a removal recommendation):")
        for item in unknown[:max_unknown]:
            lines.append("  {0}=={1}: {2}".format(item.name, item.version, item.reason))
        if len(unknown) > max_unknown:
            lines.append("  ... {0} more".format(len(unknown) - max_unknown))
    return "\n".join(lines)
