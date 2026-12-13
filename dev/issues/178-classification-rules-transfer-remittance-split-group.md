# [feat] `classification-rules`, `transfer`, `remittance` and `split-group` groups

Rename the rules, transfer, remittance and split-group commands into groups whose names say what they are about. Spec: `dev/specs/cli-command-naming.md`. Depends on 175.

## Acceptance Criteria

- These renames hold, with unchanged arguments, options and output: `show-rules`→`classification-rules show`, `apply-rules`→`classification-rules load FILE`, `edit-rules`→`classification-rules edit`, `classify-rules`→`classification-rules run`, `join-transfer`→`transfer join`, `unjoin-transfer`→`transfer unjoin`, `list-unmirrored-transfers`→`transfer list-unmirrored`, `complete-remittance`→`remittance complete`, `uncomplete-remittance`→`remittance uncomplete`, `list-pending-remittances`→`remittance list-pending`, `add-group`→`split-group add`, `rename-group`→`split-group rename`.
- `classification-rules load` still shows the plan before replacing the rules and still honours `--yes`; `classification-rules run` still classifies the unclassified entries with the current rules.
- Every old name above fails with its replacement named, and the hint-table test covers the new rows.
- Messages, docstrings and tests that quote these names use the new ones, including hints in use cases and services; the guide pages, README and `dev/beta-sandbox.sh` follow, and `docs/` `console` examples pass.
- The full suite and `mkdocs build --strict` for both sites pass.
