# [feat] The payday history and the `payday` group

Payday becomes one stored, dated rule with an optional employer label. Spec: `dev/specs/recurrence-sweep.md`. Depends on 184, so the first entries are evaluated under the right calendar.

## Acceptance Criteria

- `kohle-cli payday set --from start|YYYY-MM-DD "<rule>" [--employer NAME]` and `kohle-cli payday list` work, with no `end`. Setting an entry on an existing from-date replaces it.
- Each write is an operation group, labelled after the command path, that `undo` and `redo` revert and re-apply.
- The paydays of an entry are the dates its rule lands on from its from-date up to the day before the next entry's from-date; a shift uses the calendar in force on the unshifted date.
- With `last workday` from `start` and `last thu` from 2027-02-01, January 2027's payday is 29 January and February's is 25 February.
- A new dated table is added with its migration, shaped like `state_entries`.
- `dev/docs/command-names.md` has a `payday` row and `docs/budgeting.md` describes the group.
