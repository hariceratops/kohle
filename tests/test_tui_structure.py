"""Structural guards for the TUI.

Design §8.3."""

import ast
import importlib
import pkgutil
from pathlib import Path

import pytest
from textual.binding import Binding

import kohle.app.tui
from kohle.app import importing
from kohle.app.tui.tui import VIEWS
from kohle.infrastructure.uow import UnitOfWork
from tests.test_tui_guarantees import WRITE_DRIVERS

TUI = Path(kohle.app.tui.__file__).parent
FORBIDDEN_IMPORTS = ("kohle.services", "kohle.infrastructure.uow", "kohle.infrastructure.transaction_context")
# Where a `Result` is opened: the use-case seam and the build `Result`s the table layer takes.
UNWRAP_ALLOWED = {
    "startup",
    "main",
    "KohleApp.read",
    "KohleApp.write",
    "TableControllerBuilder.absorb",
    "TableEditor.__init__",
}


def _modules() -> list[Path]:
    return sorted(p for p in TUI.rglob("*.py"))


def test_every_tui_module_imports() -> None:
    names = [m.name for m in pkgutil.walk_packages(kohle.app.tui.__path__, "kohle.app.tui.")]

    assert "kohle.app.tui.tui" in names
    assert "kohle.app.tui.widgets.table_editor.table_editor" in names
    for name in names:
        importlib.import_module(name)


def test_no_module_imports_the_tab_widgets_or_the_footer() -> None:
    found = []
    for path in _modules():
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom):
                found += [f"{path.name}: {a.name}" for a in node.names if a.name in ("Footer", "TabbedContent", "TabPane", "Tabs")]

    assert found == []


def test_tui_imports_no_services_or_uow() -> None:
    found = []
    for path in _modules():
        for node in ast.walk(ast.parse(path.read_text())):
            imported = (
                [a.name for a in node.names] if isinstance(node, ast.Import)
                else [node.module or ""] if isinstance(node, ast.ImportFrom)
                else []
            )
            found += [f"{path.name}: {m}" for m in imported if m.startswith(FORBIDDEN_IMPORTS)]

    assert found == []


def _unwraps(path: Path) -> list[str]:
    found: list[str] = []

    def walk(node: ast.AST, scope: list[str]) -> None:
        for child in ast.iter_child_nodes(node):
            if isinstance(child, ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef):
                walk(child, [*scope, child.name])
                continue
            if (
                isinstance(child, ast.Call)
                and isinstance(child.func, ast.Attribute)
                and child.func.attr in ("unwrap", "unwrap_err")
            ):
                found.append(".".join(scope))
            walk(child, scope)

    walk(ast.parse(path.read_text()), [])
    return found


def test_unwrap_only_where_allowed() -> None:
    used = {scope for path in _modules() for scope in _unwraps(path)}

    assert used <= UNWRAP_ALLOWED
    # An allowance nothing uses has gone stale.
    assert used == UNWRAP_ALLOWED


def test_table_specs_name_fields_of_frozen_row_types() -> None:
    def never(*_: object) -> None:
        pytest.fail("building a table must not open a session")

    tables = [table for *_, view in VIEWS for table in view.TABLES]

    assert tables
    for table in tables:
        built = table(never)
        assert built.is_ok, str(built.unwrap_err()) if built.is_err else ""


def test_no_delete_or_add_bindings() -> None:
    # Only a class's own BINDINGS: Textual's `Input` binds both as text keys, inherited into the cell editor.
    own: list[tuple[str, str]] = []
    for info in pkgutil.walk_packages(kohle.app.tui.__path__, "kohle.app.tui."):
        module = importlib.import_module(info.name)
        for name, cls in vars(module).items():
            if not isinstance(cls, type) or cls.__module__ != module.__name__ or "BINDINGS" not in vars(cls):
                continue
            for binding in vars(cls)["BINDINGS"]:
                keys = binding[0] if isinstance(binding, tuple) else binding.key
                own += [(name, key) for key in keys.split(",")]

    assert ("Shell", "u") in own and ("TableEditor", "e") in own
    assert [pair for pair in own if pair[1] in ("ctrl+d", "ctrl+a")] == []


def _referenced_use_cases() -> set[str]:
    """Every `UnitOfWork` subclass the TUI and the shared import orchestration name."""
    found: set[str] = set()
    for path in [*_modules(), Path(importing.__file__)]:
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("kohle.use_cases"):
                module = importlib.import_module(node.module or "")
                for alias in node.names:
                    member = getattr(module, alias.name)
                    if isinstance(member, type) and issubclass(member, UnitOfWork):
                        found.add(alias.name)
    return found


def test_write_use_cases_are_exactly_the_covered_set() -> None:
    read = {
        "ListAccount", "ListOperations", "NetWorthHistory", "QueryAccountStatement", "QueryBudget", "QuerySpending",
        "QueryRangeBalances", "ValuedNetWorth",
    }
    write = _referenced_use_cases() - read

    assert write == set(WRITE_DRIVERS)
    assert write == {
        "ImportStatement", "Undo", "Redo", "RenameAccount", "SetAccountIban", "MoveAccount", "SetEntryDescription"
    }


def test_every_key_appears_in_the_guide() -> None:
    names = {
        "colon": ":", "slash": "/", "left_square_bracket": "[", "right_square_bracket": "]",
        "question_mark": "?", "less_than_sign": "<", "greater_than_sign": ">", "left_curly_bracket": "{", "right_curly_bracket": "}", "g": "gg",
    }
    guide = (Path(__file__).parent.parent / "docs" / "tui.md").read_text()
    shown: set[str] = set()
    for info in pkgutil.walk_packages(kohle.app.tui.__path__, "kohle.app.tui."):
        module = importlib.import_module(info.name)
        for cls in vars(module).values():
            if isinstance(cls, type) and cls.__module__ == module.__name__ and "BINDINGS" in vars(cls):
                shown |= {b.key for b in Binding.make_bindings(vars(cls)["BINDINGS"])}

    assert {"1", "u", "ctrl+r", "colon", "e", "slash"} <= shown
    missing = [key for key in sorted(shown) if f"`{names.get(key, key)}`" not in guide]
    assert missing == []


def test_view_commands_are_bindings_of_their_view() -> None:
    commanded = 0
    for *_, view in VIEWS:
        shown = {b.action for b in Binding.make_bindings(view.BINDINGS)}
        for title, helptext, action in view.COMMANDS:
            commanded += 1
            assert title and helptext
            assert callable(getattr(view, f"action_{action}", None)), (title, action)
            assert action in shown, (title, action)
        toggles = {b.action for b in Binding.make_bindings(view.BINDINGS) if b.action in ("show_chart", "show_table", "cycle_role")}
        assert toggles <= {action for _, _, action in view.COMMANDS}, view.__name__

    assert commanded >= 2
