# [feat] Command groups, old-name hints, `config` and `setting`

Introduce Click command groups under `cli`, the old-name hint mechanism, and the first two groups, `config` and `setting`, so every later slice only adds rows to the mapping. Spec: `dev/specs/cli-command-naming.md`. No dependencies.

## Acceptance Criteria

- `list-config`, `get-config`, `list-settings` and `set-setting` become `config list`, `config get`, `setting list` and `setting set`, with unchanged arguments, options and output.
- Groups are real `click.Group` objects keeping what `_KohleGroup` and `_KohleCommand` provide: the config read, the reader-device refusal for `writes=True` commands, and the ledger open and revision check. `<group> <command> --help` works with a bad config file or no ledger.
- Calling an old name runs nothing and exits non-zero with an error naming the replacement, for example ``Error: `list-settings` was renamed to `kohle-cli setting list` ``. The hint is resolved in `_KohleGroup` and the hint table is the spec's mapping; later slices add their rows to it.
- A test checks that every old name in the hint table fails with its replacement named, and that the table holds no entry whose new name does not resolve.
- `kohle-cli --help` and each group's own `--help` say that `config` is this device's config file (`config.toml`) and `setting` is stored in the ledger, and a test checks the wording.
- `docs/reference.md` renders nested groups: the nested groups already render, and `attr_list` is added to `docs/mkdocs.yml` so each heading gets a unique path anchor (`#kohle-cli-account-add`); the directive itself does not change. `mkdocs-click` joins the `dev` extra. A test renders the real `docs/reference.md` and checks that every group under `cli` has a heading.
- Operation-group labels written from now on follow the new names (`settings.py` writes `setting set`, not `set-setting`); labels already stored are left as written.
- Messages, docstrings and tests in `kohle/` and `tests/`, and the guide pages and README, that quote the four old names use the new ones, naming a command in full as `` `kohle-cli <path>` ``; `docs/` `console` examples pass.
- The full suite and `mkdocs build --strict` for both sites pass.
