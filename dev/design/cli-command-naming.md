# Design: Readable CLI command names

Spec: `dev/specs/cli-command-naming.md` (frozen, commit a453b88). Issues:
`dev/issues/175`–`181`. Order: 175, then 176–180 one at a time in number
order, then 181 (§9).

The spec leaves a few things open. They are collected in §2. Q1 blocks
slice 175. The rest of this design assumes the recommended answer for each
one and says what changes if the answer is different.

---

## 1. Decisions at a glance

| Question | Decision | § |
|---|---|---|
| How groups keep the config read, the reader refusal, the ledger open and `--help` | Nothing moves. `_KohleCommand.invoke` still does all of it, per leaf command. `_KohleGroup` gets `group_class = type`, so `@cli.group()` makes `_KohleGroup` subgroups whose `command_class` is `_KohleCommand`. A group never reads config or opens the ledger, so `<group> --help`, `<group> <cmd> --help` and a bare `<group>` work with a bad config or no ledger. | 3 |
| `writes` / `opens_ledger` on groups | Not inherited. Every leaf still declares `writes=` (it stays required). Groups carry neither flag. | 3.2 |
| Where old names are refused | In `_KohleGroup.resolve_command`, only when `ctx.parent is None`, and before Click looks the name up. The refusal is raised before any config read, ledger open or argument parse. | 4.1 |
| Hint table | Two module constants in `cli.py`, `RENAMED_COMMANDS` and `REMOVED_COMMANDS`, mapping old name → the spec's "New" cell verbatim. The same constants drive the hint test, and the spec-mapping test parses the spec's tables. | 4.2, 4.4 |
| Hint with arguments | Arguments, options and `--help` after an old name are ignored. The message names only the replacement. | 4.3 |
| Hint error form | `click.ClickException`, so the output is `` Error: `old` was renamed to `kohle-cli new` `` and the exit code is 1. | 4.3 |
| Module layout | Everything stays in `kohle/app/cli/cli.py`. One block of group definitions sits after `cli`. Commands stay where they are, and only their decorator and `def` lines change. | 5 |
| Reference page | mkdocs-click 0.9.0 already recurses into nested groups. The missing piece is the `attr_list` extension in `docs/mkdocs.yml`. With it, headings become full paths (`kohle-cli account add`) with unique anchors. The directive does not change. | 6 |
| "Every group has a section" test | Render the real `docs/reference.md` with Python-Markdown plus `mkdocs-click` and `attr_list`, then check for a `kohle-cli-<group>` heading id for every group in the tree. `mkdocs-click==0.9.0` joins the `dev` extra. | 6.2 |
| Keeping test invocations honest mid-migration | A temporary autouse fixture in `conftest.py` makes any test that invokes an old name fail at that call, even when the test never checks the exit code. | 9.2 |
| Messages that quote commands | No constants module. A user-visible message names a command as `` `kohle-cli <path> …` ``. A permanent test resolves every `kohle-cli …` quote in `kohle/`, `docs/`, the README, AGENTS.md, the tapes and `dev/beta-sandbox.sh` against the command tree. A temporary sweep test, driven by the hint table, finds bare old names. | 8 |
| Operation-group labels | They follow the new names for groups written from now on (`account add Checking`). Labels already stored are left as written. **Needs the user's confirmation (Q1).** | 2, 8.3 |
| `ledger-entries list` dates | `--from` and `--to` use `click.DateTime(formats=["%Y-%m-%d"])`, the same as `budget`/`spending`/`net-worth-history`. Both are required (Q2). `QueryJournalByPeriod.execute` takes `date`s. | 9.3 (177) |
| `list-child-accounts` | Removed, together with its now-dead `ListChildAccounts` use case and that use case's test. `list_child_accounts_service` stays, because splitting uses it. | 9.3 (176) |
| Naming convention | New page `dev/docs/command-names.md`, added to the dev nav and index. | 9.3 (181) |

---

## 2. Open questions ⚠

These are things the spec does not decide. Each has a recommendation, and
the design is written for that recommendation.

**Resolved by the user, 2026-12-13: all of Q1 to Q6 take their recommended
answer.** The text below stays as the rationale.

**Q1. Operation-group labels (blocks 175).** About 30 `ctx.label = f"add-account
{name}"` sites in `kohle/use_cases/` store a command name in
`operation_groups.label`. The label is shown by `history`, by `undo`/`redo`
("Undid group 5: add-account Checking"), by the TUI history screen, and inside
undo labels (`undo 5: add-account …`). The spec's Goals say every user-visible
message in `kohle/` that names a command takes the new name. The Non-Goals say
history is not rewritten, but they list only `dev/` and commits. No code
matches on label text (checked: labels are display-only).

*Recommendation:* new groups get new labels (`setting set foo=x`,
`account add Checking`). Stored labels are left alone, with no migration,
because rewriting them would be an audit-trail write outside `crud_*`. A
ledger from before the rename then shows both forms in `history`.

*If the user wants labels unchanged instead:* leave every `ctx.label` line as
it is. The §8.2 sweep then needs a `ctx.label` exemption, and 181's "no old
name in `kohle/`" criterion has to carve labels out. The baseline fixtures'
history blocks stay byte-identical in that case.

**Q2. Are `ledger-entries list --from/--to` required?** The spec gives the
synopsis `ACCOUNT --from DATE --to DATE` and asks for "the same date forms",
but says nothing about defaults. `budget`, `spending` and `net-worth-history`
all have defaults, and each one is different.

