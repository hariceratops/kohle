"""The generic table layer, without Textual: builders, controller, state machine.

Design §8.2."""

from dataclasses import dataclass
from typing import ClassVar

import pytest
from statemachine.exceptions import TransitionNotAllowed

from kohle.app.tui.widgets.table_editor.column_editor import ColumnEditorBuilder
from kohle.app.tui.widgets.table_editor.table_controller import TableControllerBuilder
from kohle.app.tui.widgets.table_editor.table_edit_policy import EditPolicyBuilder
from kohle.app.tui.widgets.table_editor.table_editor import TableEditorStateMachine
from kohle.app.tui.widgets.table_editor.table_editor_build_errors import (
    EditorOnReadonlyColumn,
    MissingColumnEditor,
    MissingEditPolicy,
    MultipleColumnEditor,
    MultipleEditPolicy,
    NotAFrozenRowDataclass,
    NotAnEditUseCase,
    NoVisibleColumns,
    UnknownColumnsRequested,
)
from kohle.core.result import Result
from kohle.domain.models import Account
from kohle.use_cases.edits import Edited


@dataclass(frozen=True, slots=True)
class Row:
    id: int
    name: str
    note: str | None
    parent_id: int | None = None


@dataclass
class Loose:
    id: int


class Rename:
    made: ClassVar[list[object]] = []
    calls: ClassVar[list[tuple[int, str | None]]] = []

    def __init__(self, session: object) -> None:
        Rename.made.append(session)

    def execute(self, entity_id: int, value: str | None) -> Result[Edited[str | None], Exception]:
        Rename.calls.append((entity_id, value))
        return Result.ok(Edited("old", value))


class TakesThree:
    def __init__(self, session: object) -> None: ...

    def execute(self, entity_id: int, value: str, extra: int) -> Result[Edited[str], Exception]:
        return Result.ok(Edited("a", "b"))


def _said(row: Row, edited: Edited[str | None], shown: str) -> str:
    return f"Renamed {row.name} to {shown}"


def _policy():
    return EditPolicyBuilder.for_model(Row).visible(["name", "note"]).readonly(["name", "note"]).build()


def _errors(built: Result) -> list[type]:
    assert built.is_err
    return [type(e) for e in built.unwrap_err().errors]


def _controller():
    return TableControllerBuilder.for_model(Row, key="id").edit_policy(_policy()).build(lambda: "session").unwrap()


@pytest.fixture(autouse=True)
def _reset() -> None:
    Rename.made.clear()
    Rename.calls.clear()


def test_a_declared_table_builds() -> None:
    assert _controller().key == "id"


@pytest.mark.parametrize("row_type", [Loose, Account, int])
def test_a_row_type_that_is_not_a_frozen_dataclass_is_refused(row_type) -> None:
    assert _errors(EditPolicyBuilder.for_model(row_type).visible(["id"]).build()) == [NotAFrozenRowDataclass]
    assert NotAFrozenRowDataclass in _errors(
        TableControllerBuilder.for_model(row_type, key="id").edit_policy(_policy()).build(lambda: None)
    )


def test_unknown_columns_are_named_for_each_operation() -> None:
    built = (
        EditPolicyBuilder.for_model(Row)
        .visible(["name", "missing"])
        .headers({"gone": "Gone"})
        .render("nope", lambda row: "x")
        .readonly(["name", "ghost"])
        .build()
    )

    errors = built.unwrap_err().errors
    assert [(e.columns, e.operation) for e in errors] == [
        (["missing"], "setting visibility"),
        (["gone"], "setting headers"),
        (["nope"], "setting rendering"),
        (["ghost"], "setting readonly attribute"),
    ]
    assert str(built.unwrap_err()).startswith("Row table: ")


@pytest.mark.parametrize("declare", [lambda b: b, lambda b: b.visible([])])
def test_no_visible_columns(declare) -> None:
    assert _errors(declare(EditPolicyBuilder.for_model(Row)).build()) == [NoVisibleColumns]


def test_a_controller_needs_exactly_one_edit_policy() -> None:
    assert _errors(TableControllerBuilder.for_model(Row, key="id").build(lambda: None)) == [MissingEditPolicy]
    assert _errors(
        TableControllerBuilder.for_model(Row, key="id").edit_policy(_policy()).edit_policy(_policy()).build(lambda: None)
    ) == [MultipleEditPolicy]


def test_key_and_tree_parent_must_be_fields() -> None:
    built = TableControllerBuilder.for_model(Row, key="uid").tree(parent="up").edit_policy(_policy()).build(lambda: None)

    assert [(e.columns, e.operation) for e in built.unwrap_err().errors] == [
        (["uid"], "setting the row key"),
        (["up"], "setting the tree parent"),
    ]


def test_several_mistakes_come_back_from_one_build() -> None:
    built = (
        TableControllerBuilder.for_model(Row, key="uid")
        .edit_policy(EditPolicyBuilder.for_model(Row).visible(["zzz"]).build())
        .edit_policy(EditPolicyBuilder.for_model(Loose).visible(["id"]).build())
        .build(lambda: None)
    )

    assert _errors(built) == [UnknownColumnsRequested, NotAFrozenRowDataclass, UnknownColumnsRequested, MultipleEditPolicy]


