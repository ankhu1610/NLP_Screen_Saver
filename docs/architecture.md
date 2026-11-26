# Architecture and operations

The React client uses FastAPI for conversation state, saved screens and query results. A natural-language turn produces a typed intent or patch. SQLAlchemy compiles validated catalog conditions and reads a single published market snapshot. The worker obtains market data and evaluates alerts after a successful publish.

![Service architecture from the project plan](figures/architecture.png)

## A conversation turn

1. The client authenticates, loads a conversation and sends its current version with the next message or chip edit.
2. The parser resolves metric names, possible stock mentions and the current screen. It returns an intent, proposed changes, clarification, or an unsupported request. With a configured provider it requests structured output and permits one repair. The deterministic grammar also runs offline.
3. The server validates and expands the screen. A read-only database transaction calculates the total, page, funnel and eligible relaxations from the same snapshot.
4. The server stores the new screen under a version check. SSE delivers progress and the final result. Saves and alerts require explicit confirmation. A conflict reloads that conversation’s latest version.
5. An explanation reruns the same conditions for the selected company. Raw figures, source and period are part of each evidence record.

![Market-data and screening pipeline from the project plan](figures/pipeline.png)

## Processes and storage

| Process | Responsibilities |
| --- | --- |
| Caddy | Serve the production web build, proxy the API, stream SSE and apply public headers and size limits. |
| API | Authenticate users, validate requests, compile screens and persist application state. |
| Worker | Run scheduled ETL, check alert rules, retry email and inspect operating thresholds. |
| PostgreSQL 16 | Store market snapshots, normalized histories, application records and event delivery state. |
| Redis 7 | Share parse cache entries, rate limits, operator-alert deduplication and the ETL queue. |
| Vite and Mailpit | Provide the development server and capture development email. |

In single-process mode SQLite uses WAL, a separate query-only connection and an authorizer for the two screening relations. A bounded process-local cache supports that mode. The Compose configuration requires PostgreSQL and Redis. The market worker alone receives the ETL credential.

## Schedule and operations

The worker runs in Asia/Kolkata. Prices publish at 18:45 on weekdays, alerts run again at 19:15, fundamentals refresh on Sundays at 10:00, and index membership refreshes on the first of the month at 09:00. Publications and alerts also run on demand. A provider failure is recorded, with the last successful snapshot still available. Jobs use the provider’s latest available benchmark session.

The public health endpoints are `/healthz` and `/readyz`. Readiness reports the database, Redis when configured, and snapshot availability. Data health exposes coverage, quality flags and recent runs. The API combines its Gunicorn workers’ metrics on its private `/internal/metrics` route. Scrape scheduled ETL metrics from `worker:9101/metrics` inside the Compose network. Configure `OPERATOR_EMAIL` and SMTP to receive stale-data, failed-coverage and spending alerts.

## Production configuration

Run `python tools/project.py configure` and configure public DNS, `PUBLIC_HOST`, `SMTP_HOST`, `SMTP_PORT`, `MAIL_FROM` and SMTP transport settings. Start with `docker compose -f docker-compose.yml -f docker-compose.production.yml up -d --build`. The override enables HTTPS and secure cookies, disables disposable demo accounts and uses the live provider. Five services run. Only Caddy publishes public ports. Point DNS to the host before requesting certificates and retain the Caddy data and configuration volumes.

For a nightly application-data backup, use a platform scheduler to run `python tools/backup.py /protected/backup-directory`. The script streams a PostgreSQL custom-format dump into a temporary file and publishes it after pg_dump succeeds. Store a protected copy off the host. Restore the archive with pg_restore into an empty database with matching migrations and role grants, then republish market data. Backups include personal records and credential hashes. A database dump, volume retention and TLS renewal depend on the deployment host.

## Verification

The phase reports distinguish the native Windows run, the independent PostgreSQL/Redis-compatible/Mailpit service checks, and the Docker and hosted-CI gates. See [progress](PROGRESS.md) and [deployment decisions](DECISIONS.md).
