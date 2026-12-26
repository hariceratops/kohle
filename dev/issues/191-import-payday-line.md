# [feat] The import prints its payday line

Importing the statement that carries the salary credit is how the month is closed, so the import says so. Spec: `dev/specs/observed-paydays.md`. Depends on 188.

## Acceptance Criteria

- An import that brings in an observed salary credit prints one extra line, for example `Payday 2027-01-29 (Salary): period 2026-12-30 – 2027-01-28 closed`.
- An import with no such credit prints nothing extra, and there is no `close` command.
- A closed period is not locked: late imports, edits and reclassifications inside it stay allowed and are recomputed.
- The TUI shows no payday line and no overdue marker.
- `docs/budgeting.md` shows the line in the import example.
