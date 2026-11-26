import itertools
import math
from datetime import date
from typing import Any

from screener.data.providers.base import SecurityData


def ratio(a: float | None, b: float | None, scale: float = 1) -> float | None:
    return scale * a / b if a is not None and b is not None and b > 0 else None


def annual_change(a: float | None, b: float | None) -> float | None:
    value = ratio(a, b)
    return (value - 1) * 100 if value is not None else None


def streak(years: list[dict[str, Any]], key: str) -> int:
    result = 0
    for current, previous in itertools.pairwise(years):
        if (
            current["fiscal_year"] - previous["fiscal_year"] != 1
            or current.get(key) is None
            or previous.get(key) is None
            or current[key] <= previous[key]
        ):
            break
        result += 1
    return result


def combine(*values: float | None) -> float | None:
    return sum(v for v in values if v is not None) if all(v is not None for v in values) else None


def subtract(a: float | None, b: float | None) -> float | None:
    return a - b if a is not None and b is not None else None


def trailing(stock: SecurityData) -> tuple[dict[str, Any], str]:
    quarters = sorted(stock.quarters, key=lambda r: r["period_end"], reverse=True)[:4]
    dates = [date.fromisoformat(r["period_end"]) for r in quarters]
    if len(dates) == 4 and all(60 <= (a - b).days < 100 for a, b in itertools.pairwise(dates)):
        return {
            k: combine(*(q.get(k) for q in quarters))
            for k in ("revenue", "net_income", "eps_diluted", "operating_income")
        }, "quarterly"
    return (max(stock.annual, key=lambda r: r["period_end"]) if stock.annual else {}), "annual"


def fundamentals(stock: SecurityData, close: float, as_of: date) -> tuple[dict[str, Any], str]:
    years = sorted(stock.annual, key=lambda r: r["fiscal_year"], reverse=True)
    by_year = {r["fiscal_year"]: r for r in years}
    current = years[0] if years else {}
    fy = current.get("fiscal_year", 0)
    prior = by_year.get(fy - 1, {})
    base = by_year.get(fy - 3, {})
    ttm, source = trailing(stock)
    revenue, profit, eps = (
        ttm.get("revenue"),
        ttm.get("net_income"),
        ttm.get("eps_diluted"),
    )
    equity, assets, debt, cash = (
        current.get(k) for k in ("total_equity", "total_assets", "total_debt", "cash")
    )
    cap = close * stock.shares if stock.shares else None
    fcf = subtract(current.get("cfo"), current.get("capex"))
    net_debt = subtract(debt, cash)
    history = [by_year.get(fy - i, {}) for i in range(3)]
    rev_ratio = ratio(current.get("revenue"), base.get("revenue"))
    div = sum(
        r["amount"]
        for r in stock.dividends
        if 0 <= (as_of - date.fromisoformat(r["ex_date"])).days < 365
    )
    result = {
        "revenue_ttm": revenue,
        "revenue_fy": current.get("revenue"),
        "revenue_cagr_3y": 100 * (rev_ratio ** (1 / 3) - 1)
        if rev_ratio and rev_ratio > 0
        else None,
        "net_income_ttm": profit,
        "eps_ttm": eps,
        "operating_margin": ratio(ttm.get("operating_income"), revenue, 100),
        "net_margin": ratio(profit, revenue, 100),
        "ebitda_margin": ratio(current.get("ebitda"), current.get("revenue"), 100),
        "net_income_positive_years": sum(r["net_income"] > 0 for r in history)
        if all(r.get("net_income") is not None for r in history)
        else None,
        "roe": ratio(current.get("net_income"), combine(equity, prior.get("total_equity")), 200),
        "roa": ratio(current.get("net_income"), combine(assets, prior.get("total_assets")), 200),
        "roce": ratio(
            current.get("ebit"),
            subtract(assets, current.get("current_liabilities")),
            100,
        ),
        "debt_to_equity": ratio(debt, equity),
        "net_debt_to_ebitda": ratio(net_debt, current.get("ebitda")),
        "interest_coverage": ratio(current.get("ebit"), current.get("interest_expense")),
        "current_ratio": ratio(current.get("current_assets"), current.get("current_liabilities")),
        "net_cash": subtract(cash, debt),
        "fcf_fy": fcf,
        "fcf_margin": ratio(fcf, current.get("revenue"), 100),
        "cfo_to_net_income": ratio(
            combine(*(r.get("cfo") for r in history)),
            combine(*(r.get("net_income") for r in history)),
        ),
        "dividend_yield": ratio(div, close, 100),
        "payout_ratio": ratio(div, eps, 100),
        "market_cap": cap,
        "pe_ttm": ratio(close, eps),
        "pb": ratio(cap, equity),
        "ps_ttm": ratio(cap, revenue),
        "ev_ebitda": ratio(combine(cap, net_debt), current.get("ebitda")),
        "earnings_yield": ratio(eps, close, 100),
    }
    for key, metric in [
        ("revenue", "revenue_growth_yoy"),
        ("net_income", "net_income_growth_yoy"),
        ("eps_diluted", "eps_growth_yoy"),
    ]:
        result[metric] = annual_change(current.get(key), prior.get(key))
    for key in ("revenue", "net_income"):
        result[key + "_growth_streak"] = streak(years, key) if years else None
    return result, source


def finite(value: Any) -> float | None:
    return round(float(value), 6) if value is not None and math.isfinite(value) else None
