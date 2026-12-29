from __future__ import annotations

import importlib
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Optional


class PolicyConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class Policy:
    max_paths: int = 256
    doctor_strict: bool = False
    slim_max_mb: Optional[float] = None


_POLICY_KEYS = {"max_paths", "doctor_strict", "slim_max_mb"}
_INTEGER_PATTERN = re.compile(
    r"^[+-]?(?:0|[1-9](?:_?\d)*|0x[0-9A-Fa-f](?:_?[0-9A-Fa-f])*"
    r"|0o[0-7](?:_?[0-7])*|0b[01](?:_?[01])*)$"
)
_FLOAT_PATTERN = re.compile(
    r"^[+-]?(?:(?:0|[1-9](?:_?\d)*)\.\d(?:_?\d)*(?:[eE][+-]?\d(?:_?\d)*)?"
    r"|(?:0|[1-9](?:_?\d)*)[eE][+-]?\d(?:_?\d)*)$"
)


def _strip_comment(line: str) -> str:
    quote: Optional[str] = None
    escaped = False
    for index, character in enumerate(line):
        if escaped:
            escaped = False
            continue
        if character == "\\" and quote == '"':
            escaped = True
            continue
        if character in ("'", '"'):
            if quote is None:
                quote = character
            elif quote == character:
                quote = None
        elif character == "#" and quote is None:
            return line[:index]
    return line


def _parse_scalar(raw_value: str, key: str) -> object:
    value = raw_value.strip()
    if value in ("true", "false"):
        return value == "true"
    if _INTEGER_PATTERN.fullmatch(value):
        try:
            return int(value.replace("_", ""), 0)
        except ValueError as error:
            raise PolicyConfigurationError(
                "Invalid integer value for {0}: {1}".format(key, value)
            ) from error
    if _FLOAT_PATTERN.fullmatch(value):
        try:
            return float(value.replace("_", ""))
        except ValueError as error:
            raise PolicyConfigurationError(
                "Invalid number value for {0}: {1}".format(key, value)
            ) from error
    raise PolicyConfigurationError(
        "Unsupported TOML scalar for {0}; use a boolean or numeric value.".format(key)
    )


def _parse_tool_whypip_fallback(source: str) -> Dict[str, object]:
    section = ""
    values: Dict[str, object] = {}
    found = False
    for line_number, raw_line in enumerate(source.splitlines(), 1):
        line = _strip_comment(raw_line).strip()
        if not line:
            continue
        if line.startswith("["):
            if not line.endswith("]"):
                raise PolicyConfigurationError(
                    "Malformed table header at pyproject.toml:{0}.".format(line_number)
                )
            if line.startswith("[["):
                if line[2:-2].strip() == "tool.whypip":
                    raise PolicyConfigurationError(
                        "[tool.whypip] must be a table, not an array of tables."
                    )
                section = ""
                continue
            section = line[1:-1].strip()
            if section == "tool.whypip":
                if found:
                    raise PolicyConfigurationError("Duplicate [tool.whypip] table.")
                found = True
            elif section.startswith("tool.whypip."):
                raise PolicyConfigurationError(
                    "Nested [tool.whypip.*] tables are not supported."
                )
            continue
        if section != "tool.whypip":
            continue
        if "=" not in line:
            raise PolicyConfigurationError(
                "Expected key = value at pyproject.toml:{0}.".format(line_number)
            )
        key, _, raw_value = line.partition("=")
        key = key.strip()
        if not key:
            raise PolicyConfigurationError(
                "Empty policy key at pyproject.toml:{0}.".format(line_number)
            )
        if key not in _POLICY_KEYS:
            raise PolicyConfigurationError(
                "Unknown [tool.whypip] key {0!r} at line {1}.".format(key, line_number)
            )
        if key in values:
            raise PolicyConfigurationError(
                "Duplicate [tool.whypip] key {0!r}.".format(key)
            )
        values[key] = _parse_scalar(raw_value, key)
    if not found:
        return {}
    return values


def _parse_tool_whypip(source: str) -> Dict[str, object]:
    try:
        tomllib = importlib.import_module("tomllib")
    except ImportError:
        return _parse_tool_whypip_fallback(source)

    try:
        document = tomllib.loads(source)
    except (TypeError, ValueError) as error:
        raise PolicyConfigurationError(
            "Invalid TOML configuration: {0}".format(error)
        ) from error

    tool = document.get("tool", {})
    if not isinstance(tool, dict):
        raise PolicyConfigurationError("[tool] must be a TOML table.")
    section = tool.get("whypip", {})
    if not isinstance(section, dict):
        raise PolicyConfigurationError("[tool.whypip] must be a TOML table.")
    values: Dict[str, object] = {}
    for key, value in section.items():
        if key not in _POLICY_KEYS:
            raise PolicyConfigurationError("Unknown [tool.whypip] key {0!r}.".format(key))
        values[key] = value
    return values


def _validate_policy(values: Dict[str, object]) -> Policy:
    max_paths = values.get("max_paths", 256)
    if isinstance(max_paths, bool) or not isinstance(max_paths, int) or max_paths < 1:
        raise PolicyConfigurationError("[tool.whypip].max_paths must be a positive integer.")

    doctor_strict = values.get("doctor_strict", False)
    if not isinstance(doctor_strict, bool):
        raise PolicyConfigurationError("[tool.whypip].doctor_strict must be a boolean.")

    slim_max_mb = values.get("slim_max_mb")
    if slim_max_mb is not None:
        if isinstance(slim_max_mb, bool) or not isinstance(slim_max_mb, (int, float)):
            raise PolicyConfigurationError("[tool.whypip].slim_max_mb must be a finite non-negative number.")
        if not math.isfinite(float(slim_max_mb)) or slim_max_mb < 0:
            raise PolicyConfigurationError("[tool.whypip].slim_max_mb must be a finite non-negative number.")
        slim_max_mb = float(slim_max_mb)

    return Policy(
        max_paths=max_paths,
        doctor_strict=doctor_strict,
        slim_max_mb=slim_max_mb,
    )


def load_policy(
    project_root: Optional[Path] = None,
    config_file: Optional[Path] = None,
) -> Policy:
    if config_file is not None:
        path = Path(config_file).expanduser()
        required = True
    else:
        root = Path.cwd() if project_root is None else Path(project_root)
        path = root / "pyproject.toml"
        required = False

    try:
        source = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if required:
            raise PolicyConfigurationError(
                "Policy configuration file does not exist: {0}".format(path)
            ) from None
        return Policy()
    except (OSError, UnicodeError) as error:
        raise PolicyConfigurationError(
            "Cannot read policy configuration {0}: {1}".format(path, error)
        ) from error

    try:
        values = _parse_tool_whypip(source)
    except PolicyConfigurationError as error:
        raise PolicyConfigurationError("{0}: {1}".format(path, error)) from error
    return _validate_policy(values)
