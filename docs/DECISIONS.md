# Implementation decisions

All entries were recorded for the 25–26 November 2026 implementation.

| Context | Decision and consequence |
| --- | --- |
| Session and release | The user requested all nine phases in this chat. One local implementation history carries the work. A fully accepted release and hosted CI require the outstanding external gates in the progress report. |
| Local development | The supplied environment runs Windows without a Docker engine. The explicit local mode runs one API process, a query-only SQLite connection and a bounded cache. Docker Compose retains separate PostgreSQL, Redis, worker and API services for deployment. |
| Data integrity | Use a verified official universe file and a deterministic synthetic fixture. Completed live market publications, source labels, missing fields and failures are reported independently. A narrower live universe is protected against replacing an existing broader snapshot. |
| ETL | Price, fundamental, universe and publish commands share the atomic publication pipeline and raw cache. Derive and quality are dry-run calculations. This favors consistent snapshots over independently staged intermediate tables. The staleness test counts weekdays and can differ from the NSE holiday calendar. |
| Company size | Prefer the official half-year AMFI file by ISIN. For missing classifications, rank market caps inside the loaded universe, record an issue and show the size-bucket caveat. Fixture thresholds are scaled to a 40-company universe. |
| Language parser | Use the plan’s configurable `gpt-6.2-sol` with low reasoning effort and strict Responses output. The key-free grammar is a separate parser. It was tuned against the published development corpus, so its scores do not estimate performance on an unseen sample. Live provider accuracy, latency, price and the effort comparison need a configured key. |
| Educational evidence | Render from typed numeric evidence. Explanations and financial-period labels remain available offline. The optional second-model narrative is omitted. The API rejects an out-of-range direct DSL limit. |
| Ownership and identity | Generate separate secrets for each demo workspace. Browser CSRF values are generated per session and checked server-side. The fixture has no published account credentials. Successful user-facing mutations are auditable. |
| Data and user privacy | Keep third-party raw feeds, transient databases, secrets and tool binaries outside source control. Fixture screenshots and the recording contain only generated data and a disposable workspace. |
| Verification | Replay unit tests never need paid or remote services. Explicit live ETL, live-model evaluation, the mail sink, browser automation and load checks have separate entry points. Dependency pins follow their lockfiles. Hypothesis is capped below 6.150 for compatibility with the host application-control policy. An equivalent pure-Python build of the locked mypy was used on this host. |
| Presentation and release | The locally hosted, repository-backed React app is the primary deliverable. The narrated demo is 2m52s, inside the submission checklist’s six-minute ceiling. No public hosting account, repository remote, institute license or domain was supplied. |

## Direct dependencies

| Package or tool | Reason |
| --- | --- |
| FastAPI, Pydantic (via FastAPI), pydantic-settings | Typed HTTP boundaries, validation and environment-only configuration. |
| SQLAlchemy, psycopg, Alembic | Parameterized queries, PostgreSQL access and reproducible schema/grant installation. |
| argon2-cffi | Argon2id password hashing and verification. |
| redis, APScheduler, tzdata | Shared cache and limits, scheduled jobs, and portable Asia/Kolkata timezone data. |
| httpx, yfinance | Fetch official data and obtain historical market data and financial statements. |
| pandas, NumPy, openpyxl | Align time series, derive indicators, and read official AMFI Excel classifications. |
| PyYAML, RapidFuzz | Load typed catalogs and resolve company names and aliases. |
| openai | Strict JSON-schema Responses API and provider usage metadata. |
| structlog, prometheus-client | Structured logging and operating metrics. |
| Uvicorn, Gunicorn, uvicorn-worker, swagger-ui-py | Serve the app and Linux worker processes, and provide self-hosted Swagger UI 5 assets compatible with OpenAPI 3.1. |
| pytest, httpx, Hypothesis | Unit and integration assertions, ASGI clients and property-based boundary checks. |
| Ruff, mypy, types-PyYAML, pre-commit | Formatting, linting, strict typing and developer hooks. |
| React, React DOM, React Router | Build, mount and navigate the single-page app. |
| TanStack Query, TanStack Table | Manage remote-state requests and render configurable result tables. |
| Recharts, lucide-react | Render evidence charts and accessible interface controls. |
| Tailwind CSS, its Vite plugin, class-variance-authority, clsx, tailwind-merge | Style components and compose predictable variant classes. |
| Fontsource Bricolage Grotesque and DM Sans | Provide self-hosted display and body fonts. |
| Vite, its React plugin, TypeScript, Node and React type declarations | Production bundling, development tooling and strict frontend types. |
| ESLint, @eslint/js, typescript-eslint, hooks/refresh plugins, globals, Prettier | Enforce code quality across browser, tests and build configuration. |
| openapi-typescript | Generate frontend API types and detect contract drift. |
| Playwright, Lighthouse | Exercise real-browser journeys and measure mobile accessibility. |
| uv, pnpm, GNU Make | Install locked environments and provide portable project commands. |
| Caddy, PostgreSQL, Redis, Mailpit | Serve TLS and static assets, isolate database roles, share cache and capture development email. |
| k6, Gitleaks, Bandit, Semgrep, pip-audit, pnpm audit, ZAP baseline | Measure load and inspect source, dependencies, secrets and passive HTTP behavior. |

