# Naming CLI commands

How `kohle-cli` commands are named, so that a command added later reads like
the existing ones. `tests/test_command_structure.py` and
`tests/test_old_command_names.py` guard the parts that can be checked.

## One concept, one group

A command belongs to the group of the concept it acts on. A command is
`kohle-cli <group> <verb>`. The groups:

| Group | Concept |
|---|---|
| `account` | Accounts and their sub-accounts |
| `unit` | Currencies and securities |
| `price` | Prices of units and where they come from |
| `plugin` | Installed plugins |
| `ledger-entries` | The entries recorded in the ledger |
| `classification-rules` | The rules that classify entries |
| `transfer` | Transfers between your own accounts |
| `remittance` | Remittances waiting for their other half |
| `split-group` | Split groups, such as a trip |
| `report` | Every report |
| `spending-cap` | Caps on expense accounts |
| `payday` | The dated rule your pay follows, with an optional employer label and salary account; `dates` lists the paydays |
| `workday-calendar` | The employer's (payroll) calendar that decides workdays, not where you live |
| `net-worth-sampling` | The rules that choose which dates the net-worth history samples |
| `config` | This device's config file, `config.toml` |
| `setting` | Settings stored in the ledger |

`config` and `setting` stay two groups, and each one's help says which is
which. A new concept gets a new group. A new report goes under `report`.

## The top level is closed

Only the everyday verbs are top-level: `init`, `migrate`, `snapshot`,
`import`, `record`, `record-split`, `undo`, `redo` and `history`. They are
not tied to one concept. `test_top_level_is_the_everyday_verbs_and_the_groups`
fails when anything else is added at the top, so extending the set is a
deliberate edit to that test and to this page.

## Verbs

Use these before inventing one: `add`, `list`, `show`, `rename`, `move`,
`set`, `set-<field>` (for example `set-iban`, `set-source`), and `end`.

An inverse is spelled `un<verb>`: `split` and `unsplit`, `join` and
`unjoin`, `complete` and `uncomplete`.

Some verbs belong to one concept: `join` (transfer), `split` (ledger
entries), `complete` (remittance), `fetch` (price), `load` and `run`
(classification rules), `dates` (payday). Add one only when no general verb says the same.

A filtered listing is `list-<filter>`, as in `ledger-entries
list-unclassified`, `transfer list-unmirrored` and `remittance list-pending`.
A bare filter word does not say that the command lists anything, and the
prefix makes every listing in a group start with `list`. It is a separate
command, not a flag on `list`.

## Names say what they are about

When one word would be ambiguous, the group or report name says what it is
about: `ledger-entries`, `spending-cap`, `workday-calendar`,
`net-worth-sampling`, `classification-rules`, `report open-positions`,
`report realised-gains`. `group` alone already means an undo operation group,
which is why split groups are `split-group`.

## In the code

- Every group and every command passes `name=` explicitly, so the CLI name
  sits beside its decorator. Functions are `<group>_<verb>_cmd`.
- Every leaf declares `writes=` itself. Nothing is inherited from the group,
  because groups mix reads and writes.
- A group's docstring is its help text. Its first sentence is what
  `kohle-cli --help` shows, so keep it to about 50 characters.
- A message that names a command quotes it in full as
  `` `kohle-cli <path>` ``. `test_quoted_invocations_resolve` checks that
  every such quote in `kohle/`, `docs/`, the README, `AGENTS.md`, these
  pages and `dev/beta-sandbox.sh` names a real command.
- An operation-group label follows the command path, for example
  `account add Checking`. Labels already stored in a ledger are not
  rewritten.