*Recommendation:* both required. Defaults would be new behaviour, and the
spec allows only the change from positional to options. The existing
semantics are kept: both ends inclusive, and refused when `--from` is on or
after `--to`. One output change follows from using Click's type: a malformed
date now gets Click's `Invalid value for '--from'` usage error (exit 2)
instead of `Unable to parse date from str …` (exit 1). That is the same
behaviour as the three commands the spec points to.

**Q3. Messages gain the `kohle-cli ` prefix.** Some messages name a command
bare today, for example `unjoin-transfer 5 first`, `run show-rules or
edit-rules again`, `list-caps shows its history` and `use show-rules and
apply-rules`. Renaming them to `transfer unjoin 5 first` reads badly, and the
drift test in §8.1 can only check a quote it can recognise.

*Recommendation:* when a slice renames such a message, it also rewrites it to
`` `kohle-cli transfer unjoin 5` first ``. This is a small output change
beyond the name itself, so the user should confirm it.

**Q4. The January removal has no issue.** §4.5 lists exactly what to delete.
Suggest filing it as an issue or brief so it is not lost.

**Q5. Who regenerates `docs/demo/taste.gif`?** The README "taste" block
changes in 176, 177, 178 and 179, and `taste.tape` must change with it, which
a test enforces. The GIF needs vhs, ttyd and ffmpeg (`dev/docs/demo-gif.md`).

*Recommendation:* the user regenerates it once, after 179 or in 181. The
suite does not check the GIF, and the page already allows it to lag behind
the tape.

**Q6. `dev/docs/` living pages.** 181's grep scope leaves out `dev/docs/`, but
`demo-gif.md` quotes `import-statement` and will host the convention.

*Recommendation:* treat `dev/docs/*.md` as living docs. Sweep them and include
them in both scans. Only `dev/issues/`, `dev/design/` and `dev/specs/` keep
the old names.

**Decided here, open to override.** The hint uses exit code 1
(`ClickException`) rather than 2 (`UsageError`), because the spec's example is
exactly `ClickException`'s format and a usage block would only add noise.
`kohle-cli --help` stays one alphabetical `Commands:` list mixing the verbs
and the groups, because the spec does not ask for two sections and Click's
default needs no formatter override.

**A correction to issue 175.** It says the mkdocs-click *directive* "gets the
options it needs". In 0.9.0 the directive has no such option. Nested groups
already render, and full-path headings are switched on by the `attr_list`
extension (§6).

---

## 3. The command tree (175)

### 3.1 `_KohleGroup`

```python
class _KohleGroup(click.Group):
    """`group_class = type` makes `@group.group()` build another _KohleGroup,
    so every leaf anywhere in the tree is a _KohleCommand. A group itself
    reads no config and opens no ledger: that all stays in the leaf's invoke,
    which is what keeps `--help` at every level working with a bad config
    file or no ledger."""
    command_class = _KohleCommand
    group_class = type

    def resolve_command(self, ctx: click.Context, args: list[str]):
        # Top level only: balance, net-worth, reclassify, settle-up, ... are
        # old top-level names and also new subcommand names.
        if ctx.parent is None and (refusal := _old_name_error(args[0])) is not None:
            raise refusal
        return super().resolve_command(ctx, args)
```

`_KohleCommand` is unchanged except for its docstring, which names
`config list` and `config get` instead of the old names. The behaviour was
checked with a prototype on Click 8.3.1:

- `ctx.obj` injected by tests flows down through the group context.
- `ctx.meta` is shared, so `pass_device_config` works under a group.
- `kohle-cli account` with no subcommand prints the group help and exits 2,
  as the root does.
- `kohle-cli account add --help` exits 0 before `invoke`.

### 3.2 No inheritance of `writes` / `opens_ledger`

Groups mix reads and writes: `setting` (list/set), `ledger-entries`,
`spending-cap`, `account` and more. A group-level default would be wrong for
part of each group. It would also bring back "classified by default", which
`writes` being required exists to prevent. So each leaf keeps declaring its
own flags:

```python
@config_group.command(name="list", opens_ledger=False, writes=False)
@pass_device_config
def config_list_cmd(config: DeviceConfig) -> None: ...
```

`Group.command()` passes the extra keyword arguments to `command_class`; the
prototype confirmed this.

### 3.3 The group block

All groups are defined in one block directly after `cli`, in the spec's
mapping order. Each slice adds only its own groups. Every group and every
command passes `name=` explicitly, so the CLI name sits literally beside its
decorator and does not depend on Click stripping a `_cmd`/`_group` suffix.

| Object | `name=` | Slice |
|---|---|---|
| `config_group` | `config` | 175 |
| `setting_group` | `setting` | 175 |
| `account_group`, `unit_group`, `price_group`, `plugin_group` | `account`, `unit`, `price`, `plugin` | 176 |
| `ledger_entries_group` | `ledger-entries` | 177 |
| `classification_rules_group`, `transfer_group`, `remittance_group`, `split_group_group` | `classification-rules`, `transfer`, `remittance`, `split-group` | 178 |
| `report_group` | `report` | 179 |
| `spending_cap_group`, `workday_calendar_group`, `net_worth_sampling_group` | `spending-cap`, `workday-calendar`, `net-worth-sampling` | 180 |

Each group's docstring is its help text. The first sentence is what
`kohle-cli --help` shows, so keep it to 50 characters or less. With 80
columns and `classification-rules` as the longest name, Click cuts at about
52.

