"""Migrations a, b and c of the undo feature.

Issue 137, 140, 142. Design `dev/design/undo-delete-edit.md` §11, §17.5.
"""

import pytest


@pytest.mark.xfail(reason="scaffold: issue 137, 140, 142", strict=True)
def test_undo_migrations_placeholder() -> None:
    # TODO(issue 137, 140, 142): round trip when empty; b and c refuse a downgrade with a soft-deleted row; partial indexes allow a soft-deleted and a live row to share a key but not two live ones; duplicate messages unchanged; HEAD_REVISION pinned.
    raise NotImplementedError
