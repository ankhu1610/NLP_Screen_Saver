# Implementation and verification

## Weekly comparison and NIFTY 50 movers · 28 November 2026

Movers answers now always cover the NIFTY 50, whatever universe the current screen uses. Questions such as "this week's top 5 against last week's" compare two calendar weeks by weekly return, total traded value, up days and volume against the week before, and list the stocks in both top lists and the largest rank climbers. "Top N" sets the list length, capped at 10. Stocks with a one-session move above 40%, or flagged `large_adjusted_move` by the latest published run, are left out and named, because the live feed had not adjusted Tech Mahindra's 19 November bonus (₹1,750 to ₹861.50) or the TMPV demerger. Stocks missing any price in the compared window are also named rather than ranked. Eleven tests in `tests/unit/test_daily_movers.py` cover detection, both reports, hand-calculated daily and weekly returns, a simulated split, a pipeline-flagged stock, a missing price and a NIFTY 500 screen. Ruff, 54 backend tests, the unchanged OpenAPI contract and ten Chromium journeys passed; strict mypy passed in the API's Linux image because Windows Application Control blocks mypy's compiled `librt` module on this host. The real NIFTY 50 also loaded into a fresh SQLite file with an empty download cache in 214 seconds, which is the single-process setup the free Render plan uses, and both answers ran against it. The Compose stack on real 27 November data returned both answers through chat.

## Daily movers answer · 28 November 2026

Chat questions such as "top performing stock of the day" previously fell back to the help hint because no measure covered a single session. They now return a ranking of the latest session across six measures: one-day gain, traded value on the day, volume relative to the 20-day average, distance from the 52-week high, 1-month return and distance above the 200-day average. Stocks that rank well on most measures are listed first with their average percentile and RSI. The logic is contained in `backend/screener/engine/daily_movers.py`, with a short hook in the chat route and a line-break style for chat bubbles. Five new tests cover detection, ordering, a hand calculation of the leading one-day gain from published closes, index scoping and the chat flow. Ruff, the backend tests (48), the frontend lint, type check and build, the unchanged OpenAPI contract and all ten Chromium journeys passed. Strict mypy passed on nine source files inside the API's Linux image because Windows Application Control blocked mypy's compiled `librt` module on this host. The rebuilt Compose stack answered the original question in the browser.

## Public demo preparation · 26 November 2026

The [Render configuration](../render.yaml) passed local validation against the provider’s Blueprint schema. The shared project check passed with 40 backend tests, and all ten Chromium journeys passed. One journey opened Swagger, started a fresh demo session and executed the example screen to retrieve five rows. The local screener was restarted with the updated documentation assets. Public provisioning requires the project owner to connect a Git repository and deploy the Blueprint in their Render workspace. [Publishing steps](../README.md#give-testers-a-public-url)

## 26 November 2026

The repository started with the supplied build-plan PDF. The implementation now includes the market pipeline, validated screen compiler, evidence, language parser, personal workspaces, alerts, React app, deployment configuration and demonstration. All nine phases were implemented in this chat at the user's request. External acceptance items are listed separately for each phase.

| Phase | Outcome on this machine | Evidence |
| --- | --- | --- |
| P0 · Foundation | Development and production Compose definitions resolve to seven and five services. Native services reached readiness. Docker Engine and hosted CI were unavailable. | [Foundation](progress/P0.md) |
| P1 · Market data | Pinned fixture fingerprint, six data tests and live NIFTY 50 coverage gate passed. All 50 stocks published. Two full-universe attempts stopped at the provider circuit breaker. | [Data and coverage](progress/P1.md) |
| P2 · Query engine | Fifteen tests passed, including 30 PostgreSQL SQL snapshots and a 1,000-example property check. A real PostgreSQL screen returned the six expected companies. | [Query engine](progress/P2.md) |
| P3 · Evidence | Ten rendered explanation snapshots, numeric tracing across 40 companies, and the FX07 margin check passed. | [Explanations](progress/P3.md) |
| P4 · Language | Five parser tests passed. The offline grammar passed all labeled checks on 186/200 cases, with 98.5% intent accuracy and 93.9% exact screen agreement. The live provider gate is pending. | [Parser](progress/P4.md) · [Failure analysis](evaluation.md) |
| P5 · Accounts and alerts | Four account/alert tests passed. PostgreSQL and Mailpit produced one event, one unread notification and one real email after evaluating twice. The Docker-wrapper gate needs a Docker host. | [Accounts and alerts](progress/P5.md) |
| P6 · UI | All nine Playwright journeys passed. Lighthouse mobile accessibility scored 100/100. The walkthrough was also checked at 375, 1024 and 1440 px. | [Web app](progress/P6.md) · [Recording](demo/walkthrough.mp4) |
| P7 · Security and performance | Local security and load gate passed. Screen p95 was 15.59 ms at 20 requests/s, patch p95 was 15.55 ms at five/s. Request 61 hit the catalog quota. Semgrep and passive ZAP await a compatible host. | [Security and load](progress/P7.md) |
| P8 · Delivery | The local quickstart seeded an empty database, served the built app and returned six matches. The full engineering check passed with 39 backend tests. Release acceptance remains open. | [Submission](progress/P8.md) · [Shared check output](progress/check.md) |

The demo uses synthetic companies and a deterministic day-two change. The real coverage run uses 23 November 2026 prices and a separate database. The language evaluation uses the published development corpus and the offline parser. Model accuracy, token costs and latency require a separately authorized provider run.

The raw reports normalize temporary paths and terminal color escapes. [Implementation decisions](DECISIONS.md) · [Setup](../README.md)
