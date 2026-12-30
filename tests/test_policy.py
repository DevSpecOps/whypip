import pytest

from whypip.policy import Policy, PolicyConfigurationError, load_policy


def _write_config(path, content):
    path.write_text(content, encoding="utf-8")
    return path


def test_policy_defaults_when_project_has_no_pyproject(tmp_path):
    assert load_policy(tmp_path) == Policy()


def test_policy_defaults_when_tool_section_is_absent(tmp_path):
    _write_config(
        tmp_path / "pyproject.toml",
        "[project]\nname = \"demo\"\nversion = \"1.0\"\n",
    )
    assert load_policy(tmp_path) == Policy()


def test_policy_loads_supported_values_and_ignores_other_tables(tmp_path):
    _write_config(
        tmp_path / "pyproject.toml",
        "[project]\nname = \"demo\"\n"
        "[tool.other]\nmax_paths = -100\n"
        "[tool.whypip]\n"
        "max_paths = 48 # path cap\n"
        "doctor_strict = true\n"
        "slim_max_mb = 12.5\n"
        "[tool.ruff]\nline-length = 100\n",
    )

    policy = load_policy(tmp_path)

    assert policy == Policy(max_paths=48, doctor_strict=True, slim_max_mb=12.5)


def test_policy_parses_graph_structure_constraints(tmp_path):
    _write_config(
        tmp_path / "pyproject.toml",
        "[tool.whypip]\n"
        "max_dependency_depth = 3\n"
        "forbid_dependency_cycles = true\n",
    )

    assert load_policy(tmp_path) == Policy(
        max_dependency_depth=3,
        forbid_dependency_cycles=True,
    )


def test_policy_parses_missing_dependency_integrity_constraints(tmp_path):
    _write_config(
        tmp_path / "pyproject.toml",
        "[tool.whypip]\n"
        "forbid_missing_required_dependencies = true\n"
        "forbid_missing_optional_dependencies = false\n",
    )

    assert load_policy(tmp_path) == Policy(
        forbid_missing_required_dependencies=True,
        forbid_missing_optional_dependencies=False,
    )


def test_policy_parses_underscored_integers_and_whole_number_budget(tmp_path):
    _write_config(
        tmp_path / "pyproject.toml",
        "[tool.whypip]\nmax_paths = 1_024\nslim_max_mb = 500\n",
    )
    assert load_policy(tmp_path) == Policy(max_paths=1024, slim_max_mb=500.0)


@pytest.mark.parametrize(
    "content",
    [
        "[tool.whypip]\nunknown_option = true\n",
        "[tool.whypip]\nmax_paths = 0\n",
        "[tool.whypip]\nmax_paths = true\n",
        "[tool.whypip]\ndoctor_strict = 1\n",
        "[tool.whypip]\nslim_max_mb = -1\n",
        "[tool.whypip]\nslim_max_mb = nan\n",
        "[tool.whypip]\nslim_max_mb = inf\n",
        "[tool.whypip]\nmax_paths = 10\nmax_paths = 20\n",
        "[tool.whypip]\nslim_max_mb = \"unbounded\"\n",
        "[tool.whypip]\nmax_paths = 01\n",
        "[tool.whypip]\nslim_max_mb = .5\n",
        "[tool.whypip]\nmax_dependency_depth = 0\n",
        "[tool.whypip]\nmax_dependency_depth = true\n",
        "[tool.whypip]\nmax_dependency_depth = 1.5\n",
        "[tool.whypip]\nforbid_dependency_cycles = 1\n",
        "[tool.whypip]\nforbid_missing_required_dependencies = 1\n",
        "[tool.whypip]\nforbid_missing_optional_dependencies = \"true\"\n",
        "[tool.whypip]\nmax_paths = 12\n[tool.whypip]\ndoctor_strict = true\n",
    ],
)
def test_policy_rejects_invalid_or_unsupported_values(tmp_path, content):
    _write_config(tmp_path / "pyproject.toml", content)
    with pytest.raises(PolicyConfigurationError):
        load_policy(tmp_path)


def test_explicit_policy_file_must_exist(tmp_path):
    with pytest.raises(PolicyConfigurationError, match="does not exist"):
        load_policy(config_file=tmp_path / "missing.toml")


def test_policy_section_can_follow_unrelated_tables(tmp_path):
    _write_config(
        tmp_path / "pyproject.toml",
        "[build-system]\nrequires = []\n"
        "[tool.whypip]\nmax_paths = 17\n"
        "[dependency-groups]\ndev = []\n",
    )
    assert load_policy(tmp_path).max_paths == 17


def test_policy_rejects_malformed_entries_inside_its_section(tmp_path):
    _write_config(tmp_path / "pyproject.toml", "[tool.whypip]\nthis is not a key value\n")
    with pytest.raises(PolicyConfigurationError, match="Invalid TOML|Expected key"):
        load_policy(tmp_path)


def test_policy_parser_parses_supported_scalars_on_all_python_versions(tmp_path):
    _write_config(
        tmp_path / "pyproject.toml",
        "[project]\nname = \"demo\"\n"
        "[tool.whypip]\nmax_paths = 1_024\ndoctor_strict = true\nslim_max_mb = 500.0\n",
    )
    assert load_policy(tmp_path) == Policy(
        max_paths=1024, doctor_strict=True, slim_max_mb=500.0
    )


def test_policy_parser_rejects_duplicate_table_and_invalid_numbers(tmp_path):
    _write_config(
        tmp_path / "pyproject.toml",
        "[tool.whypip]\nmax_paths = 12\n[tool.whypip]\ndoctor_strict = true\n",
    )
    with pytest.raises(PolicyConfigurationError, match=r"Duplicate \[tool\.whypip\] table"):
        load_policy(tmp_path)

    _write_config(tmp_path / "pyproject.toml", "[tool.whypip]\nmax_paths = 01\n")
    with pytest.raises(PolicyConfigurationError, match="Unsupported TOML scalar"):
        load_policy(tmp_path)


def test_policy_parser_accepts_toml_base_prefixed_integers(tmp_path):
    _write_config(
        tmp_path / "pyproject.toml",
        "[tool.whypip]\nmax_paths = 0x20\nslim_max_mb = 0b1010\n",
    )
    assert load_policy(tmp_path) == Policy(max_paths=32, slim_max_mb=10.0)