## Public testing deployment · 26 November 2026

One free Render web service builds the existing React and FastAPI applications, seeds the synthetic fixture and uses disposable SQLite storage. This gives visitors a shared HTTPS address with independent sessions. Its private Prometheus endpoint is disabled. Swagger sends a browser session's current CSRF token on same-origin write requests, so each visitor can test screening directly from the docs.

## Free Gemini parser provider · 28 November 2026

**Context.** The plan names an OpenAI model for the runtime parser, and OpenAI has no standing free API tier. The offline grammar was tuned on the same corpus it is scored against, so it is expected to miss more free-form phrasing than its 93.9% exact-screen score suggests.

**Decision.** `LLM_PROVIDER=gemini` with `GEMINI_API_KEY` selects Google Gemini through its OpenAI-compatible Chat Completions endpoint, reusing the existing `openai` SDK (no new dependency). The endpoint accepts a narrower JSON Schema subset than the strict Responses schema, so the schema is sent in the instructions with `response_format={"type": "json_object"}`. The reply is validated as `ParseResult`, repaired once on failure, and falls back to the grammar on provider errors, exactly as for OpenAI. The default provider stays `openai`, so PLAN.md behaviour is unchanged unless the variable is set.

**Consequence.** A free key makes the model path demonstrable. Test and tool configurations pin both provider keys to `None`, so no test reaches the network even when `.env` holds a key. Gemini accuracy has not been measured yet; `make eval` with the Gemini settings produces that figure. The cost-budget rates still use the OpenAI defaults and overstate free-tier spend.

## Daily movers answered by fixed rules · 28 November 2026

**Context.** Users ask for the "top performing stock of the day" and want variety rather than one figure. The catalog has no one-day metric, and adding one would change the snapshot schema and the pinned fixture fingerprint.

**Decision.** A fixed grammar in `engine/daily_movers.py` recognises daily-performance questions before the parser runs, so the language model is never involved. The one-day change and traded value are computed from the two latest universe-wide sessions in `prices_daily`, read through the application role because the read-only role is limited to the snapshot and annual financials. The other four measures come from existing snapshot metrics through `CATALOG.column()`. The universe follows the current screen and the screen itself is left unchanged. Questions containing advice words or a single stock symbol keep their existing intents, and the reply avoids recommendation language.

**Consequence.** No schema, fixture, API contract or dependency changed. The answer is text in the chat thread; the structured report is also streamed as a `daily_movers` event for future UI use.

## Movers fixed to the NIFTY 50 with data-quality exclusions · 28 November 2026

**Context.** The project owner asked to focus on the NIFTY 50, keep the answers robust and keep the app deployable at no cost. On real data the weekly comparison reported Tech Mahindra at −50.5% because the price feed had not adjusted a bonus issue.

**Decision.** Daily and weekly movers always use the NIFTY 50. A stock is left out of every movers list, and named in the answer, when the latest published run flagged it `large_adjusted_move` or when it moved more than 40% in one session inside the compared window; the threshold matches the ETL check. Weekly measures require a price on every session of both weeks and on the close each week starts from. Weeks are calendar weeks of observed sessions, so holiday weeks compare fewer sessions and up days are reported out of the sessions held.

**Consequence.** A genuine move above 40% is also excluded until the next run clears it, which errs towards omission over a false ranking. The feature needs no dependency, model call, schema change or background service, so it runs unchanged on the free single-process SQLite deployment.

## Free real-data deployment through a nightly release asset · 28 November 2026

**Context.** The project owner chose real NIFTY 50 data for the free public deployment. Loading live data when the free Render service starts took 214 seconds on every wake-up, the price provider may refuse cloud addresses, and the free plan has no scheduler or persistent disk.

**Decision.** A scheduled GitHub Actions workflow runs the existing live publish for the NIFTY 50, packages the SQLite database into one file with `VACUUM INTO`, verifies it (published live run, at least 45 NIFTY 50 stocks, at least 15 price sessions, SQLite integrity) and uploads it to a fixed `nifty50-data` release. The Render start command runs `screener.data.release install`, which looks the asset up through the GitHub API, using `DATA_SNAPSHOT_TOKEN` only for private repositories, verifies it again and exports `DATA_SOURCE` to match. Any failure loads the synthetic fixture so the service still starts. Both settings come from `screener/config.py`. `httpx` is already a runtime dependency, so nothing was added.

**Consequence.** Startup takes seconds and the site shows the latest completed session after each nightly run, or on its next wake without the optional deploy hook. Live data disables the demo workspace, so visitors register, and accounts reset with the free service's temporary storage. Alert email delivery still needs the Compose deployment. The workflow's live download from GitHub's runners is untested until the first run.

