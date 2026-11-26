# Implementation and verification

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
