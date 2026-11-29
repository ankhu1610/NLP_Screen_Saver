# NL Stock Screener

Ask a question about Indian equities, see the filters it produced, and inspect the numbers behind each match. A screen can be refined in chat, edited directly, saved, or used to notify you when its membership changes.

![A six-company screen with its filters and results](docs/demo/screen-results.png)

## How it works

You type a question. The app turns it into filters, checks each filter against a fixed catalog of 53 metrics, runs the screen on stored market data and shows every matching company with the numbers behind the match. No language model writes database queries: a built-in grammar, or an optional model, only produces a structured screen, and that screen is validated before anything runs.

| Project 6 requirement | What to try | Where it lives |
| --- | --- | --- |
| 1. Natural-language interface | Type *Find profitable companies with low debt and increasing revenue* in the chat panel | `backend/screener/nlp`, `frontend/src/routes/Screener.tsx` |
| 2. Structured, validated conditions | The filter chips above the results; an unknown metric is rejected with an error | `backend/screener/dsl` |
| 3. Fundamental, technical and market data | 53 metrics across profitability, balance sheet, growth, valuation, dividends, returns and technical indicators | `catalog/metrics.yaml`, `backend/screener/data` |
| 4. The example query | Six matches on the sample data, each with assumption chips for profitable, low debt and increasing revenue | `catalog/concepts.yaml` |
| 5. Why each stock matches | Open any row, or ask *Why isn't FX07 in the list?* | `backend/screener/engine/explain.py` |
| 6. Save screens and create alerts | **Save**, then **Alert**; a change in the data creates a notification and an email | `backend/screener/alerts` |
| 7. Conversational discovery | Follow up with *Only Information Technology*, undo it, or ask *top gainers today* and *compare this week's top 5 with last week's* | `backend/screener/chat`, `backend/screener/engine/daily_movers.py` |

