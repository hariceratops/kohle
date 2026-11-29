"""Read guard — no read command ever returns a soft-deleted row.

Issue 140-144. Design `dev/design/undo-delete-edit.md` §5.2, §17.3.
"""

import pytest


@pytest.mark.xfail(reason="scaffold: issue 140-144", strict=True)
def test_live_rows_placeholder() -> None:
    # TODO(issue 140-144): give every live row a soft-deleted twin; every read command's output stays byte-identical; scope grows per slice.
    raise NotImplementedError
