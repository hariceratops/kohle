# kohle
A command line money manager  
Kohle ist umgangssprachlich für 'Geld' im Deutschen

> [!WARNING]
> The app is still a bit personalized: it is built around one household's
> needs (German banks and public holidays, euro as the base currency), and
> some of that shows.

kohle keeps your money in a double-entry ledger that lives in one local file.
Bank accounts, savings envelopes, shares and expense categories are all
accounts, so one mechanism moves value between all of them and every report
reads the same books.

<!-- DRAFT for the author to edit: the key features -->
## Key features

- **One ledger for everything.** Cash, envelopes, shares and the people you
  share costs with are all accounts, so a purchase of shares is as ordinary as
  buying groceries.
- **Bank statements in, categories out.** Import a statement and let your own
  rules sort every line, with a queue for what is left.
- **Shared costs without a spreadsheet.** Split a line with someone, group the
  splits by trip and let kohle suggest the fewest transfers that settle up.
- **Net worth you can check.** Reports show each holding at cost and at market
  value, say how fresh every price is, and never fetch anything behind your
  back.
- **Budgets that are estimates.** Caps per category and period, compared with
  what was spent, with overshoots shown and never enforced.
- **A terminal interface.** `kohle-tui` browses accounts, statements, net
  worth and the budget, charts the budget, spending and net worth over time,
  imports statements, edits names, IBANs, parents and descriptions, and undoes
  and redoes, on the same use cases as the command line.
- **Plugins for the edges.** Statement importers and price sources are plugins,
  and new ones need no change to the core.
- **Yours, on your machines.** A single SQLite file, upgraded safely, with
  read-only copies for your other devices.

## A taste

![kohle-tui tour](docs/demo/tui.gif)

The terminal interface on a fictional ledger: accounts beside their lines, the
keys help, net worth over time, a calendar on the range, budget bars and
spending by category.

![kohle taste](docs/demo/taste.gif)

The command line: a fictional statement, three rules and a report. The files
are in [`docs/examples/`](docs/examples/).

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Rent --type expense
Added account Rent (expense) with id 3
$ kohle-cli account add Groceries --type expense
Added account Groceries (expense) with id 4
$ kohle-cli account add Salary --type income
Added account Salary (income) with id 5
$ kohle-cli classification-rules load rules.toml --yes
3 added, 0 retired, 0 reordered, 0 note changed, 0 unchanged
  rule 1 (new) -> Rent { iban = "DE02120300000000202051", amount = { min = 400, max = 1500 }, direction = "out" }
  rule 2 (new) -> Groceries { any_field = "FRISCHMARKT|KORNLADEN" }
  rule 3 (new) -> Salary { counterparty = "Beispiel Software", direction = "in" }
Applied: 3 added, 0 retired, 0 reordered, 0 note changed, 0 unchanged
$ kohle-cli import kohle-deutsche-bank Checking statement.csv
Import succeeded, 9 entries imported
$ kohle-cli report balance Groceries
unit                     quantity  price    price date      market value  status      average cost
---------------------  ----------  -------  ------------  --------------  --------  --------------
EUR                        125.05  -        -                     125.05  -                   1.00
Total (base currency)      125.05  -        -                     125.05  -                   -
```

## Read the guide

The guide covers installing kohle, every concept and every command. Read it at
<https://hariceratops.github.io/kohle/> once GitHub Pages is switched on for
the repository, or on GitHub in [`docs/`](docs/index.md), or serve it locally
from the repository root:

```sh
uv run --with-requirements docs/requirements.txt mkdocs serve -f docs/mkdocs.yml
```

The examples in the guide and in this README are run by the test suite, so
they show what kohle really prints. Notes for people working on kohle itself
are in [`dev/docs/`](dev/docs/index.md).

## Roadmap

Planned, in no particular order:

- Consistent, guessable command names, grouped by concept, before more
  commands are added.
- Debts and liabilities such as mortgages and credit cards, with each payment
  split between what is spent and what is repaid.
- Savings targets per period, and where contributions fell short of them.
- Expected payments, and a warning when a recurring one has not appeared.
- A second price source with good European coverage, for portfolios the first
  source's daily quota cannot refresh.
- Keeping reader devices in sync by sending recorded changes instead of whole
  copies, and agreeing between devices on which one writes.
