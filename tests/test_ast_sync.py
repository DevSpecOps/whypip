import json
from email.message import Message

from whypip.ast_sync import (
    build_module_distribution_map,
    inventory_data,
    map_import_inventory,
    render_import_inventory,
    scan_project_imports,
)


class FakeDistribution:
    def __init__(self, name, top_level=None, record=None):
        self.metadata = Message()
        self.metadata["Name"] = name
        self.top_level = top_level
        self.record = record

    def read_text(self, filename):
        if filename == "top_level.txt":
            return self.top_level
        if filename == "RECORD":
            return self.record
        return None


def _write(path, source):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(source, encoding="utf-8")
    return path


def test_ast_inventory_reads_imports_without_executing_source(tmp_path):
    _write(
        tmp_path / "src" / "sample" / "__init__.py",
        "raise RuntimeError('source must not execute')\nimport json\nfrom xml.etree import ElementTree\n",
    )
    _write(
        tmp_path / "tests" / "test_sample.py",
        "import pytest\nfrom sample import helper\n",
    )

    inventory = scan_project_imports(tmp_path)

    assert inventory.files_scanned == 2
    assert [(item.module, item.area, item.line) for item in inventory.imports] == [
        ("pytest", "development", 1),
        ("sample", "development", 2),
        ("json", "runtime", 2),
        ("xml.etree", "runtime", 3),
    ]
    assert not inventory.issues
    assert "does not execute" in render_import_inventory(inventory)


def test_ast_inventory_detects_relative_and_type_checking_imports(tmp_path):
    _write(
        tmp_path / "src" / "pkg" / "module.py",
        "from . import sibling\n"
        "from ..shared import helper\n"
        "from typing import TYPE_CHECKING as TC\n"
        "if TC:\n"
        "    import typing_extensions\n"
        "else:\n"
        "    import json\n",
    )

    inventory = scan_project_imports(tmp_path)

    relative = [item for item in inventory.imports if item.classification == "relative"]
    assert [item.module for item in relative] == [".", "..shared"]
    typing_import = next(item for item in inventory.imports if item.module == "typing_extensions")
    json_import = next(item for item in inventory.imports if item.module == "json")
    assert typing_import.context == "type_checking"
    assert json_import.context == "runtime"


def test_ast_inventory_detects_qualified_type_checking_import(tmp_path):
    _write(
        tmp_path / "src" / "module.py",
        "import typing as t\n"
        "if t.TYPE_CHECKING:\n"
        "    import typing_extensions\n",
    )

    inventory = scan_project_imports(tmp_path)
    optional_import = next(item for item in inventory.imports if item.module == "typing_extensions")
    assert optional_import.context == "type_checking"


def test_ast_inventory_resolves_literal_dynamic_imports_and_reports_dynamic_names(tmp_path):
    _write(
        tmp_path / "src" / "pkg.py",
        "import importlib as il\n"
        "from importlib import import_module as load\n"
        "import builtins as bi\n"
        "def load_plugins(name):\n"
        "    il.import_module('plugin_one')\n"
        "    load('plugin_two.submodule')\n"
        "    __import__('plugin_three')\n"
        "    bi.__import__('plugin_four')\n"
        "    __import__(name)\n"
        "    il.import_module('plugin_' + name)\n",
    )

    inventory = scan_project_imports(tmp_path)

    literals = [item for item in inventory.imports if item.kind == "dynamic_literal"]
    assert [item.module for item in literals] == [
        "plugin_one",
        "plugin_two.submodule",
        "plugin_three",
        "plugin_four",
    ]
    assert [item.function for item in inventory.dynamic_imports] == [
        "__import__",
        "importlib.import_module",
    ]
    assert [item.expression for item in inventory.dynamic_imports] == [
        "name",
        "'plugin_' + name",
    ]


def test_ast_inventory_detects_import_functions_imported_from_builtins(tmp_path):
    _write(
        tmp_path / "src" / "module.py",
        "from builtins import __import__ as dynamic_import\n"
        "dynamic_import('literal_module')\n"
        "dynamic_import(module_name)\n",
    )

    inventory = scan_project_imports(tmp_path)

    assert [item.module for item in inventory.imports if item.kind == "dynamic_literal"] == ["literal_module"]
    assert len(inventory.dynamic_imports) == 1
    assert inventory.dynamic_imports[0].function == "__import__"


def test_ast_inventory_collects_syntax_errors_and_respects_ignored_directories(tmp_path):
    _write(tmp_path / "src" / "broken.py", "import json\nif :\n")
    _write(tmp_path / "src" / ".venv" / "ignored.py", "import should_not_be_seen\n")
    _write(tmp_path / "build" / "generated.py", "import also_ignored\n")

    inventory = scan_project_imports(tmp_path)

    assert inventory.files_scanned == 1
    assert not inventory.imports
    assert len(inventory.issues) == 1
    assert inventory.issues[0].path == "src/broken.py"
    assert inventory.issues[0].line == 2


