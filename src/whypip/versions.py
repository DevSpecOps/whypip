from __future__ import annotations

import re
from dataclasses import dataclass
from functools import total_ordering
from typing import Optional, Tuple, Union


class InvalidVersion(ValueError):
    """Raised when a version string does not follow PEP 440."""


class InvalidSpecifier(ValueError):
    """Raised when a version specifier does not follow PEP 440."""


def _parse_integer(value: str) -> int:
    result = 0
    for offset in range(0, len(value), 1000):
        chunk = value[offset : offset + 1000]
        result = result * (10 ** len(chunk)) + int(chunk)
    return result


def _format_integer(value: int) -> str:
    if value == 0:
        return "0"
    chunks = []
    base = 10 ** 1000
    while value:
        value, remainder = divmod(value, base)
        chunks.append(remainder)
    return str(chunks[-1]) + "".join(
        str(chunk).zfill(1000) for chunk in reversed(chunks[:-1])
    )


_VERSION_PATTERN = re.compile(
    r"""
    ^\s*v?
    (?:(?P<epoch>[0-9]+)!)?
    (?P<release>[0-9]+(?:\.[0-9]+)*)
    (?P<pre>
        [._-]?
        (?P<pre_label>alpha|a|beta|b|preview|pre|c|rc)
        [._-]?
        (?P<pre_number>[0-9]+)?
    )?
    (?P<post>
        -(?P<post_number_one>[0-9]+)
        |
        [._-]?(?P<post_label>post|rev|r)[._-]?(?P<post_number_two>[0-9]+)?
    )?
    (?P<dev>[._-]?dev[._-]?(?P<dev_number>[0-9]+)?)?
    (?:\+(?P<local>[a-z0-9]+(?:[._-][a-z0-9]+)*))?
    \s*$
    """,
    re.IGNORECASE | re.VERBOSE | re.ASCII,
)
_SPECIFIER_PATTERN = re.compile(r"^(===|~=|==|!=|<=|>=|<|>)\s*(\S(?:.*\S)?)$")
_LOCAL_SEPARATOR_PATTERN = re.compile(r"[._-]+")


