"""Pure — which groups are live or undone, which group a bare `undo`/`redo` targets, and the refusal (a) predicate.

Issue 137, 139. Design `dev/design/undo-delete-edit.md` §6.1, §7.1, §17.1.
"""

import pytest

from kohle.domain.domain_errors import (
    GroupAlreadyUndone,
    GroupNotFound,
    NothingToRedo,
    NothingToUndo,
)
from kohle.use_cases.operations import (
    later_blockers,
    redo_target,
    trail_state,
    undo_target,
)


@pytest.mark.parametrize(
    ("links", "undone_by", "levels"),
    [
        # a chain of writes
        ({1: None, 2: None}, {}, [0, 0]),
        # undo
        ({1: None, 2: 1}, {1: 2}, [0, 1]),
        # undo then redo: the undo is the undone one
        ({1: None, 2: 1, 3: 2}, {2: 3}, [0, 1, 2]),
        # undo, redo, undo: two undos of group 1, one of them live
        ({1: None, 2: 1, 3: 2, 4: 1}, {1: 4, 2: 3}, [0, 1, 2, 1]),
        # an explicit undo of a redo
        ({1: None, 2: 1, 3: 2, 4: 3}, {1: 2, 3: 4}, [0, 1, 2, 3]),
    ],
)
def test_trail_state(links: dict[int, int | None], undone_by: dict[int, int], levels: list[int]) -> None:
    state = trail_state(links)

    assert state.undone_by == undone_by
    assert state.live == links.keys() - undone_by.keys()
    assert [state.level[g] for g in sorted(links)] == levels


@pytest.mark.parametrize(
    ("links", "expected"),
    [
        ({1: None, 2: None}, 2),
        # skips undos and redos, and writes that are undone
        ({1: None, 2: None, 3: 2}, 1),
        ({1: None, 2: None, 3: 2, 4: 3}, 2),
    ],
)
def test_bare_undo_takes_the_newest_live_write(links: dict[int, int | None], expected: int) -> None:
    assert undo_target(links, None).unwrap() == expected


@pytest.mark.parametrize(
    ("links", "expected"),
    [
        ({1: None, 2: 1}, 2),
        ({1: None, 2: None, 3: 2, 4: 1}, 4),
        # the newest undo was itself redone, so the older one is next
        ({1: None, 2: None, 3: 2, 4: 1, 5: 4}, 3),
        # an undo of a redo is an undo
        ({1: None, 2: 1, 3: 2, 4: 3}, 4),
    ],
)
def test_bare_redo_takes_the_newest_live_undo(links: dict[int, int | None], expected: int) -> None:
    assert redo_target(links).unwrap() == expected


def test_selection_refusals() -> None:
    assert isinstance(undo_target({}, None).unwrap_err(), NothingToUndo)
    assert isinstance(redo_target({1: None}).unwrap_err(), NothingToRedo)
    assert isinstance(redo_target({1: None, 2: 1, 3: 2}).unwrap_err(), NothingToRedo)
    assert isinstance(undo_target({1: None}, 9).unwrap_err(), GroupNotFound)
    error = undo_target({1: None, 2: 1}, 1).unwrap_err()
    assert isinstance(error, GroupAlreadyUndone)
    assert error.undone_by == 2


# The rows of design §7.1's table that need no journal entries. `touching` are
# the later groups that wrote a row the target wrote.
@pytest.mark.parametrize(
    ("links", "target", "touching", "expected"),
    [
        # G: undo G
        ({1: None}, 1, [], []),
        # G, U(G), G3 on the same row: redo G
        ({1: None, 2: 1, 3: None}, 2, [3], [3]),
        # G, G2, U(G2): undo G
        ({1: None, 2: None, 3: 2}, 1, [2, 3], []),
        # W, G, U(G), U(W): redo G
        ({1: None, 2: None, 3: 2, 4: 1}, 3, [4], [4]),
        # every live later group is named, newest first
        ({1: None, 2: None, 3: None}, 1, [2, 3], [3, 2]),
        # an earlier group never blocks
        ({1: None, 2: None}, 2, [1], []),
    ],
)
def test_later_blockers(
    links: dict[int, int | None], target: int, touching: list[int], expected: list[int]
) -> None:
    assert later_blockers(target, touching, links) == expected
