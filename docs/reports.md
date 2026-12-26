# Reports

Balances, net worth, positions and realised gains.

The reports read the ledger and the stored price history, and never write to
either. They are the commands you run to ask where you stand: `kohle-cli report net-worth` for
the total, `kohle-cli report open-positions` and `kohle-cli report realised-gains` for securities, `kohle-cli report net-worth-history`
for the total at past dates, and `kohle-cli report spending` for what each expense category
cost over a range. `kohle-cli report balance`, which shows one account, is on
[Recording entries](recording-entries.md). Every column of every report is
listed in the [command reference](reference.md), so this page shows the output
and explains what is worth knowing about it.

The examples share one small ledger, built from two files shipped with these
docs. `broker.csv` is a fictional broker export read by the `kohle-simple-broker`
importer, and `prices.csv` holds closes for the same two securities, `ACME` and
`GLOBEX`. It buys 10 `ACME` at 100 and 5 more at 104, buys 5 `GLOBEX` at 40,
sells 12 `ACME` at 112 on 20 April, and pays a 3.50 `GLOBEX` dividend. Today is
17 June 2026 throughout. `Checking` is negative because the sample records no
deposit, which does not matter for the reports.

## Net worth

`kohle-cli report net-worth` totals your own accounts and what people owe you, valued in euros.
Each holding is shown twice: at cost, which is what you recorded, and at
market, which is the quantity times the latest stored close. The close comes
from the price history that `kohle-cli price fetch` fills, and reports never fetch (see
[Prices](prices.md)).

Here the ledger also lends 16 euros to Jonas, who lives under the `People`
branch:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GLOBEX "Globex Industrial" --kind security
Added unit GLOBEX (security) with id 2
$ kohle-cli import kohle-simple-broker Checking Broker broker.csv
Import succeeded, 5 entries imported
$ kohle-cli account add Jonas --type asset --parent People
Added account Jonas (asset) with id 6
$ kohle-cli record 2026-05-20 "Lent to Jonas" 16 --from Checking --to Jonas
Recorded 16 EUR: credited Checking, debited Jonas
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ kohle-cli price set-source GLOBEX file GLOBEX
Price source for GLOBEX: file GLOBEX
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source       outcome    date          close  detail
------  -----------  ---------  ----------  -------  -------------
ACME    file:ACME    priced     2026-06-16    110.5  previous none
GLOBEX  file:GLOBEX  priced     2026-06-02     44.3  previous none
$ kohle-cli report net-worth
section               unit    name                  quantity    price  price date      market value  status                at cost
--------------------  ------  ------------------  ----------  -------  ------------  --------------  ------------------  ---------
Own accounts          ACME    Acme Global Equity        3.00   110.50  2026-06-16            331.50  fresh                  304.00
Own accounts          EUR     Euro                   -388.50     -     -                    -388.50  -                     -388.50
Own accounts          GLOBEX  Globex Industrial         5.00    44.30  2026-06-02            221.50  stale (2026-06-02)     200.00
Receivables (People)  EUR     Euro                     16.00     -     -                      16.00  -                       16.00

Net worth (at cost): 131.50
Net worth (at market): 180.50
1 of 2 holdings estimated (1 stale, 0 at cost)
```

Income and expense accounts are left out, because every entry balances and
including them would always report exactly 0. The `People` branch appears as its
own section, `Receivables (People)`, at face value. A person who is owed money
by you has a negative balance and lowers the total, and one who owes you raises
it. Per-person balances are `kohle-cli report balance <person>` or `kohle-cli report owed`, which
[People and splitting](people-and-splitting.md) covers.

The `name` column is the name stored with the unit by `kohle-cli unit add`.
`kohle-cli report open-positions` and `kohle-cli report realised-gains` show it too.
The holdings in `report net-worth` and `report open-positions` are listed by name, ignoring case.

The `status` column says where each market value came from. The values, the
`--max-age-days` option that moves the freshness limit, and the last line that
counts estimated holdings are explained on [Prices](prices.md#how-reports-use-prices).
`Net worth (at cost)` totals the `at cost` column, and `Net worth (at market)`
totals the `market value` column across both sections. The estimates line
counts the holdings that are not euros and not zero, so `GLOBEX`, whose close is
fifteen days old, is the one estimate above.

### A wrong close

A close that should not have been stored is removed by undoing the
`kohle-cli price fetch` run that stored it (see [Undo and redo](undo.md)). Reports then
read as if that run had never happened, for every date, and the right close can
be fetched. The whole run is undone, with every close it stored. Here the first
price file has a slip in `ACME`'s close:

<!-- docs: file prices-slip.csv -->
```csv
identifier,date,close
ACME,2026-06-16,1105.00
```

<!-- docs: uses prices-slip.csv -->
```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli record 2026-03-06 "Buy ACME" 10 --from Checking --to Broker --to-unit ACME --to-price 100
Recorded 10 ACME @ 100: credited Checking, debited Broker
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ KOHLE_PRICE_FILE=prices-slip.csv kohle-cli price fetch
unit    source     outcome    date          close  detail
------  ---------  ---------  ----------  -------  -------------
ACME    file:ACME  priced     2026-06-16     1105  previous none
$ kohle-cli report balance Broker
unit      quantity    price  price date      market value  status      average cost
------  ----------  -------  ------------  --------------  --------  --------------
ACME         10.00  1105.00  2026-06-16          11050.00  fresh             100.00

