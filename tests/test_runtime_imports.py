import ast
from pathlib import Path


def test_runtime_imports_are_standard_library_only():
    source_root = Path(__file__).resolve().parents[1] / "src" / "whypip"
    standard_library = {
        "argparse",
        "base64",
        "ast",
        "dataclasses",
        "collections",
        "csv",
        "__future__",
        "email",
        "functools",
        "importlib",
        "hashlib",
        "heapq",
        "io",
        "math",
        "json",
        "os",
        "platform",
        "pathlib",
        "re",
        "subprocess",
        "sysconfig",
        "tokenize",
        "sys",
        "typing",
    }
    for source_file in sorted(source_root.glob("*.py")):
        tree = ast.parse(source_file.read_text(encoding="utf-8"), filename=str(source_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported = {alias.name.split(".", 1)[0] for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                imported = {node.module.split(".", 1)[0]} if node.module else set()
            else:
                continue
            unexpected = imported.difference(standard_library | {"whypip"})
            assert not unexpected, (
                "Non-standard runtime import in {0}: {1}".format(
                    source_file.name, sorted(unexpected)
                )
            )
