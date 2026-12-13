# Prices

A holding in anything but euros is worth its quantity times a price, and the
price changes. kohle keeps the price you paid on every entry, and keeps the
prices you fetch afterwards in a separate history. Reports read that history to
show what a holding is worth now. This page covers how to get prices into it,
how reports use them, and why the two never mix.

Prices come from price plugins, a second kind of plugin in the same
`kohle.plugins` group as the statement importers. Fetching is always an
explicit command: recording, importing and reports never fetch, and a recorded
entry never depends on a price.

## Choosing a price source

`kohle-cli price set-source UNIT PLUGIN SYMBOL [--currency CODE]` binds a unit to exactly
one plugin and the symbol that plugin knows it by. Only `security` units and
currency units other than EUR can be bound; commodities and EUR itself cannot. Running it again replaces the binding, and the symbol is taken as you
give it, never guessed.

## The quote currency

A binding also records the currency its closes are quoted in. It is EUR unless
you say otherwise with `--currency`, and it must be EUR or the identifier of a
currency unit you have already added. Binding a symbol is your assertion of its
quote currency: kohle cannot tell that a wrongly bound symbol is really quoted
in another currency.

Every close is compared with the quote currency of the unit it is stored for. A
euro close for a unit bound with `--currency INR` is refused, and so is a rupee
close for a unit bound in euros; the unit stays unpriced with the reason and
nothing is stored for it. Each stored close keeps its own currency, so
rebinding a unit to a different quote currency is allowed: older closes stay
in the currency they were fetched in.

```console
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GOLD-G "Gold, grams" --kind commodity
Added unit GOLD-G (commodity) with id 2
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ kohle-cli price set-source ACME file ACME-EUR
Price source for ACME: file ACME-EUR
$ kohle-cli price set-source GOLD-G file GOLD
Error: Unit 'GOLD-G' is a commodity, not a security
$ kohle-cli price set-source ACME file ACME-INR --currency INR
Error: 'INR' is not EUR or a currency unit, so it cannot be a quote currency
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 3
$ kohle-cli price set-source ACME file ACME-INR --currency INR
Price source for ACME: file ACME-INR
$ kohle-cli price set-source ACME file ACME-EUR
Price source for ACME: file ACME-EUR
$ kohle-cli price set-source ACME nosuchplugin ACME
Error: Unknown price plugin 'nosuchplugin'. Available: alphavantage, ecb, file, nse
```

## Binding a currency

A currency unit such as `INR` is bound like a security, and its rate is fetched
like a close. The stored rate is an ordinary row in the price history, the price
of one unit of the currency in euros, so a currency must be quoted in EUR:
`--currency` on a currency unit other than EUR is refused with the reason.

```console
$ kohle-cli unit add INR "Indian rupee" --kind currency
Added unit INR (currency) with id 1
$ kohle-cli price set-source INR file INR --currency INR
Error: The rate of 'INR' is a price in EUR, so it cannot be quoted in 'INR'
$ kohle-cli price set-source INR file INR
Price source for INR: file INR
```

Physical gold and other commodity units are not priced yet, so they stay valued
at cost.

## Fetching prices

`kohle-cli price fetch` asks each plugin once for the latest daily close of the
securities and non-euro currency units you hold that are bound to it, and
appends it to the price history. It prints one row per held unit. It also
fetches the rate of every currency a held, bound security is quoted in, even
when you hold none of that currency, because the security cannot be valued
without it; an unbound one shows as `unbound`. The examples here use the bundled `file`
plugin, which reads a CSV of `identifier,date,close` rows from the file named
by the environment variable `KOHLE_PRICE_FILE`. It works offline, and each
symbol gets its most recent row:

<!-- docs: file prices.csv -->
```csv
identifier,date,close
ACME,2026-03-31,98.40
ACME,2026-05-29,104.20
ACME,2026-06-16,110.50
GLOBEX,2026-03-31,41.10
GLOBEX,2026-05-29,43.75
GLOBEX,2026-06-02,44.30
```