Market value: 11050.00
0 of 1 holdings estimated
$ kohle-cli undo
Undid group 7: price fetch (1 closes)
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source     outcome    date          close  detail
------  ---------  ---------  ----------  -------  -------------
ACME    file:ACME  priced     2026-06-16    110.5  previous none
$ kohle-cli report balance Broker
unit      quantity    price  price date      market value  status      average cost
------  ----------  -------  ------------  --------------  --------  --------------
ACME         10.00   110.50  2026-06-16           1105.00  fresh             100.00

Market value: 1105.00
0 of 1 holdings estimated
```

### Holdings quoted in another currency

A stock can be quoted in a currency other than euros, for example a share
bound with a quote currency of `INR`. `kohle-cli report balance`, `kohle-cli report net-worth` and `kohle-cli report open-positions`
then value it as quantity times its latest close times the latest rate of that
currency, and rupees you hold as cash are valued as quantity times the rate.
The close and the rate are each the latest stored on or before the report's
date, and their dates need not match.

- `price` and `price date` show the close in its own currency.
- `status` is the worse of the two: a stale close or a stale rate makes the row
  stale, and the date shown is the older of the two.
- If the close or the rate is missing, the holding is valued at its cost in
  euros and reads `no price (at cost)`.

The rate is an ordinary price of the currency unit, fetched like any other (see
[Prices](prices.md)).

When any close in a table is quoted in another currency, `kohle-cli report balance`, `kohle-cli report net-worth`
and `kohle-cli report open-positions` add a `quoted in` column after `price` that names the currency of
each price. A currency's own price, such as the rate of the rupee, is shown to
eight places. A table with only euro prices is unchanged.

`kohle-cli report open-positions` shows `price` in that quote currency, while `market value`, `FIFO
cost` and `unrealised gain` are always in euros. Rupees you hold are a row of
their own: their FIFO cost is the euros you sent, so their unrealised gain is
the unrealised exchange-rate gain. A share quoted in rupees has the same gain
folded in with its price gain, since both are measured in euros.

### Subtotals per currency

When some holding is in a currency other than euros, `kohle-cli report net-worth` and
`kohle-cli report open-positions` print a small table after their closing lines, with one row per
currency: `market value` in that currency and `in EUR`.

- A holding's currency is the unit itself for a currency unit such as `INR`,
  its binding's quote currency for a security bound with one, and euros for a
  security with no binding.
- The `in EUR` figures add up to the euro total, which is unchanged.
- `market value` shows `-` when any holding in that currency has no close in
  it, for example while a rebound security still has only euro closes. A
  security valued at cost has no close, so it counts as missing.
- Euro cash is its own quantity, so the `EUR` row shows `-` only when a euro
  security has no euro close.

A ledger with only euro holdings prints no subtotal table. `kohle-cli report balance` and
`kohle-cli report net-worth-history` print none either.

## Positions and profit

`kohle-cli report open-positions` lists each security still held, summed over all your own accounts,
at its latest stored close beside the cost of the lots still held. `kohle-cli report realised-gains`
lists every sale with its gain. Both replay the ledger in order and charge each
sale against the oldest lots first, which is first in, first out (FIFO), per
depot. Lots are rebuilt on every run and never stored.

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GLOBEX "Globex Industrial" --kind security
Added unit GLOBEX (security) with id 2
$ kohle-cli import kohle-simple-broker Checking Broker broker.csv
Import succeeded, 5 entries imported
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ kohle-cli price set-source GLOBEX file GLOBEX
Price source for GLOBEX: file GLOBEX
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source       outcome    date          close  detail
------  -----------  ---------  ----------  -------  -------------
ACME    file:ACME    priced     2026-06-16    110.5  previous none
GLOBEX  file:GLOBEX  priced     2026-06-02     44.3  previous none
$ kohle-cli report realised-gains
date        account    unit    name                  quantity    proceeds    FIFO cost    gain    gain %
----------  ---------  ------  ------------------  ----------  ----------  -----------  ------  --------
2026-04-20  Broker     ACME    Acme Global Equity       12.00     1344.00      1208.00  136.00     11.26

Realised gain: 136.00 (11.26%)
$ kohle-cli report realised-gains --year 2025
No sales

Realised gain: 0.00
$ kohle-cli report balance Broker
unit      quantity    price  price date      market value  status                average cost
------  ----------  -------  ------------  --------------  ------------------  --------------
ACME          3.00   110.50  2026-06-16            331.50  fresh                       101.33
GLOBEX        5.00    44.30  2026-06-02            221.50  stale (2026-06-02)           40.00

Market value: 553.00
1 of 2 holdings estimated (1 stale, 0 at cost)
$ kohle-cli report open-positions
unit    name                  quantity    price  price date      market value  status                FIFO cost    unrealised gain    gain %
------  ------------------  ----------  -------  ------------  --------------  ------------------  -----------  -----------------  --------
ACME    Acme Global Equity        3.00   110.50  2026-06-16            331.50  fresh                    312.00              19.50      6.25
GLOBEX  Globex Industrial         5.00    44.30  2026-06-02            221.50  stale (2026-06-02)       200.00              21.50     10.75

Market value: 553.00
FIFO cost: 512.00
Unrealised gain: 41.00 (8.01%)
1 of 2 holdings estimated (1 stale, 0 at cost)
```

