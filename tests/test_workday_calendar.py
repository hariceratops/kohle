"""Country-qualified workday-calendar codes (issue 184)."""

import pytest


def test_placeholder() -> None:
    # TODO: validation for DE, DE-BY, BY (hint), DE-XX, FR, FR-75, de-by, empty, 1, and with no plugin installed; calendar_lookup refusing a stored FR-75 with no French plugin; design §13 184 L1
    pytest.skip("scaffold: not written yet")
