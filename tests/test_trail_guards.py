"""Write guard — every runtime write is recorded with its before-values, and no service writes through bulk or raw SQL.

Issue 138, 145. Design `dev/design/undo-delete-edit.md` §3.3, §17.4.
"""

import pytest


@pytest.mark.xfail(reason="scaffold: issue 138, 145", strict=True)
def test_trail_guards_placeholder() -> None:
    # TODO(issue 138, 145): extend conftest.py's label guard (issue 137) so the autouse fixture checks each commit against what was saved, before-values read from the database; source scan bans bulk/raw SQL writes in services.
    raise NotImplementedError