The sale of 12 `ACME` used the whole first lot, 10 at 100, and 2 of the second,
at 104, for a cost of 1208 against proceeds of 1344. That leaves 3 `ACME`, all
from the second lot, so `kohle-cli report open-positions` reports a FIFO cost of 312.

`kohle-cli report balance`, by contrast, shows a moving average cost, 101.33 per share for the
same 3 `ACME`, so the two can disagree about what a lot cost. `kohle-cli report open-positions` and
`kohle-cli report realised-gains` are the ones to compare with a broker's certificate.

- Proceeds are the quantity sold times the sale line's recorded unit price. The
  figures are gross, before fees and tax, so `kohle-cli report realised-gains` is a cross-check and not
  a tax computation.
- `--year` lists only sales dated in that year. Their gains still use lots bought
  in earlier years. Without it every sale from every year is listed under one
  total.
- `unrealised gain` is `market value` minus `FIFO cost`. A security with no
  stored close is valued at its FIFO cost, so its gain is 0 and the row reads
  `no price (at cost)`.
- `gain %` is the gain as a percentage of the FIFO cost, on every row and on the
  `Unrealised gain` and `Realised gain` totals, which divide the total gain by the
  total cost. A row or total with no cost, such as a gifted holding, shows `-` (a
  total shows no percentage).
- With nothing sold or held, `No sales` or `No positions` takes the place of
  the table.
- The `People` branch is excluded from both reports. `kohle-cli report open-positions` never fetches
  prices.

### Exchange-rate gain

