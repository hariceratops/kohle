"""Pure — which groups are live or undone, which group a bare `undo`/`redo` targets, and the refusal (a) predicate.

Issue 139. Design `dev/design/undo-delete-edit.md` §7.1, §17.1.
"""

import pytest


@pytest.mark.xfail(reason="scaffold: issue 139", strict=True)
def test_undo_selection_placeholder() -> None:
    # TODO(issue 139): trail_state over write chains, undo, undo-redo, undo-redo-undo, undo of a redo; bare undo/redo target selection; every row of the §7.1 (a) table.
    raise NotImplementedError
