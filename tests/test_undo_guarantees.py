"""Feature-wide guarantees of the undo feature.

Issue 145. Design `dev/design/undo-delete-edit.md` §17.4.
"""

import pytest


@pytest.mark.xfail(reason="scaffold: issue 145", strict=True)
def test_undo_guarantees_placeholder() -> None:
    # TODO(issue 145): undo_baseline.txt byte-identical; run, undo, redo every write command and compare live rows; a crash mid-undo leaves ledger and group count unchanged; guard completeness.
    raise NotImplementedError