Two securities, bought and bound to that file. Before any source is bound,
`kohle-cli price fetch` reports the holdings as `unbound` and changes nothing, which is
not an error. With a source bound but the variable missing, the plugin cannot
run and the holdings are `unpriced`, with the reason:

<!-- docs: uses prices.csv -->
```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GLOBEX "Globex Industrial" --kind security
Added unit GLOBEX (security) with id 2
$ kohle-cli record 2026-03-06 "Buy ACME" 10 --from Checking --to Broker --to-unit ACME --to-price 100
Recorded 10 ACME @ 100: credited Checking, debited Broker
$ kohle-cli record 2026-03-07 "Buy GLOBEX" 5 --from Checking --to Broker --to-unit GLOBEX --to-price 40
Recorded 5 GLOBEX @ 40: credited Checking, debited Broker
$ kohle-cli price fetch
unit    source    outcome    date    close    detail
------  --------  ---------  ------  -------  --------
ACME    -         unbound    -       -        -
GLOBEX  -         unbound    -       -        -
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ kohle-cli price set-source GLOBEX file GLOBEX
Price source for GLOBEX: file GLOBEX
$ kohle-cli price fetch
unit    source       outcome    date    close    detail
------  -----------  ---------  ------  -------  ---------------------------
ACME    file:ACME    unpriced   -       -        KOHLE_PRICE_FILE is not set
GLOBEX  file:GLOBEX  unpriced   -       -        KOHLE_PRICE_FILE is not set
Error: 2 held securities unpriced
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source       outcome    date          close  detail
------  -----------  ---------  ----------  -------  -------------
ACME    file:ACME    priced     2026-06-16    110.5  previous none
GLOBEX  file:GLOBEX  priced     2026-06-02     44.3  previous none
```

The outcomes are:

- `priced`: a new close was stored, with the previous stored close beside it.
- `already stored`: that date already has a close, so nothing changed.
- `unpriced`: the unit is bound but got no price, and the detail says why.
- `unbound`: the unit has no price source.

`kohle-cli price fetch` exits non-zero if any bound unit ends unpriced, which is what
makes it usable from a scheduled job. An unbound unit alone is not an error.
There is no fallback to another plugin: to change where a unit's prices come
from, rebind it.

## Appending prices

The price history is append-only and a date is stored once. Running
`kohle-cli price fetch` again with nothing new is a no-op, and a later close adds a row
beside the earlier one:

<!-- docs: file prices-later.csv -->
```csv
identifier,date,close
ACME,2026-06-17,112.00
GLOBEX,2026-06-02,44.30
```

<!-- docs: uses prices.csv prices-later.csv -->
```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GLOBEX "Globex Industrial" --kind security
Added unit GLOBEX (security) with id 2
$ kohle-cli record 2026-03-06 "Buy ACME" 10 --from Checking --to Broker --to-unit ACME --to-price 100
Recorded 10 ACME @ 100: credited Checking, debited Broker
$ kohle-cli record 2026-03-07 "Buy GLOBEX" 5 --from Checking --to Broker --to-unit GLOBEX --to-price 40
Recorded 5 GLOBEX @ 40: credited Checking, debited Broker
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ kohle-cli price set-source GLOBEX file GLOBEX
Price source for GLOBEX: file GLOBEX
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source       outcome    date          close  detail
------  -----------  ---------  ----------  -------  -------------
ACME    file:ACME    priced     2026-06-16    110.5  previous none
GLOBEX  file:GLOBEX  priced     2026-06-02     44.3  previous none
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source       outcome         date        close    detail
------  -----------  --------------  ----------  -------  --------
ACME    file:ACME    already stored  2026-06-16  -        -
GLOBEX  file:GLOBEX  already stored  2026-06-02  -        -
$ KOHLE_PRICE_FILE=prices-later.csv kohle-cli price fetch
unit    source       outcome         date        close    detail
------  -----------  --------------  ----------  -------  ----------------------------
ACME    file:ACME    priced          2026-06-17  112.00   previous 110.5 on 2026-06-16
GLOBEX  file:GLOBEX  already stored  2026-06-02  -        -
```

