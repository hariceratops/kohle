# Terminal interface

`kohle-tui` is a terminal application over the same ledger and the same use
cases as `kohle-cli`. This page lists what it shows and the keys it answers
to. It starts with the Accounts screen; the other screens are added to it as
they arrive.

## Starting

```sh
kohle-tui
```

It finds the ledger the same way `kohle-cli` does (see
[Where the ledger lives](getting-started.md#where-the-ledger-lives)) and
checks the schema revision before any screen shows. A missing ledger, a
ledger behind or ahead of this kohle, or a bad `config.toml` stops it with
the line `kohle-cli` prints for the same fault, such as `Error: no ledger at
...; run `kohle-cli init``, and exit code 1. Nothing is created or upgraded:
`kohle-cli init` and `kohle-cli migrate` do that.

## The shell

```text
 kohle  ~/.local/share/kohle/kohle.db                                   READER
 Accounts
┌──────────────────────────────────────────────────────────────────────────┐
│ account                 type       IBAN                                  │
│ ▾ Assets                asset      -                                     │
│     Checking            asset      DE89 3704 0044 0532 0130 00           │
│ Groceries               expense    -                                     │
└──────────────────────────────────────────────────────────────────────────┘
 Last message or error
 1 Accounts  r Refresh  / Filter  : Palette  q Quit
```

- The header shows the ledger path, and a `READER` badge on a device whose
  `ledger.mode` is `reader`.
- The tab bar lists the screens.
- The status line shows the last message, or the last error in red, until the
  next one replaces it. A long message wraps to at most three lines.
- The footer lists the keys of the screen you are on.

A screen loads when it is shown and again on `r`. kohle does not watch the
ledger file, so a change made elsewhere shows after the next refresh.

## Keys

| Key | Does |
|---|---|
| `1`, `2` | Show Accounts, Statement |
| `h` / `left`, `l` / `right` | Previous and next tab, where the screen does not use the key itself |
| `r` | Refresh the current screen |
| `escape` | Go back to the previous tab; at the first tab it does nothing |
| `:`, `ctrl+p` | Open the command palette, which lists the same screens |
| `q`, `ctrl+q` | Quit |

In every table:

| Key | Does |
|---|---|
| `j` / `down`, `k` / `up` | Move down and up |
| `gg` / `home`, `G` / `end` | Jump to the first and last row |
| `/` | Filter the rows by what they show, ignoring case; `enter` keeps the filter and `escape` clears it |

While the filter is open, every key types into it, and the keys above stay off
until it closes.

## Accounts

The accounts tree shows each account with its type and IBAN, children indented
under their parent. `-` means the account has no IBAN.

| Key | Does |
|---|---|
| `h` / `left` | Collapse the account, or move to its parent |
| `l` / `right` | Expand the account |
| `enter` | Open the account's statement |

Collapsed accounts and the cursor position stay as they are across a refresh.
An active filter keeps the parents of the accounts it matches.

## Statement

The statement lists the lines posted to one account over a date range, one row
per line: the entry's date and description, whether the line is a debit (`dr`)
or a credit (`cr`), and its quantity and unit. There is no running balance. It
shows exactly the lines `kohle-cli entries-in-period` lists for the same
account and range, except that quantities are shown in full instead of rounded
to cents.

```text
 Statement: Checking
 from [2026-03-01] to [2026-03-30]
┌──────────────────────────────────────────────────────────────────────────┐
│ date         description              side      quantity    unit         │
│ 2026-03-05   market                   cr        12.5        EUR          │
│ 2026-03-10   bakery                   cr        4           EUR          │
└──────────────────────────────────────────────────────────────────────────┘
```

Press `enter` on an account in Accounts to open its statement; `escape`
returns to Accounts. Before an account has been opened the screen says so and
shows nothing.

The range is two typed dates, `YYYY-MM-DD`. It starts as the 30 days ending
today and stays as you left it when you open another account. It does not
snap to budget or payday periods.

| Key | Does |
|---|---|
| `f` | Edit the range: focus the `from` field |
| `tab`, `shift+tab` | Move between `from`, `to` and the table |
| `enter` in a field | Apply the typed range |
| `escape` in a field | Put back the applied range and return to the table |
| `[` | Shift the range back by its own length |
| `]` | Shift the range forward by its own length |

`[` and `]` move to the adjacent range of the same inclusive length: from
`2026-03-01` to `2026-03-30`, `]` gives `2026-03-31` to `2026-04-29`. They step
from the applied range, not from text you have typed but not applied.

A date that is not a date shows `from: '2026-13-01' is not a date YYYY-MM-DD`
in the status line and nothing is queried. A range whose `to` is not after its
`from` is refused with the message `kohle-cli entries-in-period` prints, so a
one-day range is refused too, and the table is emptied until you apply a valid
range or press `r`.

## Reader devices

On a device with `ledger.mode = "reader"` the ledger is opened read-only, and
every action that would write is refused with the message `kohle-cli` prints,
before anything runs.

## Errors

A failed read shows its message in the status line and empties the screen it
was loading, rather than leaving old rows that look current. The terminal
interface keeps running; `r` tries again.