- `config`: the first sentence names `config.toml`, for example "This
  device's config file, config.toml." The rest of the docstring says kohle
  never writes the file and that ledger settings are under
  `` `kohle-cli setting` ``.
- `setting`: "Settings stored in the ledger." The rest points to
  `` `kohle-cli config` `` for this device's file.

Command functions are renamed `<group>_<verb>_cmd` (for example
`classification_rules_load_cmd`), so a search for the command path finds its
body. Top-level renames become `import_cmd` with `name="import"` and
`history_cmd` with `name="history"`. Only the `def` line changes; no test
imports a command function.

---

## 4. Old-name hints

### 4.1 Where

The check runs at resolution in the root `_KohleGroup`, and before
`super().resolve_command`. Click's lookup would otherwise fail with "No such
command". By that point only the root's own options have been parsed, so:

- no `_KohleCommand.invoke` runs, so there is no config read, reader check or
  ledger open;
- no argument of the old command is parsed;
- no old name reaches a command body.

`ctx.parent is None` limits the check to the top level, where the flat names
were typed. Eight old names survive as new subcommand names (`balance`,
`budget`, `spending`, `net-worth`, `net-worth-history`, `settle-up`,
`reclassify`, `list-unclassified`), so a check on every level would refuse
`kohle-cli report balance`.

### 4.2 The table

```python
# Old flat names, refused at resolution until the January rollout deletes this
# block and _KohleGroup.resolve_command. Values are the spec mapping's "New"
# cells verbatim (dev/specs/cli-command-naming.md); tests check them row for row.
RENAMED_COMMANDS: dict[str, str] = {
    "list-config": "config list",
    "get-config": "config get",
    "list-settings": "setting list",
    "set-setting": "setting set",
    # each later slice appends its rows here
}
REMOVED_COMMANDS: dict[str, str] = {}  # 176 adds the account-list row


def _old_name_error(name: str) -> click.ClickException | None:
    if name in RENAMED_COMMANDS:
        return click.ClickException(f"`{name}` was renamed to `kohle-cli {RENAMED_COMMANDS[name]}`")
    if name in REMOVED_COMMANDS:
        return click.ClickException(f"`{name}` was removed; use `kohle-cli {REMOVED_COMMANDS[name]}`")
    return None
```

- The values are the spec cells, argument notation included. The hint for
  `entries-in-period` therefore reads `` `kohle-cli ledger-entries list
  ACCOUNT --from --to` ``. That is the one row whose argument shape changes,
  and it is where the user most needs the notation.
- The block (the comment, both dicts and `_old_name_error`) sits directly
  above `_KohleGroup` and is one contiguous deletion in January.
- The names are public because tests import them.
- `resolve_command` looks `_old_name_error` up as a module global at call
  time, so the conftest guard in §9.2 can monkeypatch it.
- The comment above the block deliberately quotes no old name: the §8.2 sweep
  exempts only `"old": ` dict keys.

### 4.3 Behaviour

| Input | Result |
|---|---|
| `kohle-cli add-account Checking --type asset` | `` Error: `add-account` was renamed to `kohle-cli account add` `` (stderr), exit 1. Nothing else runs. |
| `kohle-cli add-account --help` | The same hint. The help flag belongs to the old command and is never parsed. |
| `kohle-cli list-child-accounts X` | `` Error: `list-child-accounts` was removed; use `kohle-cli account list ACCOUNT` `` |
| `kohle-cli report balance X` | Runs: the hint is root-only. |
| `kohle-cli account add-account` | Click's "No such command": there is no hint below the root. |
| `kohle-cli --help` | Old names are not listed, because they are not in `cli.commands`. |

Arguments are not carried over into the hint. Translating the whole command
line would make the hint a working alias in all but execution, which the spec
rules out. The arguments of `entries-in-period` would also translate wrongly.

### 4.4 Tests (`tests/test_old_command_names.py`, temporary)

The module sets `pytestmark = pytest.mark.old_command_names`, which switches
off the guard in §9.2. It holds no literal old name: every name comes from
the table or from the spec.

- `test_an_old_name_runs_nothing_and_names_its_replacement[old]`, over every
  key of both dicts. It writes a malformed `config.toml` first (`write_config`)
  and then invokes `[old, "x", "--yes"]`. The test asserts the exact
  one-line hint and a non-zero exit. Seeing the hint rather than the config
  error proves nothing ran before resolution.
- `test_a_hint_points_at_a_working_command[old]`. The path is the words of the
  value up to the first token that is not `[a-z][a-z-]*`. The test invokes
  `[*path, "--help"]` and asserts exit 0 and `Usage: kohle-cli <path>`. This
  covers 175's "no entry whose new name does not resolve", and through the
  eight survivors it shows the hint is root-only.
- `test_no_old_name_is_a_current_command`: the keys of both dicts and
  `cli.commands` are disjoint, so a hint can never shadow a command.
- `test_every_hint_is_a_spec_mapping_row` (175). It parses the two tables
  under `### Mapping` in `dev/specs/cli-command-naming.md` (rows
  `` | `old` | cell | ``). A renamed row must equal the cell with its
  backticks stripped. A removed row must equal the backticked text inside
  `removed (use …)`.
- `test_every_spec_mapping_row_is_kept_or_hinted` (181), the reverse
  direction. There are exactly 59 rows. A row whose cell is the old name is a
  top-level leaf in `cli.commands`. Every other row is in exactly one dict.
  Together with the previous test this is "row for row".
