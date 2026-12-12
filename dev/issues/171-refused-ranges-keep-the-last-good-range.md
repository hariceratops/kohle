# [feat] Refused ranges keep the last good range and turn the field red

A range a view refuses queries nothing, keeps what the view showed, and marks the field red, on all four range headers. Each view states its limits once. Depends on 169.

## Acceptance Criteria

- Each view states the bounds a field may take given today and the other field: Accounts follows `_period_lines` (a `from` on or after `to` is refused), Spending, Budget and Net worth follow `kohle/app/parsing.py`; refusal on apply comes from that statement.
- A refused typed range queries nothing and keeps the last good range and its lines or bars; Accounts no longer empties its table.
- The field the refusal is about is red: the field whose text is not a date, else the field just typed; the status line shows the view's existing message unchanged.
- The red mark clears when a range applies, or when `escape` in the field puts back the applied range.
- On Accounts, typing a `to` equal to the `from` and `enter` keeps the lines, marks `to` red and shows the `entries-in-period` message; on Spending, a `to` after today keeps the bars and marks `to` red.
- Red is the existing red; no colour is added. `docs/tui.md` replaces "the table is emptied" in this commit.
