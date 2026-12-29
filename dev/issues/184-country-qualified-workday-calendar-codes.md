# [feat] Country-qualified `workday-calendar` codes and the migration

`workday-calendar` codes become ISO 3166-2 (`DE-BY`) or a country code alone, and the country part selects the plugin. Spec: `dev/specs/recurrence-sweep.md`. Depends on 183.

## Acceptance Criteria

- `workday-calendar set` accepts `DE-BY` and `DE`.
- A code with no installed plugin, or an unknown subdivision, is refused with the accepted codes listed.
- A bare `BY` is refused with a hint to write `DE-BY`.
- The migration renames `state_entries.state` to `calendar_entries.code` and rewrites or resets stored calendar rows. Existing data need not be preserved (a beta-only decision that sets no precedent).
- After the migration, a command that needs a missing history refuses with the command that sets it.
- The group's help text, `dev/docs/command-names.md` and `docs/budgeting.md` say it is the employer's (payroll) calendar, not the user's residence.
- One ledger carries on across a move abroad by a dated entry.