@total_ordering
@dataclass(frozen=True, eq=False)
class Version:
    """A normalized PEP 440 version with total ordering."""

    epoch: int
    release: Tuple[int, ...]
    pre: Optional[Tuple[str, int]]
    post: Optional[int]
    dev: Optional[int]
    local: Optional[Tuple[Union[int, str], ...]]

    def __init__(self, value: str) -> None:
        if not isinstance(value, str):
            raise InvalidVersion("Version must be a string")
        match = _VERSION_PATTERN.fullmatch(value)
        if match is None:
            raise InvalidVersion("Invalid PEP 440 version: {0!r}".format(value))

        pre_label = match.group("pre_label")
        pre_number = _parse_integer(match.group("pre_number") or "0")
        if pre_label is None:
            pre = None
        else:
            normalized_label = pre_label.lower()
            if normalized_label in ("alpha", "a"):
                normalized_label = "a"
            elif normalized_label in ("beta", "b"):
                normalized_label = "b"
            else:
                normalized_label = "rc"
            pre = (normalized_label, pre_number)

        post_number = match.group("post_number_one") or match.group("post_number_two")
        post = (_parse_integer(post_number or "0") if match.group("post") is not None else None)
        dev_number = match.group("dev_number")
        dev = (_parse_integer(dev_number or "0") if match.group("dev") is not None else None)
        local_value = match.group("local")
        local: Optional[Tuple[Union[int, str], ...]]
        if local_value is None:
            local = None
        else:
            local = tuple(
                _parse_integer(part) if part.isdigit() else part.lower()
                for part in _LOCAL_SEPARATOR_PATTERN.split(local_value)
            )

        object.__setattr__(self, "epoch", _parse_integer(match.group("epoch") or "0"))
        object.__setattr__(
            self,
            "release",
            tuple(_parse_integer(part) for part in match.group("release").split(".")),
        )
        object.__setattr__(self, "pre", pre)
        object.__setattr__(self, "post", post)
        object.__setattr__(self, "dev", dev)
        object.__setattr__(self, "local", local)

    @property
    def is_prerelease(self) -> bool:
        return self.pre is not None or self.dev is not None

    @property
    def is_postrelease(self) -> bool:
        return self.post is not None

    @property
    def is_devrelease(self) -> bool:
        return self.dev is not None

    def _key(self) -> Tuple[object, ...]:
        release = list(self.release)
        while len(release) > 1 and release[-1] == 0:
            release.pop()

        if self.pre is None:
            pre_key: Tuple[int, int] = (-1, 0) if self.dev is not None and self.post is None else (3, 0)
        else:
            pre_order = {"a": 0, "b": 1, "rc": 2}[self.pre[0]]
            pre_key = (pre_order, self.pre[1])

        post_key = -1 if self.post is None else self.post
        dev_key = float("inf") if self.dev is None else self.dev
        if self.local is None:
            local_key: Tuple[Tuple[int, object], ...] = ((-1, ""),)
        else:
            local_key = tuple(
                (1, part) if isinstance(part, int) else (0, part)
                for part in self.local
            )
        return (
            self.epoch,
            tuple(release),
            pre_key,
            post_key,
            dev_key,
            local_key,
        )

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() == other._key()

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._key() < other._key()

    def __hash__(self) -> int:
        return hash(self._key())

    def __str__(self) -> str:
        value = "" if self.epoch == 0 else "{0}!".format(_format_integer(self.epoch))
        value += ".".join(_format_integer(part) for part in self.release)
        if self.pre is not None:
            value += "{0}{1}".format(self.pre[0], _format_integer(self.pre[1]))
        if self.post is not None:
            value += ".post{0}".format(_format_integer(self.post))
        if self.dev is not None:
            value += ".dev{0}".format(_format_integer(self.dev))
        if self.local is not None:
            value += "+" + ".".join(
                _format_integer(part) if isinstance(part, int) else part
                for part in self.local
            )
        return value

    def __repr__(self) -> str:
        return "<Version({0!r})>".format(str(self))


