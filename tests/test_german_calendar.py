"""German calendar plugin (issue 183)."""

import pytest


def test_placeholder() -> None:
    # TODO: the moved is_working_day table as is_closed; DE national; 24/31 December under every Land; importing the plugin and calling calendar() does not import holidays (subprocess); design §13 183 L1
    pytest.skip("scaffold: not written yet")
