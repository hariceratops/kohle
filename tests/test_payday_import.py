"""The import's payday line (issue 191). Design §8, §13."""

import pytest


def test_placeholder() -> None:
    # TODO: one credit gives one line; two credits give two, ascending; a re-import gives none;
    # no account set, output identical to the same import with no payday entry; a credit into
    # Unclassified Income gives no line, nor does the later reclassify; a credit on an already
    # observed date gives no line; no `start` entry gives no line and exit 0; the TUI import shows
    # no line; design §13 191 L3
    pytest.skip("scaffold: not written yet")
