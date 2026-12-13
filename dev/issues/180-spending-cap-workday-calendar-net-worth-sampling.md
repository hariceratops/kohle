# [feat] `spending-cap`, `workday-calendar` and `net-worth-sampling` groups

Rename the cap, state and sampling commands into groups whose names say what they are about. Spec: `dev/specs/cli-command-naming.md`. Depends on 175.

## Acceptance Criteria

- These renames hold, with unchanged arguments, options and output: `list-caps`→`spending-cap list`, `set-cap`→`spending-cap set`, `end-cap`→`spending-cap end`, `list-states`→`workday-calendar list`, `move-state`→`workday-calendar set --from`, `list-sampling-rules`→`net-worth-sampling list`, `set-sampling-rules`→`net-worth-sampling set`.
- The stored values, the dated history of the calendar and the sampling and cap rule grammars are untouched; this slice changes names only.
- Every old name above fails with its replacement named, and the hint-table test covers the new rows.
- Messages, docstrings and tests that quote these names use the new ones, including hints in use cases and domain errors; the guide pages, README and `dev/beta-sandbox.sh` follow, and `docs/` `console` examples pass.
- The full suite and `mkdocs build --strict` for both sites pass.
