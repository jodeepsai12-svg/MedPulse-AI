"""Automated AST and static-quality tests enforcing modular backend boundaries."""

from __future__ import annotations

import ast
import importlib
from pathlib import Path

BACKEND_DIR = Path(__file__).resolve().parent.parent / "backend"


def _iter_backend_files() -> list[Path]:
    return sorted(BACKEND_DIR.rglob("*.py"))


def test_backend_imports_cleanly_without_circular_errors():
    mod = importlib.import_module("backend.main")
    assert hasattr(mod, "app")
    intel = importlib.import_module("backend.services.intelligence")
    for name in intel.__all__:
        assert hasattr(intel, name), f"Missing exported symbol {name}"


def test_no_backend_file_exceeds_250_lines():
    for path in _iter_backend_files():
        lines = path.read_text(encoding="utf-8").splitlines()
        assert len(lines) <= 250, f"{path} has {len(lines)} lines (limit 250)"


def test_no_backend_function_exceeds_35_lines() -> None:
    for path in _iter_backend_files():
        src = path.read_text(encoding="utf-8")
        tree = ast.parse(src)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                body_start = node.body[0].lineno if node.body else node.lineno
                fn_len = (node.end_lineno or body_start) - body_start + 1
                assert fn_len <= 35, f"{path}:{node.name} body is {fn_len} lines (limit 35)"


def _check_module_docstrings_and_types(path: Path) -> None:
    """Assert module/function docstrings, future annotations, and return types."""
    src = path.read_text(encoding="utf-8")
    tree = ast.parse(src)
    assert ast.get_docstring(tree), f"{path} missing module docstring"
    if path.name != "__init__.py":
        assert "from __future__ import annotations" in src, f"{path} missing future annotations"
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            assert ast.get_docstring(node), f"{path}:{node.name} missing docstring"
            if not node.name.startswith("_"):
                assert node.returns is not None, (
                    f"{path}:{node.name} missing return type annotation"
                )


def test_all_backend_modules_and_functions_have_docstrings_and_types() -> None:
    for path in _iter_backend_files():
        _check_module_docstrings_and_types(path)


def test_zero_bare_except_clauses_in_backend():
    for path in _iter_backend_files():
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.ExceptHandler):
                assert node.type is not None, f"{path}:{node.lineno} has bare except:"
