from __future__ import annotations

import ast
import csv
import importlib.metadata
import importlib.util
import io
import os
import sys
import sysconfig
import tokenize
from collections import defaultdict
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

from whypip.graph import canonicalize_name


@dataclass(frozen=True)
class ImportReference:
    module: str
    top_level: Optional[str]
    path: str
    line: int
    kind: str
    area: str
    context: str = "runtime"
    classification: str = "unmapped"
    distributions: Tuple[str, ...] = ()


@dataclass(frozen=True)
class DynamicImport:
    function: str
    expression: str
    path: str
    line: int
    area: str
    context: str = "runtime"


@dataclass(frozen=True)
class ImportScanIssue:
    path: str
    line: Optional[int]
    message: str


@dataclass(frozen=True)
class ImportInventory:
    files_scanned: int
    imports: Tuple[ImportReference, ...]
    dynamic_imports: Tuple[DynamicImport, ...]
    issues: Tuple[ImportScanIssue, ...]


@dataclass(frozen=True)
class _ScanRoot:
    path: Path
    area: str
    exclude_children: Tuple[str, ...] = ()


_EXCLUDED_DIRECTORIES = {
    ".git",
    ".hg",
    ".mypy_cache",
    ".nox",
    ".pytest_cache",
    ".ruff_cache",
    ".tox",
    ".venv",
    "__pycache__",
    "build",
    "dist",
    "node_modules",
    "site-packages",
    "venv",
}
_DEVELOPMENT_DIRECTORIES = ("tests", "test", "scripts", "tools")


def _module_root(module: str) -> Optional[str]:
    if not module or module.startswith("."):
        return None
    return module.split(".", 1)[0]


def _expression_text(node: ast.AST) -> str:
    try:
        return ast.unparse(node)
    except (AttributeError, TypeError, ValueError):
        return ast.dump(node, include_attributes=False)


def _is_literal_string(node: ast.AST) -> Optional[str]:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_type_checking_test(
    node: ast.AST,
    typing_modules: Set[str],
    type_checking_names: Set[str],
) -> bool:
    if isinstance(node, ast.Name):
        return node.id == "TYPE_CHECKING" or node.id in type_checking_names
    if isinstance(node, ast.Attribute) and node.attr == "TYPE_CHECKING":
        return isinstance(node.value, ast.Name) and node.value.id in typing_modules
    return False


class _ImportVisitor(ast.NodeVisitor):
    def __init__(self, path: str, area: str) -> None:
        self.path = path
        self.area = area
        self.context = "runtime"
        self.imports: List[ImportReference] = []
        self.dynamic_imports: List[DynamicImport] = []
        self.module_aliases: Dict[str, str] = {}
        self.import_function_aliases: Set[str] = set()
        self.builtin_import_aliases: Set[str] = set()
        self.typing_module_aliases: Set[str] = set()
        self.type_checking_aliases: Set[str] = set()

    def _record(self, module: str, line: int, kind: str, relative: bool = False) -> None:
        self.imports.append(
            ImportReference(
                module=module,
                top_level=None if relative else _module_root(module),
                path=self.path,
                line=line,
                kind=kind,
                area=self.area,
                context=self.context,
                classification="relative" if relative else "unmapped",
            )
        )

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            bound_name = alias.asname or alias.name.split(".", 1)[0]
            if alias.name == "importlib":
                self.module_aliases[bound_name] = "importlib"
            elif alias.name == "builtins":
                self.module_aliases[bound_name] = "builtins"
            elif alias.name in {"typing", "typing_extensions"}:
                self.typing_module_aliases.add(bound_name)
            self._record(alias.name, node.lineno, "import")

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        if node.level:
            relative_module = "." * node.level + (node.module or "")
            self._record(relative_module, node.lineno, "from", relative=True)
        elif node.module:
            self._record(node.module, node.lineno, "from")

        if node.level == 0 and node.module == "importlib":
            for alias in node.names:
                if alias.name == "import_module":
                    self.import_function_aliases.add(alias.asname or alias.name)
        if node.level == 0 and node.module == "builtins":
            for alias in node.names:
                if alias.name == "__import__":
                    self.builtin_import_aliases.add(alias.asname or alias.name)
        if node.level == 0 and node.module in {"typing", "typing_extensions"}:
            for alias in node.names:
                if alias.name == "TYPE_CHECKING":
                    self.type_checking_aliases.add(alias.asname or alias.name)

    def visit_If(self, node: ast.If) -> None:
        if _is_type_checking_test(
            node.test,
            self.typing_module_aliases,
            self.type_checking_aliases,
        ):
            previous = self.context
            self.context = "type_checking"
            for statement in node.body:
                self.visit(statement)
            self.context = previous
            for statement in node.orelse:
                self.visit(statement)
            return
        self.generic_visit(node)

    def visit_Call(self, node: ast.Call) -> None:
        function: Optional[str] = None
        if isinstance(node.func, ast.Name):
            if node.func.id == "__import__" or node.func.id in self.builtin_import_aliases:
                function = "__import__"
            elif node.func.id in self.import_function_aliases:
                function = "importlib.import_module"
        elif isinstance(node.func, ast.Attribute) and isinstance(node.func.value, ast.Name):
            alias = node.func.value.id
            imported_module = self.module_aliases.get(alias)
            if imported_module == "importlib" and node.func.attr == "import_module":
                function = "importlib.import_module"
            elif imported_module == "builtins" and node.func.attr == "__import__":
                function = "__import__"

        if function is not None:
            argument = node.args[0] if node.args else next(
                (keyword.value for keyword in node.keywords if keyword.arg == "name"),
                None,
            )
            literal = _is_literal_string(argument) if argument is not None else None
            if literal is None:
                self.dynamic_imports.append(
                    DynamicImport(
                        function=function,
                        expression=_expression_text(argument) if argument is not None else "<missing>",
                        path=self.path,
                        line=node.lineno,
                        area=self.area,
                        context=self.context,
                    )
                )
            else:
                self._record(
                    literal,
                    node.lineno,
                    "dynamic_literal",
                    relative=literal.startswith("."),
                )
        self.generic_visit(node)


