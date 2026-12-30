from __future__ import annotations

import ast
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


class PolicyConfigurationError(ValueError):
    pass


@dataclass(frozen=True)
class Policy:
    max_paths: int = 256
    doctor_strict: bool = False
    slim_max_mb: Optional[float] = None
    required_distributions: Tuple[str, ...] = ()
    forbidden_distributions: Tuple[str, ...] = ()
    allowed_distributions: Tuple[str, ...] = ()
    max_dependency_depth: Optional[int] = None
    forbid_dependency_cycles: bool = False
    forbid_missing_required_dependencies: bool = False
    forbid_missing_optional_dependencies: bool = False


_POLICY_RULE_KEYS = {
    "required_distributions",
    "forbidden_distributions",
    "allowed_distributions",
}
_POLICY_KEYS = {
    "max_paths",
    "doctor_strict",
    "slim_max_mb",
    "max_dependency_depth",
    "forbid_dependency_cycles",
    "forbid_missing_required_dependencies",
    "forbid_missing_optional_dependencies",
}.union(_POLICY_RULE_KEYS)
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


def _parse_string_array(raw_value: str, key: str) -> Tuple[str, ...]:
    value = raw_value.strip()
    if not value.startswith("[") or not value.endswith("]"):
        raise PolicyConfigurationError(
            "[tool.whypip].{0} must be a TOML array of strings.".format(key)
        )

    source = value[1:-1]
    index = 0
    result: List[str] = []
    expect_value = True
    while index < len(source):
        while index < len(source) and source[index].isspace():
            index += 1
        if index >= len(source):
            break
        if source[index] == ",":
            if expect_value:
                raise PolicyConfigurationError(
                    "[tool.whypip].{0} contains an empty array item.".format(key)
                )
            expect_value = True
            index += 1
            continue
        if not expect_value:
            raise PolicyConfigurationError(
                "[tool.whypip].{0} array items must be comma-separated.".format(key)
            )

        quote = source[index]
        if quote not in ("'", '"'):
            raise PolicyConfigurationError(
                "[tool.whypip].{0} must contain only quoted strings.".format(key)
            )
        start = index
        index += 1
        while index < len(source):
            character = source[index]
            if quote == '"' and character == "\\":
                index += 1
                if index >= len(source):
                    break
                escape = source[index]
                if escape in ("b", "t", "n", "f", "r", "\\", '"'):
                    index += 1
                    continue
                if escape in ("u", "U"):
                    digits = 4 if escape == "u" else 8
                    sequence = source[index + 1 : index + 1 + digits]
                    if len(sequence) != digits or any(
                        item not in "0123456789abcdefABCDEF" for item in sequence
                    ):
                        raise PolicyConfigurationError(
                            "[tool.whypip].{0} contains an invalid Unicode escape.".format(key)
                        )
                    index += digits + 1
                    continue
                raise PolicyConfigurationError(
                    "[tool.whypip].{0} contains an unsupported TOML string escape.".format(
                        key
                    )
                )
            if character == quote:
                index += 1
                break
            if character in "\r\n":
                raise PolicyConfigurationError(
                    "[tool.whypip].{0} strings must not contain literal newlines.".format(
                        key
                    )
                )
            index += 1
        else:
            raise PolicyConfigurationError(
                "[tool.whypip].{0} contains an unterminated string.".format(key)
            )

        raw_string = source[start:index]
        if quote == "'":
            item = raw_string[1:-1]
        else:
            try:
                item = ast.literal_eval(raw_string)
            except (SyntaxError, ValueError) as error:
                raise PolicyConfigurationError(
                    "[tool.whypip].{0} contains an invalid TOML basic string.".format(
                        key
                    )
                ) from error
        if not item.strip():
            raise PolicyConfigurationError(
                "[tool.whypip].{0} must contain only non-empty strings.".format(key)
            )
        result.append(item.strip())
        expect_value = False

    return tuple(result)


def _array_balance(value: str) -> int:
    quote: Optional[str] = None
    escaped = False
    depth = 0
    for character in value:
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
            continue
        if quote is None:
            if character == "[":
                depth += 1
            elif character == "]":
                depth -= 1
    return depth

def _parse_tool_whypip_fallback(source: str) -> Dict[str, object]:
    section = ""
    values: Dict[str, object] = {}
    found = False
    source_lines = source.splitlines()
    line_index = 0
    while line_index < len(source_lines):
        line_number = line_index + 1
        line = _strip_comment(source_lines[line_index]).strip()
        line_index += 1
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
        if key in _POLICY_RULE_KEYS:
            array_value = raw_value.strip()
            while _array_balance(array_value) > 0 and line_index < len(source_lines):
                next_line = _strip_comment(source_lines[line_index]).strip()
                line_index += 1
                array_value += "\n" + next_line
            if _array_balance(array_value) != 0:
                raise PolicyConfigurationError(
                    "Unterminated array for [tool.whypip].{0}.".format(key)
                )
            values[key] = _parse_string_array(array_value, key)
        else:
            values[key] = _parse_scalar(raw_value, key)
    if not found:
        return {}
    return values


