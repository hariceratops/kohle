# [chore] Naming convention and final sweep

Write the convention down for later commands and close the feature by checking nothing still carries an old name. Spec: `dev/specs/cli-command-naming.md`. Depends on 175 to 180.

## Acceptance Criteria

- `dev/docs/` has the naming convention: which concept group a command belongs to, that only the everyday verbs `init`, `migrate`, `snapshot`, `import`, `record`, `record-split`, `undo`, `redo` and `history` are top-level, the verb set including `un<verb>` inverses and the verbs that belong to one concept, `list-<filter>` for filtered listings, and that a group or report name says what it is about when one word would be ambiguous.
- A test checks that the hint table matches the spec's mapping row for row, so every one of the 59 old names is either kept, renamed with a hint, or removed with a hint.
- A grep of `kohle/`, `tests/`, `docs/`, the README, `dev/beta-sandbox.sh` and `AGENTS.md` finds no old command name outside the hint table; `dev/issues/`, `dev/design/`, `dev/specs/` and commit messages are left as written.
- `kohle-cli --help` lists only the everyday verbs and the groups, and every group's `--help` lists its commands.
- The full suite and `mkdocs build --strict` for both sites pass.