def _iter_python_files(root: Path, exclude_children: Sequence[str] = ()) -> Iterable[Path]:
    excluded = set(_EXCLUDED_DIRECTORIES).union(exclude_children)
    try:
        candidates = root.rglob("*.py")
        for path in sorted(candidates):
            if path.is_symlink() or any(part in excluded for part in path.relative_to(root).parts[:-1]):
                continue
            if path.is_file():
                yield path
    except OSError:
        return


def _discover_scan_roots(project_root: Path) -> Tuple[_ScanRoot, ...]:
    source_root = project_root / "src"
    if source_root.is_dir():
        runtime_root = source_root
        runtime_excludes: Tuple[str, ...] = ()
    else:
        runtime_root = project_root
        runtime_excludes = _DEVELOPMENT_DIRECTORIES

    roots: List[_ScanRoot] = [_ScanRoot(runtime_root, "runtime", runtime_excludes)]
    for directory in _DEVELOPMENT_DIRECTORIES:
        path = project_root / directory
        if path.is_dir() and path != runtime_root:
            roots.append(_ScanRoot(path, "development"))
    return tuple(roots)


def scan_project_imports(project_root: Path) -> ImportInventory:
    root = Path(project_root).resolve()
    if not root.is_dir():
        raise ValueError("Project path is not a directory: {0}".format(root))

    imports: List[ImportReference] = []
    dynamic_imports: List[DynamicImport] = []
    issues: List[ImportScanIssue] = []
    scanned: Set[str] = set()

    for scan_root in _discover_scan_roots(root):
        for path in _iter_python_files(scan_root.path, scan_root.exclude_children):
            try:
                relative_path = path.relative_to(root).as_posix()
            except ValueError:
                continue
            if relative_path in scanned:
                continue
            scanned.add(relative_path)
            try:
                with tokenize.open(str(path)) as stream:
                    source = stream.read()
                tree = ast.parse(source, filename=relative_path)
            except SyntaxError as error:
                issues.append(
                    ImportScanIssue(
                        path=relative_path,
                        line=error.lineno,
                        message="Python syntax error: {0}".format(error.msg),
                    )
                )
                continue
            except (OSError, UnicodeError, LookupError) as error:
                issues.append(
                    ImportScanIssue(
                        path=relative_path,
                        line=None,
                        message="Cannot read Python source: {0}".format(error),
                    )
                )
                continue

            visitor = _ImportVisitor(relative_path, scan_root.area)
            visitor.visit(tree)
            imports.extend(visitor.imports)
            dynamic_imports.extend(visitor.dynamic_imports)

    imports.sort(key=lambda item: (item.area, item.path, item.line, item.module, item.kind))
    dynamic_imports.sort(
        key=lambda item: (item.area, item.path, item.line, item.function, item.expression)
    )
    issues.sort(key=lambda item: (item.path, item.line or 0, item.message))
    return ImportInventory(
        files_scanned=len(scanned),
        imports=tuple(imports),
        dynamic_imports=tuple(dynamic_imports),
        issues=tuple(issues),
    )