The app has two datasets. The default is 40 synthetic companies (FX01 to FX40) frozen on 20 November 2026, so every demo gives the same answers; those names and dates are not real. With `DATA_SOURCE=live` it loads real NSE end-of-day prices and fundamentals, described under [Data and verification](#data-and-verification).

## Run the demo

From the project directory, run these three commands with Python 3, GNU Make, Docker Engine and Docker Compose v2.24.4 or later. The first command builds the stack and creates local credentials. The fixture and the language fallback run without a market-data account or model key.

```sh
make up
make seed
make demo
```

Open [the screener](http://localhost:8080/screener). A private demo workspace is created in your browser. Try **Find profitable companies with low debt and increasing revenue**. The 20 November fixture produces six matches. Ask **Why isn't FX07 in the list?** to see its debt-to-equity ratio of 0.52 against the 0.50 threshold.

Save the screen and choose an entry/exit alert. Run `make demo-alert` to publish fixture day two. FX07 enters the screen. An alert using email also appears in [the local Mailpit inbox](http://localhost:8025). Use `make down` to stop the stack. The database is kept in a named volume.

### Run directly on Windows, macOS or Linux

For a single-process demo, install Python 3.12–3.14, uv, Node 24 and pnpm 11.25.0. These commands install the locked dependencies, build the frontend, create a local SQLite database, seed day one on first launch and serve the app on port 8080.

```sh
python tools/project.py bootstrap
python tools/project.py local
```

In a second terminal, `python tools/project.py local-demo-alert` publishes day two against the same database. The daily scheduler and captured email are part of the Compose setup. Most Make targets have the same name in `python tools/project.py <command>`, including on Windows without Make.

## Deploy for free with real NIFTY 500 data

Two free services work together. A GitHub Actions job, [Nightly NIFTY 500 data](.github/workflows/nightly-data.yml), loads real end-of-day data for the NIFTY 500 at 19:00 IST on weekdays, checks the result and publishes it as one SQLite file on the repository's `nifty50-data` release (the name is kept because the deployed service looks it up). If the NIFTY 500 run fails its checks, the job publishes the NIFTY 50 instead, and a run where both fail publishes nothing, so the site keeps the previous night's data. The Render web service in [render.yaml](render.yaml) downloads that file when it starts and checks it again. If the file is missing or fails a check, the site starts with the synthetic sample data instead and shows the fixture badge, so it never fails to start.

1. Push this repository to GitHub. Under **Actions**, open **Nightly NIFTY 500 data** and choose **Run workflow** once so the first data file exists; it takes about half an hour. **Releases** then lists `nifty50-data` with `nifty50.sqlite3`.
2. For a private repository, create a [fine-grained personal access token](https://github.com/settings/personal-access-tokens/new) for this repository only, with **Contents: Read-only**. A public repository needs no token.
3. In the [Render Dashboard](https://dashboard.render.com) choose **New → Blueprint** and connect the repository. Enter `DATA_SNAPSHOT_REPO` as `owner/name`, and `DATA_SNAPSHOT_TOKEN` for a private repository, then click **Deploy Blueprint**. [Render Blueprint setup](https://render.com/docs/infrastructure-as-code#setup)
4. Optional, for free-form questions: create a free key at [Google AI Studio](https://aistudio.google.com/apikey) and enter it as `GEMINI_API_KEY` in the Render service's **Environment**. The Blueprint already selects Gemini; without a key the offline grammar answers every question.
5. Optional, for same-evening updates: copy the **Deploy Hook** URL from the Render service's settings and save it as the repository secret `RENDER_DEPLOY_HOOK`. The nightly job then restarts the site after publishing.

Visitors create an account on the sign-in page; the instant demo workspace exists only with sample data. To try the API, sign in on the site and open **`/api/docs`** in the same browser. On the free plan the service sleeps after 15 idle minutes and takes about a minute to wake, downloading the latest data each time it starts. Accounts and saved screens reset when it restarts because its storage is temporary. Scheduled alert delivery by email needs the [production Compose deployment](docs/architecture.md#production-configuration). [Render free service limits](https://render.com/docs/free#free-web-services)

## Use a free language model (Google Gemini)

The app runs without any model key. To let a model handle free-form phrasing, create a free key at [Google AI Studio](https://aistudio.google.com/apikey) and add these lines to `.env`, then restart the app:

```sh
LLM_PROVIDER=gemini
GEMINI_API_KEY=your-key
LLM_MODEL_PARSER=gemini-3.5-flash-lite
```

Use a model listed in AI Studio; on the free tier the larger Flash models often return 503 (overloaded), while the Flash-Lite models respond. Every reply is validated against the screen schema before it runs; if Gemini is unavailable or over its free quota, the offline grammar answers instead. `GET /api/v1/config` reports `"parser": "model"` once the key is picked up.

## Work with the screener

- **Screen and refine.** Ask for metric comparisons, sector and index filters, intervals, percentiles or named concepts. The results show assumptions, warnings, coverage and a count after each filter. Adjust a chip, change the sort or undo a refinement.
- **Inspect a company.** Open its row for evidence, annual revenue and price charts. Why-not explanations show failed conditions, missing data, or position outside a requested top N.
- **Market movers.** Ask *top gainers today* or *compare this week's top 5 with last week's*. Answers always cover the NIFTY 50 and rank several measures: the day's or week's return, traded value, volume against normal, distance from the 52-week high, 1-month return and trend. A stock whose price moved more than 40% in one session, which usually means a split or bonus the price feed has not adjusted, is named and left out.
- **Save and monitor.** Create an account for a reusable workspace. Save a named definition, create entry/exit, stock-condition or weekly-digest alerts, and view their event history in Alerts.
- **Use the API.** Account settings can issue personal tokens with read or read/write scope. The OpenAPI contract is available from [the running API](http://localhost:8080/api/docs) and [the repository](docs/openapi.json).

With a read token in `SCREENER_TOKEN`, this shell example runs a screen for the NIFTY 50.

```sh
curl http://localhost:8080/api/v1/screens/run \
  -H "Authorization: Bearer $SCREENER_TOKEN" -H 'Content-Type: application/json' \
  -d '{"screen":{"universe":{"market":"IN","index":"NIFTY50"},"clauses":[{"id":"c1.1","group":"c1","label":"ROE above 15%","any_of":[{"kind":"compare","metric":"roe","op":"gt","value":15}]}]}}'
```

## Data and verification

The default 40-company fixture is synthetic and repeatable. For market data, set `DATA_SOURCE=live` in `.env` before starting a separate stack and run `make etl-live`. The NIFTY 50 coverage gate uses its own database. Results show the market session and financial-period dates. The parser uses the local grammar unless an OpenAI key is configured.

`make check` runs backend and frontend lint, types, tests, the production build and an API-contract drift check. `make e2e` runs browser journeys. `make eval-offline` evaluates 200 labeled cases. The live evaluation requires a separately configured provider key. [Verification results](docs/PROGRESS.md) · [Evaluation and failure cases](docs/evaluation.md)

[Watch the narrated demo](docs/demo/walkthrough.mp4) · [Screenshots and walkthrough](docs/demo/README.md) · [Architecture and operations](docs/architecture.md) · [Screen DSL](docs/dsl-spec.md) · [Data](docs/data.md) · [Security](docs/security.md) · [Build plan](docs/PLAN.md)
