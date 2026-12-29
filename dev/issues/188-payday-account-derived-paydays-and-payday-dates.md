# [feat] `--account` on payday entries, the derived paydays and `payday dates`

The salary credit that was actually recorded sets the payday; the stored rule forecasts and is the fallback. Spec: `dev/specs/observed-paydays.md`. Depends on none.

## Acceptance Criteria

- `kohle-cli payday set --from start|YYYY-MM-DD "<rule>" [--employer NAME] [--account ACCOUNT]` stores the salary account on the dated entry. It is not set in the per-device `config.toml`.
- The account must exist and be an income account other than `Unclassified Income`; anything else is refused. A parent account is allowed and its subtree counts, as with caps.
- Replacing an entry sets every column as given, so leaving out `--account` clears it, as `--employer` does. `payday list` shows the account, or `-`.
- One additive migration adds a nullable `account_id` foreign key to `payday_entries`; existing entries stay rule-only. The write is one operation group that `undo` and `redo` handle; the design decides what the key does to undo, redo and archiving of the referenced account.
- Within an entry that has an account, every credit to that account (or its subtree), read from live journal lines, is an observed payday on its `entry_date`. Debits are ignored, and two credits on the same day count as one. A line still in `Unclassified Income` is not observed.
- Each observed credit, the first included, stands for the rule date nearest to it. Rule dates before the first credit's are paydays (the fallback); from then on only credits are paydays and a month with no credit is not filled in; rule dates after the last credit's are forecasts, not paydays.
- An entry without an account, or with an account but no credit in its span, behaves as today: its rule dates are the paydays.
- Testable, with `last workday` and calendar `DE-BY`: a credit on 22 December 2026 stands for 30 December and the next forecast payday is 29 January 2027, not 31 December. A credit to `Salary` on 15 January cuts a period; once reclassified to `Bonus` the period runs on.
- `kohle-cli payday dates [--from D --to D]` lists each payday with its source (`observed`, `rule` or `forecast`) and the rule date it stands for. The default range is `--to` today and `--from` 1 January of `--to`'s year; a range that reaches today ends with the next forecast.
- Paydays are derived on every read and nothing derived is stored; undoing or redoing an import, soft-deleting an entry, reclassifying a line and importing out of order change them on the next read, with nothing refused.
- The derivation is pure, in `kohle/use_cases/payday.py`, given the payday history and the salary-account credit dates.
- `docs/budgeting.md`, `docs/reports.md` and `dev/docs/command-names.md` (the `payday dates` row and `--account`) are updated.
