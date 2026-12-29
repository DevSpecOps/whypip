import itertools

import pytest
from packaging.specifiers import InvalidSpecifier as PackagingInvalidSpecifier
from packaging.specifiers import SpecifierSet as PackagingSpecifierSet
from packaging.version import Version as PackagingVersion

from whypip.versions import InvalidSpecifier, InvalidVersion, SpecifierSet, Version


@pytest.mark.parametrize(
    "raw,normalized",
    [
        ("1.0", "1.0"),
        ("v1.0", "1.0"),
        ("1.0.0", "1.0.0"),
        ("1.0alpha1", "1.0a1"),
        ("1.0beta2", "1.0b2"),
        ("1.0preview3", "1.0rc3"),
        ("1.0c1", "1.0rc1"),
        ("1.0-1", "1.0.post1"),
        ("1.0post", "1.0.post0"),
        ("1.0dev", "1.0.dev0"),
        ("2!1.0+ABC_def", "2!1.0+abc.def"),
    ],
)
def test_versions_normalize_like_packaging(raw, normalized):
    parsed = Version(raw)
    assert str(parsed) == normalized
    assert str(PackagingVersion(raw)) == normalized


def test_version_ordering_matches_packaging():
    values = [
        "1.0.dev0",
        "1.0.dev1",
        "1.0a0.dev0",
        "1.0a1",
        "1.0a1.post1",
        "1.0b1",
        "1.0rc1",
        "1.0",
        "1.0+abc",
        "1.0+1",
        "1.0.post0.dev0",
        "1.0.post0",
        "1.0.post1.dev0",
        "1.0.post1",
        "1.0.1.dev0",
        "1.0.1",
        "2!0.1",
    ]
    parsed = [Version(value) for value in values]
    reference = [PackagingVersion(value) for value in values]
    for left, right in itertools.product(range(len(values)), repeat=2):
        assert (parsed[left] < parsed[right]) == (reference[left] < reference[right])
        assert (parsed[left] == parsed[right]) == (reference[left] == reference[right])


@pytest.mark.parametrize(
    "value",
    ["", "abc", "1..0", "1.0+", "1.0..dev1", "1!", "1.0+local..part"],
)
def test_invalid_versions_are_rejected(value):
    with pytest.raises(InvalidVersion):
        Version(value)
    with pytest.raises(ValueError):
        PackagingVersion(value)


@pytest.mark.parametrize(
    "candidate,specifier",
    [
        ("1.0", ">=1.0"),
        ("1.0+abc", "==1.0"),
        ("1.0+abc", ">1.0"),
        ("1.0+abc", ">=1.0"),
        ("1.0.post1", ">1.0"),
        ("1.0.post1.dev0", "<1.0.post1"),
        ("1.0a1", "<1.0"),
        ("1.0rc1", "<=1.0"),
        ("1.1a1", ">=1.0"),
        ("1.0+abc", "===1.0+abc"),
        ("1.2.9", "~=1.2"),
        ("1.3.0", "~=1.2.3"),
        ("1.2.3", "==1.2.*"),
        ("1.3.0", "!=1.2.*"),
        ("1!1.2.3", "==1!1.2.*"),
        ("1.2.3+local.1", "==1.2.3"),
    ],
)
def test_specifier_contains_matches_packaging(candidate, specifier):
    actual = SpecifierSet(specifier).contains(candidate)
    expected = PackagingSpecifierSet(specifier).contains(candidate)
    assert actual == expected


def test_specifier_differential_matrix():
    versions = [
        "0.1", "0.1.dev0", "0.1a1", "0.1b1", "0.1rc1", "0.1.post0", "0.1.post1",
        "1.0.dev0", "1.0a1.dev0", "1.0a1", "1.0a1.post1", "1.0b1", "1.0rc1",
        "1.0", "1.0+abc", "1.0+1", "1.0.post0.dev0", "1.0.post0", "1.0.post1.dev0",
        "1.0.post1", "1.0.post1+abc", "1.0.1.dev0", "1.0.1", "1.1.dev0", "1.1a1",
        "1.1", "1.2.0", "2.0", "2!0.1",
    ]
    specs = [
        "==0.1", "!=0.1", "==0.1.*", "!=0.1.*", "<0.1", "<=0.1", ">0.1", ">=0.1",
        "~=0.1.0", "==1.0", "!=1.0", "==1.0.*", "!=1.0.*", "<1.0", "<=1.0", ">1.0",
        ">=1.0", "~=1.0", "~=1.0.0", "==1.0+abc", "==1.0+1", "<1.0.post1", ">1.0rc1",
        "<=1.0rc1", ">=1.0rc1", ">1.0.post1", ">=1.0.dev0", "==2!0.1", "===1.0",
    ]
    for version, specifier in itertools.product(versions, specs):
        assert SpecifierSet(specifier).contains(version) == PackagingSpecifierSet(
            specifier
        ).contains(version), (version, specifier)


def test_specifier_set_is_an_intersection():
    assert SpecifierSet(">=1.2,<2.0").contains("1.8")
    assert not SpecifierSet(">=1.2,<2.0").contains("2.0")


@pytest.mark.parametrize("value", ["==", ">=abc", "~=1", "==1.0.*.post1", ">=1.0+local"])
def test_invalid_specifiers_are_rejected(value):
    with pytest.raises(InvalidSpecifier):
        SpecifierSet(value)
    with pytest.raises(PackagingInvalidSpecifier):
        PackagingSpecifierSet(value)


def test_extremely_long_numeric_component_is_parsed_consistently():
    value = "1." + ("9" * 5000)
    parsed = Version(value)
    assert str(parsed) == value
    assert parsed > Version("1.0")
    assert parsed == Version(value)
