# Screen DSL 1.0

A screen selects a market and index, combines clauses, sorts results, chooses columns and limits the result set. The API accepts a strict Pydantic schema. Omitted fields use the NIFTY 500, descending market cap, a limit of 50 and the default result columns.

```json
{
  "dsl_version": "1.0",
  "universe": {"market": "IN", "index": "NIFTY500"},
  "clauses": [
    {"id": "c1.1", "group": "c1", "label": "Low debt",
     "any_of": [{"kind": "concept", "concept": "low_debt", "level": "default"}]},
    {"id": "c2.1", "group": "c2", "label": "ROE above 15%",
     "any_of": [{"kind": "compare", "metric": "roe", "op": "gt", "value": 15}]}
  ],
  "sort": [{"metric": "market_cap", "direction": "desc"}],
  "limit": 50,
  "columns": ["debt_to_equity", "roe", "market_cap"]
}
```

## Conditions

Clauses are joined with AND. Alternatives in a clause’s `any_of` are joined with OR. A concept occupies its own clause and expands into grouped primitive conditions. A user can change a concept’s level across its whole group. A missing value cannot satisfy a numeric condition.

| Kind | Fields and interpretation |
| --- | --- |
| `compare` | A catalog metric, operator and number. `gt`, `gte`, `lt` and `lte` work on continuous metrics. Equality and inequality apply to discrete metrics. |
| `between` | An inclusive lower and upper bound. The validator normalizes reversed bounds and emits a warning. |
| `compare_metric` | Compare two unit-compatible metrics. An optional factor multiplies the right metric. |
| `rank` | Select the top or bottom percentage, between 1 and 50, of the eligible universe or sector. Ranking runs before the other filter clauses and excludes missing values. |
| `category` | Include or exclude values of sector, industry, market-cap bucket or index membership. Values are validated against the field’s allowed choices. |
| `concept` | Choose `lenient`, `default` or `strict` for a named concept. The catalog defines its numeric thresholds and sector caveats. |

Money is absolute INR. Explicit crore, lakh and other supported magnitude suffixes are normalized once. A percentage is expressed in percentage points, so `15` means 15%. Ratios remain ratios. Crossing and streak windows use sessions or fiscal periods as specified by the metric.

A screen supports 12 expanded clauses, 24 total conditions, four alternatives per clause, 30 category values, three sort keys, ten result columns and a limit of 1–200. Stable symbol ordering breaks ties. Invalid fields, incompatible units and impossible bounds return structured errors. A request beyond the hard limit returns validation feedback.

## Refinement and evidence

Patch operations add or replace a group, remove a group or its lender caveat, change a concept level, set the index, sort or limit, add columns, or reset the screen. Conversation versions prevent concurrent edits from overwriting one another. Undo restores the preceding validated state. Normalized screen hashes support deterministic comparisons and caching.

`POST /api/v1/screens/run` returns the normalized screen, rows, total, coverage and diagnostics. Zero-result relaxations include a proposed patch and its recounted total. `POST /api/v1/screens/explain` accepts a screen and symbol and returns the same condition outcomes with values, dates and sources. [Metric definitions](../catalog/metrics.yaml) · [Concept thresholds](../catalog/concepts.yaml) · [Complete wire schema](openapi.json)