Rupees are lots like shares. Buying shares or spending rupees realises nothing;
the gain is realised when rupees are changed back into euros (see
[Changing a currency back into euros](recording-entries.md#changing-a-currency-back-into-euros)).
`kohle-cli report realised-gains` then lists a row with the unit `INR`: the proceeds are the euros
received, the FIFO cost is the euros the rupees used up cost, and the gain is
the difference. It counts under the same `Realised gain` total as share sales,
and `--year` filters it the same way. A shortfall of rupees fails `kohle-cli report realised-gains`
and `kohle-cli report open-positions` as a whole.

### Economic gain, not tax basis

The euro gain kohle reports is the economic gain: what you ended up with in
euros against what you actually sent. Cost is the euros actually sent, the
`--total` of the remittance, carried through the rupee lots to the shares they
bought. Proceeds use the rate recorded on the entry that received the rupees.
No report reads a fetched rate for a gain, so a rate fetched later never
changes it.

This is not the basis German tax law converts on. As far as the author
understands it (unverified), that basis uses the exchange rate on the purchase
date and on the sale date, and treats the currency itself as a separate private
sale. No German broker certificate exists for these holdings, so there is
nothing to check kohle's figure against. Do not read it as a tax figure.

Take a remittance of 90,000 rupees for 1,000 euros, a purchase of 50 shares at
1,200 rupees paid from those rupees, and a sale of the 50 shares at 1,300 rupees
with a recorded rate of 0.0104 euros per rupee:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add IndianBank --type asset
Added account IndianBank (asset) with id 3
$ kohle-cli account add Demat --type asset
Added account Demat (asset) with id 4
$ kohle-cli account add DematCash --type asset
Added account DematCash (asset) with id 5
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli unit add INFY "Infosys" --kind security
Added unit INFY (security) with id 2
$ kohle-cli record 2026-03-05 "Remittance" 90000 --from Checking --to IndianBank --to-unit INR --total 1000
Recorded 90000 INR for 1000 EUR: credited Checking, debited IndianBank
$ kohle-cli record 2026-03-20 "Buy INFY" 50 --from IndianBank --to Demat --to-unit INFY --to-price 1200 --currency INR
Recorded 50 INFY @ 1200 INR: credited IndianBank, debited Demat
$ kohle-cli record 2026-05-10 "Sell INFY" 50 --from Demat --to DematCash --from-unit INFY --from-price 1300 --currency INR --rate 0.0104
Recorded 50 INFY @ 1300 INR at 0.0104 EUR: credited Demat, debited DematCash
$ kohle-cli report realised-gains
date        account    unit    name       quantity    proceeds    FIFO cost    gain    gain %
----------  ---------  ------  -------  ----------  ----------  -----------  ------  --------
2026-05-10  Demat      INFY    Infosys       50.00      676.00       666.67    9.33      1.40

Realised gain: 9.33 (1.40%)
```

The 60,000 rupees spent on the shares cost 1000 × 60000 / 90000 = 666.67 euros
of the euros sent, so that is the shares' FIFO cost. The sale brought in 65,000
rupees, which the entry values at 65000 × 0.0104 = 676.00 euros, so the gain is
676.00 - 666.67 = 9.33. It folds the price gain and the exchange-rate gain
together. A tax computation would instead convert the purchase at the rate on
the purchase date, which kohle never looks up, and the sale at the rate on the
sale date, which here is whatever you recorded.

### FIFO across your own depots

A security can sit in more than one depot of your own. Lots are tracked per
depot, and moving shares from one to another is a move, not a sale. Record it
as one entry that credits one depot and debits the other with the same quantity.
The lots keep their original dates and costs, and the price on the move's lines
is ignored. Selling from the second depot afterwards therefore charges the
cost of the lot you bought, not the price of the move:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GLOBEX "Globex Industrial" --kind security
Added unit GLOBEX (security) with id 2
$ kohle-cli import kohle-simple-broker Checking Broker broker.csv
Import succeeded, 5 entries imported
$ kohle-cli account add Depot2 --type asset
Added account Depot2 (asset) with id 6
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ kohle-cli price set-source GLOBEX file GLOBEX
Price source for GLOBEX: file GLOBEX
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source       outcome    date          close  detail
------  -----------  ---------  ----------  -------  -------------
ACME    file:ACME    priced     2026-06-16    110.5  previous none
GLOBEX  file:GLOBEX  priced     2026-06-02     44.3  previous none
$ kohle-cli record-split 2026-05-01 "Move to Depot2" --line Broker:3:ACME:110:credit --line Depot2:3:ACME:110:debit
Recorded entry with 2 lines
$ kohle-cli record 2026-06-10 "Sell ACME" 1 --from Depot2 --to Checking --from-unit ACME --from-price 120
Recorded 1 ACME @ 120: credited Depot2, debited Checking
$ kohle-cli report realised-gains
date        account    unit    name                  quantity    proceeds    FIFO cost    gain    gain %
----------  ---------  ------  ------------------  ----------  ----------  -----------  ------  --------
2026-04-20  Broker     ACME    Acme Global Equity       12.00     1344.00      1208.00  136.00     11.26
2026-06-10  Depot2     ACME    Acme Global Equity        1.00      120.00       104.00   16.00     15.38

Realised gain: 152.00 (11.59%)
$ kohle-cli report open-positions
unit    name                  quantity    price  price date      market value  status                FIFO cost    unrealised gain    gain %
------  ------------------  ----------  -------  ------------  --------------  ------------------  -----------  -----------------  --------
ACME    Acme Global Equity        2.00   110.50  2026-06-16            221.00  fresh                    208.00              13.00      6.25
GLOBEX  Globex Industrial         5.00    44.30  2026-06-02            221.50  stale (2026-06-02)       200.00              21.50     10.75

Market value: 442.50
FIFO cost: 408.00
Unrealised gain: 34.50 (8.46%)
1 of 2 holdings estimated (1 stale, 0 at cost)
$ kohle-cli report balance Depot2
unit      quantity    price  price date      market value  status      average cost
------  ----------  -------  ------------  --------------  --------  --------------
ACME          2.00   110.50  2026-06-16            221.00  fresh             110.00

Market value: 221.00
0 of 1 holdings estimated
$ kohle-cli record-split 2026-06-11 "Odd move" --line Depot2:2:ACME:165:credit --line Broker:3:ACME:110:debit
Recorded entry with 2 lines
$ kohle-cli report realised-gains
Error: Entry 8 on 2026-06-11 moves 2 ACME out of own accounts but 3 in; record the move and any sale or purchase as separate entries
```

After the move, the 3 `ACME` left from the second lot sit in `Depot2`, and the
sale of one of them at 120 realises 16 against the original cost of 104. `kohle-cli report balance Depot2`
shows 110, the price of the move, as its average cost, because `kohle-cli report balance` only
sees the lines in that account. `kohle-cli report open-positions` still holds the lots at 104.

A move must move the same quantity out as in. An entry that balances in euros
but moves 2 shares out and 3 in is not a move and not a trade either, so
`kohle-cli report realised-gains` and `kohle-cli report open-positions` refuse to run until it is fixed, and name the entry.
Record a sale or a purchase as its own entry instead of folding it into a move.
The same two reports also fail, printing nothing else, when a sale exceeds the
lots its depot holds (the error names the unit, depot, date and shortfall), or
when a security moves between one of your accounts and a `People` account, which
is not supported yet.

## Net worth over time

`kohle-cli report net-worth-history` shows net worth at past sample dates, chosen by the ledger's
sampling rules, plus a final row dated `--to` when that is not itself a sample
date. A fresh ledger samples the 15th, role `mid-month`, of each month. The role
`salary` is taken on each payday of the [payday history](budgeting.md#payday),
with the salary in: the balance at the end of that day (`kohle-cli payday dates` lists them).
Where the payday names a salary account (`payday set --account`), the sample is taken on each
date a credit reached that account, and on rule dates only where no credit applies; a rule
date after the last credit is a forecast and is never sampled, even once it has passed. Record your payday
first, as the example does. Pass `--from` and `--to` to get the same rows
whenever you run it:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GLOBEX "Globex Industrial" --kind security
Added unit GLOBEX (security) with id 2
$ kohle-cli import kohle-simple-broker Checking Broker broker.csv
Import succeeded, 5 entries imported
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ kohle-cli price set-source GLOBEX file GLOBEX
Price source for GLOBEX: file GLOBEX
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source       outcome    date          close  detail
------  -----------  ---------  ----------  -------  -------------
ACME    file:ACME    priced     2026-06-16    110.5  previous none
GLOBEX  file:GLOBEX  priced     2026-06-02     44.3  previous none
$ kohle-cli payday set --from start "last workday"
Set payday from start: last workday
$ kohle-cli report net-worth-history --from 2026-03-01 --to 2026-06-17
date          at cost    at market  estimated    role
----------  ---------  -----------  -----------  ---------
2026-03-15       0.00         0.00  2 of 2       mid-month
2026-03-31       0.00         0.00  2 of 2       salary
2026-04-15       0.00         0.00  2 of 2       mid-month
2026-04-30     128.00       128.00  2 of 2       salary
2026-05-15     131.50       131.50  2 of 2       mid-month
2026-05-29     131.50       131.50  2 of 2       salary
2026-06-15     131.50       153.00  2 of 2       mid-month
2026-06-17     131.50       180.50  1 of 2       -
$ kohle-cli report net-worth-history --from 2026-03-01 --to 2026-06-17 --role salary
date          at cost    at market  estimated    role
----------  ---------  -----------  -----------  ------
2026-03-31       0.00         0.00  2 of 2       salary
2026-04-30     128.00       128.00  2 of 2       salary
2026-05-29     131.50       131.50  2 of 2       salary
2026-06-17     131.50       180.50  1 of 2       -
$ kohle-cli report net-worth-history --from 2026-06-10 --to 2026-06-01
Usage: kohle-cli report net-worth-history [OPTIONS]
Try 'kohle-cli report net-worth-history --help' for help.

Error: Invalid value for --from: 2026-06-10 is after the last date 2026-06-01
$ kohle-cli report net-worth-history --to 2026-06-18
Usage: kohle-cli report net-worth-history [OPTIONS]
Try 'kohle-cli report net-worth-history --help' for help.

Error: Invalid value for --to: 2026-06-18 is after today
```

Each row values the ledger as `kohle-cli report net-worth` does, using only the lines dated on or
before that date. A non-euro holding is valued at its last stored close on or
before that date, never a later one, and a date before any stored close values
the holding at cost. Both count in the `estimated` column, which reads `K of M`
like the last line of `kohle-cli report net-worth`.

A holding quoted in another currency is valued the same way at each date: its
latest close on or before the date times the latest rate of that currency on or
before the same date, and rupees held as cash at the rate alone. A date with no
close or no rate for a holding values it at cost and counts it in `estimated`,
as `kohle-cli report net-worth` does. Closes and rates need not share a date.

That is why the history is flat at cost while the market column moves: buying
shares swaps cash for shares at the same value, and the market column only moves
once there is a close to value them at. `kohle-cli price fetch` stores only the latest
close and does not backfill, so the history shows market movement only from the
closes you have fetched: from 2 June for `GLOBEX` and from 16 June for `ACME`,
and every earlier row is valued at cost. The
report never fetches prices or calls a price plugin.

The `role` column lists every role whose rule reached the date, so a date hit by
two rules is one row, such as `mid-month, salary`. The `--to` row, when it is
not a sample date, has role `-`. `--role` keeps only the rows listing that role,
and the `--to` row is always shown.

Without a payday entry that starts at `start`, the report shows the `mid-month`
rows only and ends with a note naming the command that adds the salary rows,
`kohle-cli payday set --from start "<rule>"`, instead of refusing. A payday
history with dated entries only counts as missing, because before its first
date nothing defines payday. A new ledger has no payday, and an existing ledger
that had a `salary:` rule in its sampling list keeps it as the `start` payday
when it migrates. `--role salary` with no payday shows the `--to` row and the
note.

`--from` defaults to the earliest ledger entry and `--to` to today. A `--to`
after today, or a `--from` later than `--to`, is a usage error. With `--to`
omitted the last row equals what `kohle-cli report net-worth` prints, unless an entry is dated in
the future, which `kohle-cli report net-worth` counts and the history does not.

### Sampling rules

The rule list is stored in the ledger and applies to its whole history.
`kohle-cli net-worth-sampling set` replaces it as a whole, so changing it re-samples every
past month. `kohle-cli net-worth-sampling list` prints it. The default is
`mid-month: day 15`. The list holds the `mid-month` role only: the `salary` role
follows the payday history, so a `salary:` entry is refused with a hint to
`kohle-cli payday set`:

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GLOBEX "Globex Industrial" --kind security
Added unit GLOBEX (security) with id 2
$ kohle-cli import kohle-simple-broker Checking Broker broker.csv
Import succeeded, 5 entries imported
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ kohle-cli price set-source GLOBEX file GLOBEX
Price source for GLOBEX: file GLOBEX
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source       outcome    date          close  detail
------  -----------  ---------  ----------  -------  -------------
ACME    file:ACME    priced     2026-06-16    110.5  previous none
GLOBEX  file:GLOBEX  priced     2026-06-02     44.3  previous none
$ kohle-cli net-worth-sampling list
mid-month: day 15
$ kohle-cli net-worth-sampling set "mid-month: day 15; salary: 3rd fri"
Error: the salary rows are taken on each payday, not from the sampling list; set payday with `kohle-cli payday set --from <start|YYYY-MM-DD> "<rule>"`
$ kohle-cli payday set --from start "3rd fri"
Set payday from start: 3rd fri
$ kohle-cli report net-worth-history --from 2026-03-01 --to 2026-06-17
date          at cost    at market  estimated    role
----------  ---------  -----------  -----------  -----------------
2026-03-15       0.00         0.00  2 of 2       mid-month
2026-03-20       0.00         0.00  2 of 2       salary
2026-04-15       0.00         0.00  2 of 2       mid-month
2026-04-17       0.00         0.00  2 of 2       salary
2026-05-15     131.50       131.50  2 of 2       mid-month, salary
2026-06-15     131.50       153.00  2 of 2       mid-month
2026-06-17     131.50       180.50  1 of 2       -
$ kohle-cli net-worth-sampling set "mid-month: every 3 years from 2026-01-15"
Error: invalid rule 'every 3 years from 2026-01-15'; expected a unit days, weeks or months; for years write months, e.g. every 24 months
$ kohle-cli net-worth-sampling set "bogus: day 3"
Error: unknown role 'bogus' in 'bogus: day 3'; roles: mid-month
```

A list is `"<role>: <rule>; <role>: <rule>"`, and the only role is `mid-month`.
The payday rule `3rd fri` samples the third Friday of the month, and on 15 May
2026, a Friday, it lands on the same day as `day 15`, so that date is one row. An invalid rule or role writes nothing, and the error
names the bad part and what is allowed. The rules are:

| Rule | Meaning |
|---|---|
| `day N` | Calendar day N (1-31). Never moves. In a shorter month it is the last day. |
| `workday N` | Day N, clamped the same way, or the last working day before it. |
| `<nth> <weekday>` | `1st` to `4th` plus `mon` to `sun`, such as `3rd fri`: that weekday of the month, or the working day before it if it is not one. |
| `last <weekday>` | `last mon` to `last sun`, such as `last thu`: the last such weekday of the month (in October 2026 `last thu` is the 29th, where `4th thu` is the 22nd), or the working day before it if it is not one. |
| `2nd last <weekday>` | `2nd last mon` to `2nd last sun`, such as `2nd last thu`: the second to last such weekday of the month (in October 2026 it is the 22nd, and in February 2026, with four Thursdays, the 19th), or the working day before it if it is not one. |
| `last workday` | The last working day of the month. |
| `last day` | The last calendar day of the month. |
| `every N days\|weeks\|months from YYYY-MM-DD` | Every N units in step with the date, which fixes only the phase, so it also lands before the date. N is 1 to 999 and the units are plural, with no `years`: write `every 24 months`. A month-based date keeps the start's day, clamped to each month without drifting. Never moves to a working day. |
| `yearly MM-DD` | That calendar day every year. `yearly 02-29` lands on 28 February in non-leap years. Never moves to a working day. |

A working day is a day the workday calendar in force on the rule's unshifted
date does not close. For the German calendar that is Monday to Friday, not a
public holiday of the Land, and never 24 or 31 December. A shift only
moves backward, and may land in the previous month. The row is dated where it
lands and includes its lines. `day 15` on a Sunday stays on the 15th, while
`workday 15` moves to the Friday before. With payday `last workday`, a month ending
on a Saturday or a holiday samples the working day before it.

### Workday calendar

Which days are closed depends on the workday calendar, which is an
effective-dated history of codes. It is the employer's (payroll) calendar, the
one that decides when pay lands, and not where you live. A code is an ISO 3166-2
code such as `DE-BY` (Bavaria) or a country alone such as `DE`, and the country
part selects the calendar plugin that answers which days are closed. Germany's
plugin ships with kohle and knows `DE` and its sixteen Laender, `DE-BB` to
`DE-TH`. The codes are written in capitals, and a bare `BY` is refused with a
hint to write `DE-BY`. A change of employer or country is one dated entry, in
the same ledger. Moving applies from a date onward and leaves earlier samples
alone. `workday 4` shows it. Fronleichnam, 4 June 2026, is a holiday in Baden-Wuerttemberg
and not in Niedersachsen, so the sample for June moves to the day before while
the ledger is in `DE-BW`, and stays put after a move to `DE-NI`. The 4th of April is a Saturday and the Friday before it is
Good Friday, so that sample lands on Thursday 2 April in both. The ledger here is empty, so the values are zero:

```console
$ kohle-cli payday set --from start "workday 4"
Set payday from start: workday 4
$ kohle-cli workday-calendar list
from    calendar
------  ----------
start   DE-BW
$ kohle-cli report net-worth-history --from 2026-03-01 --to 2026-06-17 --role salary
date          at cost    at market  estimated    role
----------  ---------  -----------  -----------  ------
2026-03-04       0.00         0.00  0 of 0       salary
2026-04-02       0.00         0.00  0 of 0       salary
2026-05-04       0.00         0.00  0 of 0       salary
2026-06-03       0.00         0.00  0 of 0       salary
2026-06-17       0.00         0.00  0 of 0       -
$ kohle-cli workday-calendar set --from 2026-06-01 DE-NI
Set workday calendar from 2026-06-01 to DE-NI
$ kohle-cli workday-calendar list
from        calendar
----------  ----------
start       DE-BW
2026-06-01  DE-NI
$ kohle-cli report net-worth-history --from 2026-03-01 --to 2026-06-17 --role salary
date          at cost    at market  estimated    role
----------  ---------  -----------  -----------  ------
2026-03-04       0.00         0.00  0 of 0       salary
2026-04-02       0.00         0.00  0 of 0       salary
2026-05-04       0.00         0.00  0 of 0       salary
2026-06-04       0.00         0.00  0 of 0       salary
2026-06-17       0.00         0.00  0 of 0       -
$ kohle-cli workday-calendar set --from 2026-06-01 BY
Error: workday calendar 'BY' has no country; write DE-BY
$ kohle-cli workday-calendar set --from 2026-06-01 DE-XX
Error: unknown workday calendar 'DE-XX'; accepted: DE, DE-BB, DE-BE, DE-BW, DE-BY, DE-HB, DE-HE, DE-HH, DE-MV, DE-NI, DE-NW, DE-RP, DE-SH, DE-SL, DE-SN, DE-ST, DE-TH
$ kohle-cli workday-calendar set --from 2026-06-01 DE-HB
Set workday calendar from 2026-06-01 to DE-HB
$ kohle-cli history
  group  time              label                                  undo          change
-------  ----------------  -------------------------------------  ------------  --------------------------------------
      4  2026-06-17 09:00  workday-calendar set 2026-06-01 DE-HB                calendar_entries 2: code DE-NI → DE-HB
      3  2026-06-17 09:00  workday-calendar set 2026-06-01 DE-NI                calendar_entries 2 created
      2  2026-06-17 09:00  payday set start workday 4                           payday_entries 1 created
      1  2026-06-17 09:00  init                                   not undoable  calendar_entries 1 created
```

`--from` is required and takes a date or `start`, the entry that applies from
the start of the ledger. The date may be in the future. Repeating a date
replaces that entry, which is how you correct a wrong code, and a later entry
wins from its own date onward. `kohle-cli workday-calendar list` shows the history oldest first, with
`start` for the first entry. An invalid code writes nothing and lists the accepted
ones; a code whose country has no installed plugin is refused the same way. Each successful change is one group in `kohle-cli history`, labelled with
the command; replacing an entry shows the code before and after, and `init`'s
group is marked `not undoable`. A ledger
with no `start` entry makes `kohle-cli report net-worth-history` exit with an error that points
to `kohle-cli workday-calendar set --from start <code>`.

A move entered with the wrong date is removed with `undo` (see
[Undo and redo](undo.md)) and entered again. Here the move was in June, not May:

```console
$ kohle-cli workday-calendar set --from 2026-05-01 DE-NI
Set workday calendar from 2026-05-01 to DE-NI
$ kohle-cli undo
Undid group 2: workday-calendar set 2026-05-01 DE-NI
$ kohle-cli workday-calendar set --from 2026-06-01 DE-NI
Set workday calendar from 2026-06-01 to DE-NI
$ kohle-cli workday-calendar list
from        calendar
----------  ----------
start       DE-BW
2026-06-01  DE-NI
```

Holidays come from the pinned `holidays` package, so a deliberate upgrade of it
can move a date.

## Spending

`kohle-cli report spending` shows net spending per expense category over a range, without
needing a cap. A row's figure is debits minus credits on the account and
everything under it, so a refund lowers its category, and an account with no
entry in the range has no row. A category is printed with its sub-accounts
beneath it, as `kohle-cli account list` prints a tree, and the figure of a category is
the sum of its sub-accounts. The top level is every expense account that has no
expense account above it. `Unclassified Expense` is its own top-level row, and
accounts under `People` are left out.

The `share` column is the row's part of the positive rows at its level, so the
children of a category add up to 100 % of that category when nothing was
refunded. A row that nets below zero has no share. The last line is the sum of
the top-level rows and the range that was used. `--to` defaults to today and may
not be after it, and `--from` defaults to 29 days before `--to`, which makes a
range of 30 days. A `--from` after `--to` is refused, and a single day is a
valid range. Holdings bought in another currency count at the cost of the lots
they came from, as in `kohle-cli report budget`, and no price is read. For a capped account,
`kohle-cli report spending` over one of its periods gives that period's `spent` in
[`kohle-cli report budget`](budgeting.md#the-budget-report).

```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Food --type expense
Added account Food (expense) with id 3
$ kohle-cli account add Groceries --type expense --parent Food
Added account Groceries (expense) with id 4
$ kohle-cli account add Restaurants --type expense --parent Food
Added account Restaurants (expense) with id 5
$ kohle-cli account add Rent --type expense
Added account Rent (expense) with id 6
$ kohle-cli account add Gifts --type expense
Added account Gifts (expense) with id 7
$ kohle-cli record 2026-06-01 "June rent" 600 --from Checking --to Rent
Recorded 600 EUR: credited Checking, debited Rent
$ kohle-cli record 2026-06-03 "Weekly shop" 450 --from Checking --to Groceries
Recorded 450 EUR: credited Checking, debited Groceries
$ kohle-cli record 2026-06-05 "Dinner" 150 --from Checking --to Restaurants
Recorded 150 EUR: credited Checking, debited Restaurants
$ kohle-cli record 2026-06-10 "Returned gift" 10 --from Gifts --to Checking
Recorded 10 EUR: credited Gifts, debited Checking
$ kohle-cli report spending --from 2026-06-01 --to 2026-06-17
account           spent  share
--------------  -------  -------
Food/            600.00  50.0%
|- Groceries     450.00  75.0%
|- Restaurants   150.00  25.0%
Rent             600.00  50.0%
Gifts            -10.00  -
Net spending 1190.00, 2026-06-01 to 2026-06-17
```
