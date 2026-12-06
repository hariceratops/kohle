# [feat] Open an account's statement over a typed date range

`enter` on an account opens its statement: the lines posted to it, one row per line. Depends on 153.

## Acceptance Criteria

- Rows show the entry's date and description, and the line's quantity and unit. There is no running balance.
- The range is a typed from date and to date. `[` and `]` shift it back and forward by its own length. It does not snap to budget or payday periods.
- The view shows exactly the lines `entries-in-period` lists for the same account and range.
- The data comes from a use case returning frozen row dataclasses, not ORM instances.
- An invalid date is shown in the status bar and the TUI stays up.
- The guide page covers the screen and its keys.