def _recorded_top_level_modules(distribution: importlib.metadata.Distribution) -> Set[str]:
    try:
        top_level = distribution.read_text("top_level.txt")
    except (OSError, UnicodeError, ValueError):
        top_level = None
    if top_level:
        modules = {
            line.strip()
            for line in top_level.splitlines()
            if line.strip() and line.strip().isidentifier()
        }
        if modules:
            return modules

    try:
        record_text = distribution.read_text("RECORD")
    except (OSError, UnicodeError, ValueError):
        record_text = None
    if not record_text:
        return set()

    fallback_modules: Set[str] = set()
    try:
        for row in csv.reader(io.StringIO(record_text, newline=""), strict=True):
            if len(row) != 3 or not row[0]:
                continue
            parts = Path(row[0]).parts
            if not parts:
                continue
            first = parts[0]
            if first.endswith((".dist-info", ".data")) or first == "__pycache__":
                continue
            if len(parts) == 1 and first.endswith(".py"):
                module = first[:-3]
            else:
                module = first
            if module.isidentifier() and module not in {"__init__", "__pycache__"}:
                fallback_modules.add(module)
    except (csv.Error, UnicodeError, ValueError):
        return set()
    return fallback_modules


def build_module_distribution_map(
    distributions: Optional[Iterable[importlib.metadata.Distribution]] = None,
    prefer_native: bool = True,
) -> Mapping[str, Tuple[str, ...]]:
    if distributions is None:
        source_distributions = list(importlib.metadata.distributions())
    else:
        source_distributions = list(distributions)

    module_names: Dict[str, Set[str]] = {}
    native_function = getattr(importlib.metadata, "packages_distributions", None)
    if prefer_native and callable(native_function):
        try:
            native_mapping = native_function()
        except (AttributeError, ImportError, OSError, RuntimeError, TypeError, ValueError):
            native_mapping = None
        if native_mapping is not None:
            for module, names in native_mapping.items():
                if not isinstance(module, str) or not module.isidentifier():
                    continue
                for name in names or ():
                    try:
                        module_names.setdefault(module, set()).add(canonicalize_name(name))
                    except ValueError:
                        continue

    fallback: Dict[str, Set[str]] = {}
    for distribution in source_distributions:
        try:
            name = distribution.metadata["Name"]
        except KeyError:
            name = None
        if not name:
            continue
        try:
            canonical = canonicalize_name(name)
        except ValueError:
            continue
        for module in _recorded_top_level_modules(distribution):
            fallback.setdefault(module, set()).add(canonical)
    for module, names in fallback.items():
        module_names.setdefault(module, set()).update(names)
    return {
        module: tuple(sorted(names))
        for module, names in sorted(module_names.items())
    }


def _path_is_within(path: Path, parent: Path) -> bool:
    try:
        return os.path.commonpath((str(path), str(parent))) == str(parent)
    except (OSError, ValueError):
        return False


def _is_stdlib_module(module: str) -> bool:
    builtins = set(sys.builtin_module_names)
    if module in builtins:
        return True
    stdlib_names = getattr(sys, "stdlib_module_names", None)
    if stdlib_names is not None:
        return module in stdlib_names

    try:
        spec = importlib.util.find_spec(module)
    except (ImportError, ModuleNotFoundError, ValueError):
        return False
    if spec is None:
        return False
    if spec.origin in {"built-in", "frozen"}:
        return True

    paths = sysconfig.get_paths()
    standard_roots = [
        Path(paths[key]).resolve()
        for key in ("stdlib", "platstdlib")
        if paths.get(key)
    ]
    site_roots = [
        Path(paths[key]).resolve()
        for key in ("purelib", "platlib")
        if paths.get(key)
    ]
    origins: List[Path] = []
    if spec.origin and spec.origin not in {"namespace", "built-in", "frozen"}:
        origins.append(Path(spec.origin).resolve())
    for location in spec.submodule_search_locations or ():
        origins.append(Path(location).resolve())

    for origin in origins:
        in_standard_library = any(_path_is_within(origin, parent) for parent in standard_roots)
        in_site_packages = any(_path_is_within(origin, parent) for parent in site_roots)
        if in_standard_library and not in_site_packages:
            return True
    return False


