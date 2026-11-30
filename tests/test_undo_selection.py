"""Pure — which groups are live or undone, which group a bare `undo`/`redo` targets, and the refusal (a) predicate.

Issue 137, 139. Design `dev/design/undo-delete-edit.md` §6.1, §7.1, §17.1.
"""

import pytest

from kohle.use_cases.operations import undone_by


@pytest.mark.parametrize(
    ("links", "expected"),
    [
        ({1: None, 2: None}, {}),
        # undo
        ({1: None, 2: 1}, {1: 2}),
        # undo then redo: the undo is the undone one
        ({1: None, 2: 1, 3: 2}, {2: 3}),
        # undo, redo, undo: two undos of group 1, one of them live
        ({1: None, 2: 1, 3: 2, 4: 1}, {1: 4, 2: 3}),
        # an undo of a redo
        ({1: None, 2: 1, 3: 2, 4: 3}, {1: 2, 3: 4}),
    ],
)
def test_undone_by_names_only_live_undoers(links: dict[int, int | None], expected: dict[int, int]) -> None:
    assert undone_by(links) == expected


@pytest.mark.xfail(reason="scaffold: issue 139", strict=True)
def test_undo_selection_placeholder() -> None:
    # TODO(issue 139): trail_state's live set and levels (extending undone_by); bare undo/redo target selection; every row of the §7.1 (a) table.
    raise NotImplementedError