def test_the_order_of_the_fluent_calls_does_not_matter() -> None:
    forward = (
        EditPolicyBuilder.for_model(Row).visible(["note", "name"]).readonly(["name"]).headers({"name": "Name"}).build()
    )
    backward = (
        EditPolicyBuilder.for_model(Row).headers({"name": "Name"}).readonly(["name"]).visible(["note", "name"]).build()
    )

    def shape(built):
        return [(p.column, p.header, p.readonly) for p in built.unwrap()]

    assert shape(forward) == shape(backward) == [("note", "note", False), ("name", "Name", True)]
    assert [p.column for p in forward.unwrap()] == ["note", "name"]


def test_populate_columns_gives_one_policy_per_visible_column() -> None:
    controller = (
        TableControllerBuilder.for_model(Row, key="id")
        .edit_policy(
            EditPolicyBuilder.for_model(Row)
            .visible(["name", "note"])
            .headers({"name": "Name"})
            .readonly(["name", "note"])
            .build()
        )
        .build(lambda: None)
        .unwrap()
    )

    columns = controller.populate_columns()

    assert [(p.column, p.header, p.readonly) for p in columns] == [("name", "Name", True), ("note", "note", True)]


def test_populate_rows_renders_by_default_and_by_override_in_the_order_given() -> None:
    controller = (
        TableControllerBuilder.for_model(Row, key="id")
        .edit_policy(
            EditPolicyBuilder.for_model(Row)
            .visible(["name", "note"])
            .render("name", lambda row: row.name.upper())
            .readonly(["name", "note"])
            .build()
        )
        .build(lambda: None)
        .unwrap()
    )

    rows = [Row(2, "b", None), Row(1, "a", "hello")]

    assert controller.populate_rows(rows) == [("2", ["B", "-"]), ("1", ["A", "hello"])]


def test_key_and_parent_of_a_row() -> None:
    controller = (
        TableControllerBuilder.for_model(Row, key="id").tree(parent="parent_id").edit_policy(_policy()).build(lambda: None).unwrap()
    )

    assert controller.is_tree
    assert controller.key_of(Row(4, "x", None, 2)) == "4"
    assert controller.parent_of(Row(4, "x", None, 2)) == "2"
    assert controller.parent_of(Row(4, "x", None)) is None
    assert not _controller().is_tree


def _editable():
    return (
        EditPolicyBuilder.for_model(Row).visible(["name", "note"]).readonly(["note"]).build()
    )


def test_an_editable_column_needs_exactly_one_editor_on_an_editable_column() -> None:
    editor = ColumnEditorBuilder.for_use_case(Rename, Row, key="id", said=_said).build()

    assert _errors(TableControllerBuilder.for_model(Row, key="id").edit_policy(_editable()).build(lambda: None)) == [
        MissingColumnEditor
    ]
    assert _errors(
        TableControllerBuilder.for_model(Row, key="id").edit_policy(_editable()).editor("name", editor).editor("note", editor).build(lambda: None)
    ) == [EditorOnReadonlyColumn]
    assert _errors(
        TableControllerBuilder.for_model(Row, key="id").edit_policy(_editable()).editor("name", editor).editor("name", editor).build(lambda: None)
    ) == [MultipleColumnEditor]


def test_an_editor_that_is_not_an_edit_use_case_is_refused() -> None:
    built = ColumnEditorBuilder.for_use_case(TakesThree, Row, key="id", said=_said).build()

    assert _errors(built) == [NotAnEditUseCase]
    assert str(built.unwrap_err()) == "TakesThree editor: TakesThree.execute does not take exactly an id and a value"


def test_an_editor_key_must_be_a_field_of_the_row() -> None:
    built = ColumnEditorBuilder.for_use_case(Rename, Row, key="uid", said=_said).build()

    assert _errors(built) == [UnknownColumnsRequested]


def test_a_failing_editor_adds_its_errors_to_the_tables() -> None:
    bad = ColumnEditorBuilder.for_use_case(TakesThree, Row, key="id", said=_said).build()

    built = TableControllerBuilder.for_model(Row, key="id").edit_policy(_editable()).editor("name", bad).build(lambda: None)

    assert _errors(built) == [NotAnEditUseCase, MissingColumnEditor]


def test_request_edit_builds_the_use_case_once_per_call_with_a_fresh_session_and_the_rows_id() -> None:
    sessions = iter(["s1", "s2"])
    controller = (
        TableControllerBuilder.for_model(Row, key="id")
        .edit_policy(_editable())
        .editor("name", ColumnEditorBuilder.for_use_case(Rename, Row, key="id", said=_said).clearable().build())
        .build(lambda: next(sessions))
        .unwrap()
    )

    first = controller.request_edit(Row(7, "old", None), "name", "new")
    second = controller.request_edit(Row(8, "old", None), "name", None)

    assert first.unwrap() == Edited("old", "new")
    assert second.unwrap() == Edited("old", None)
    assert Rename.made == ["s1", "s2"]
    assert Rename.calls == [(7, "new"), (8, None)]
    editor = controller.editor("name")
    assert editor is not None and editor.clearable
    assert controller.editor("note") is None


