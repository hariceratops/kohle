# [feat] `payday` caps follow the derived paydays

A cap that names `payday` follows the observed paydays, with the forecast end and an overdue marker for the running period. Spec: `dev/specs/observed-paydays.md`. Depends on 188.

## Acceptance Criteria

- A `payday` cap's periods use the derived list: observed paydays where seen, rule dates elsewhere.
- Until the forecast payday the running period ends the day before it, so `report budget` shows `day 12 of 31` as today.
- From the forecast payday on, while no credit has been seen, the period runs through today and is marked `salary overdue since <forecast date>`. The marker shows on the forecast day itself, before the statement is imported. A forecast date never becomes a payday by passing.
- Following payday is opt-in: caps with their own rule (`day 1`, `workday 25`, `every 3 months from …`) keep their own periods, and nothing makes a cap follow payday by default.
- `report spending` keeps calendar months, and `report budget` changes only by the overdue marker.
- `docs/budgeting.md` describes the forecast end and the marker.
