# [feat] `report` group

Move the nine report commands under `report`, with longer names where the old word read as a fragment. Spec: `dev/specs/cli-command-naming.md`. Depends on 175.

## Acceptance Criteria

- These renames hold, with unchanged arguments, options and output: `balance`→`report balance`, `net-worth`→`report net-worth`, `net-worth-history`→`report net-worth-history`, `positions`→`report open-positions`, `realised`→`report realised-gains`, `budget`→`report budget`, `spending`→`report spending`, `who-owes-what`→`report owed`, `settle-up`→`report settle-up`.
- Output of each report is byte-identical to before for the same ledger; the CLI baseline tests pass unchanged apart from the command line they invoke.
- Every old name above fails with its replacement named, and the hint-table test covers the new rows.
- Messages, docstrings and tests that quote these names use the new ones; the guide pages, README and `dev/beta-sandbox.sh` follow, and `docs/` `console` examples pass.
- The full suite and `mkdocs build --strict` for both sites pass.
