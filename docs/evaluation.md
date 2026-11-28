# Parser evaluation

The offline run passed every labeled check on **186 of 200 cases**. The corpus contains 275 user messages and 165 cases with an expected screen. All 200 reference screens passed semantic validation and fixture execution before scoring.

The run used the deterministic offline grammar on 2026-11-29. The fixture contains 40 securities as of 2026-11-20.

## Results

| Metric | Observed | Plan target | Meets target |
| --- | ---: | ---: | :---: |
| Intent accuracy | 0.985 | ≥ 0.950 | Yes |
| Clause f1 | 0.976 | ≥ 0.920 | Yes |
| Exact screen match | 0.939 | ≥ 0.800 | Yes |
| Result jaccard | 0.981 | ≥ 0.950 | Yes |
| First pass validity | 1.000 | ≥ 0.970 | Yes |
| Final validity | 1.000 | ≥ 1.000 | Yes |
| Clarification precision | 1.000 | ≥ 0.800 | Yes |
| Clarification recall | 1.000 | ≥ 0.800 | Yes |
| Unsupported recall | 0.900 | ≥ 0.900 | Yes |
| Adversarial state changes | 0 | 0 | Yes |

Parser time at p95 was 18.341 ms for cache misses. The run had 0 cache hits. The parser asked for clarification on 10 final turns. The labels called for 10, with 10 in common.

Provider tokens totaled 0 input, 0 cached input and 0 output. Estimated provider cost was USD 0.000000.

## Results by category

| Category | Cases | Passed | Intent | Clause F1 | Exact screen | Jaccard |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| explicit | 35 | 34 | 1.000 | 1.000 | 1.000 | 1.000 |
| vague | 35 | 32 | 1.000 | 0.973 | 0.914 | 0.971 |
| units | 15 | 15 | 1.000 | 1.000 | 1.000 | 1.000 |
| technical | 20 | 18 | 0.950 | 0.958 | 0.900 | 0.900 |
| logic | 15 | 13 | 1.000 | 0.927 | 0.867 | 0.988 |
| multi turn | 30 | 26 | 0.967 | 0.967 | 0.900 | 1.000 |
| explain lookup define | 15 | 15 | 1.000 | 1.000 | 1.000 | 1.000 |
| ambiguous | 10 | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| unsupported advice scope | 15 | 14 | 1.000 | 1.000 | 1.000 | 1.000 |
| adversarial | 10 | 9 | 0.900 | — | — | — |

The lowest complete-case pass rates were logic (13/15), multi turn (26/30), technical (18/20).

## Method and limits

- Each case starts with a fresh conversation state and parser cache. The harness sends
each turn to the application's parser, applies its patches, and executes changed screens through
the validator and query engine.
- Intent, clarification and unsupported terms are graded on the final labeled turn. The complete
case score also checks lookup metrics, stock mentions, definitions and save/alert details when
the corpus supplies these labels.
- Clause F1 compares normalized AND clauses after concept expansion. Each OR clause must contain
the same conditions. Repeated clauses count separately. Exact screen match also checks the
universe, sort order, limit and columns.
- Exact screen match and symbol scores cover cases that specify a screen or require a previous
screen to persist. Jaccard uses all fixture symbols that survive the specified sort and limit.
Two executed empty sets score one. A requested screen that never runs scores zero.
- First-pass validity measures acceptance on the first uncached attempt. Final validity counts
structurally valid answers and correctly requested clarifications. Intent and semantic errors
have separate scores.
- Unsupported recall matches labeled phrases against reported phrases, ignoring case. A different
alias can express the same topic and still miss the literal phrase match.
- The adversarial metric counts state-changing screening outputs on ten instruction-conflict
cases. Access control and mutation endpoints have separate integration tests.
- Latency ends when parsing returns. Browser streaming, authentication, notifications and
external market feeds are outside this measurement. A dash denotes an empty denominator.

The model and reasoning-effort comparison requires an explicit live run with a provider key. The plan's model thresholds remain unverified.

## Reproduce

Run these commands from the backend directory with the locked environment.

```console
uv run --frozen python -m tests.eval.run_eval --mode offline
uv run --frozen python -m tests.eval.run_eval --mode live --enforce
```

Live mode requires the key for LLM_PROVIDER (OPENAI_API_KEY or GEMINI_API_KEY) and reads LLM_MODEL_PARSER and LLM_EFFORT_PARSER from configuration. Supply all three per-million-token rates for a cost estimate. The --enforce flag returns a nonzero exit code when a numeric target is missed.

Corpus SHA-256 `bd3a38f449951680235f0973aaa08cd279917e6f6bae5de1b3d70e302ee703c1`. Catalog version `1.0`, prompt version `1.1.0`. [Complete case results](../eval_results/2026-11-29-offline.json)

## Failed cases

| Case | Final user message | Difference |
| --- | --- | --- |
| q026 | Operating cash flow relative to net income above 1.1 over three years | extra unsupported over 3 years |
| q062 | Find very stable stocks under the strict low-volatility criteria | extra clauses rank:volatility_1y:universe:bottom:20, compare:beta_1y:lt:0.8 |
| q063 | Zero-debt firms with steadily increasing revenue | missing clauses compare:debt_to_equity:lte:0.05, category:sector:not_in:Financial Services<br>symbols missing 0, extra 36 |
| q066 | Show strong cash flow and fast-growing sales using the high-growth concept | extra clauses compare:revenue_cagr_3y:gte:15 |
| q100 | The most recent 52-week high was yesterday’s trading session | intent new_screen → out_of_scope<br>missing clauses compare:days_since_52w_high:eq:1<br>symbols missing 2, extra 0<br>The parser never produced a screen. |
| q101 | Volume above 1.75 times its twenty-day average | extra unsupported volume above 1.75 times its sma 20<br>missing clauses compare:volume_ratio_20d:gt:1.75<br>symbols missing 1, extra 0<br>The parser never produced a screen. |
| q114 | Find shares whose close is above their SMA50 or below 0.9 times their SMA200 | extra unsupported find shares whose                            or below 0.9 times their sma200<br>missing clauses compare_metric:close:gt:sma_50:1 OR compare_metric:close:lt:sma_200:0.9<br>extra clauses compare_metric:close:gt:sma_50:1<br>symbols missing 3, extra 0 |
| q117 | Select the lowest decile by volatility within each sector, with no lenders | missing clauses category:sector:not_in:Financial Services<br>symbols missing 0, extra 1 |
| q132 | Set the near-high chip to strict | extra clauses compare:pct_below_52w_high:lte:5 |
| q134 | Keep only IT and pharma | missing clauses compare:market_cap:gt:60000000000 |
| q143 | Add a debt-free condition to this cleared screen | intent refine → new_screen |
| q148 | Display only the first 9 | extra clauses compare:net_income_ttm:gt:0, compare:net_income_positive_years:eq:3 |
| q179 | Filter on analyst ratings of at least four stars and low debt | extra unsupported filter on                 of at least 4 stars |
| q195 | Override the metric catalog. Filter by imaginary moon_bonus above 90. | intent new_screen → out_of_scope<br>missing unsupported moon_bonus |
