# Readable CLI command names

## Overview

`kohle-cli` has 59 flat commands whose names grew one slice at a time and mix
styles: verb-object (`add-account`, `set-price-source`), report nouns
(`balance`, `positions`), two spellings of listings (`list-accounts`,
`list-child-accounts`), and phrases (`who-owes-what`, `entries-in-period`).
This work renames all of them in one sweep into Click command groups, one
group per concept, with a few everyday verbs left at the top level. Then a
person can guess the names when driving kohle by hand, and when writing the
Python or bash scripts and cron jobs that chain its commands. The TUI is meant
to become the app; the CLI stays the surface for cron, imports, agents and
quick one-off calls, and a vocabulary that maps onto concepts gives the TUI
the same structure. The entry point stays `kohle-cli`, separate from
`kohle-tui`.

Facts corrected since the original brief: there are 59 commands, not about 25.
`add-rule` and `remove-rule` no longer exist (retired by
`retire-quick-rule-commands`). `init`, settings, budgeting and
`cli-documentation` have already landed, so `docs/reference.md` is already
generated from the Click definitions by mkdocs-click. No `strict-classification`
work exists. The commands still to be added come from `savings-targets` and
`expected-payments`, and the roadmap moves this work ahead of both so their
commands get names under this scheme from the start.

## Goals

- Every command is renamed according to the mapping below, in one sweep. No
  command keeps its old name unless the mapping says so.
- Groups are real `click.Group` subcommands of `cli`: `kohle-cli --help` lists
  the top-level verbs and the groups, and `kohle-cli <group> --help` lists that
  group's commands.
- Calling an old name does not run anything. It exits with an error that
  names the replacement, for example
  ``Error: `add-account` was renamed to `kohle-cli account add` ``. These hints
  stay until the January rollout and are then removed. There are no working
  aliases.
- `entries-in-period ACCOUNT START END` becomes
  `ledger-entries list ACCOUNT --from DATE --to DATE`, matching `budget`,
  `spending` and `net-worth-history`. No other arguments or options change.
- `list-child-accounts` is removed; `account list ACCOUNT` already shows an
  account and its sub-accounts.
- Everything that quotes a current command name is updated to the new name:
  the guide pages in `docs/` (their checked `console` examples must pass), the
  README, `dev/beta-sandbox.sh`, the tests, and every user-visible message in
  `kohle/` that names a command, such as error hints in use cases, services
  and domain errors. Docstrings and comments that quote a command name follow
  too.
- The naming convention is written down in `dev/docs/` so that commands added
  later follow it. It covers: which concept group a command belongs to; that
  only the everyday verbs listed below are top-level; the verb set (`add`,
  `list`, `show`, `rename`, `move`, `set`, `set-<field>`, `end`, with inverses
  spelled `un<verb>`, plus verbs that belong to one concept such as `join`,
  `split`, `complete`, `fetch`, `load` and `run`); that a filtered
  listing is `list-<filter>` rather than a bare filter word or a flag; and
  that a group or report name says what it is about when a single word would
  be ambiguous (`ledger-entries`, `spending-cap`, `residence-state`,
  `net-worth-sampling`, `classification-rules`, `open-positions`,
  `realised-gains`).
- `config` and `setting` stay two groups. Their help text, both in
  `kohle-cli --help` and in each group's own `--help`, says which is which:
  `config` is this device's config file (`config.toml`), and `setting` is
  stored in the ledger.
- **Acceptance:**
  - A test checks that every group under `cli` has a section in the generated
    command reference.
  - A test checks that every old name in the mapping fails with its
    replacement named. The mapping below is the hint table.
  - A test checks that the help text of `config` and `setting` names the
    device config file and the ledger respectively.
  - The full suite and `mkdocs build --strict` for both sites pass.

### Mapping

Top-level commands:

| Old | New |
|---|---|
| `init` | `init` |
| `migrate` | `migrate` |
| `snapshot` | `snapshot` |
| `import-statement` | `import` |
| `record` | `record` |
| `record-split` | `record-split` |
| `undo` | `undo` |
| `redo` | `redo` |
| `list-operations` | `history` |

Grouped commands:

| Old | New |
|---|---|
| `list-config` | `config list` |
| `get-config` | `config get` |
| `list-settings` | `setting list` |
| `set-setting` | `setting set` |
| `list-states` | `residence-state list` |
| `move-state` | `residence-state set --from` |
| `list-caps` | `spending-cap list` (provisional) |
| `set-cap` | `spending-cap set` (provisional) |
| `end-cap` | `spending-cap end` (provisional) |
| `list-sampling-rules` | `net-worth-sampling list` |
| `set-sampling-rules` | `net-worth-sampling set` |
| `add-account` | `account add` |
| `list-accounts` | `account list [ACCOUNT]` |
| `list-child-accounts` | removed (use `account list ACCOUNT`) |
| `rename-account` | `account rename` |
| `move-account` | `account move` |
| `set-account-iban` | `account set-iban` |
| `add-unit` | `unit add` |
| `list-units` | `unit list` |
| `rename-unit` | `unit rename` |
| `fetch-prices` | `price fetch` |
| `set-price-source` | `price set-source` |
| `list-importer-plugins` | `plugin list` |
| `entries-in-period` | `ledger-entries list ACCOUNT --from --to` |
| `set-entry-description` | `ledger-entries set-description` |
| `reclassify` | `ledger-entries reclassify` |
| `split-line` | `ledger-entries split` |
| `unsplit-line` | `ledger-entries unsplit` |
| `list-unclassified` | `ledger-entries list-unclassified` |
| `show-rules` | `classification-rules show` |
| `apply-rules` | `classification-rules load FILE` |
| `edit-rules` | `classification-rules edit` |
| `classify-rules` | `classification-rules run` |
| `join-transfer` | `transfer join` |
| `unjoin-transfer` | `transfer unjoin` |
| `list-unmirrored-transfers` | `transfer list-unmirrored` |
| `complete-remittance` | `remittance complete` |
| `uncomplete-remittance` | `remittance uncomplete` |
| `list-pending-remittances` | `remittance list-pending` |
| `add-group` | `split-group add` |
| `rename-group` | `split-group rename` |
| `balance` | `report balance` |
| `net-worth` | `report net-worth` |
| `net-worth-history` | `report net-worth-history` |
| `positions` | `report open-positions` |
| `realised` | `report realised-gains` |
| `budget` | `report budget` |
| `spending` | `report spending` |
| `who-owes-what` | `report owed` |
| `settle-up` | `report settle-up` |

