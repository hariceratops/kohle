# [feat] Calendar popup on the Accounts range, choosing applies the range

A popup calendar picks a date for a range field and applies the range at once, with the days the view refuses dimmed and blocked. Built on Accounts first. Depends on 171.

## Acceptance Criteria

- `down` on a focused date field opens a Monday-first month grid with the month and year above it, starting on the field's date, else its applied date, else today; focusing a field alone does not open it.
- Keys: `h`/`left` and `l`/`right` move a day, `k`/`up` and `j`/`down` a week, `[`/`]` a month and `{`/`}` a year, clamped to the month's last day (`2026-01-31` then `]` gives `2026-02-28`), `t` today; the cursor crosses month edges and dimmed days.
- `enter` on a valid day puts `YYYY-MM-DD` in the field, closes the calendar, returns focus and applies the range at once; the Accounts lines match `kohle-cli entries-in-period` for it.
- `escape` closes it, leaves the field as it was and queries nothing.
- Days Accounts refuses are dim (the `to` calendar dims the `from` day and earlier, the `from` calendar the `to` day and later); `enter` on one does nothing and shows the message applying it would show.
- A typed date plus `enter` still applies; while the calendar is open the view's keys, the shell's keys and the palette do not act.
- It fits 80×24, works on a reader device, writes nothing, is built with Textual alone, and the help lists its keys under their own heading.
- `docs/tui.md` describes the calendar in this commit.