def _local_top_level_names(project_root: Path) -> Set[str]:
    roots = _discover_scan_roots(project_root)
    names: Set[str] = set()
    for scan_root in roots:
        for child in scan_root.path.iterdir():
            if child.is_dir() and child.name.isidentifier() and child.name not in _EXCLUDED_DIRECTORIES:
                names.add(child.name)
            elif child.is_file() and child.suffix == ".py" and child.stem.isidentifier():
                names.add(child.stem)
    if (project_root / "src").is_dir():
        names.add("src")
    for directory in _DEVELOPMENT_DIRECTORIES:
        path = project_root / directory
        if path.is_dir() and (path / "__init__.py").exists():
            names.add(directory)
    return names


def map_import_inventory(
    inventory: ImportInventory,
    project_root: Path,
    module_distributions: Optional[Mapping[str, Sequence[str]]] = None,
    stdlib_detector: Optional[Callable[[str], bool]] = None,
) -> ImportInventory:
    root = Path(project_root).resolve()
    raw_distribution_map = (
        build_module_distribution_map() if module_distributions is None else module_distributions
    )
    distribution_map: Dict[str, Tuple[str, ...]] = {}
    for module_name, distribution_names in raw_distribution_map.items():
        normalized_names: Set[str] = set()
        for distribution_name in distribution_names:
            try:
                normalized_names.add(canonicalize_name(distribution_name))
            except ValueError:
                continue
        distribution_map[module_name] = tuple(sorted(normalized_names))
    local_names = _local_top_level_names(root)
    detector = _is_stdlib_module if stdlib_detector is None else stdlib_detector
    mapped_imports: List[ImportReference] = []

    for item in inventory.imports:
        if item.classification == "relative" or item.top_level is None:
            mapped_imports.append(item)
            continue
        top_level = item.top_level
        if top_level in local_names:
            mapped_imports.append(replace(item, classification="local"))
            continue
        if detector(top_level):
            mapped_imports.append(replace(item, classification="stdlib"))
            continue
        distributions = tuple(sorted(set(distribution_map.get(top_level, ()))))
        if distributions:
            classification = "mapped" if len(distributions) == 1 else "ambiguous"
            mapped_imports.append(
                replace(
                    item,
                    classification=classification,
                    distributions=distributions,
                )
            )
        else:
            mapped_imports.append(replace(item, classification="unmapped"))

    return replace(inventory, imports=tuple(mapped_imports))


def inventory_data(inventory: ImportInventory) -> Dict[str, object]:
    return {
        "schema_version": "whypip.imports.v1",
        "files_scanned": inventory.files_scanned,
        "summary": {
            "imports": len(inventory.imports),
            "unique_modules": len({item.module for item in inventory.imports}),
            "dynamic_imports": len(inventory.dynamic_imports),
            "scan_issues": len(inventory.issues),
            "unmapped_modules": len(
                {
                    import_item.top_level
                    for import_item in inventory.imports
                    if import_item.classification == "unmapped" and import_item.top_level is not None
                }
            ),
        },
        "imports": [
            {
                "module": import_item.module,
                "top_level": import_item.top_level,
                "path": import_item.path,
                "line": import_item.line,
                "kind": import_item.kind,
                "area": import_item.area,
                "context": import_item.context,
                "classification": import_item.classification,
                "distributions": list(import_item.distributions),
            }
            for import_item in inventory.imports
        ],
        "dynamic_imports": [
            {
                "function": dynamic_item.function,
                "expression": dynamic_item.expression,
                "path": dynamic_item.path,
                "line": dynamic_item.line,
                "area": dynamic_item.area,
                "context": dynamic_item.context,
            }
            for dynamic_item in inventory.dynamic_imports
        ],
        "issues": [
            {"path": issue_item.path, "line": issue_item.line, "message": issue_item.message}
            for issue_item in inventory.issues
        ],
    }