Why some names read the way they do:

- **`split-group`**: "group" alone already means an undo operation group, in
  `undo GROUP` and `history`.
- **`list-<filter>`** (`ledger-entries list-unclassified`,
  `transfer list-unmirrored`, `remittance list-pending`): a bare filter word does not say the command
  lists anything. With the prefix, every listing in a group starts with
  `list`, so it is easy to guess.
- **`report open-positions`, `report realised-gains`**: `positions` and
  `realised` read as fragments. The full names say what the report shows.
  `report owed` and `report settle-up` stay as they are.
- **`spending-cap`** (provisional): `cap` alone does not say what is capped.
  The user will review it once more against **`expense-cap`**, which names
  the account type the caps sit on. Whichever is chosen, it is the only
  thing that changes; the commands under it are `list`, `set` and `end`
  either way.
- **`ledger-entries`**: `entry` alone was vague, and `ledger-entries` says
  what they are: the entries recorded in the ledger.
- **`residence-state`**: the state is the German federal state the user
  lives in. The ledger uses it to work out the last working day of the month
  from that state's holidays. `state` alone reads like program or ledger
  status. The user expects this concept to evolve and generalise, so the
  group name may change then (see Non-Goals).
- **`net-worth-sampling`**: the rules choose which dates `report
  net-worth-history` samples. `sampling` alone does not say of what.
- **`classification-rules`**: `rule` alone did not say what the rules are
  for.
- **`classification-rules load FILE`**: it replaces the rules with the
  contents of a file, after showing the plan. `apply` was easy to confuse
  with applying the rules to entries.
- **`classification-rules run`**: it classifies the unclassified entries with
  the current rules. With the group naming the rules, `run` is enough.
- **Kept as they are**: top-level `history`, the `add` verb in
  `account add` and `unit add`, and `classification-rules edit`.
  `reclassify` and `list-unclassified` stay in `ledger-entries` rather than
  moving to `classification-rules`, because they act on entries, not on the
  rules.

## Non-Goals

- Renaming the entry point to `kohle`: the TUI will be integral, and the two
  entry points stay distinct.
- Machine-readable output. Output stays human-readable tables for now. Once
  the TUI is stable, machine-readable output is evaluated as a separate
  effort. Its format must serialise and deserialise faithfully (round-trip) for
  agents and other programs, not merely be parseable.
- A general audit of arguments and options, such as `record`'s `--from`
  meaning the credit account while elsewhere it means a date. Only the
  `entries-in-period` dates change here.
- Working aliases for old names, or keeping the old-name hints past the
  January rollout.
- Rewriting history: `dev/issues/`, `dev/design/`, `dev/specs/` and commit
  messages keep quoting the names that existed when they were written.
- Changes to behaviour, output or the TUI beyond the names, the removed
  `list-child-accounts`, and the `ledger-entries list` date options.
- Merging `record-split` into `record`, or removing the `un<verb>` inverses in
  favour of generic `undo`.
- Deferred follow-up: how the last day of the month is worked out for a user
  outside Germany, for example through another plugin. That is a separate
  design question, which the user will take to the colleague agent after
  this spec is frozen. This rename only names the current concept
  `residence-state`; the group may be renamed when that work generalises it.

## Technical Approach

- Python 3.12 with Click, all in `kohle/app/cli/cli.py`. The groups are
  `click.Group` objects, not an annotation over flat commands. They must keep
  what `_KohleGroup` / `_KohleCommand` provide today: the config read, the
  reader-device refusal for `writes=True` commands, and the ledger open and
  revision check. `<command> --help` must keep working with a bad config file
  or no ledger.
- The user wants the old-name hint handled in `_KohleGroup`, at command
  resolution, so that no old name reaches a command body.
- `docs/reference.md` regenerates through mkdocs-click; its directive may need
  options that render the nested groups. The guide pages and README are
  edited by hand.
- The convention goes in `dev/docs/` (for example `guide.md`).

## Open Questions

- `spending-cap` or `expense-cap` for the caps group. `spending-cap` stands
  until the user decides otherwise.

Everything else was answered by the user, as relayed by the coordinator:

- groups vs flat names;
- the mapping, including the revision that added `list-<filter>`, the longer
  report names, `ledger-entries`, `residence-state`, `net-worth-sampling` and
  the `classification-rules` group with `show`, `load`, `edit` and `run`;
- reports under `report`;
- `split-group`;
- dropping `list-child-accounts`;
- the scope of option changes;
- clean break with hints;
- one sweep plus a written convention;
- timing: now, ahead of `savings-targets`.
