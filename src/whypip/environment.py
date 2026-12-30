from __future__ import annotations

import importlib.metadata
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Protocol, Sequence, Tuple, Union

from whypip.markers import default_environment


class EnvironmentResolutionError(RuntimeError):
    pass


@dataclass(frozen=True)
class EnvironmentTarget:
    root: Path
    site_packages: Tuple[Path, ...]
    distribution_metadata: Tuple[Tuple[Path, Path], ...]
    marker_environment: Mapping[str, str]
    python_version: str
    python_full_version: str
    implementation: str
    include_system_site_packages: bool
    warnings: Tuple[str, ...]
    marker_warnings: Tuple[str, ...]


class VenvDistribution(Protocol):
    """Read-only distribution metadata discovered inside a foreign venv."""

    @property
    def metadata(self) -> Any:
        ...

    @property
    def version(self) -> str:
        ...

    @property
    def requires(self) -> Optional[Sequence[str]]:
        ...

    def read_text(self, filename: str) -> Optional[str]:
        ...

    def locate_file(self, path: str) -> Optional[Path]:
        ...


class _SafeVenvDistribution:
    """Distribution adapter that refuses metadata and RECORD paths outside a venv."""

    def __init__(
        self,
        distribution: importlib.metadata.Distribution,
        metadata_path: Path,
        site_root: Path,
        venv_root: Path,
    ) -> None:
        self._distribution = distribution
        self._metadata_path = metadata_path
        self._site_root = site_root
        self._venv_root = venv_root

    @property
    def metadata(self) -> Any:
        return self._distribution.metadata

    @property
    def version(self) -> str:
        return self._distribution.version

    @property
    def requires(self) -> Optional[List[str]]:
        return self._distribution.requires

    def read_text(self, filename: str) -> Optional[str]:
        if self._metadata_path.is_file():
            if filename:
                return None
            candidate = self._metadata_path
        else:
            candidate = self._metadata_path / filename
        try:
            resolved = candidate.resolve(strict=True)
        except (OSError, RuntimeError):
            return None
        if not _is_within(resolved, self._venv_root) or not resolved.is_file():
            return None
        try:
            return resolved.read_text(encoding="utf-8")
        except (OSError, UnicodeError):
            return None

    def locate_file(self, path: str) -> Optional[Path]:
        try:
            candidate = Path(str(self._distribution.locate_file(path)))
            resolved = candidate.resolve()
        except (OSError, RuntimeError, TypeError, ValueError):
            return None
        if not _is_within(resolved, self._venv_root):
            return None
        return resolved

    def __getattr__(self, name: str) -> Any:
        return getattr(self._distribution, name)


_VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?$")
_PTH_IMPORT_PATTERN = re.compile(r"^import(?:\s|\t)")


def _parse_config(path: Path) -> Dict[str, str]:
    values: Dict[str, str] = {}
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeError) as error:
        raise EnvironmentResolutionError(
            "Cannot read venv configuration {0}: {1}".format(path, error)
        ) from error

    for line_number, raw_line in enumerate(lines, 1):
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if "=" not in line:
            raise EnvironmentResolutionError(
                "Malformed venv configuration line {0} in {1}.".format(line_number, path)
            )
        key, _, value = line.partition("=")
        normalized_key = key.strip().lower().replace("_", "-")
        if not normalized_key:
            continue
        if normalized_key in values:
            raise EnvironmentResolutionError(
                "Duplicate venv configuration key {0!r} in {1}.".format(
                    normalized_key, path
                )
            )
        values[normalized_key] = value.strip()
    if not values:
        raise EnvironmentResolutionError(
            "Venv configuration {0} contains no key/value settings.".format(path)
        )
    return values


def _version_from_config(
    config: Mapping[str, str],
    root: Path,
) -> Tuple[str, str, Tuple[str, ...]]:
    warnings = []
    candidates = (
        config.get("version-info"),
        config.get("version"),
        config.get("python-version"),
    )
    for candidate in candidates:
        if not candidate:
            continue
        match = _VERSION_PATTERN.match(candidate.strip())
        if match is None:
            continue
        major, minor, patch = match.groups()
        python_version = "{0}.{1}".format(major, minor)
        if patch is None:
            python_full_version = python_version + ".0"
            warnings.append(
                "The venv configuration does not include the Python patch version; "
                "python_full_version markers use {0}.".format(python_full_version)
            )
        else:
            python_full_version = "{0}.{1}.{2}".format(major, minor, patch)
        return python_version, python_full_version, tuple(warnings)

    for base_name in ("lib", "lib64"):
        base = root / base_name
        if not base.is_dir():
            continue
        for directory_candidate in sorted(base.glob("python*")):
            directory_version = directory_candidate.name.removeprefix("python").rstrip("t")
            match = _VERSION_PATTERN.match(directory_version)
            if match is not None:
                major, minor, patch = match.groups()
                version = "{0}.{1}".format(major, minor)
                full = version + (".{0}".format(patch) if patch else ".0")
                warnings.append(
                    "Python version was inferred from the site-packages directory name."
                )
                return version, full, tuple(warnings)

    raise EnvironmentResolutionError(
        "Cannot determine the venv Python version from pyvenv.cfg or its library paths."
    )