def test_an_editor_is_neither_clearable_nor_a_picker_until_declared() -> None:
    def pick(rows, row):
        return [("(top level)", None), *((r.name, r.id) for r in rows if r.id != row.id)]

    plain = ColumnEditorBuilder.for_use_case(Rename, Row, key="id", said=_said).build().unwrap()
    picker = ColumnEditorBuilder.for_use_case(Rename, Row, key="id", said=_said).choices(pick).build().unwrap()

    assert not plain.clearable and plain.choices is None
    assert picker.choices is pick
    rows = [Row(1, "a", None), Row(2, "b", None)]
    assert pick(rows, rows[0]) == [("(top level)", None), ("b", 2)]


def test_a_refused_edit_comes_back_unopened() -> None:
    class Refuses:
        def __init__(self, session: object) -> None: ...

        def execute(self, entity_id: int, value: str) -> Result[Edited[str], Exception]:
            return Result.err(ValueError("no"))

    controller = (
        TableControllerBuilder.for_model(Row, key="id")
        .edit_policy(_editable())
        .editor("name", ColumnEditorBuilder.for_use_case(Refuses, Row, key="id", said=_said).build())
        .build(lambda: "session")
        .unwrap()
    )

    result = controller.request_edit(Row(1, "a", None), "name", "x")

    assert result.is_err and str(result.unwrap_err()) == "no"


def test_building_never_calls_the_session_factory() -> None:
    def never():
        pytest.fail("building must not open a session")

    TableControllerBuilder.for_model(Row, key="id").edit_policy(_policy()).build(never).unwrap()


def test_the_state_machine_moves_between_navigation_filtering_and_editing() -> None:
    machine = TableEditorStateMachine(owner=_Owner())

    machine.send("filter")
    assert machine.filtering.is_active
    machine.send("filtered")
    assert machine.navigation.is_active
    machine.send("edit")
    assert machine.editing.is_active
    machine.send("committed")
    assert machine.navigation.is_active


def test_the_editor_is_shown_on_entering_editing_and_hidden_on_leaving_it() -> None:
    owner = _Owner()
    machine = TableEditorStateMachine(owner=owner)

    machine.send("edit")
    assert (owner.opened, owner.closed) == (1, 0)
    machine.send("cancel")
    assert (owner.opened, owner.closed) == (1, 1)
    machine.send("edit")
    machine.send("committed")
    assert (owner.opened, owner.closed) == (2, 2)


def test_a_refused_write_sends_nothing_so_editing_stays() -> None:
    machine = TableEditorStateMachine(owner=_Owner())
    machine.send("edit")

    # A refusal sends no event; only a commit or a cancel leaves `editing`.
    assert machine.editing.is_active
    machine.send("cancel")
    assert machine.navigation.is_active


def test_cancel_clears_the_filter_and_an_illegal_event_raises() -> None:
    owner = _Owner()
    machine = TableEditorStateMachine(owner=owner)

    machine.send("filter")
    machine.send("cancel")
    assert owner.cleared == 1
    assert owner.shown == 1 and owner.hidden == 1
    with pytest.raises(TransitionNotAllowed):
        machine.send("cancel")
    with pytest.raises(TransitionNotAllowed):
        machine.send("committed")
    machine.send("edit")
    with pytest.raises(TransitionNotAllowed):
        machine.send("filter")


class _Owner:
    def __init__(self) -> None:
        self.cleared = self.shown = self.hidden = self.opened = self.closed = 0

    def clear_filter(self) -> None:
        self.cleared += 1

    def show_editor(self) -> None:
        self.opened += 1

    def hide_editor(self) -> None:
        self.closed += 1

    def show_filter(self) -> None:
        self.shown += 1

    def hide_filter(self) -> None:
        self.hidden += 1


def test_an_editor_on_a_hidden_column_needs_choices() -> None:
    plain = ColumnEditorBuilder.for_use_case(Rename, Row, key="id", said=_said)
    picker = ColumnEditorBuilder.for_use_case(Rename, Row, key="id", said=_said).choices(lambda rows, row: [("x", 1)])

    def build(hidden):
        return (
            TableControllerBuilder.for_model(Row, key="id")
            .edit_policy(EditPolicyBuilder.for_model(Row).visible(["name"]).build())
            .editor("name", plain.build())
            .editor("note", hidden.build())
            .build(lambda: None)
        )

    assert _errors(build(plain)) == [EditorOnReadonlyColumn]
    assert str(build(plain).unwrap_err().errors[0]) == "Column note is read-only, or hidden without choices, but has an editor"
    assert build(picker).is_ok
