# TUI graphs

## Goal

Add charts to the TUI, after `tui-wiring` has landed its read-only views.
Charts follow the shape of the data, not one chart type everywhere.

## Wanted (user, 2026-12-06)

- **Net worth over time:** a line chart over `NetWorthHistory`.
- **Budget:** a bar chart per capped account and period, showing overshoot
  against the cap.
- **Spending:** a pie chart of spending by classified account for a period.

## Open questions

- Terminal plotting library (a new dependency, no precedent in the codebase)
  versus Textual's own drawing, and whether it works over SSH on the Pi.
- Where each chart lives: on the existing net-worth and budget screens, or on
  its own screens.
- Which period and sampling rules each chart uses, and whether the CLI's
  defaults carry over.
- Whether a pie chart of spending needs a new report use case; today's
  reports may not return spending by account.
- How charts degrade in a narrow terminal.

## Depends on

`tui-wiring` parts 1 (screens, table layer, error display). Read-only, so no
writes and no undo concerns.
