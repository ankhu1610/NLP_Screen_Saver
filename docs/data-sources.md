# Market data sources

## Index membership

The bundled NIFTY 500 constituent file was retrieved on 26 November 2026 in India. The publisher's HTTP last-modified time was 25 November 2026 at 17:50:09 UTC. The CSV has no effective-date field. Record the retrieval date separately from the trading date on every refresh. [Nifty 500 index](https://www.niftyindices.com/indices/equity/broad-based-indices/NIFTY-500) · [Official constituent CSV](https://www.niftyindices.com/IndexConstituent/ind_nifty500list.csv)

| Property | Verified value |
| --- | --- |
| File | `catalog/universe_nifty500.csv` |
| SHA-256 of original bytes | `31b764a95cc03ad1d7ddb6c42340de9125ed2c78b3d436bf0dbc8440e4e38c5e` |
| Size | 32,765 bytes |
| Named columns | `Company Name`, `Industry`, `Symbol`, `Series`, `ISIN Code` |
| Data rows | 501, each with a distinct symbol and ISIN |
| Trading series | 496 EQ, 2 BE, 3 RR |
| Distinct industry labels | 20 |

The screener uses the publisher's `Industry` field as its broad sector. The alias dictionary maps requests such as “pharma” and “banks” to Healthcare and Financial Services. These categories include companies outside the narrower phrase. The sector chip displays the actual category.

The NIFTY 50 and 100 constituent files returned the same five headers and contained 50 and 100 rows when checked. Join these memberships by ISIN. File order carries no market-cap rank. [Nifty 50 constituents](https://www.niftyindices.com/IndexConstituent/ind_nifty50list.csv) · [Nifty 100 constituents](https://www.niftyindices.com/IndexConstituent/ind_nifty100list.csv)

## Daily bars

yfinance accepts a list of symbols, inclusive start date, exclusive end date and daily interval. Its data frame normally has a date index and two column levels for the symbol and price field. The order of the levels depends on `group_by`. Pass `auto_adjust=True` to request adjusted OHLC and `actions=True` when extracting dividends and splits. NSE symbols use the `.NS` suffix and the benchmark uses `^NSEI`. [yfinance download API](https://ranaroussi.github.io/yfinance/reference/api/yfinance.download.html) · [Column structure](https://ranaroussi.github.io/yfinance/advanced/multi_level_columns.html)

NSE publishes a zipped CSV for each completed trading session. The archive for 25 November 2026 contained one CSV with `TradDt` equal to `2026-11-25`. Both this file and NSE's sample included the headers below. Resolve columns by header and merge the matching ISIN and trading series. The raw NSE close can cross-check that day's adjusted-provider close. Corporate actions require an adjustment before a raw bar can join a historical adjusted series. [NSE report formats and test files](https://www.nseindia.com/static/resources/forms-formats-members) · [Verified daily archive](https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_20261125_F_0000.csv.zip)

| Meaning | Bhavcopy header |
| --- | --- |
| Trading session | `TradDt` |
| Security identifiers | `ISIN`, `TckrSymb`, `SctySrs` |
| Open, high, low, close | `OpnPric`, `HghPric`, `LwPric`, `ClsPric` |
| Volume in shares | `TtlTradgVol` |

## Statements and events

The yfinance income statement, balance sheet and cash-flow accessors return data frames keyed by statement line item, with one column per period end. Annual and quarterly accessors are separate. The field map accepts both the display labels returned by the properties and the unspaced labels returned by the raw accessor. Missing and nonfinite values stay null. A reported zero is valid. [Financial statements API](https://ranaroussi.github.io/yfinance/reference/yfinance.financials.html) · [Provider field catalog](https://github.com/ranaroussi/yfinance/blob/main/yfinance/const.py)

Statement currency and quote currency can differ. Check the reported currency before using a statement as INR. For the project's FCF calculation, store capital expenditure as cash spent, a positive magnitude. Use the newest available ordinary share count, and record whether it came from quote data or the balance sheet. Dividends are a dated series of amounts per share. [yfinance ticker implementation](https://github.com/ranaroussi/yfinance/blob/main/yfinance/ticker.py) · [Dividend series](https://ranaroussi.github.io/yfinance/reference/api/yfinance.Ticker.get_dividends.html)
