"""Drives every CLI command this feature touches, on success and refusal paths.

Design `dev/design/tui-wiring.md` §8.4. Capture into
`tests/fixtures/tui_wiring_baseline.txt` in issue 153's second commit, from
pre-feature code and before any CLI change. Do not edit this script without
recapturing from pre-feature code.
"""


def capture() -> str:
    # TODO: list-accounts, entries-in-period, net-worth, balance, positions, budget,
    # import-statement, list-importer-plugins, list-operations, undo/redo,
    # the four edit commands, set-cap and move-state bad --from, record bad decimal
    raise NotImplementedError
