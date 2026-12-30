from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterable, Mapping, Optional, Tuple, Union

from whypip.comparison import VenvComparison
from whypip.comparison import compare_venvs as _compare_venvs
from whypip.doctor import DoctorDistribution, DoctorReport, run_doctor
from whypip.environment import (
    EnvironmentTarget,
    VenvDistribution,
    distributions_for_environment,
    resolve_venv,
)
from whypip.graph import DependencyGraph, DistributionLike, build_graph
from whypip.slim import SlimDistribution, SlimReport, run_slim


@dataclass(frozen=True)
class VenvInspection:
    """Metadata-only snapshot of an existing virtual environment."""

    target: EnvironmentTarget
    distributions: Tuple[VenvDistribution, ...]


def inspect_graph(
    distributions: Optional[Iterable[DistributionLike]] = None,
    environment: Optional[Mapping[str, str]] = None,
) -> DependencyGraph:
    """Build a dependency graph from distribution metadata without importing packages."""
    return build_graph(distributions=distributions, environment=environment)


def inspect_doctor(
    distributions: Optional[Iterable[DoctorDistribution]] = None,
    environment: Optional[Mapping[str, str]] = None,
) -> DoctorReport:
    """Validate distribution metadata and requirements without changing an environment."""
    return run_doctor(distributions=distributions, environment=environment)


def inspect_slim(
    distributions: Optional[Iterable[SlimDistribution]] = None,
    environment: Optional[Mapping[str, str]] = None,
) -> SlimReport:
    """Estimate RECORD-based distribution footprints without modifying an environment."""
    return run_slim(distributions=distributions, environment=environment)


def inspect_venv(path: Union[str, Path]) -> VenvInspection:
    """Read a foreign venv's configuration and installed metadata without activation."""
    target = resolve_venv(path)
    distributions = distributions_for_environment(target)
    return VenvInspection(target=target, distributions=distributions)


def compare_venvs(left: Union[str, Path], right: Union[str, Path]) -> VenvComparison:
    """Compare two foreign virtual environments using metadata only."""
    return _compare_venvs(left, right)