def _parse_tool_whypip(source: str) -> Dict[str, object]:
    """Parse supported scalar values and string arrays without a TOML runtime module."""
    return _parse_tool_whypip_fallback(source)



def _validate_distribution_rules(values: object, key: str) -> Tuple[str, ...]:
    if not isinstance(values, tuple) or any(
        not isinstance(item, str) for item in values
    ):
        raise PolicyConfigurationError(
            "[tool.whypip].{0} must be an array of strings.".format(key)
        )
    from whypip.graph import GraphBuildError, parse_requirement
    from whypip.markers import marker_references_extra, parse_marker

    validated: List[str] = []
    for index, raw_rule in enumerate(values):
        try:
            requirement = parse_requirement(raw_rule)
        except (GraphBuildError, TypeError, ValueError) as error:
            raise PolicyConfigurationError(
                "[tool.whypip].{0}[{1}] is not a valid requirement: {2}".format(
                    key, index, error
                )
            ) from error
        if requirement.extras:
            raise PolicyConfigurationError(
                "[tool.whypip].{0}[{1}] must target a distribution, not package extras.".format(
                    key, index
                )
            )
        if requirement.url is not None:
            raise PolicyConfigurationError(
                "[tool.whypip].{0}[{1}] must not use a direct URL.".format(
                    key, index
                )
            )
        if requirement.marker is not None:
            try:
                expression = parse_marker(requirement.marker)
            except ValueError as error:
                raise PolicyConfigurationError(
                    "[tool.whypip].{0}[{1}] has an invalid environment marker: {2}".format(
                        key, index, error
                    )
                ) from error
            if marker_references_extra(expression):
                raise PolicyConfigurationError(
                    "[tool.whypip].{0}[{1}] may not reference the 'extra' marker because selected extras are unknown.".format(
                        key, index
                    )
                )
        validated.append(raw_rule)
    return tuple(validated)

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

    max_dependency_depth = values.get("max_dependency_depth")
    if max_dependency_depth is not None:
        if (
            isinstance(max_dependency_depth, bool)
            or not isinstance(max_dependency_depth, int)
            or max_dependency_depth < 1
        ):
            raise PolicyConfigurationError(
                "[tool.whypip].max_dependency_depth must be a positive integer."
            )

    forbid_dependency_cycles = values.get("forbid_dependency_cycles", False)
    if not isinstance(forbid_dependency_cycles, bool):
        raise PolicyConfigurationError(
            "[tool.whypip].forbid_dependency_cycles must be a boolean."
        )

    forbid_missing_required_dependencies = values.get(
        "forbid_missing_required_dependencies", False
    )
    if not isinstance(forbid_missing_required_dependencies, bool):
        raise PolicyConfigurationError(
            "[tool.whypip].forbid_missing_required_dependencies must be a boolean."
        )

    forbid_missing_optional_dependencies = values.get(
        "forbid_missing_optional_dependencies", False
    )
    if not isinstance(forbid_missing_optional_dependencies, bool):
        raise PolicyConfigurationError(
            "[tool.whypip].forbid_missing_optional_dependencies must be a boolean."
        )

    required_distributions = _validate_distribution_rules(
        values.get("required_distributions", ()),
        "required_distributions",
    )
    forbidden_distributions = _validate_distribution_rules(
        values.get("forbidden_distributions", ()),
        "forbidden_distributions",
    )
    allowed_distributions = _validate_distribution_rules(
        values.get("allowed_distributions", ()),
        "allowed_distributions",
    )
    if "allowed_distributions" in values and not allowed_distributions:
        raise PolicyConfigurationError(
            "[tool.whypip].allowed_distributions must contain at least one rule when configured."
        )

    return Policy(
        max_paths=max_paths,
        doctor_strict=doctor_strict,
        slim_max_mb=slim_max_mb,
        required_distributions=required_distributions,
        forbidden_distributions=forbidden_distributions,
        allowed_distributions=allowed_distributions,
        max_dependency_depth=max_dependency_depth,
        forbid_dependency_cycles=forbid_dependency_cycles,
        forbid_missing_required_dependencies=forbid_missing_required_dependencies,
        forbid_missing_optional_dependencies=forbid_missing_optional_dependencies,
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
