from typing import Any

from pydantic import Field

from screener.catalog import CATALOG
from screener.dsl.models import (
    Between,
    Category,
    Compare,
    CompareMetric,
    Rank,
    Screen,
    Strict,
)
from screener.dsl.validator import signature
from screener.engine.compiler import Compiled

WORDS = {
    "gt": "above",
    "gte": "at least",
    "lt": "under",
    "lte": "at most",
    "eq": "equal to",
    "neq": "different from",
}


class Evidence(Strict):
    metric: str | None
    label: str
    actual: float | str | list[str] | None
    op: str
    threshold: float | str | list[str] | list[float] | None
    passed: bool | None
    margin_pct: float | None
    as_of: str | None
    source: str
    text: str


class GroupEvidence(Strict):
    group: str
    label: str
    origin: str
    passed: bool | None
    conditions: list[Evidence]
    series: list[tuple[str, float | None]] = Field(default_factory=list)


class Explanation(Strict):
    symbol: str
    name: str
    matched: bool
    groups: list[GroupEvidence]
    summary: str
    provenance: str


def indian(value: float) -> str:
    digits = str(round(abs(value)))
    tail = digits[-3:]
    rest = digits[:-3]
    while rest:
        tail = rest[-2:] + "," + tail
        rest = rest[:-2]
    return ("−" if value < 0 else "") + tail


def display(value: float | None, metric: str) -> str:
    if value is None:
        return "no data"
    info = CATALOG.metrics[metric]
    if info.unit == "inr":
        return "₹" + indian(value / 1e7) + " Cr" if abs(value) >= 1e7 else f"₹{value:,.2f}"
    return f"{value:.{info.decimals}f}" + ("%" if info.unit == "pct" else "")


def explanation(
    screen: Screen, compiled: Compiled, row: dict[str, Any], years: list[dict[str, Any]]
) -> Explanation:
    groups = []
    for group, indices in compiled.groups.items():
        first = screen.clauses[indices[0]]
        flags = [row[f"clause_{i}"] for i in indices]
        group_pass = False if False in flags else None if None in flags else True
        details = []
        series: list[tuple[str, float | None]] = []
        for i in indices:
            cl = screen.clauses[i]
            for j, c in enumerate(cl.any_of):
                passed = row[f"condition_{i}_{j}"]
                margin = None
                threshold: Any = None
                actual: Any = None
                metric = None
                op = ""
                if isinstance(c, Category):
                    actual = row[c.field]
                    threshold = c.values
                    label = (
                        cl.label
                        if cl.origin.startswith("caveat:")
                        else c.field.replace("_", " ").title()
                    )
                    op = c.op
                    text = (
                        label
                        + " · "
                        + (", ".join(actual) if isinstance(actual, list) else str(actual))
                    )
                elif isinstance(c, (Rank, Between, CompareMetric, Compare)):
                    metric = c.left if isinstance(c, CompareMetric) else c.metric
                    actual = row[metric]
                    label = CATALOG.metrics[metric].label
                    if isinstance(c, Rank):
                        op = c.side
                        threshold = c.pct
                        pct = row[compiled.ranks[signature(c)]]
                        text = (
                            f"{label} {display(actual, metric)}, {c.side} {pct:.1f}% of {c.within} (limit {c.pct:g}%)"
                            if pct is not None
                            else label + " · no data"
                        )
                    elif isinstance(c, Between):
                        op = "between"
                        threshold = [c.low, c.high]
                        text = f"{label} {display(actual, metric)}, range {display(c.low, metric)}–{display(c.high, metric)}"
                    else:
                        op = c.op
                        threshold = (
                            c.value
                            if isinstance(c, Compare)
                            else (row[c.right] * c.factor if row[c.right] is not None else None)
                        )
                        if (
                            actual is not None
                            and threshold is not None
                            and op in {"lt", "lte", "gt", "gte"}
                        ):
                            gap = (
                                (threshold - actual) if op in {"lt", "lte"} else actual - threshold
                            )
                            margin = 100 * gap / abs(threshold) if threshold else gap
                        boundary = display(threshold, metric)
                        if isinstance(c, CompareMetric):
                            boundary = CATALOG.metrics[c.right].label + " (" + boundary + ")"
                        text = f"{label} {display(actual, metric)} · {WORDS[op]} {boundary}"
                        if (
                            margin is not None
                            and abs(margin) < 5
                            and threshold
                            and passed is not None
                        ):
                            text += f" ({abs(margin):.1f}% {'inside' if passed else 'outside'} the limit)"
                    if metric in {
                        "revenue_growth_streak",
                        "revenue_cagr_3y",
                        "net_income_growth_streak",
                    }:
                        key = "net_income" if metric.startswith("net_income") else "revenue"
                        series = [("FY" + str(r["fiscal_year"]), r[key]) for r in years[-4:]]
                else:
                    continue
                date = (
                    row["fundamentals_as_of"]
                    if metric
                    and CATALOG.metrics[metric].period
                    not in {
                        "latest_close",
                        "14d",
                        "20d",
                        "21d",
                        "50d",
                        "63d",
                        "126d",
                        "200d",
                        "252d",
                    }
                    else row["price_as_of"]
                )
                if metric and CATALOG.metrics[metric].period == "ttm":
                    date = row["ttm_as_of"]
                details.append(
                    Evidence(
                        metric=metric,
                        label=label,
                        actual=actual,
                        threshold=threshold,
                        op=op,
                        passed=passed,
                        margin_pct=margin,
                        as_of=date,
                        source=row["source"],
                        text=text if passed is not None else label + " · no data",
                    )
                )
        groups.append(
            GroupEvidence(
                group=group,
                label=first.label,
                origin=first.origin,
                passed=group_pass,
                conditions=details,
                series=series,
            )
        )
    hits = sum(g.passed is True for g in groups)
    matched = bool(row["eligible"] and hits == len(groups))
    if not row["in_universe"]:
        summary = f"{row['symbol']} is outside {screen.universe.index}."
    elif row["is_stale"]:
        summary = f"{row['symbol']} has a stale price dated {row['price_as_of']}."
    else:
        summary = (
            f"{row['name']} meets {hits} of {len(groups)} criteria."
            if groups
            else f"{row['name']} is in the selected universe."
        )
    return Explanation(
        symbol=row["symbol"],
        name=row["name"],
        matched=matched,
        groups=sorted(groups, key=lambda g: g.passed is True),
        summary=summary,
        provenance=f"Prices {row['price_as_of']} · Fundamentals {row['fy_label'] or 'unavailable'} · {row['source']}",
    )
