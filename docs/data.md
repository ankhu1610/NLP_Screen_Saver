# Data and coverage

## What the dates mean

The **price date** identifies the security’s latest market session. The **financial date** identifies the annual statement, or the newest of four consecutive quarters for a trailing metric. A company may have an older price or statement than another company in the same screen. More than five missed business weekdays marks the price stale. This implementation uses a weekday approximation to the exchange calendar.

The day-one fixture contains 40 fictional companies as of 20 November 2026. It includes lenders, losses, missing fields, a stale price and different technical patterns. Day two advances the session to 23 November. FX07 crosses the low-debt threshold. The two fixture days preserve historical prices and volumes. [Fixture definition](../catalog/fixture.yaml) · [Pinned day-one checksum](../backend/tests/fixtures/snapshot.sha256)

## Live sources

| Input | Source and treatment |
| --- | --- |
| Index membership | NSE Indices constituent CSVs for NIFTY 50, 100 and 500. Match on ISIN and preserve series and index codes. An official NIFTY 500 snapshot is bundled for an unavailable network response. |
| Price, volume, splits and dividends | yfinance adjusted daily OHLCV and actions. Two years of history are requested. A date-keyed raw cache supports repeatable retries. |
| Daily quote check | NSE UDiFF bhavcopy, parsed by header name and matched on ISIN and series. Close differences above 0.5% are flagged. A bhavcopy-only price is identified as an unadjusted single session. |
| Financial statements | Annual and quarterly income, balance-sheet and cash-flow fields are mapped by name. The live provider accepts statements denominated in INR. Missing fields stay null. |
| Company size | The latest completed half-year AMFI workbook is joined by ISIN. If unavailable for an issuer, an approximate bucket comes from market-cap rank within the loaded universe. Each live fallback creates a data-quality issue. |

The November 2026 official NIFTY 500 constituent file contains 501 listed securities. Membership and the count of companies with a publishable price can differ. The AMFI June 2026 reader recognized 5,427 ISINs. [Provider mappings and official files](data-sources.md) · [AMFI classification](https://www.amfiindia.com/otherdata/categorisation-of-stocks)

## Derivations and gaps

Money is stored in absolute INR. Percent metrics use percentage points, and display formatting converts to crore or lakh. Four consecutive quarters supply TTM when available. Otherwise the latest fiscal year supplies an explicitly labeled fallback. Positive denominators, missing fiscal years, negative equity, insufficient price history and nonfinite results are handled before publication. Financial issuers receive a specific caveat in debt-related screens.

Technical measures use adjusted daily bars and include Wilder RSI, moving averages, crossing ages, volatility, returns and benchmark-relative performance. Sector-relative P/E needs at least five valid peers. All formulas, units, allowed ranges and rounding are listed in the [metric catalog](../catalog/metrics.yaml).

The worker records missing or suspect data and all metric coverage percentages. A drop of more than 15 percentage points in any of revenue TTM, net income TTM, D/E, P/E or RSI 14 blocks replacement of the previous published snapshot. A run can also report no new session. Coverage uses the provider’s whole requested membership as denominator, including members with missing prices. A narrow live run belongs in its own database.

## Reproduce a run

`make seed` and `make demo-alert` load the two fixture snapshots. `make etl-live` publishes the live NIFTY 500 in Compose. `make gate-P1` separately runs the fixture tests and checks live NIFTY 50 core coverage against 90%. For a direct run use the backend environment and `python -m screener.data.etl.cli run publish --source live --universe NIFTY500`. Set `LOCAL_DB` to a separate file for a local live run. Provider access is subject to provider availability and terms. The repository ships the official constituent list and reproducible synthetic data. [Measured market coverage](progress/P1.md)
