# [feat] The TUI starts on a ledger and shows the accounts tree

The foundation slice: the shell, the rebuilt read side of the table layer and the accounts tree, with the dead TUI code deleted first. Useful on its own. Part 1 of `tui-wiring`.

## Acceptance Criteria

- The first commit deletes `kohle/infrastructure/model_serde.py`, `__get_policy__` in `kohle/domain/models.py`, `DemoApp`, every `DebitCategory` / `debit_categories` reference and the duplicate `AppPalleteCommands`.
- `kohle-tui` reads `config.toml`, resolves the ledger and checks the schema revision before any screen shows. Against a ledger one migration behind it exits with the CLI's `LedgerBehind` message.
- The shell has a header with the ledger path and a `READER` badge on a reader device, a tab bar, a one-line status bar and a footer listing the current screen's keys.
- Keys are vim-style: `j`/`k`/`h`/`l`, `gg`/`G`, `/`, `:` for the command palette, `escape` back, and a refresh key. Arrow keys work too. The palette offers the same screens.
- The accounts tree shows account, type and IBAN, expands and collapses, and is built from frozen row dataclasses returned by a use case, never ORM instances.
- The rebuilt table layer has no `unwrap()` on an error path. A `Result` error, expected or not, is shown in the status bar with the use case's own message and never exits the TUI or leaves a traceback.
- Each user action builds `UseCase(make_session()).execute(...)`; the controller never opens a `UnitOfWork`.
- The screen reloads when shown and on the refresh key.
- Browsing and refreshing leave `list-operations` unchanged.
- A first TUI guide page lists the screens and keys, and `AGENTS.md` stops saying `kohle-tui` is unwired.