def _is_within(path: Path, root: Path) -> bool:
    try:
        return os.path.commonpath((str(path), str(root))) == str(root)
    except (OSError, ValueError):
        return False


def _find_site_packages(root: Path, python_version: str) -> Tuple[Path, ...]:
    candidates = [
        root / "Lib" / "site-packages",
        root / "lib" / ("python" + python_version) / "site-packages",
        root / "lib64" / ("python" + python_version) / "site-packages",
        root / "lib" / ("python" + python_version) / "dist-packages",
        root / "lib64" / ("python" + python_version) / "dist-packages",
    ]
    for base_name in ("lib", "lib64"):
        base = root / base_name
        if base.is_dir():
            for candidate in sorted(base.glob("python*/site-packages")):
                directory_version = candidate.parent.name.removeprefix("python").rstrip("t")
                if directory_version == python_version:
                    candidates.append(candidate)
            for candidate in sorted(base.glob("python*/dist-packages")):
                directory_version = candidate.parent.name.removeprefix("python").rstrip("t")
                if directory_version == python_version:
                    candidates.append(candidate)

    result = []
    seen = set()
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        try:
            resolved = candidate.resolve()
        except (OSError, RuntimeError):
            continue
        if not _is_within(resolved, root):
            continue
        if resolved not in seen:
            seen.add(resolved)
            result.append(resolved)
    return tuple(sorted(result))


def _expand_safe_pth_paths(
    site_packages: Tuple[Path, ...],
    root: Path,
) -> Tuple[Tuple[Path, ...], Tuple[str, ...]]:
    paths = set(site_packages)
    warnings = set()
    for site_path in site_packages:
        try:
            pth_files = sorted(site_path.glob("*.pth"))
        except OSError as error:
            warnings.add(
                "Cannot enumerate .pth files in {0}: {1}".format(site_path, error)
            )
            continue
        for pth_file in pth_files:
            try:
                resolved_pth = pth_file.resolve(strict=True)
                if not _is_within(resolved_pth, root):
                    warnings.add(
                        "{0}: symlinked .pth file escapes the selected venv and was excluded.".format(
                            pth_file.name
                        )
                    )
                    continue
                lines = resolved_pth.read_text(encoding="utf-8").splitlines()
            except (OSError, RuntimeError, UnicodeError) as error:
                warnings.add(
                    "{0}: cannot read .pth file: {1}".format(pth_file.name, error)
                )
                continue
            for line_number, raw_line in enumerate(lines, 1):
                line = raw_line.strip()
                if not line or line.startswith("#"):
                    continue
                if _PTH_IMPORT_PATTERN.match(line):
                    warnings.add(
                        "{0}:{1}: executable .pth line was not run or evaluated.".format(
                            pth_file.name, line_number
                        )
                    )
                    continue
                try:
                    candidate = (site_path / line).resolve()
                except (OSError, RuntimeError):
                    warnings.add(
                        "{0}:{1}: unsafe or unresolvable .pth path was excluded.".format(
                            pth_file.name, line_number
                        )
                    )
                    continue
                if not candidate.is_dir():
                    continue
                if not _is_within(candidate, root):
                    warnings.add(
                        "{0}:{1}: external .pth path was excluded from inspection.".format(
                            pth_file.name, line_number
                        )
                    )
                    continue
                paths.add(candidate)
    return tuple(sorted(paths)), tuple(sorted(warnings))



def _find_distribution_metadata(
    site_packages: Tuple[Path, ...],
    root: Path,
) -> Tuple[Tuple[Tuple[Path, Path], ...], Tuple[str, ...]]:
    metadata_paths: List[Tuple[Path, Path]] = []
    warnings = set()
    metadata_filenames = (
        "METADATA",
        "PKG-INFO",
        "RECORD",
        "REQUESTED",
        "top_level.txt",
        "entry_points.txt",
        "direct_url.json",
        "requires.txt",
        "SOURCES.txt",
    )
    for site_root in site_packages:
        try:
            entries = sorted(site_root.iterdir())
        except OSError as error:
            warnings.add(
                "Cannot enumerate distribution metadata in {0}: {1}".format(
                    site_root, error
                )
            )
            continue
        for entry in entries:
            lowered = entry.name.lower()
            if not lowered.endswith((".dist-info", ".egg-info")):
                continue
            try:
                resolved = entry.resolve(strict=True)
            except (OSError, RuntimeError):
                warnings.add(
                    "{0}: distribution metadata path is broken and was excluded.".format(
                        entry.name
                    )
                )
                continue
            if not _is_within(resolved, root):
                warnings.add(
                    "{0}: distribution metadata symlink escapes the selected venv and was excluded.".format(
                        entry.name
                    )
                )
                continue
            if not resolved.is_dir() and not (
                resolved.is_file() and lowered.endswith(".egg-info")
            ):
                warnings.add(
                    "{0}: unsupported distribution metadata entry was excluded.".format(
                        entry.name
                    )
                )
                continue
            unsafe_metadata_file = False
            if resolved.is_dir():
                for filename in metadata_filenames:
                    metadata_file = resolved / filename
                    if not metadata_file.is_symlink():
                        continue
                    try:
                        metadata_target = metadata_file.resolve(strict=True)
                    except (OSError, RuntimeError):
                        unsafe_metadata_file = True
                        break
                    if not _is_within(metadata_target, root):
                        unsafe_metadata_file = True
                        break
            if unsafe_metadata_file:
                warnings.add(
                    "{0}: metadata contains a broken or external symlink and was excluded.".format(
                        entry.name
                    )
                )
                continue
            metadata_paths.append((site_root, resolved))
    metadata_paths.sort(key=lambda item: (str(item[0]), str(item[1])))
    return tuple(metadata_paths), tuple(sorted(warnings))

