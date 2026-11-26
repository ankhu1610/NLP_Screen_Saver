# AGENTS.md — NL Stock Screener
## What this repo is
A natural-language stock screener for NSE (NIFTY 500): FastAPI + PostgreSQL
backend, React SPA,
evening ETL, LLM query parser. The full specification is docs/PLAN.md. If
this file and PLAN.md
disagree, PLAN.md wins; record the conflict in docs/DECISIONS.md.
## Commands
- make up / make down    start or stop the stack (docker compose)
- make seed              load the fixture dataset
- make check             lint, types, unit and integration tests; must pass
before every commit
- make gate-Pn           acceptance gate for phase n
- make eval              live LLM eval (needs OPENAI_API_KEY)
- make e2e               Playwright journeys
## Non-negotiable rules
1. The app's runtime LLM never produces SQL or executable code. Its output is
parsed into
Pydantic models and validated before anything else happens.
2. The only path from a metric id to a database column is CATALOG.column().
No f-strings or
string concatenation in SQL, anywhere.
3. Every query for user-owned rows goes through owned(Model, user).


4. No test calls the network or a real LLM. Use fixtures and FakeLLMClient
cassettes.
5. Never weaken, skip or delete a test to make a gate pass. If a test is
wrong, explain why in
docs/DECISIONS.md and ask before changing it.
6. No new dependency without a one-line reason in docs/DECISIONS.md.
7. No secrets in code, tests, logs or commits. Config comes only from env via
screener/config.py.
8. UI copy and templates never use: buy, sell, hold, target, recommend, best
stock.
9. Money is stored as absolute INR, percentages as percent numbers; follow
catalog units.
## Working protocol
- One phase per session, on branch phase/Pn-<name>. Never start work
belonging to a later phase.
- Before coding: restate the phase goal, list the files you will create or
change, list open questions.
- Keep docs/PROGRESS.md (a dated entry per work block) and docs/DECISIONS.md
(context, decision,
consequence) current, so a fresh session can resume from the repo alone.
- Finish by running make check and make gate-Pn, then write
docs/progress/Pn.md with:
- the raw command output, not a summary of it;
- "Blocked or skipped": every requirement not done, every test skipped,
every tool or data source
that failed. Write "none" only if that is true;
- every deviation from PLAN.md and its reason.
- If a tool, service or data source is unavailable, stop and report it. Never
mock around a real
failure in non-test code.
## Code style
- Python 3.12+, type hints everywhere, mypy strict on screener/dsl and
screener/engine, ruff format.
- Pydantic v2 models with extra="forbid" for anything that crosses a
boundary.
- Small, pure functions where possible; side effects stay in api/,
data/providers/ and alerts/notifier.
- TypeScript strict; API types only from the generated file; no `any`.
- One test file per module; test names state the behaviour
(test_low_debt_excludes_lenders).


## Definition of done
make check and make gate-Pn green; new behaviour tested; docs/progress/Pn.md
written;
PROGRESS.md and DECISIONS.md updated.
