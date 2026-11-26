# NL Stock Screener

Ask a question about Indian equities, see the filters it produced, and inspect the numbers behind each match. A screen can be refined in chat, edited directly, saved, or used to notify you when its membership changes.

![A six-company screen with its filters and results](docs/demo/screen-results.png)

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

## Give testers a public URL

The included [Render Blueprint](render.yaml) deploys the web app, Swagger UI and API together on one free HTTPS service. It seeds 40 synthetic companies on startup and uses the offline parser. A visitor can test the API without creating an account or entering an OpenAI key.

1. Push this branch to a GitHub repository that you can connect to Render. A private repository works. If this checkout has no remote, create an empty repository on GitHub, then run `git remote add origin https://github.com/YOUR-USERNAME/YOUR-REPO.git` and `git push -u origin HEAD` from the project directory. Keep the generated local `.env` out of Git.
2. In the Render Dashboard choose **New → Blueprint**, connect the repository, and select the branch containing `render.yaml`. Review the single **Free** web service and click **Deploy Blueprint**. [Render setup instructions](https://render.com/docs/infrastructure-as-code#setup)
3. Once the service is **Live**, open its assigned HTTPS address. Share **`/screener`** for the app, **`/api/docs`** for interactive testing, or **`/api/v1/openapi.json`** to import the contract into an API client.

In Swagger, expand **GET /api/v1/metrics**, choose **Try it out → Execute**, and the metric catalog appears. For a screen, execute **POST /api/v1/auth/demo** once, then **POST /api/v1/screens/run** with the prefilled example. The response contains five companies. Each browser gets its own session. For scripts, use a personal read token from **Account** or pass the demo session cookie and returned CSRF token together.

The free service sleeps after 15 idle minutes. Its first request can take about a minute, and a spin-down, restart or redeploy resets locally stored accounts, tokens and saved screens. The demo rebuilds its sample data at startup. The scheduled market-data worker and SMTP delivery use the [production Compose deployment](docs/architecture.md#production-configuration). [Render free service limits](https://render.com/docs/free#free-web-services)

## Work with the screener

- **Screen and refine.** Ask for metric comparisons, sector and index filters, intervals, percentiles or named concepts. The results show assumptions, warnings, coverage and a count after each filter. Adjust a chip, change the sort or undo a refinement.
- **Inspect a company.** Open its row for evidence, annual revenue and price charts. Why-not explanations show failed conditions, missing data, or position outside a requested top N.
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