def render_import_inventory(inventory: ImportInventory) -> str:
    lines = [
        "whypip imports",
        "Python files scanned: {0}".format(inventory.files_scanned),
        "Import statements: {0}; unique modules: {1}".format(
            len(inventory.imports), len({item.module for item in inventory.imports})
        ),
    ]
    for area in ("runtime", "development"):
        selected = [item for item in inventory.imports if item.area == area]
        lines.extend(("", "{0} imports:".format(area.title())))
        if not selected:
            lines.append("  (none)")
        for item in selected:
            if item.top_level is None:
                mapping = "relative/local"
            elif item.classification == "stdlib":
                mapping = "stdlib"
            elif item.classification == "local":
                mapping = "local"
            elif item.distributions:
                mapping = ", ".join(item.distributions)
            else:
                mapping = "unmapped"
            suffix = " [type-checking]" if item.context == "type_checking" else ""
            lines.append(
                "  {0}:{1}: {2} -> {3}{4}".format(
                    item.path, item.line, item.module, mapping, suffix
                )
            )
    if inventory.dynamic_imports:
        lines.extend(("", "Unresolved dynamic imports:"))
        for dynamic_item in inventory.dynamic_imports:
            lines.append(
                "  {0}:{1}: {2}({3})".format(
                    dynamic_item.path, dynamic_item.line, dynamic_item.function, dynamic_item.expression
                )
            )
    if inventory.issues:
        lines.extend(("", "Source scan issues:"))
        for issue_item in inventory.issues:
            location = issue_item.path
            if issue_item.line is not None:
                location += ":{0}".format(issue_item.line)
            lines.append("  {0}: {1}".format(location, issue_item.message))
    lines.append("Analysis uses AST parsing and does not execute project source files.")
    return "\n".join(lines)


@dataclass(frozen=True)
class DependencyDeclarations:
    runtime: Tuple[str, ...]
    development: Tuple[str, ...]
    issues: Tuple[str, ...]


@dataclass(frozen=True)
class MissingDependency:
    scope: str
    distribution: str
    imported_modules: Tuple[str, ...]


@dataclass(frozen=True)
class ImportSyncReport:
    inventory: ImportInventory
    declarations: DependencyDeclarations
    runtime_required: Tuple[str, ...]
    development_required: Tuple[str, ...]
    missing: Tuple[MissingDependency, ...]
    unmapped_modules: Tuple[Tuple[str, str], ...]
    ambiguous_modules: Tuple[Tuple[str, str, Tuple[str, ...]], ...]
    passed: bool


def _strip_toml_comment(line: str) -> str:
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


def _toml_array_balance(value: str) -> int:
    quote: Optional[str] = None
    escaped = False
    balance = 0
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
        elif quote is None:
            if character == "[":
                balance += 1
            elif character == "]":
                balance -= 1
    return balance


def _fallback_dependency_arrays(source: str) -> Mapping[str, object]:
    values: Dict[str, object] = {}
    section = ""
    lines = source.splitlines()
    index = 0
    wanted = {
        ("project", "dependencies"): "runtime",
        ("project", "dynamic"): "project_dynamic",
        ("dependency-groups", "dev"): "development",
    }
    while index < len(lines):
        line = _strip_toml_comment(lines[index]).strip()
        index += 1
        if not line:
            continue
        if line.startswith("[") and line.endswith("]") and not line.startswith("[["):
            section = line[1:-1].strip()
            continue
        if "=" not in line:
            continue
        key, _, raw_value = line.partition("=")
        key = key.strip()
        target = wanted.get((section, key))
        if target is None:
            continue
        value = _strip_toml_comment(raw_value).strip()
        if not value.startswith("["):
            raise ValueError(
                "Expected a TOML string array for [{0}] {1}.".format(section, key)
            )
        chunks = [value]
        balance = _toml_array_balance(value)
        while balance > 0 and index < len(lines):
            next_line = _strip_toml_comment(lines[index])
            index += 1
            chunks.append(next_line)
            balance += _toml_array_balance(next_line)
        if balance != 0:
            raise ValueError(
                "Unterminated TOML array for [{0}] {1}.".format(section, key)
            )
        try:
            parsed = ast.literal_eval("\n".join(chunks))
        except (SyntaxError, ValueError) as error:
            raise ValueError(
                "Cannot parse TOML array for [{0}] {1}: {2}".format(
                    section, key, error
                )
            ) from error
        values[target] = parsed
    dynamic_fields = values.get("project_dynamic", [])
    if not isinstance(dynamic_fields, list) or any(
        not isinstance(item, str) for item in dynamic_fields
    ):
        raise ValueError("[project].dynamic must be an array of strings.")
    if "dependencies" in dynamic_fields:
        raise ValueError(
            "[project].dependencies is declared dynamic and cannot be verified statically."
        )
    return values


