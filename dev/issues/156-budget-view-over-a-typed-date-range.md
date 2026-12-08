# [feat] Budget view over a typed date range

A read-only budget screen over `QueryBudget`. Depends on 153.

## Acceptance Criteria

- The range is a typed from and to date, defaulting as `kohle-cli budget` does (1 January through today). The CLI's validation messages are shown for an end date after today or a start after the end.
- A summary strip shows total spent against total capped.
- One row per cap period in the range shows its own period start and end, cap, spent, over, and a note (over, short, partial day), followed by the unclassified and uncapped rows.
- Overshoot is red. No month assumption is made and no stepping applies.
- The rows match `kohle-cli budget` on the same scratch ledger.
- The guide page covers the screen.
