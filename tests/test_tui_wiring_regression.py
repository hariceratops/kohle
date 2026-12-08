"""No regression in the CLI while the TUI shares its code. Design §8.4."""

from tests.oracle_blocks import without_list_operations
from tests.tui_wiring_baseline import BASELINE, run_script


def test_every_command_matches_the_pre_feature_tui_wiring_baseline(session_factory) -> None:
    assert without_list_operations(run_script(session_factory)) == without_list_operations(BASELINE.read_text())