`kohle-cli price fetch` only ever stores the latest close; it does not backfill earlier
dates. A stored close is not overwritten: to replace a wrong one, undo the run
that stored it and fetch again, as shown under
[A wrong close](reports.md#a-wrong-close).

Every close is checked before it is written: the price must be finite and above
zero, the date not in the future, and the currency the one its unit's binding
quotes in. A rejected close leaves only that unit unpriced, and the other units
are still stored. A close in a currency other than EUR shows its currency after
the close, for example `1181.40 INR`.

## How reports use prices

`kohle-cli report balance`, `kohle-cli report net-worth` and `kohle-cli report open-positions` value each holding at the latest stored
close on or before today, and say in the `status` column how much to trust it:

- `fresh`: the latest close is at most 7 days old.
- `stale (YYYY-MM-DD)`: the latest close is older. It is still used, and its
  date is shown so you can judge it.
- `no price (at cost)`: no close is stored, because it was never fetched, no
  source is bound, or the unit has no price. The holding is valued at cost.
- `-`: euros are worth their quantity, so they look up no close.

`--max-age-days N` changes the 7, and `0` means only today's close is fresh.
This guide's sessions run on 2026-06-17. With the closes above, `ACME` was
priced yesterday and `GLOBEX` fifteen days ago. The first `kohle-cli report balance` runs before
anything is fetched and values both at cost; the second reads the stored closes;
the third accepts closes up to 30 days old, so both are fresh:

<!-- docs: uses prices.csv -->
```console
$ kohle-cli account add Checking --type asset
Added account Checking (asset) with id 2
$ kohle-cli account add Broker --type asset
Added account Broker (asset) with id 3
$ kohle-cli unit add ACME "Acme Global Equity" --kind security
Added unit ACME (security) with id 1
$ kohle-cli unit add GLOBEX "Globex Industrial" --kind security
Added unit GLOBEX (security) with id 2
$ kohle-cli record 2026-03-06 "Buy ACME" 10 --from Checking --to Broker --to-unit ACME --to-price 100
Recorded 10 ACME @ 100: credited Checking, debited Broker
$ kohle-cli record 2026-03-07 "Buy GLOBEX" 5 --from Checking --to Broker --to-unit GLOBEX --to-price 40
Recorded 5 GLOBEX @ 40: credited Checking, debited Broker
$ kohle-cli report balance Broker
unit      quantity  price    price date      market value  status                average cost
------  ----------  -------  ------------  --------------  ------------------  --------------
ACME         10.00  -        -                    1000.00  no price (at cost)          100.00
GLOBEX        5.00  -        -                     200.00  no price (at cost)           40.00

Market value: 1200.00
2 of 2 holdings estimated (0 stale, 2 at cost)
$ kohle-cli price set-source ACME file ACME
Price source for ACME: file ACME
$ kohle-cli price set-source GLOBEX file GLOBEX
Price source for GLOBEX: file GLOBEX
$ KOHLE_PRICE_FILE=prices.csv kohle-cli price fetch
unit    source       outcome    date          close  detail
------  -----------  ---------  ----------  -------  -------------
ACME    file:ACME    priced     2026-06-16    110.5  previous none
GLOBEX  file:GLOBEX  priced     2026-06-02     44.3  previous none
$ kohle-cli report balance Broker
unit      quantity    price  price date      market value  status                average cost
------  ----------  -------  ------------  --------------  ------------------  --------------
ACME         10.00   110.50  2026-06-16           1105.00  fresh                       100.00
GLOBEX        5.00    44.30  2026-06-02            221.50  stale (2026-06-02)           40.00

Market value: 1326.50
1 of 2 holdings estimated (1 stale, 0 at cost)
$ kohle-cli report balance Broker --max-age-days 30
unit      quantity    price  price date      market value  status      average cost
------  ----------  -------  ------------  --------------  --------  --------------
ACME         10.00   110.50  2026-06-16           1105.00  fresh             100.00
GLOBEX        5.00    44.30  2026-06-02            221.50  fresh              40.00

Market value: 1326.50
0 of 2 holdings estimated
```

The last line of each report counts the holdings whose market value is an
estimate, meaning those that are stale or valued at cost. A stale close is
still a real price, so a stale holding is usually a better value than the cost
but a worse one than a fresh close. Fetch again to refresh it.

## Why reports never call a price plugin

A report only reads the prices already stored. It never asks a plugin for a
fresh one, for three reasons.

- **Reports stay fast and work offline.** A price source is a network call
  with a key and a rate limit. If `kohle-cli report balance` made one, a train without signal
  would turn a read into an error.
- **A report gives the same answer twice.** The history only changes when you
  run `kohle-cli price fetch`, so two `kohle-cli report net-worth` runs a minute apart agree, and the
  `status` column tells you how old the numbers are instead of hiding it.
- **Recording never depends on a price.** An entry carries the price you gave
  it and nothing else, so what you recorded cannot change because a source said
  something different on some day. Only the valuation of a holding in a report
  reads the history, and it never writes to the ledger.

The cost of this is that a price is only as fresh as your last `kohle-cli price fetch`.
The `stale` and `no price (at cost)` statuses say so when that matters, and
running `kohle-cli price fetch` on a schedule (see
[Several devices](several-devices.md)) keeps them rare.

## The bundled price plugins

- **`file`** reads `identifier,date,close` rows from the CSV named by
  `KOHLE_PRICE_FILE` and returns each symbol's most recent row, as above. An
  optional fourth column, `currency`, names a row's currency; a missing column
  or an empty cell means EUR. It is
  the way to price a unit no other plugin covers, and the one to use when you
  want to type prices yourself or keep them in a spreadsheet export.
- **`alphavantage`** reads Alpha Vantage's `TIME_SERIES_DAILY`, with the API key
  in `KOHLE_ALPHAVANTAGE_KEY`. It stores the latest daily bar dated before today
  (UTC), so a trading day still in progress is never stored. The free tier
  allows one symbol per request and about 25 requests a day. Symbols are
  requested with the oldest stored close first, so prices rotate, and a
  throttled run keeps what it fetched and reports the rest as `transient`.
  Symbols carry the exchange suffix (for example `.DEX`), so look up the
  listing in the binding's currency yourself. It does not report a currency of
  its own: it stores each close in the quote currency of the binding.
- **`ecb`** reads the European Central Bank's daily euro reference rates, with
  no key. The symbol is the ISO currency code, for example `INR`. The ECB
  quotes units of the currency per euro; the stored figure is the reciprocal,
  the price of one unit in euros, rounded to 8 places, so it is kohle's
  number and not the ECB's. The rate is the latest working day's, fixed around
  14:10 CET and published around 16:00 CET, and a published rate is treated as
  final, so a revision by the ECB is never picked up. A code the ECB does not
  publish is `unpriced` with that reason. The rates are for information; using
  them to value holdings is fine, but the rate you enter on a foreign-currency
  entry is your own choice. Source: ECB statistics.
- **`nse`** reads the National Stock Exchange of India's daily bhavcopy (the
  UDiFF file), with no key. The symbol is the ISIN, for example
  `INE009A01021`, and the close is the official one in INR, so bind it with
  `--currency INR`. It starts at the latest weekday and steps back over
  holidays, up to 10 weekdays, until a file exists. Only the `EQ` series is
  read, so a stock moved to another series such as `BE` is `unpriced` with
  that reason. A file with other columns than expected is an error, never a
  guess. NSE's terms of use for the archive are unverified: using it is your
  risk.

<!-- docs: illustration -->
```sh
export KOHLE_ALPHAVANTAGE_KEY=your-key
kohle-cli price set-source ACME alphavantage ACME.DEX
kohle-cli price fetch
```

That fetch needs the network and a key, so this guide does not run it. The
[plugin list](plugins.md) shows what is installed, and
[Writing plugins](writing-plugins.md) explains how to add a price source of
your own.
