# [feat] `account`, `unit`, `price` and `plugin` groups

Rename the commands for accounts, units, prices and plugins into their concept groups and drop `list-child-accounts`. Spec: `dev/specs/cli-command-naming.md`. Depends on 175.

## Acceptance Criteria

- These renames hold, with unchanged arguments, options and output: `add-account`→`account add`, `list-accounts`→`account list [ACCOUNT]`, `rename-account`→`account rename`, `move-account`→`account move`, `set-account-iban`→`account set-iban`, `add-unit`→`unit add`, `list-units`→`unit list`, `rename-unit`→`unit rename`, `fetch-prices`→`price fetch`, `set-price-source`→`price set-source`, `list-importer-plugins`→`plugin list`.
- `list-child-accounts` is removed; its hint says to use `account list ACCOUNT`, and `account list ACCOUNT` shows the account and its sub-accounts as before.
- Every old name above fails with its replacement named, and the hint-table test from 175 covers the new rows.
- Messages, docstrings and tests in `kohle/` and `tests/`, the guide pages, the README and `dev/beta-sandbox.sh` that quote these names use the new ones; `docs/` `console` examples pass.
- The full suite and `mkdocs build --strict` for both sites pass.