- `test_no_quote_of_an_old_name_remains[old]`: the sweep described in §8.2.

The spec is the single source of the mapping. The tests read it, and the
runtime cannot (`dev/` is not packaged), so `cli.py` carries the copy and the
tests hold the two together.

### 4.5 Removal at the January rollout (one commit)

1. Delete the hint block in `cli.py` and `_KohleGroup.resolve_command`.
2. Delete `tests/test_old_command_names.py`.
3. Delete the conftest guard fixture and its marker registration (§9.2).
4. Leave alone `tests/cli_tree.py`, `tests/test_command_structure.py`, the
   convention page and `group_class`.

After that an old name gets Click's `No such command 'add-account'.` (exit 2).

---

## 5. Module layout

Everything stays in `kohle/app/cli/cli.py`. The file is 1905 lines today and
ends up at about 2050: roughly 75 lines of group definitions, about 60 lines
of hint block, minus `list-child-accounts`. The size comes from 58 command
bodies, which this feature does not touch.

Splitting per group was weighed and rejected:

- The spec's Technical Approach puts this work in `cli.py`.
- A split needs a shared core module for `_KohleCommand`/`_KohleGroup`/`cli`
  and the cross-group helpers (`DECIMAL`, `MAX_AGE_DAYS`, `_looked_up`,
  `_market_columns`, `_market_table`, `_tree_label`).
- `cli.py` would then have to import every group module for its registration
  side effect, because the entry point `kohle.app.cli.cli:cli` and
  mkdocs-click's `:module:` must see the whole tree. That is an import-order
  coupling with no forcing problem behind it.
- If the file ever needs splitting, it is a refactor with its own reason.

Commands are also not reordered into group sections. Each slice's diff stays
at decorator and `def` lines, and `git blame` survives. The group block is the
index, and `rg '@ledger_entries_group.command'` finds a group's members.

---

## 6. Reference page

### 6.1 Configuration

mkdocs-click 0.9.0's `_recursively_make_command_docs` walks `command.commands`
at every depth, whatever options the directive has. With `:depth: 1`:

- `cli` renders as `##`, groups and top-level verbs as `###`, subcommands as
  `####`.
- `:list_subcommands: true` gives each group a bulleted list of its commands.

Without `attr_list` the headings are bare names, so there are about ten
headings called `list` with anchors `list`, `list_1`, and so on. The change
in each place:

- **`docs/mkdocs.yml`:** add `- attr_list` under `markdown_extensions`.
  mkdocs-click then titles each heading with `ctx.command_path`
  (`kohle-cli account add`) and anchors it `#kohle-cli-account-add`. The TOC
  label stays the leaf name, and the subcommand bullets become links (checked
  with a prototype). No page links to a reference anchor today, so nothing
  breaks.
- **`docs/reference.md`:** the directive stays as it is. The prose changes to
  "run `kohle-cli <group> --help` or `kohle-cli <group> <command> --help`".

### 6.2 Tests (`tests/test_command_structure.py`, permanent)

- `test_every_group_has_a_section_in_the_reference`: convert
  `docs/reference.md` with `markdown.Markdown(extensions=["attr_list",
  "mkdocs-click"])`, collect `<h\d id="…">`, and for every group path `p` in
  the tree assert `kohle-cli-` + `p.replace(" ", "-")` is among them. Running
  the real page through the real extension catches a wrong `:command:`, a
  hidden group, or a mkdocs-click upgrade that stops recursing.
- `test_the_reference_anchors_full_command_paths`: assert `docs/mkdocs.yml`
  lists `attr_list`. The section test forces the extension on itself, so
  without this check the site could lose unique anchors unnoticed.
- `pyproject.toml`: `mkdocs-click==0.9.0` joins
  `[project.optional-dependencies].dev`, pinned the same as
  `docs/requirements.txt`, and `uv.lock` is regenerated. It brings in
  `markdown`. When one pin moves, the other moves with it.

---

## 7. `console` examples: how they are checked, what the sweep does

**Today.** `tests/docs_examples.py` parses every `console` fence in
`docs/**/*.md` and `README.md` with markdown-it. Each `$ kohle-cli …` line
runs in-process through `CliRunner` against a fresh scratch home and a
template ledger, with the date pinned to 2026-06-17 and the network blocked.
The output must match exactly, but exit codes are not compared. A
`kohle-cli` line outside a console fence is a lint problem unless the fence
is marked `<!-- docs: illustration -->`.
`test_the_demo_tape_types_the_readme_taste_commands_in_order` ties
`docs/demo/taste.tape` to the README block.

An old name left in a console block would print the hint, which mismatches
the expected output. With §9.2 in place it fails earlier, naming the old
command; the test id is `page:line`.

**What each slice rewrites, for its own rows:**