def _dependency_strings(value: object, label: str, issues: List[str]) -> Tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list):
        issues.append("{0} must be an array of requirement strings.".format(label))
        return ()
    requirements: List[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            issues.append(
                "{0}[{1}] is not a string; dependency-group includes are not expanded yet.".format(
                    label, index
                )
            )
            continue
        requirements.append(item)
    return tuple(requirements)


def load_dependency_declarations(project_root: Path) -> DependencyDeclarations:
    path = Path(project_root) / "pyproject.toml"
    issues: List[str] = []
    try:
        source = path.read_text(encoding="utf-8")
    except (OSError, UnicodeError) as error:
        return DependencyDeclarations(
            runtime=(),
            development=(),
            issues=("Cannot read {0}: {1}".format(path, error),),
        )

    try:
        declarations = _fallback_dependency_arrays(source)
    except ValueError as error:
        issues.append(str(error))
        declarations = {}

    runtime = _dependency_strings(
        declarations.get("runtime"), "[project].dependencies", issues
    )
    development = _dependency_strings(
        declarations.get("development"), "[dependency-groups].dev", issues
    )
    return DependencyDeclarations(
        runtime=runtime,
        development=development,
        issues=tuple(sorted(issues)),
    )


def _declared_distribution_names(
    requirements: Sequence[str],
    scope: str,
    issues: List[str],
) -> Set[str]:
    names: Set[str] = set()
    from whypip.graph import GraphBuildError, parse_requirement

    for requirement in requirements:
        try:
            names.add(parse_requirement(requirement).canonical_name)
        except (GraphBuildError, ValueError) as error:
            issues.append(
                "Invalid {0} dependency declaration {1!r}: {2}".format(
                    scope, requirement, error
                )
            )
    return names


def run_sync_check(
    project_root: Path,
    module_distributions: Optional[Mapping[str, Sequence[str]]] = None,
    stdlib_detector: Optional[Callable[[str], bool]] = None,
) -> ImportSyncReport:
    root = Path(project_root).resolve()
    inventory = scan_project_imports(root)
    mapped_inventory = map_import_inventory(
        inventory,
        root,
        module_distributions=module_distributions,
        stdlib_detector=stdlib_detector,
    )
    declarations = load_dependency_declarations(root)
    declaration_issues = list(declarations.issues)
    runtime_declared = _declared_distribution_names(
        declarations.runtime, "runtime", declaration_issues
    )
    development_declared = _declared_distribution_names(
        declarations.development, "development", declaration_issues
    )

    required_modules: Dict[str, Dict[str, Set[str]]] = {
        "runtime": defaultdict(set),
        "development": defaultdict(set),
    }
    unmapped: Set[Tuple[str, str]] = set()
    ambiguous: Set[Tuple[str, str, Tuple[str, ...]]] = set()

    for item in mapped_inventory.imports:
        scope = (
            "development"
            if item.area == "development" or item.context == "type_checking"
            else "runtime"
        )
        if item.classification == "mapped":
            for distribution in item.distributions:
                required_modules[scope][distribution].add(item.top_level or item.module)
        elif item.classification == "ambiguous" and item.top_level is not None:
            ambiguous.add((scope, item.top_level, item.distributions))
        elif item.classification == "unmapped" and item.top_level is not None:
            unmapped.add((scope, item.top_level))

    missing: List[MissingDependency] = []
    for scope, declared, imported in (
        ("runtime", runtime_declared, required_modules["runtime"]),
        ("development", development_declared.union(runtime_declared), required_modules["development"]),
    ):
        for distribution in sorted(set(imported).difference(declared)):
            missing.append(
                MissingDependency(
                    scope=scope,
                    distribution=distribution,
                    imported_modules=tuple(sorted(imported[distribution])),
                )
            )

    incomplete = bool(
        mapped_inventory.dynamic_imports
        or mapped_inventory.issues
        or declarations.issues
        or declaration_issues
        or unmapped
        or ambiguous
    )
    passed = not missing and not incomplete
    return ImportSyncReport(
        inventory=mapped_inventory,
        declarations=DependencyDeclarations(
            runtime=declarations.runtime,
            development=declarations.development,
            issues=tuple(sorted(set(declaration_issues))),
        ),
        runtime_required=tuple(sorted(required_modules["runtime"])),
        development_required=tuple(sorted(required_modules["development"])),
        missing=tuple(
            sorted(missing, key=lambda item: (item.scope, item.distribution))
        ),
        unmapped_modules=tuple(sorted(unmapped)),
        ambiguous_modules=tuple(sorted(ambiguous)),
        passed=passed,
    )


def sync_data(report: ImportSyncReport) -> Dict[str, object]:
    return {
        "schema_version": "whypip.sync.v1",
        "passed": report.passed,
        "files_scanned": report.inventory.files_scanned,
        "runtime": {
            "declared": list(report.declarations.runtime),
            "required": list(report.runtime_required),
        },
        "development": {
            "declared": list(report.declarations.development),
            "required": list(report.development_required),
        },
        "missing": [
            {
                "scope": item.scope,
                "distribution": item.distribution,
                "imported_modules": list(item.imported_modules),
            }
            for item in report.missing
        ],
        "unmapped_modules": [
            {"scope": scope, "module": module}
            for scope, module in report.unmapped_modules
        ],
        "ambiguous_modules": [
            {
                "scope": scope,
                "module": module,
                "distributions": list(distributions),
            }
            for scope, module, distributions in report.ambiguous_modules
        ],
        "dynamic_imports": [
            {
                "function": item.function,
                "expression": item.expression,
                "path": item.path,
                "line": item.line,
                "scope": (
                    "development"
                    if item.area == "development" or item.context == "type_checking"
                    else "runtime"
                ),
            }
            for item in report.inventory.dynamic_imports
        ],
        "scan_issues": [
            {"path": item.path, "line": item.line, "message": item.message}
            for item in report.inventory.issues
        ],
        "declaration_issues": list(report.declarations.issues),
    }


def render_sync_report(report: ImportSyncReport) -> str:
    lines = [
        "whypip sync --check",
        "Python files scanned: {0}".format(report.inventory.files_scanned),
        "Runtime dependencies:",
        "  declared: {0}".format(", ".join(report.declarations.runtime) or "(none)"),
        "  imported: {0}".format(", ".join(report.runtime_required) or "(none)"),
        "Development dependencies:",
        "  declared: {0}".format(", ".join(report.declarations.development) or "(none)"),
        "  imported: {0}".format(", ".join(report.development_required) or "(none)"),
    ]
    if report.missing:
        lines.extend(("", "Missing declarations:"))
        for item in report.missing:
            lines.append(
                "  [{0}] {1} (imports: {2})".format(
                    item.scope, item.distribution, ", ".join(item.imported_modules)
                )
            )
    if report.unmapped_modules:
        lines.extend(("", "Unmapped imports (cannot infer distribution names):"))
        lines.extend(
            "  [{0}] {1}".format(scope, module)
            for scope, module in report.unmapped_modules
        )
    if report.ambiguous_modules:
        lines.extend(("", "Ambiguous module-to-distribution mappings:"))
        lines.extend(
            "  [{0}] {1} -> {2}".format(scope, module, ", ".join(distributions))
            for scope, module, distributions in report.ambiguous_modules
        )
    if report.inventory.dynamic_imports:
        lines.extend(("", "Unresolved dynamic imports:"))
        lines.extend(
            "  {0}:{1}: {2}({3})".format(
                item.path, item.line, item.function, item.expression
            )
            for item in report.inventory.dynamic_imports
        )
    if report.inventory.issues:
        lines.extend(("", "Source scan issues:"))
        lines.extend(
            "  {0}:{1}: {2}".format(item.path, item.line or "?", item.message)
            for item in report.inventory.issues
        )
    if report.declarations.issues:
        lines.extend(("", "Dependency declaration issues:"))
        lines.extend("  {0}".format(item) for item in report.declarations.issues)
    lines.extend(
        (
            "",
            "Result: {0}".format("PASS" if report.passed else "FAIL / INCOMPLETE"),
            "Static analysis does not execute project source; dynamic imports cannot be proven complete.",
        )
    )
    return "\n".join(lines)