def test_ast_inventory_reports_invalid_project_root(tmp_path):
    not_a_directory = tmp_path / "file.py"
    not_a_directory.write_text("", encoding="utf-8")
    try:
        scan_project_imports(not_a_directory)
    except ValueError as error:
        assert "not a directory" in str(error)
    else:
        raise AssertionError("invalid project root was accepted")


def test_mapping_classifies_standard_local_mapped_ambiguous_and_unknown_imports(tmp_path):
    _write(tmp_path / "src" / "localpkg" / "__init__.py", "")
    _write(
        tmp_path / "src" / "app.py",
        "import json\nimport localpkg\nimport yaml\nimport google\nimport mystery_module\n",
    )
    inventory = scan_project_imports(tmp_path)

    mapped = map_import_inventory(
        inventory,
        tmp_path,
        module_distributions={
            "yaml": ("PyYAML",),
            "google": ("google-api-core", "google-auth"),
        },
        stdlib_detector=lambda module: module == "json",
    )
    results = {item.top_level: item for item in mapped.imports}

    assert results["json"].classification == "stdlib"
    assert results["localpkg"].classification == "local"
    assert results["yaml"].classification == "mapped"
    assert results["yaml"].distributions == ("pyyaml",)
    assert results["google"].classification == "ambiguous"
    assert results["google"].distributions == ("google-api-core", "google-auth")
    assert results["mystery_module"].classification == "unmapped"


def test_python39_distribution_mapping_fallback_uses_top_level_and_record_metadata():
    distributions = [
        FakeDistribution("PyYAML", top_level="yaml\n"),
        FakeDistribution(
            "Zope-Interface",
            record=(
                "zope/interface/__init__.py,,10\n"
                "zope/interface/adapter.py,,20\n"
                "demo.py,,5\n"
                "demo.dist-info/METADATA,,1\n"
                "demo.data/purelib/ignored.py,,1\n"
            ),
        ),
    ]

    mapping = build_module_distribution_map(distributions, prefer_native=False)

    assert mapping == {
        "demo": ("zope-interface",),
        "yaml": ("pyyaml",),
        "zope": ("zope-interface",),
    }


def test_native_distribution_mapping_is_normalized(monkeypatch):
    class FakeImportlibMetadata:
        @staticmethod
        def packages_distributions():
            return {
                "Yaml": ["PyYAML"],
                "google": ["google-auth", "Google-Api-Core"],
                "bad-module": ["ignored"],
            }

    monkeypatch.setattr("whypip.ast_sync.importlib.metadata", FakeImportlibMetadata())
    mapping = build_module_distribution_map([], prefer_native=True)
    assert mapping == {
        "Yaml": ("pyyaml",),
        "google": ("google-api-core", "google-auth"),
    }


def test_mapping_does_not_call_native_api_when_disabled(monkeypatch):
    def should_not_run():
        raise AssertionError("native API must not be called")

    monkeypatch.setattr(
        "whypip.ast_sync.importlib.metadata",
        type("FakeMetadata", (), {"packages_distributions": staticmethod(should_not_run)})(),
    )
    assert build_module_distribution_map([], prefer_native=False) == {}


def test_inventory_json_schema_is_versioned_and_deterministic(tmp_path):
    _write(tmp_path / "src" / "app.py", "import json\n__import__(module_name)\n")
    first = inventory_data(scan_project_imports(tmp_path))
    second = inventory_data(scan_project_imports(tmp_path))

    assert first == second
    assert first["schema_version"] == "whypip.imports.v1"
    json.dumps(first)
    assert first["summary"]["dynamic_imports"] == 1


def test_inventory_scan_excludes_generated_and_virtual_environment_trees(tmp_path):
    _write(tmp_path / "src" / "app.py", "import json\n")
    _write(tmp_path / "src" / "__pycache__" / "generated.py", "import badcache\n")
    _write(tmp_path / "src" / "build" / "generated.py", "import badbuild\n")
    _write(tmp_path / ".tox" / "env" / "lib" / "site.py", "import badtox\n")

    inventory = scan_project_imports(tmp_path)

    assert inventory.files_scanned == 1
    assert [item.module for item in inventory.imports] == ["json"]


