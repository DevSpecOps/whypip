import pytest
from packaging.markers import Marker

from whypip.markers import (
    MarkerSyntaxError,
    default_environment,
    evaluate_marker,
    marker_references_extra,
    parse_marker,
)


def test_platform_marker_evaluation_uses_supplied_environment():
    environment = default_environment()
    environment.update({"sys_platform": "linux", "python_version": "3.11"})
    assert evaluate_marker('sys_platform == "linux"', environment)
    assert not evaluate_marker('sys_platform == "win32"', environment)
    assert evaluate_marker('python_version >= "3.9"', environment)


def test_marker_precedence_and_parentheses():
    environment = default_environment()
    environment.update({"sys_platform": "linux", "os_name": "posix"})
    assert evaluate_marker(
        'sys_platform == "win32" or os_name == "posix" and sys_platform == "linux"',
        environment,
    )
    assert not evaluate_marker(
        '(sys_platform == "win32" or os_name == "nt") and os_name == "posix"',
        environment,
    )


def test_marker_in_and_not_in():
    environment = default_environment()
    environment.update({"platform_system": "Linux"})
    assert evaluate_marker('"Lin" in platform_system', environment)
    assert evaluate_marker('"Win" not in platform_system', environment)


def test_extra_values_are_normalized():
    environment = default_environment()
    environment["extra"] = "PDF_Render"
    assert evaluate_marker('extra == "pdf-render"', environment)


def test_marker_exposes_extra_dependency_condition():
    expression = parse_marker('python_version >= "3.9" and extra == "cli"')
    assert marker_references_extra(expression)
    assert not marker_references_extra(parse_marker('sys_platform == "linux"'))


def test_version_marker_comparisons_support_prereleases_and_compatible_release():
    environment = default_environment()
    environment["python_full_version"] = "3.13.0rc1"
    assert not evaluate_marker('python_full_version < "3.13.0"', environment)
    assert evaluate_marker('python_full_version ~= "3.13.0rc1"', environment)
    assert not evaluate_marker('python_full_version >= "3.13.0"', environment)


@pytest.mark.parametrize(
    "marker",
    [
        "sys_platform = linux",
        "unknown_variable == 'x'",
        "python_version == ",
        "sys_platform == 'linux' trailing",
        "(sys_platform == 'linux'",
        "sys_platform == 'linux')",
        "sys_platform not 'linux'",
    ],
)
def test_invalid_markers_are_rejected(marker):
    with pytest.raises(MarkerSyntaxError):
        evaluate_marker(marker)


def test_empty_marker_is_rejected():
    with pytest.raises(MarkerSyntaxError):
        parse_marker("  ")


@pytest.mark.parametrize(
    "marker,updates",
    [
        ('python_version == "3.11"', {}),
        ('python_version > "3.9"', {}),
        ('python_full_version < "3.13.0"', {"python_full_version": "3.13.0rc1"}),
        ('python_full_version == "3.11.*"', {"python_full_version": "3.11.8"}),
        ('implementation_version ~= "3.0"', {"implementation_version": "3.11.18"}),
        ('sys_platform in "linux win32"', {"sys_platform": "linux"}),
        ('sys_platform not in "win32 darwin"', {"sys_platform": "linux"}),
        ('extra == "PDF_Render"', {"extra": "pdf-render"}),
        ('os_name == "posix" or sys_platform == "win32"', {"os_name": "posix"}),
    ],
)
def test_marker_results_match_packaging_reference(marker, updates):
    environment = default_environment()
    environment.update(updates)
    assert evaluate_marker(marker, environment) == Marker(marker).evaluate(
        environment=environment
    )


@pytest.mark.parametrize(
    "marker,updates",
    [
        ('python_full_version < "3.13.0"', {"python_full_version": "3.13.0rc1"}),
        ('python_full_version <= "3.13.0"', {"python_full_version": "3.13.0rc1"}),
        ('python_full_version > "3.13.0"', {"python_full_version": "3.13.0.post1"}),
        ('python_full_version == "3.13.0"', {"python_full_version": "3.13.0+local"}),
        ('python_full_version != "3.13.0"', {"python_full_version": "3.13.0+local"}),
        ('python_full_version == "3.13.*"', {"python_full_version": "3.13.0rc1"}),
        ('python_full_version ~= "3.13.0"', {"python_full_version": "3.13.0rc1"}),
    ],
)
def test_pep440_edge_markers_match_packaging_reference(marker, updates):
    environment = default_environment()
    environment.update(updates)
    assert evaluate_marker(marker, environment) == Marker(marker).evaluate(
        environment=environment
    )


@pytest.mark.parametrize(
    "marker,updates",
    [
        ('python_full_version == "3.13.*"', {"python_full_version": "3.13"}),
        ('python_full_version == "3.13.*"', {"python_full_version": "3.13.0"}),
        ('python_full_version == "3.13.*"', {"python_full_version": "3.13.0rc1"}),
        ('python_full_version == "3.13.*"', {"python_full_version": "3.13.1"}),
        ('python_full_version != "3.13.*"', {"python_full_version": "3.14.0"}),
        ('python_full_version == "1.0.*"', {"python_full_version": "1.0"}),
    ],
)
def test_wildcard_markers_match_packaging_reference(marker, updates):
    environment = default_environment()
    environment.update(updates)
    assert evaluate_marker(marker, environment) == Marker(marker).evaluate(
        environment=environment
    )



def test_marker_variable_names_are_case_sensitive():
    with pytest.raises(MarkerSyntaxError):
        parse_marker('SYS_PLATFORM == "linux"')


def test_marker_boolean_keywords_are_case_insensitive():
    environment = default_environment()
    environment.update({"sys_platform": "linux", "os_name": "posix"})
    assert evaluate_marker(
        'sys_platform == "linux" AND os_name == "posix"', environment
    )



def test_version_operator_matrix_matches_packaging_reference():
    versions = (
        "1.0.dev0",
        "1.0a1",
        "1.0b2",
        "1.0rc1",
        "1.0",
        "1.0.post1",
        "1.0.post1.dev1",
        "1.0+local",
        "1.0+1",
        "2.0",
        "v1.0",
        "3.13",
        "3.13.0rc1",
        "3.13.0",
        "3.13.1",
    )
    operators = ("==", "!=", "<", "<=", ">", ">=", "~=", "===")
    for candidate in versions:
        environment = {**default_environment(), "python_full_version": candidate}
        for operator in operators:
            for specifier in versions:
                expression = 'python_full_version {0} "{1}"'.format(
                    operator, specifier
                )
                try:
                    expected = Marker(expression).evaluate(environment=environment)
                except Exception:
                    continue
                assert evaluate_marker(expression, environment) == expected, expression
        for specifier in ("1.0.*", "1.0.0.*", "3.13.*"):
            expression = 'python_full_version == "{0}"'.format(specifier)
            try:
                expected = Marker(expression).evaluate(environment=environment)
            except Exception:
                continue
            assert evaluate_marker(expression, environment) == expected, expression
