# [feat] `ledger-entries` group, `import` and `history`

Rename the entry commands into `ledger-entries`, give `ledger-entries list` date options, and shorten `import-statement` and `list-operations` at top level. Spec: `dev/specs/cli-command-naming.md`. Depends on 175.

## Acceptance Criteria

- These renames hold: `entries-in-period`→`ledger-entries list ACCOUNT --from DATE --to DATE`, `set-entry-description`→`ledger-entries set-description`, `reclassify`→`ledger-entries reclassify`, `split-line`→`ledger-entries split`, `unsplit-line`→`ledger-entries unsplit`, `list-unclassified`→`ledger-entries list-unclassified`, `import-statement`→`import`, `list-operations`→`history`.
- `ledger-entries list` takes `--from` and `--to` and accepts the same date forms as `budget`, `spending` and `net-worth-history`; its output is otherwise unchanged. No other argument or option changes.
- Every old name above fails with its replacement named, and the hint-table test covers the new rows.
- `record`, `record-split`, `undo`, `redo`, `init`, `migrate` and `snapshot` keep their names.
- Messages, docstrings and tests that quote these names use the new ones, including error hints in use cases, services and domain errors; the guide pages, README and `dev/beta-sandbox.sh` follow, and `docs/` `console` examples pass.
- The full suite and `mkdocs build --strict` for both sites pass.
