# [feat] Calendar plugin interface and the German plugin

Working days are answered by an injected calendar plugin; recurrence code never names a country or the `holidays` package. Spec: `dev/specs/recurrence-sweep.md`. Depends on none.

## Acceptance Criteria

- A calendar interface answers which days are closed; nothing in it assumes pay or a state, so an exchange calendar can be another implementation later.
- `kohle/use_cases/recurrence.py` takes the calendar and no longer calls `holidays.country_holidays("DE", …)` itself.
- The German plugin is discovered like the importer and price plugins (the `kohle.plugins` entry points) and holds national and state holidays through `holidays`.
- The 24/31 December closing is held by the German plugin and applies only while a German code is in force.
- Existing German payday and cap behaviour is unchanged: the current tests pass without edits.
- The design records that this reverses the brief's "a calendar plugin: not now".
