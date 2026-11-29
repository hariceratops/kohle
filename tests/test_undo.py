"""Undo and redo through the use cases and the CLI.

Issue 139-144. Design `dev/design/undo-delete-edit.md` §17.3.
"""

import pytest


@pytest.mark.xfail(reason="scaffold: issue 139-144", strict=True)
def test_undo_placeholder() -> None:
    # TODO(issue 139-144): spec testables (cap 200→250, record 50.00, wrong-account import, buy/sell, add X then record); one test per command of 140, 141, 143, 144; redoing from scratch; each refusal leaves every table and the group count unchanged and names the blocker.
    raise NotImplementedError