@dataclass(frozen=True)
class Specifier:
    operator: str
    version: str
    parsed_version: Optional[Version]
    wildcard_release: Optional[Tuple[int, Tuple[int, ...]]]

    def __init__(self, value: str) -> None:
        if not isinstance(value, str):
            raise InvalidSpecifier("Specifier must be a string")
        match = _SPECIFIER_PATTERN.fullmatch(value.strip())
        if match is None:
            raise InvalidSpecifier("Invalid PEP 440 specifier: {0!r}".format(value))
        operator, raw_version = match.groups()
        raw_version = raw_version.strip()
        if not raw_version:
            raise InvalidSpecifier("Specifier version must not be empty")

        parsed_version: Optional[Version] = None
        wildcard_release: Optional[Tuple[int, Tuple[int, ...]]] = None
        if operator == "==" or operator == "!=":
            if raw_version.endswith(".*"):
                prefix = raw_version[:-2]
                try:
                    parsed = Version(prefix)
                except InvalidVersion as error:
                    raise InvalidSpecifier(str(error)) from error
                if parsed.pre is not None or parsed.post is not None or parsed.dev is not None or parsed.local is not None:
                    raise InvalidSpecifier("Wildcard specifiers may only use epoch and release segments")
                wildcard_release = (parsed.epoch, parsed.release)
            else:
                try:
                    parsed_version = Version(raw_version)
                except InvalidVersion as error:
                    raise InvalidSpecifier(str(error)) from error
        elif operator == "===" :
            parsed_version = None
        else:
            try:
                parsed_version = Version(raw_version)
            except InvalidVersion as error:
                raise InvalidSpecifier(str(error)) from error
            if parsed_version.local is not None:
                raise InvalidSpecifier("Local versions are not permitted with {0}".format(operator))
            if operator == "~=" and len(parsed_version.release) < 2:
                raise InvalidSpecifier("Compatible release specifiers require at least two release segments")

        object.__setattr__(self, "operator", operator)
        object.__setattr__(self, "version", raw_version)
        object.__setattr__(self, "parsed_version", parsed_version)
        object.__setattr__(self, "wildcard_release", wildcard_release)

    def contains(self, candidate: Union[str, Version]) -> bool:
        raw_candidate = str(candidate)
        if self.operator == "===":
            return raw_candidate.lower() == self.version.lower()
        try:
            version = candidate if isinstance(candidate, Version) else Version(candidate)
        except InvalidVersion:
            return False

        if self.wildcard_release is not None:
            epoch, release = self.wildcard_release
            candidate_release = version.release + (0,) * max(0, len(release) - len(version.release))
            matches = version.epoch == epoch and candidate_release[: len(release)] == release
            return matches if self.operator == "==" else not matches

        spec_version = self.parsed_version
        if spec_version is None:
            return False
        operator = self.operator

        if operator in ("==", "!="):
            left = version
            if spec_version.local is None and left.local is not None:
                left = _without_local(left)
            matches = left == spec_version
            return matches if operator == "==" else not matches

        if operator == ">=":
            return version >= spec_version
        if operator == "<=":
            candidate_for_comparison = (
                _without_local(version) if spec_version.local is None else version
            )
            return candidate_for_comparison <= spec_version
        if operator == "<":
            if version >= spec_version:
                return False
            if version.epoch == spec_version.epoch and version.release == spec_version.release:
                if (
                    spec_version.pre is None
                    and spec_version.post is None
                    and version.is_prerelease
                ):
                    return False
                if (
                    spec_version.post is not None
                    and version.post == spec_version.post
                    and version.dev is not None
                ):
                    return False
            return True
        if operator == ">":
            if version <= spec_version:
                return False
            if (
                spec_version.local is None
                and version.local is not None
                and _without_local(version) == spec_version
            ):
                return False
            if version.epoch == spec_version.epoch and version.release == spec_version.release:
                if spec_version.pre is None and spec_version.post is None:
                    if version.is_prerelease or version.post is not None:
                        return False
            return True
        if operator == "~=":
            upper_release = list(spec_version.release[:-1])
            upper_release[-1] += 1
            upper = Version(
                ("{0}!".format(_format_integer(spec_version.epoch)) if spec_version.epoch else "")
                + ".".join(_format_integer(part) for part in upper_release)
            )
            return version >= spec_version and _less_than(version, upper)
        return False

    def __str__(self) -> str:
        return "{0}{1}".format(self.operator, self.version)


def _without_local(version: Version) -> Version:
    return Version(
        ("{0}!".format(_format_integer(version.epoch)) if version.epoch else "")
        + ".".join(_format_integer(part) for part in version.release)
        + _pre_text(version)
        + _post_text(version)
        + _dev_text(version)
    )


def _pre_text(version: Version) -> str:
    return "" if version.pre is None else "{0}{1}".format(version.pre[0], _format_integer(version.pre[1]))


def _post_text(version: Version) -> str:
    return "" if version.post is None else ".post{0}".format(_format_integer(version.post))


def _dev_text(version: Version) -> str:
    return "" if version.dev is None else ".dev{0}".format(_format_integer(version.dev))


def _less_than(candidate: Version, upper: Version) -> bool:
    if candidate >= upper:
        return False
    if candidate.epoch == upper.epoch and candidate.release == upper.release:
        if upper.pre is None and candidate.is_prerelease:
            return False
    return True


@dataclass(frozen=True)
class SpecifierSet:
    specifiers: Tuple[Specifier, ...]

    def __init__(self, value: str = "") -> None:
        if not isinstance(value, str):
            raise InvalidSpecifier("Specifier set must be a string")
        parts = [part.strip() for part in value.split(",")]
        parsed = tuple(Specifier(part) for part in parts if part)
        object.__setattr__(self, "specifiers", parsed)

    def contains(self, candidate: Union[str, Version]) -> bool:
        return all(specifier.contains(candidate) for specifier in self.specifiers)

    def __contains__(self, candidate: Union[str, Version]) -> bool:
        return self.contains(candidate)

    def __str__(self) -> str:
        return ",".join(str(specifier) for specifier in self.specifiers)