def _write_pyproject(root, runtime=(), development=()):
    runtime_lines = ",\n".join('    "{0}"'.format(item) for item in runtime)
    development_lines = ",\n".join('    "{0}"'.format(item) for item in development)
    content = (
        "[project]\n"
        "name = \"demo-project\"\n"
        "version = \"0.1.0\"\n"
        "dependencies = [\n"
        + runtime_lines
        + "\n]\n\n[dependency-groups]\ndev = [\n"
        + development_lines
        + "\n]\n"
    )
    (root / "pyproject.toml").write_text(content, encoding="utf-8")


def test_load_dependency_declarations_reads_runtime_and_development_groups(tmp_path):
    from whypip.ast_sync import load_dependency_declarations

    _write_pyproject(tmp_path, ["requests>=2", "PyYAML>=6"], ["pytest>=8", "packaging>=24"])
    declarations = load_dependency_declarations(tmp_path)

    assert declarations.runtime == ("requests>=2", "PyYAML>=6")
    assert declarations.development == ("pytest>=8", "packaging>=24")
    assert not declarations.issues


def test_fallback_toml_array_parser_handles_multiline_arrays_comments_and_extras():
    from whypip.ast_sync import _fallback_dependency_arrays

    document = _fallback_dependency_arrays(
        "[project]\n"
        "dependencies = [\n"
        '  "requests[security]>=2", # comment\n'
        '  "PyYAML>=6",\n'
        "]\n"
        "[dependency-groups]\n"
        "dev = [\n"
        '  "pytest>=8",\n'
        "]\n"
    )

    assert document == {
        "runtime": ["requests[security]>=2", "PyYAML>=6"],
        "development": ["pytest>=8"],
    }


def test_sync_check_passes_when_runtime_and_dev_imports_are_declared(tmp_path):
    from whypip.ast_sync import run_sync_check, sync_data

    _write_pyproject(
        tmp_path,
        ["requests>=2", "PyYAML>=6"],
        ["pytest>=8", "packaging>=24"],
    )
    _write(tmp_path / "src" / "app.py", "import requests\nimport yaml\nimport json\n")
    _write(
        tmp_path / "tests" / "test_app.py",
        "import pytest\nfrom packaging.version import Version\nimport requests\n",
    )

    report = run_sync_check(
        tmp_path,
        module_distributions={
            "requests": ("requests",),
            "yaml": ("PyYAML",),
            "pytest": ("pytest",),
            "packaging": ("packaging",),
        },
        stdlib_detector=lambda module: module == "json",
    )

    assert report.passed is True
    assert report.runtime_required == ("pyyaml", "requests")
    assert report.development_required == ("packaging", "pytest", "requests")
    assert not report.missing
    assert sync_data(report)["schema_version"] == "whypip.sync.v1"


def test_sync_check_does_not_allow_dev_dependency_to_satisfy_runtime_import(tmp_path):
    from whypip.ast_sync import run_sync_check

    _write_pyproject(tmp_path, [], ["requests>=2"])
    _write(tmp_path / "src" / "app.py", "import requests\n")

    report = run_sync_check(
        tmp_path,
        module_distributions={"requests": ("requests",)},
        stdlib_detector=lambda module: False,
    )

    assert report.passed is False
    assert [(item.scope, item.distribution) for item in report.missing] == [
        ("runtime", "requests")
    ]


def test_sync_check_fails_for_unmapped_ambiguous_and_dynamic_imports(tmp_path):
    from whypip.ast_sync import run_sync_check

    _write_pyproject(tmp_path, [], [])
    _write(
        tmp_path / "src" / "app.py",
        "import unknown_module\nimport shared_namespace\n"
        "def load(name):\n"
        "    __import__(name)\n",
    )

    report = run_sync_check(
        tmp_path,
        module_distributions={
            "shared_namespace": ("package-one", "package-two"),
        },
        stdlib_detector=lambda module: False,
    )

    assert report.passed is False
    assert report.unmapped_modules == (("runtime", "unknown_module"),)
    assert report.ambiguous_modules == (
        ("runtime", "shared_namespace", ("package-one", "package-two")),
    )
    assert len(report.inventory.dynamic_imports) == 1


def test_sync_check_reports_missing_pyproject_and_syntax_issues(tmp_path):
    from whypip.ast_sync import run_sync_check

    _write(tmp_path / "src" / "broken.py", "if :\n")
    report = run_sync_check(
        tmp_path,
        module_distributions={},
        stdlib_detector=lambda module: False,
    )

    assert report.passed is False
    assert report.inventory.issues
    assert report.declarations.issues
    assert report.declarations.issues[0].startswith("Cannot read")


def test_sync_check_reports_invalid_dependency_declaration(tmp_path):
    from whypip.ast_sync import run_sync_check

    _write_pyproject(tmp_path, ["not a valid requirement"], [])
    _write(tmp_path / "src" / "app.py", "import json\n")

    report = run_sync_check(
        tmp_path,
        module_distributions={},
        stdlib_detector=lambda module: module == "json",
    )

    assert report.passed is False
    assert any("Invalid runtime dependency declaration" in issue for issue in report.declarations.issues)


