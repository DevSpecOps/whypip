"""Zero-runtime-dependency Python dependency and environment inspection."""

__version__ = "1.6.0"

from whypip.api import (
    VenvInspection,
    compare_venvs,
    inspect_doctor,
    inspect_graph,
    inspect_slim,
    inspect_venv,
)
from whypip.comparison import EnvironmentComparisonError, VenvComparison
from whypip.doctor import DoctorInspectionError, DoctorReport
from whypip.environment import (
    EnvironmentResolutionError,
    EnvironmentTarget,
    VenvDistribution,
)
from whypip.graph import (
    DependencyGraph,
    ExplanationPath,
    GraphBuildError,
    build_graph,
    canonicalize_name,
)
from whypip.graph_diff import (
    DependencyGraphDiff,
    DependencyGraphDiffError,
    PackageNodeChange,
    SharedDependencyChange,
    diff_dependency_graphs,
    diff_venv_graphs,
)
from whypip.markers import MarkerSyntaxError, evaluate_marker, parse_marker
from whypip.policy import Policy, PolicyConfigurationError
from whypip.policy_check import (
    PolicyFinding,
    PolicyReport,
    check_policy,
)
from whypip.slim import SlimInspectionError, SlimReport

__all__ = [
    "__version__",
    "DependencyGraph",
    "DependencyGraphDiff",
    "DependencyGraphDiffError",
    "PackageNodeChange",
    "SharedDependencyChange",
    "diff_dependency_graphs",
    "diff_venv_graphs",
    "ExplanationPath",
    "GraphBuildError",
    "MarkerSyntaxError",
    "Policy",
    "PolicyConfigurationError",
    "PolicyFinding",
    "PolicyReport",
    "check_policy",
    "DoctorInspectionError",
    "DoctorReport",
    "EnvironmentResolutionError",
    "EnvironmentTarget",
    "VenvDistribution",
    "SlimInspectionError",
    "SlimReport",
    "build_graph",
    "canonicalize_name",
    "evaluate_marker",
    "parse_marker",
    "VenvInspection",
    "VenvComparison",
    "EnvironmentComparisonError",
    "compare_venvs",
    "inspect_graph",
    "inspect_doctor",
    "inspect_slim",
    "inspect_venv",
]