## Platform-stable fixture fingerprint · 28 November 2026

**Context.** The pinned day-one fingerprint hashed every float at full precision. On GitHub's Linux runners `avg_traded_value_20d` for two fixture companies differed from Windows in the 16th significant digit, one unit of rounding from a different summation order, with identical numpy and pandas versions. The test therefore failed on every hosted run although the data was correct. AGENTS.md requires asking before changing a test; the project owner approved this change on 28 November 2026.

**Decision.** `tests/fixtures/build.py` rounds floats to 10 significant digits before hashing, and `snapshot.sha256` records the new value, `f942ee6a…`, which Windows and Linux both produce. Dependabot opens one grouped minor and patch pull request per ecosystem each month and skips major versions. The scheduled live evaluation emits a notice when `OPENAI_API_KEY` is absent instead of failing, and still enforces its thresholds when the key is present.

**Consequence.** The fingerprint still detects any change to the fixture or its derived metrics above one part in ten billion, but no longer depends on the platform. Major dependency upgrades are made deliberately. The live accuracy gate remains unmeasured until a provider key is configured.

## Deterministic checks after every parse · 29 November 2026

**Context.** The percentile-only `rank` condition led Gemini to read "top 10 by ROE" as the top 10 percent, and the model did not always report topics listed in `catalog/unsupported.yaml`, so a question about ESG ran an unfiltered screen.

**Decision.** `screener.nlp.fallback.guard` runs on every parse result before validation, for the grammar and the model alike. A "top or bottom N by <metric>" request without a percent sign becomes a sort on that metric with a limit of N, replacing a percentile rank on the same metric. Unavailable-data phrases found in the message are always added to `unsupported`, and a new screen with no remaining condition is dropped so the chat explains the gap. A grammar refusal for manipulation keywords is never turned into a screen.

**Consequence.** Ranking by count and unavailable-data reporting no longer depend on the model's interpretation. The rule reads only typed results and catalog phrases, so it adds no path to SQL.

## NIFTY 500 in the nightly release with a NIFTY 50 fallback · 29 November 2026

**Context.** The project owner asked to extend real data from the NIFTY 50 to the NIFTY 500. Earlier full-universe runs on the development host stopped at the five-failure breaker on certificate errors from that host's network; the hosted NIFTY 50 run had no such errors.

**Decision.** The nightly job loads the NIFTY 500 with the existing 90% core-coverage gate and packages it with a 450-stock minimum. If that load fails, it rebuilds and publishes the NIFTY 50 with a 45-stock minimum. The breaker pauses 120 seconds after five consecutive failures and stops after three unsuccessful pauses. The release tag and asset names stay `nifty50-data` and `nifty50.sqlite3` so deployed services keep finding them. Market-mover answers remain scoped to the NIFTY 50 as decided earlier; screens use the NIFTY 500.

**Consequence.** The free site serves about ten times as many stocks after a successful run and never regresses to stale data when the larger load fails. A night with a long provider outage still publishes nothing and keeps the previous file.

## Derive missing EPS from net income and update cross-spawn · 5 December 2026

**Context.** Starting 1–2 December 2026, both scheduled GitHub Actions workflows began failing: `Verify screener` failed `pnpm audit --audit-level high` on `cross-spawn@7.0.6` (a transitive dependency of `eslint`), and `Nightly NIFTY 500 data` failed `--min-core-coverage 90` on both the NIFTY 500 and NIFTY 50 fallback because Yahoo Finance stopped returning `DilutedEPS` and `BasicEPS` for `.NS` stocks in `fundamentals-timeseries`, driving `pe_ttm`, `eps_ttm`, `eps_growth_yoy`, `payout_ratio`, `earnings_yield` and `pe_rel_sector` to 0.0%. On 1 December the NIFTY 500 publish also raised `KeyError` in `snapshot.publish` when a constituent with no price bars (`BAGMANE.NS`) passed an empty `DataFrame`.

**Decision.** Update `cross-spawn` to `7.1.2` in `frontend/pnpm-lock.yaml` within `eslint`'s existing range, adding no new dependency. Add `Basic EPS` and `BasicEPS` after `Diluted EPS` in `catalog/yf_fields.yaml`, derive missing `eps_diluted` in `screener.data.providers.live` from `net_income / shares` (preferring current `sharesOutstanding` so EPS matches split/bonus-adjusted prices and dividends, otherwise period or nearest `Ordinary Shares Number`), and skip `m.prices` inserts when `s.bars.empty` in `snapshot.publish`.

**Consequence.** Yahoo-reported `Diluted EPS` still wins when present, non-INR statements stay excluded, and the fixture snapshot fingerprint is unchanged. Testing all 50 NIFTY 50 symbols against live Yahoo data reproduced the prior 94% `eps_ttm` / 90% `pe_ttm` coverage.