1. `$ kohle-cli <old> …` lines, including `\` continuations.
2. Expected-output lines that quote a renamed command: hints such as
   ``No caps; set one with `kohle-cli set-cap …` ``, and (Q1) labels in
   `history` output and in `Undid group N: …` lines. A `history` table
   re-pads when label lengths change (`import-statement …` → `import …`),
   so regenerate the block from a real run rather than editing tokens.
3. Prose and backticked mentions, and illustration fences.
4. README "taste" plus `docs/demo/taste.tape` in the same commit (176–179),
   and the hidden setup line of `docs/demo/tui.tape` (176). The GIFs are
   covered by Q5.
5. The synthetic pages inside `tests/test_docs_examples.py` (`list-accounts`,
   `add-account`, `list-importer-plugins`, all in 176) and the syntax example
   in `tests/docs_examples.py`'s module docstring (176).

Per AGENTS.md, a page that drifts is fixed by fixing the page, never by
loosening the example.

---

## 8. Messages that quote command names

### 8.1 Permanent guard: quoted invocations resolve

`test_quoted_invocations_resolve` in `tests/test_command_structure.py`:

- **Files:** `kohle/**/*.py` (`cli.py` and the migrations included),
  `docs/**/*.md`, `docs/demo/*.tape`, `README.md`, `AGENTS.md`,
  `dev/docs/*.md`, `dev/beta-sandbox.sh`. In the script, `"${cli[@]}"` counts
  as `kohle-cli`.
- **Matching:** `kohle-cli` followed by one or more space-separated words
  matching `[a-z][a-z0-9-]*`. The match stops at `<`, `{`, a backtick, an
  upper-case argument, `--opt` or a quote.
- **Walk:** start at `cli`. For each word, descend while the current node is
  a group and the word is one of its commands. The quote fails if the first
  word does not resolve, or if the walk stops at a group while a word is
  still left.

This needs no constants and outlives the hints. It catches
`kohle-cli set-cap …` the moment `set-cap` moves.

Measured today, 803 `kohle-cli <word>` quotes exist in scope and every first
word is a real command, so the rule has no false positives to start with.
Hint text such as ``f"`kohle-cli {RENAMED_COMMANDS[name]}`"`` yields no word
and is skipped.

`tests/` is deliberately left out. Test invocations are checked at runtime
(§9.2), and the hint tests' expected strings resolve anyway.

The convention this rests on (Q3): a user-visible message names a command in
full as `` `kohle-cli <path> …` ``. Bare-name messages are converted by the
slice that renames them.

### 8.2 Temporary sweep: no old name remains

`test_no_quote_of_an_old_name_remains[old]` is parametrised over the hint
table, so each slice is swept for exactly the rows it adds.

- **Files:** the scope of §8.1 plus `tests/**/*.py` and `tests/fixtures/*.txt`.
- **Exempt:** the form `"old": ` (a dict key, so the hint table itself).

It flags any of these:

- a backtick directly followed by `old` and then a space or backtick
  (`` `balance` ``, `` `entries-in-period Groceries` ``);
- `kohle-cli old`;
- a baseline-fixture header `^\$ old\b`;
- the bare token `(?<![\w-])old(?![\w-])`, but only when `old` is hyphenated
  and is not a group or command name anywhere in the new tree. That excludes
  `net-worth`, `net-worth-history`, `settle-up` and `list-unclassified`,
  which survive.

Still out of reach: single-word old names in plain prose (`balance`,
`budget`, `spending`, `positions`, `realised`, `reclassify`) and the
single-word `reclassify` label. 181 reviews these by hand, using `rg -nw
'balance|budget|spending|positions|realised|reclassify'` over the §8.1 files.
About 130 backticked single-word mentions exist today. The flagged ones are
mostly in `docs/reports.md` (47) and `docs/recording-entries.md` (24).

### 8.3 Where the quotes are (found with the scans above)

**User-visible messages:**

- `kohle/domain/domain_errors.py`:
  - `add-unit` hint (≈210)
  - `RulesChanged` "run show-rules or edit-rules again" (≈413)
  - `classify-rules` again (≈424)
  - `unjoin-transfer` ×2
  - `uncomplete-remittance`
  - `unsplit-line` (≈644)
  - `SettingDiffers` `set-setting` (972)
  - `StateNotASetting` and two more `move-state` hints
  - `add-account` (≈1162)
  - `list-caps` (≈1183)
- `kohle/use_cases/rules.py:460`: "stays with split-line"
- the migration `d7f3b9a1c846` downgrade refusal: "moved by classify-rules"
- in `cli.py`:
  - `list_states` and `list_caps` empty-state hints
  - `edit-rules` "use show-rules and apply-rules"
- `infra_errors.py` quotes `init`/`migrate`, which are kept.

**Labels (Q1):**

- 175: `settings.py:69`
- 176: `accounts.py` 89, 120, 150, 196; `units.py` 31, 59; `prices.py` 74, 299
- 177: `journal.py` 136, 626; `classification.py:189` (`reclassify`); `splitting.py` 183, 287
- 178: `classification.py:405`; `rules.py:495`; `transfers.py` 312, 330; `remittances.py` 142, 196; `splitting.py` 80, 107
- 180: `budgeting.py` 134, 167; `bundesland.py:49`; `sampling.py:106`

**Docstrings and comments:** across `models.py`, `services/`, `use_cases/`,
`plugin/*.py` and `crud.py`. The §8.2 sweep lists them per slice.

Internal identifiers are not renamed: `MoveState`, `bundesland.py`,
`state_entries`, `import_statement_file`, test file names. The spec renames
commands, not code.

---

## 9. Migration, slice by slice

### 9.1 Every slice, for its own rows

1. Add the slice's groups to the group block (§3.3). Move its commands by
   changing the decorator to `@<g>_group.command(name=…, writes=…)` and
   renaming the `def`.
2. Append its rows to `RENAMED_COMMANDS` / `REMOVED_COMMANDS`, verbatim from
   the spec.
3. Rewrite the quotes:
   - test invocations;
   - `tests/test_reader.py` `_WRITE_ARGV` / `_read_argv`, whose keys become
     paths such as `"account add"`;
   - the baseline scripts and fixtures (§9.4);
   - `kohle/` messages, labels, docstrings and comments;
   - the docs pages (§7), README with the taste tape, `tui.tape`,
     `dev/beta-sandbox.sh`, `AGENTS.md`, `dev/docs/*.md`.
4. Green means: the full suite, which includes the guard, the sweep, the drift
   test, the docs examples and the baselines; and `mkdocs build --strict` for
   both sites. `docs/reference.md` regenerates by itself.

The CLI is half-renamed between slices, and that is consistent at every
commit:

- Each command answers to exactly one name.
- Every quote of a moved name has moved, which the guard, the sweep and the
  drift test enforce.
- Unmoved names still work flat.
- A page may hold old and new names side by side, because each one resolves
  at that commit.

The slices run one at a time. Every slice edits the group block, the hint
table, `test_reader.py`'s argv tables, the shared baseline fixtures and the
same guide pages, so parallel branches would conflict in all of them.

### 9.2 The runtime guard (175, removed in January)

About 80 `invoke(cli, ["…", …])` calls in `tests/` throw their result away,
because they are setup steps (for example `tests/test_cli.py:72-73`). Others build their argv dynamically (`args`,
`[name]`, the baseline `SCRIPT`s). After a rename, a missed one silently
prints a hint, and the assertions that follow can pass vacuously.

```python
# tests/conftest.py
def pytest_configure(config): config.addinivalue_line("markers", "old_command_names: …")

@pytest.fixture(autouse=True)
def _old_command_names_fail_the_test(request, monkeypatch):
    if request.node.get_closest_marker("old_command_names"):
        return
    real = cli_module._old_name_error
    def guarded(name):
        refusal = real(name)
        if refusal is not None:
            pytest.fail(f"invoked the old command name {name!r}: {refusal.message}", pytrace=False)
        return refusal
    monkeypatch.setattr(cli_module, "_old_name_error", guarded)
```

`pytest.fail` raises `Failed`, a `BaseException`. That gets past both Click's
standalone handling and `CliRunner`'s `except Exception`, so the test fails at
the offending call (checked with a prototype). The fixture follows the
autouse pattern conftest already uses (`write_guard`, `_no_real_user_paths`).

### 9.3 Slice specifics

**175 — `config`, `setting`, and the infrastructure.**

- In `cli.py`: `group_class`, `resolve_command`, the hint block and the group
  block.
- New test helper `tests/cli_tree.py`:
  - `leaf_commands(group) -> dict[str, click.Command]` keyed by path
    (`"config list"`);
  - `group_paths(group) -> list[str]`;
  - `walk(words) -> tuple[click.Command, int]`.

  Four modules use it: `test_reader`, `test_device_config`,
  `test_old_command_names` and `test_command_structure`.
- Changes to existing tests:
  - `test_reader._commands` walks the leaves, and its argv tables are keyed
    by path.
  - `test_device_config.test_every_cli_command_is_a_kohle_command` walks the
    leaves and also asserts that every group is a `_KohleGroup`.
  - `test_unknown_key_stops_commands_but_not_help` adds `["config", "--help"]`
    and `["setting", "set", "--help"]`.
  - The no-ledger `--help` test in `test_schema_check.py` adds a nested path.
- New tests:
  - `test_config_and_setting_say_which_is_which`: in `kohle-cli --help`, the
    `config` row contains `config.toml` and the `setting` row contains
    `ledger`. Each group's own `--help` says the same and names the other
    group.
  - `test_every_group_help_lists_its_commands[group]`.
  - The §6.2 tests, the §8.1 test, and §4.4 apart from 181's test.
- Also: the conftest guard, `docs/mkdocs.yml` `attr_list`, the `dev` extra
  plus `uv.lock`, and the `reference.md` prose.
- Quotes: `SettingDiffers`, the label (Q1), `docs/several-devices.md` and
  `docs/getting-started.md`, and the `_KohleCommand` docstring.

**176 — `account`, `unit`, `price`, `plugin`.**

- `list-child-accounts` is removed: its command, `ListChildAccounts` in
  `use_cases/accounts.py`, its test in `tests/test_accounts.py`, its row in
  `test_reader._read_argv`, the row in `tests/test_live_rows.py`, and the
  `pre_feature_baseline.SCRIPT` row with its block in all three fixtures
  derived from it.
- README taste and tape (`add-account`). `tui.tape` hidden line.
- `dev/beta-sandbox.sh`, the synthetic pages in `test_docs_examples.py`, and
  the `docs_examples.py` docstring.
- `domain_errors` `add-unit`/`add-account`, and `price_plugin.py` docstrings.
- `AGENTS.md` (`fetch-prices`, `set-price-source`).

**177 — `ledger-entries`, `import`, `history`.**

- `ledger-entries list ACCOUNT --from --to`: both options are
  `click.DateTime(formats=["%Y-%m-%d"])` and required (Q2).
- `QueryJournalByPeriod.execute(account_name: str, start: date, end: date)`
  passes `start.isoformat()` and `end.isoformat()` as the refusal texts, the
  same way `QueryAccountStatement` does. `journal.parse_date` and
  `InvalidDateError` then become dead and are removed, which also drops
  `InvalidDateError` from `QueryJournalByPeriodError`.
- `tests/test_journal_use_cases.py` passes dates.
- README taste and tape (`import-statement`), `dev/docs/demo-gif.md`, and the
  `importer_plugin.py` docstring.
- Messages: `unsplit-line`, and `rules.py:460` `split-line`.

**178 — `classification-rules`, `transfer`, `remittance`, `split-group`.**

- README taste and tape (`apply-rules`).
- Messages:
  - in `cli.py`: the `edit-rules` no-editor message;
  - in `domain_errors`: `RulesChanged`, classify-rules, unjoin-transfer and
    uncomplete-remittance;
  - the migration `d7f3b9a1c846`'s downgrade message and docstring.
- `load` still shows the plan and honours `--yes`. Only the decorator
  changes.

**179 — `report`.**

- README taste and tape (`balance`).
- `AGENTS.md` (`balance`, `net-worth`, `net-worth-history`, `budget`,
  `spending`).
- `test_reader.test_report_commands_are_not_writes` keys by path.
- Report bodies are untouched, so output is byte-identical. Only the `$`
  lines in the fixtures change, and no report prints a label.

**180 — `spending-cap`, `workday-calendar`, `net-worth-sampling`.**

- `cli.py` `list_states` and `list_caps` hints.
- `domain_errors`: the three `move-state` hints and `list-caps`.
- `dev/beta-sandbox.sh` `set-cap`.
- `move-state --from` → `workday-calendar set --from`, with the same options.

**181 — Convention and final sweep.**

- `dev/docs/command-names.md`, added to the nav in `dev/docs/mkdocs.yml` and
  to `dev/docs/index.md`. It covers:
  - which group a command belongs to (the group list with one line each);
  - that the top level is the closed set of nine everyday verbs, with a test
    as tripwire;
  - the verb set: `add`, `list`, `show`, `rename`, `move`, `set`,
    `set-<field>`, `end`, `un<verb>`, and the concept verbs `join`, `split`,
    `complete`, `fetch`, `load`, `run`;
  - `list-<filter>`;
  - disambiguating names;
  - `name=` and `writes=` on every command;
  - quoting commands in messages as `` `kohle-cli <path>` `` (§8.1);
  - labels following command paths (Q1).
- `test_every_spec_mapping_row_is_kept_or_hinted` (§4.4).
- `test_top_level_is_the_everyday_verbs_and_the_groups`: the non-group
  entries of `cli.commands` equal `{init, migrate, snapshot, import, record,
  record-split, undo, redo, history}`.
- The manual review of single-word names from §8.2, and the GIF (Q5).

### 9.4 Baseline fixtures

`tests/fixtures/{pre_feature,tui_wiring,undo,transfer}_baseline.txt` record
`$ <argv>` headers followed by output. Their docstrings forbid editing the
`SCRIPT` without recapturing from pre-feature code. The rename is the
sanctioned exception, and each slice handles it like this:

1. Change the slice's rows in `SCRIPT`.
2. Regenerate the fixture by writing `run_script(...)`'s output.
3. Review `git diff --word-diff` on the fixture. Every change must be one of:
   - a `$` header;
   - a `history` / `list-operations` block, a `Undid group`/`Redid group`
     line, or a label (Q1);
   - a message that quotes a renamed command;
   - in 176, the dropped `list-child-accounts` block.

   Anything else is a regression. Stop and report it.
4. Add one sentence to each baseline module docstring saying that
   cli-command-naming rewrote the command names in place without
   recapturing, so the next reader does not take it for a fresh capture.

---

## 10. Files

```
kohle/app/cli/cli.py                 175–180: group block, hint block, _KohleGroup; decorators, def names
kohle/use_cases/*.py, domain_errors.py,
  db/migrations/versions/d7f3b9a1c846_*.py, plugin/*.py, services/*.py, models.py
                                     messages, labels (Q1), docstrings, per slice
kohle/use_cases/accounts.py          176: drop ListChildAccounts
kohle/use_cases/journal.py           177: QueryJournalByPeriod takes dates; drop parse_date
pyproject.toml, uv.lock              175: mkdocs-click==0.9.0 in the dev extra
docs/mkdocs.yml                      175: + attr_list
docs/reference.md                    175: prose only
docs/*.md, README.md, docs/demo/*.tape, dev/beta-sandbox.sh, AGENTS.md, dev/docs/*.md
                                     per slice (§7, §9.3)
dev/docs/command-names.md, dev/docs/mkdocs.yml, dev/docs/index.md      181
tests/cli_tree.py                    175 (new, permanent)
tests/test_command_structure.py      175 (new, permanent); 181 adds the top-level test
tests/test_old_command_names.py      175 (new, removed in January); 181 adds the reverse mapping test
tests/conftest.py                    175: guard + marker (removed in January)
tests/test_reader.py, test_device_config.py, test_schema_check.py      175: walk the tree
tests/*baseline*.py, tests/fixtures/*.txt, every test invoking a renamed command   per slice
```

---

## 11. Cross-cutting decisions

### 11.1 State and data lifecycle

- **Schema and stored data:** no schema change and no migration.
- **What fails as a unit:**
  - The hint fires before config, mode or ledger are touched, so there is
    nothing to roll back.
  - The reader refusal and the ledger revision check stay in
    `_KohleCommand.invoke` in their current order.
  - Every use case keeps its one-transaction `UnitOfWork`.
- **Labels (Q1):** they are display-only; no code reads their text. Renaming
  them for new groups therefore leaves undo, redo and the audit trail's
  replayability untouched.
- **Stored labels:** not rewritten. That would be an audit-trail write outside
  `crud_*`, and it would rewrite history.
- **Baseline oracles:** the rename edits their recorded command lines, under
  the diff discipline of §9.4.
- **Reversibility:** each slice is its own revertable commit set. Reverting
  one in the middle conflicts only in shared files.

### 11.2 Error propagation

The hint is an app-layer `click.ClickException`, created in `cli.py` and
printed by Click (`Error: …`, exit 1). No domain error type is involved and
no lower layer knows about old names.

Domain and infrastructure errors still cross into the CLI as `str(err)`
wrapped in `ClickException`, unchanged. Only their text changes.

These messages already name CLI commands, which is an existing leak of the
CLI into lower layers that the TUI also displays. This design does not fix
the leak. §8.1 makes sure the names it leaks stay true.

### 11.3 Concurrency and ownership

- The CLI runs in a single process on a single thread.
- The Click tree is built at import and never mutated afterwards.
- The hint dicts are module constants and are never written at runtime.
- In tests, `_old_name_error` is replaced per test through `monkeypatch` and
  restored at teardown. The suite does not run tests in parallel.
- mkdocs-click builds read-only contexts over the same objects at docs-build
  time.
- The TUI never touches the Click tree.

### 11.4 Reuse

**Used as-is:**

- `_KohleCommand`
- Click's `group_class = type`
- `click.DateTime(formats=["%Y-%m-%d"])` as in `budget`, `spending` and
  `net-worth-history`
- `QueryAccountStatement`'s pattern of dates in and `isoformat()` texts
- the docs-examples harness, unchanged apart from a docstring example
- `write_config`, `pin_today`, and conftest's autouse-fixture pattern
- mkdocs-click's built-in recursion

**New and kept for later work:**

- the group block, as the CLI's index;
- `tests/cli_tree.py`;
- the drift test;
- the convention page.

`savings-targets` and `expected-payments` slot into these without new
machinery.

### 11.5 Extension points

- **New commands:** a command is `@<g>_group.command(name=…, writes=…)`. A
  new group is one entry in the block.
- **Tests that extend themselves:** the reference-section, group-help, hint
  and drift tests are parametrised over the live tree or the live table.
- **The one tripwire:** the top-level-verbs test fails on purpose when a
  command lands at the top level.
- **No rename registry:** there is no general deprecation or rename
  mechanism. The hint block is deleted in January, and a future rename
  decides its own transition.

### 11.6 Build vs. buy

| Need | Chosen | Evaluated and rejected |
|---|---|---|
| Groups | Click `Group` (built in) | — |
| Old-name refusal | ~15 lines in `_KohleGroup.resolve_command` | Click 8.2+ `deprecated=`: it still runs the command, which makes it an alias. `click-didyoumean`: suggests by edit distance and does not know `add-account`→`account add`. `click-aliases`: real aliases, which the spec forbids. |
| Nested reference | mkdocs-click 0.9.0 recursion plus Python-Markdown's `attr_list` (both already in the docs toolchain) | — |
| Section test rendering | `markdown` + `mkdocs-click` in the dev extra | Building the site inside pytest: needs mkdocs-material and is slow. Testing the directive's options instead of the output: does not test "generated". |
| Quote checking | A regex walk over the Click tree | A constants module, see §11.8. |

### 11.7 Abstractions introduced

- **`_old_name_error(name)`.** One place formats both hint kinds, and the
  conftest guard needs a seam to patch. Without the guard it would be inlined.
- **`RENAMED_COMMANDS` / `REMOVED_COMMANDS`.** The spec makes the mapping a
  table, and the tests need it as data.
- **`tests/cli_tree.py`.** Four test modules have to walk a nested tree that
  today is iterated flat.
- **The conftest guard.** Unchecked and dynamically built invocations would
  pass vacuously after a rename. It is temporary.
- **Not introduced:**
  - group-level flags (§3.2);
  - a custom help formatter;
  - per-group modules (§5);
  - command-name constants (§11.8);
  - a deprecation framework (§11.5).

### 11.8 Alternatives rejected

- **Hidden stub commands that raise.** They run `_KohleCommand.invoke` (a
  config read) before the body, so an old name reaches a command body. They
  also need `writes=`, show up in completion, and add 51 objects.
- **The hint in `get_command`.** That method also serves help listing,
  completion and mkdocs-click's fallback. Returning anything for an old name
  makes it resolvable.
- **The hint at every level.** It refuses `report balance` and seven other
  surviving names.
- **`UsageError` for the hint.** It adds a usage block and "Try --help" to a
  one-line answer, and the spec's example is the `ClickException` form.
- **Translating the arguments in the hint.** That is an alias by another name
  and is wrong for `entries-in-period`.
- **Group-level `writes` / `opens_ledger`.** Groups are mixed, and a default
  undoes the reason `writes` is required.
- **Per-group modules, or reordering `cli.py` by group.** See §5.
- **A test-side copy of the mapping.** It would be a second source; the test
  reads the spec instead.
- **Generating the table from the spec at runtime.** `dev/` is not shipped.
- **Command-name constants for messages** (e.g. `kohle/domain/commands.py`).
  The domain layer would import the CLI's vocabulary. Messages are f-strings
  with arguments, so constants barely help. A test would still be needed to
  tie the constants to the tree.
- **Rewriting stored labels with a migration.** See §11.1.
- **Mechanical token substitution on the baseline fixtures.** `history`
  tables re-pad, so §9.4 regenerates and reviews the diff instead.
- **Running 176–180 in parallel.** Every slice edits the same shared files.
