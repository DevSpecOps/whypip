from __future__ import annotations

import ast
import os
import platform
import re
import sys
from dataclasses import dataclass
from functools import total_ordering
from typing import Dict, Mapping, Optional, Tuple, cast


class MarkerSyntaxError(ValueError):
    pass


@dataclass(frozen=True)
class _Token:
    kind: str
    value: str
    position: int


@total_ordering
@dataclass(frozen=True)
class _VersionKey:
    epoch: int
    release: Tuple[int, ...]
    pre: Tuple[int, int]
    post: int
    dev: Optional[int]
    local: Tuple[str, ...]

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, _VersionKey):
            return NotImplemented
        left_dev = (1, 0) if self.dev is None else (0, self.dev)
        right_dev = (1, 0) if other.dev is None else (0, other.dev)
        return (
            self.epoch,
            self.release,
            self.pre,
            self.post,
            left_dev,
            self.local,
        ) < (
            other.epoch,
            other.release,
            other.pre,
            other.post,
            right_dev,
            other.local,
        )


_VARIABLES = {
    "python_version",
    "python_full_version",
    "os_name",
    "sys_platform",
    "platform_release",
    "platform_system",
    "platform_version",
    "platform_machine",
    "platform_python_implementation",
    "implementation_name",
    "implementation_version",
    "extra",
}
_VERSION_VARIABLES = {
    "python_version",
    "python_full_version",
    "implementation_version",
}
_TOKEN_PATTERN = re.compile(
    r"""(?P<space>\s+)|(?P<operator>===|~=|==|!=|<=|>=|<|>)|"""
    r"""(?P<left>\()|(?P<right>\))|"""
    r"""(?P<string>'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*")|"""
    r"""(?P<identifier>[A-Za-z_][A-Za-z0-9_]*)"""
)
_VERSION_PATTERN = re.compile(
    r"""
    ^\s*v?
    (?:(?P<epoch>[0-9]+)!)?
    (?P<release>[0-9]+(?:\.[0-9]+)*)
    (?:[-_.]?(?P<pre_label>alpha|a|beta|b|preview|pre|c|rc)[-_.]?(?P<pre_number>[0-9]+)?)?
    (?:-(?P<post_number_one>[0-9]+)|[-_.]?(?:post|rev|r)[-_.]?(?P<post_number_two>[0-9]+)?)?
    (?:[-_.]?dev[-_.]?(?P<dev_number>[0-9]+)?)?
    (?:\+(?P<local>[a-z0-9]+(?:[-_.][a-z0-9]+)*))?
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE,
)


class _Parser:
    def __init__(self, source: str) -> None:
        self.source = source
        self.tokens = self._tokenize(source)
        self.index = 0

    @staticmethod
    def _tokenize(source: str) -> Tuple[_Token, ...]:
        tokens = []
        position = 0
        while position < len(source):
            match = _TOKEN_PATTERN.match(source, position)
            if match is None:
                raise MarkerSyntaxError(
                    "Unexpected character at marker position {0}".format(position)
                )
            kind = match.lastgroup
            value = match.group(0)
            if kind != "space":
                tokens.append(_Token(cast(str, kind), value, position))
            position = match.end()
        if not tokens:
            raise MarkerSyntaxError("Environment marker is empty")
        return tuple(tokens)

    def _peek(self) -> Optional[_Token]:
        if self.index >= len(self.tokens):
            return None
        return self.tokens[self.index]

    def _take(self) -> _Token:
        token = self._peek()
        if token is None:
            raise MarkerSyntaxError("Unexpected end of environment marker")
        self.index += 1
        return token

    def _keyword(self, value: str) -> bool:
        token = self._peek()
        return token is not None and token.kind == "identifier" and token.value.lower() == value

    def parse(self) -> Tuple[object, ...]:
        expression = self._parse_or()
        if self._peek() is not None:
            token = cast(_Token, self._peek())
            raise MarkerSyntaxError(
                "Unexpected token {0!r} at marker position {1}".format(
                    token.value, token.position
                )
            )
        return expression

    def _parse_or(self) -> Tuple[object, ...]:
        expression = self._parse_and()
        while self._keyword("or"):
            self._take()
            expression = ("or", expression, self._parse_and())
        return expression

    def _parse_and(self) -> Tuple[object, ...]:
        expression = self._parse_atom()
        while self._keyword("and"):
            self._take()
            expression = ("and", expression, self._parse_atom())
        return expression

    def _parse_atom(self) -> Tuple[object, ...]:
        token = self._peek()
        if token is not None and token.kind == "left":
            self._take()
            expression = self._parse_or()
            closing = self._take()
            if closing.kind != "right":
                raise MarkerSyntaxError(
                    "Expected ')' at marker position {0}".format(closing.position)
                )
            return expression
        left = self._parse_operand()
        operator_token = self._take()
        if operator_token.kind == "operator":
            operator = operator_token.value
        elif operator_token.kind == "identifier" and operator_token.value.lower() == "in":
            operator = "in"
        elif operator_token.kind == "identifier" and operator_token.value.lower() == "not":
            following = self._take()
            if following.kind != "identifier" or following.value.lower() != "in":
                raise MarkerSyntaxError(
                    "Expected 'in' after 'not' at marker position {0}".format(
                        following.position
                    )
                )
            operator = "not in"
        else:
            raise MarkerSyntaxError(
                "Expected comparison operator at marker position {0}".format(
                    operator_token.position
                )
            )
        right = self._parse_operand()
        return ("compare", left, operator, right)

    def _parse_operand(self) -> Tuple[str, str]:
        token = self._take()
        if token.kind == "string":
            try:
                value = ast.literal_eval(token.value)
            except (SyntaxError, ValueError) as error:
                raise MarkerSyntaxError("Invalid quoted marker value") from error
            if not isinstance(value, str):
                raise MarkerSyntaxError("Marker values must be strings")
            return ("string", value)
        if token.kind == "identifier":
            variable = token.value
            if variable not in _VARIABLES:
                raise MarkerSyntaxError(
                    "Unknown environment marker variable: {0}".format(token.value)
                )
            return ("variable", variable)
        raise MarkerSyntaxError(
            "Expected marker variable or quoted string at position {0}".format(
                token.position
            )
        )


def default_environment() -> Dict[str, str]:
    implementation = sys.implementation.version
    implementation_version = "{0}.{1}.{2}".format(
        implementation.major, implementation.minor, implementation.micro
    )
    if implementation.releaselevel != "final":
        suffixes = {"alpha": "a", "beta": "b", "candidate": "rc"}
        implementation_version += suffixes.get(
            implementation.releaselevel, ""
        ) + str(implementation.serial)
    return {
        "python_version": "{0}.{1}".format(sys.version_info.major, sys.version_info.minor),
        "python_full_version": platform.python_version(),
        "os_name": os.name,
        "sys_platform": sys.platform,
        "platform_release": platform.release(),
        "platform_system": platform.system(),
        "platform_version": platform.version(),
        "platform_machine": platform.machine(),
        "platform_python_implementation": platform.python_implementation(),
        "implementation_name": sys.implementation.name,
        "implementation_version": implementation_version,
        "extra": "",
    }


def parse_marker(source: str) -> Tuple[object, ...]:
    if not isinstance(source, str) or not source.strip():
        raise MarkerSyntaxError("Environment marker must be a non-empty string")
    return _Parser(source).parse()


def marker_references_extra(expression: Tuple[object, ...]) -> bool:
    kind = expression[0]
    if kind in ("and", "or"):
        return marker_references_extra(cast(Tuple[object, ...], expression[1])) or marker_references_extra(
            cast(Tuple[object, ...], expression[2])
        )
    if kind == "compare":
        left = cast(Tuple[str, str], expression[1])
        right = cast(Tuple[str, str], expression[3])
        return (left[0] == "variable" and left[1] == "extra") or (
            right[0] == "variable" and right[1] == "extra"
        )
    return False


def _version_key(value: str) -> _VersionKey:
    match = _VERSION_PATTERN.match(value)
    if match is None:
        raise ValueError("Not a PEP 440 version: {0}".format(value))
    release = [int(part) for part in match.group("release").split(".")]
    while len(release) > 1 and release[-1] == 0:
        release.pop()
    pre_label = match.group("pre_label")
    pre_number = int(match.group("pre_number") or "0")
    if pre_label is None:
        pre = (-1, 0) if match.group("dev_number") is not None and match.group(
            "post_number_one"
        ) is None and match.group("post_number_two") is None else (3, 0)
    else:
        normalized = pre_label.lower()
        level = 0 if normalized in ("a", "alpha") else 1 if normalized in (
            "b", "beta"
        ) else 2
        pre = (level, pre_number)
    post_value = match.group("post_number_one") or match.group("post_number_two")
    post = int(post_value) if post_value is not None else -1
    dev_value = match.group("dev_number")
    dev = int(dev_value) if dev_value is not None else None
    local_value = match.group("local")
    local_parts = []
    if local_value is None:
        local_parts.append("0")
    else:
        local_parts.append("1")
        for part in re.split(r"[-_.]", local_value.lower()):
            if part.isdigit():
                number = str(int(part))
                local_parts.append("1:{0:010d}:{1}".format(len(number), number))
            else:
                local_parts.append("0:{0}".format(part))
    return _VersionKey(
        epoch=int(match.group("epoch") or "0"),
        release=tuple(release),
        pre=pre,
        post=post,
        dev=dev,
        local=tuple(local_parts),
    )


def _invert(operator: str) -> str:
    return {
        "<": ">",
        "<=": ">=",
        ">": "<",
        ">=": "<=",
    }.get(operator, operator)


def _compare_versions(left: str, operator: str, right: str) -> bool:
    if operator == "===":
        return left.lower() == right.lower()

    if operator in ("==", "!=") and right.endswith(".*"):
        right_match = _VERSION_PATTERN.match(right[:-2])
        if right_match is None:
            raise ValueError("Invalid PEP 440 wildcard version: {0}".format(right))
        if (
            right_match.group("pre_label") is not None
            or right_match.group("post_number_one") is not None
            or right_match.group("post_number_two") is not None
            or right_match.group("dev_number") is not None
            or right_match.group("local") is not None
        ):
            raise ValueError("Invalid PEP 440 wildcard version: {0}".format(right))
        candidate_match = _VERSION_PATTERN.match(left)
        if candidate_match is None:
            return False
        spec_epoch = int(right_match.group("epoch") or "0")
        candidate_epoch = int(candidate_match.group("epoch") or "0")
        spec_release = tuple(
            int(part) for part in right_match.group("release").split(".")
        )
        candidate_release = [
            int(part) for part in candidate_match.group("release").split(".")
        ]
        candidate_release.extend(
            [0] * max(0, len(spec_release) - len(candidate_release))
        )
        matches = (
            spec_epoch == candidate_epoch
            and tuple(candidate_release[: len(spec_release)]) == spec_release
        )
        return matches if operator == "==" else not matches

    right_match = _VERSION_PATTERN.match(right)
    if right_match is None:
        raise ValueError("Invalid PEP 440 comparison version: {0}".format(right))
    if operator in ("<", "<=", ">", ">=") and right_match.group("local") is not None:
        raise ValueError("Local versions are not valid with {0}".format(operator))
    if operator == "~=" and right_match.group("local") is not None:
        raise ValueError("Local versions are not valid with ~=")

    right_key = _version_key(right)
    try:
        left_key = _version_key(left)
    except ValueError:
        return False

    if operator in ("==", "!="):
        if right_match.group("local") is None:
            left_key = _VersionKey(
                left_key.epoch,
                left_key.release,
                left_key.pre,
                left_key.post,
                left_key.dev,
                ("0",),
            )
        equal = left_key == right_key
        return equal if operator == "==" else not equal

    if operator == ">=":
        return left_key >= right_key

    if operator == "<=":
        if right_match.group("local") is None:
            left_key = _VersionKey(
                left_key.epoch,
                left_key.release,
                left_key.pre,
                left_key.post,
                left_key.dev,
                ("0",),
            )
        return left_key <= right_key

    if operator == "<":
        is_prerelease = (
            right_match.group("pre_label") is not None
            or right_match.group("dev_number") is not None
        )
        upper_key = right_key
        if not is_prerelease:
            upper_key = _VersionKey(
                right_key.epoch,
                right_key.release,
                (-1, 0) if right_key.post == -1 else right_key.pre,
                right_key.post,
                0,
                ("0",),
            )
        return left_key < upper_key

    if operator == ">":
        if right_key.dev is not None:
            lower_key = _VersionKey(
                right_key.epoch,
                right_key.release,
                right_key.pre,
                right_key.post,
                right_key.dev + 1,
                ("0",),
            )
            return left_key >= lower_key
        if right_key.post >= 0:
            lower_key = _VersionKey(
                right_key.epoch,
                right_key.release,
                right_key.pre,
                right_key.post + 1,
                0,
                ("0",),
            )
            return left_key >= lower_key
        same_release = (
            left_key.epoch == right_key.epoch
            and left_key.release == right_key.release
        )
        return left_key > right_key and (
            not same_release or left_key.pre != right_key.pre
        )

    if operator == "~=":
        release = [
            int(part) for part in right_match.group("release").split(".")
        ]
        if len(release) < 2:
            raise ValueError(
                "Compatible release markers require at least two release segments"
            )
        upper = release[:-1]
        upper[-1] += 1
        upper_key = _VersionKey(
            epoch=right_key.epoch,
            release=tuple(upper),
            pre=(-1, 0),
            post=-1,
            dev=0,
            local=("0",),
        )
        return left_key >= right_key and left_key < upper_key

    raise ValueError("Unsupported version comparison operator: {0}".format(operator))


def _fallback_version_comparison(left: str, operator: str, right: str) -> bool:
    if operator in ("<", ">"):
        return False
    if operator in ("==", "<=", ">="):
        return left == right
    if operator == "!=":
        return left != right
    if operator == "~=":
        raise MarkerSyntaxError("Undefined compatible-release comparison")
    raise MarkerSyntaxError(
        "Undefined version comparison operator: {0}".format(operator)
    )


def _canonicalize_extra(value: str) -> str:
    return re.sub(r"[-_.]+", "-", value).lower()


def _evaluate(expression: Tuple[object, ...], environment: Mapping[str, str]) -> bool:
    kind = expression[0]
    if kind == "and":
        return _evaluate(cast(Tuple[object, ...], expression[1]), environment) and _evaluate(
            cast(Tuple[object, ...], expression[2]), environment
        )
    if kind == "or":
        return _evaluate(cast(Tuple[object, ...], expression[1]), environment) or _evaluate(
            cast(Tuple[object, ...], expression[2]), environment
        )
    if kind != "compare":
        raise MarkerSyntaxError("Invalid parsed environment marker")
    left_operand = cast(Tuple[str, str], expression[1])
    operator = cast(str, expression[2])
    right_operand = cast(Tuple[str, str], expression[3])
    left = environment[left_operand[1]] if left_operand[0] == "variable" else left_operand[1]
    right = environment[right_operand[1]] if right_operand[0] == "variable" else right_operand[1]
    if (left_operand == ("variable", "extra")) or (
        right_operand == ("variable", "extra")
    ):
        left = _canonicalize_extra(left)
        right = _canonicalize_extra(right)
    if operator in ("in", "not in"):
        result = left in right
        return not result if operator == "not in" else result
    version_comparison = (
        left_operand[0] == "variable" and left_operand[1] in _VERSION_VARIABLES
    ) or (
        right_operand[0] == "variable" and right_operand[1] in _VERSION_VARIABLES
    )
    if version_comparison:
        if right_operand[0] == "variable" and left_operand[0] != "variable":
            try:
                return _compare_versions(right, _invert(operator), left)
            except ValueError:
                return _fallback_version_comparison(left, operator, right)
        else:
            try:
                return _compare_versions(left, operator, right)
            except ValueError:
                return _fallback_version_comparison(left, operator, right)
    if operator == "===":
        return left == right
    return {
        "==": left == right,
        "!=": left != right,
        "<": left < right,
        "<=": left <= right,
        ">": left > right,
        ">=": left >= right,
        "~=": left.startswith(right),
    }[operator]


def evaluate_marker(
    source: str,
    environment: Optional[Mapping[str, str]] = None,
) -> bool:
    values = default_environment()
    if environment is not None:
        values.update(environment)
    missing = _VARIABLES.difference(values)
    if missing:
        raise MarkerSyntaxError(
            "Missing environment marker values: {0}".format(", ".join(sorted(missing)))
        )
    expression = parse_marker(source)
    return _evaluate(expression, values)