def test_sync_report_json_is_deterministic_and_includes_unresolved_imports(tmp_path):
    from whypip.ast_sync import run_sync_check, sync_data

    _write_pyproject(tmp_path, [], [])
    _write(
        tmp_path / "src" / "app.py",
        "import importlib\nimportlib.import_module(module_name)\n",
    )
    first = sync_data(
        run_sync_check(
            tmp_path,
            module_distributions={},
            stdlib_detector=lambda module: module == "importlib",
        )
    )
    second = sync_data(
        run_sync_check(
            tmp_path,
            module_distributions={},
            stdlib_detector=lambda module: module == "importlib",
        )
    )

    assert first == second
    assert first["schema_version"] == "whypip.sync.v1"
    assert len(first["dynamic_imports"]) == 1
    json.dumps(first)



def test_imports_cli_emits_versioned_json(tmp_path, capsys):
    from whypip.cli import main

    _write(tmp_path / "src" / "app.py", "import json\n")

    assert main(["imports", str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.imports.v1"
    assert payload["files_scanned"] == 1


def test_sync_cli_check_emits_versioned_json_and_passes(tmp_path, capsys):
    from whypip.cli import main

    _write_pyproject(tmp_path, [], [])
    _write(tmp_path / "src" / "app.py", "import json\n")

    assert main(["sync", "--check", str(tmp_path), "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "whypip.sync.v1"
    assert payload["passed"] is True


def test_sync_cli_requires_explicit_check_flag(tmp_path):
    from whypip.cli import main

    try:
        main(["sync", str(tmp_path)])
    except SystemExit as error:
        assert error.code == 2
    else:
        raise AssertionError("sync must require explicit --check")


def test_sync_cli_returns_one_for_unresolved_dynamic_imports(tmp_path, capsys):
    from whypip.cli import main

    _write_pyproject(tmp_path, [], [])
    _write(tmp_path / "src" / "app.py", "def load(name):\n    __import__(name)\n")

    assert main(["sync", "--check", str(tmp_path), "--json"]) == 1
    payload = json.loads(capsys.readouterr().out)
    assert payload["passed"] is False
    assert len(payload["dynamic_imports"]) == 1



def test_ast_inventory_detects_typing_extensions_type_checking_alias(tmp_path):
    _write(
        tmp_path / "src" / "module.py",
        "import typing_extensions as te\n"
        "if te.TYPE_CHECKING:\n"
        "    import type_only_module\n",
    )

    inventory = scan_project_imports(tmp_path)
    reference = next(item for item in inventory.imports if item.module == "type_only_module")
    assert reference.context == "type_checking"


def test_ast_inventory_resolves_keyword_dynamic_import_names(tmp_path):
    _write(
        tmp_path / "src" / "module.py",
        "import importlib\n"
        "importlib.import_module(name='literal_module')\n"
        "__import__(name='another_module')\n",
    )

    inventory = scan_project_imports(tmp_path)
    literal_imports = [item.module for item in inventory.imports if item.kind == "dynamic_literal"]
    assert literal_imports == ["literal_module", "another_module"]
    assert not inventory.dynamic_imports


def test_native_distribution_mapping_merges_record_fallback_for_unmapped_modules(monkeypatch):
    class FakeImportlibMetadata:
        @staticmethod
        def packages_distributions():
            return {"native_module": ["Native-Distribution"]}

    distributions = [
        FakeDistribution(
            "Fallback-Distribution",
            record="fallback_module/__init__.py,,10\n",
        )
    ]
    monkeypatch.setattr("whypip.ast_sync.importlib.metadata", FakeImportlibMetadata())
    mapping = build_module_distribution_map(distributions, prefer_native=True)

    assert mapping == {
        "fallback_module": ("fallback-distribution",),
        "native_module": ("native-distribution",),
    }


def test_sync_check_fails_closed_when_project_dependencies_are_dynamic(tmp_path):
    from whypip.ast_sync import run_sync_check

    (tmp_path / "pyproject.toml").write_text(
        '[project]\nname = "demo-project"\nversion = "0.1.0"\ndynamic = ["dependencies"]\n',
        encoding="utf-8",
    )
    _write(tmp_path / "src" / "app.py", "import json\n")

    report = run_sync_check(
        tmp_path,
        module_distributions={},
        stdlib_detector=lambda module: module == "json",
    )

    assert report.passed is False
    assert any(
        "declared dynamic" in issue for issue in report.declarations.issues
    )