def resolve_venv(path: Union[str, Path]) -> EnvironmentTarget:
    root = Path(path).expanduser()
    try:
        root = root.resolve(strict=True)
    except (OSError, RuntimeError) as error:
        raise EnvironmentResolutionError(
            "Venv path does not exist or contains an invalid symlink: {0}".format(path)
        ) from error
    if not root.is_dir():
        raise EnvironmentResolutionError(
            "Venv path is not a directory: {0}".format(root)
        )

    config_path = root / "pyvenv.cfg"
    if not config_path.is_file():
        raise EnvironmentResolutionError(
            "Expected pyvenv.cfg in venv root: {0}".format(root)
        )
    config = _parse_config(config_path)
    python_version, python_full_version, version_warnings = _version_from_config(
        config, root
    )
    site_packages = _find_site_packages(root, python_version)
    if not site_packages:
        raise EnvironmentResolutionError(
            "No site-packages directories found in venv: {0}".format(root)
        )

    expanded_paths, pth_warnings = _expand_safe_pth_paths(site_packages, root)
    distribution_metadata, metadata_warnings = _find_distribution_metadata(
        expanded_paths, root
    )
    include_system_value = config.get("include-system-site-packages", "false").lower()
    if include_system_value not in {"true", "false"}:
        raise EnvironmentResolutionError(
            "include-system-site-packages in pyvenv.cfg must be true or false."
        )
    include_system = include_system_value == "true"
    warnings = list(pth_warnings) + list(metadata_warnings)
    marker_warnings = list(version_warnings)
    if include_system:
        warnings.append(
            "include-system-site-packages is enabled; base-interpreter packages outside "
            "this venv are not included in this metadata-only scan."
        )

    marker_environment = default_environment()
    marker_environment["python_version"] = python_version
    marker_environment["python_full_version"] = python_full_version
    implementation = config.get("implementation")
    if implementation:
        normalized_implementation = implementation.strip()
        marker_environment["platform_python_implementation"] = normalized_implementation
        marker_environment["implementation_name"] = normalized_implementation.lower()
        implementation_version = config.get("implementation-version")
        if implementation_version:
            marker_environment["implementation_version"] = implementation_version
        elif normalized_implementation.lower() == "cpython":
            marker_environment["implementation_version"] = python_full_version
        else:
            marker_warnings.append(
                "The venv implementation version is unavailable; implementation_version "
                "markers use the inspecting interpreter's value."
            )
    else:
        marker_warnings.append(
            "pyvenv.cfg does not identify the Python implementation; implementation "
            "markers use the inspecting interpreter's values."
        )

    return EnvironmentTarget(
        root=root,
        site_packages=expanded_paths,
        distribution_metadata=distribution_metadata,
        marker_environment=marker_environment,
        python_version=python_version,
        python_full_version=python_full_version,
        implementation=implementation or marker_environment["platform_python_implementation"],
        include_system_site_packages=include_system,
        warnings=tuple(sorted(set(warnings))),
        marker_warnings=tuple(sorted(set(marker_warnings))),
    )


def distributions_for_environment(
    target: EnvironmentTarget,
) -> Tuple[VenvDistribution, ...]:
    try:
        distributions = []
        for site_root, metadata_path in target.distribution_metadata:
            distribution = importlib.metadata.Distribution.at(metadata_path)
            distributions.append(
                _SafeVenvDistribution(
                    distribution=distribution,
                    metadata_path=metadata_path,
                    site_root=site_root,
                    venv_root=target.root,
                )
            )
        return tuple(distributions)
    except (OSError, TypeError, ValueError) as error:
        raise EnvironmentResolutionError(
            "Cannot enumerate distributions in {0}: {1}".format(target.root, error)
        ) from error


def environment_data(target: EnvironmentTarget) -> Dict[str, object]:
    return {
        "kind": "venv",
        "root": str(target.root),
        "python_version": target.python_version,
        "python_full_version": target.python_full_version,
        "implementation": target.implementation,
        "site_packages": [str(item) for item in target.site_packages],
        "marker_environment": dict(sorted(target.marker_environment.items())),
        "include_system_site_packages": target.include_system_site_packages,
        "warnings": list(target.warnings),
        "marker_warnings": list(target.marker_warnings),
        "activated": False,
        "target_packages_imported": False,
    }
