from collections import defaultdict
from datetime import date
from statistics import median
from typing import Any

import numpy as np
import pandas as pd
from sqlalchemy import Connection, delete, func, insert, select

from screener.catalog import CATALOG
from screener.data.etl.derive import finite, fundamentals
from screener.data.etl.indicators import technical
from screener.data.providers.base import SecurityData
from screener.db import models as m
from screener.db.session import Database, now, one, uid

CORE = ("revenue_ttm", "net_income_ttm", "debt_to_equity", "pe_ttm", "rsi_14")


def build(
    stocks: list[SecurityData], benchmark: pd.Series, as_of: date
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    rows, issues = [], []
    buckets = {s.symbol: s.amfi_bucket for s in stocks if s.amfi_bucket}
    for stock in stocks:
        bars = stock.bars
        if bars.empty:
            continue
        dates = bars.index
        invalid = (
            bars[["open", "high", "low", "close", "volume"]].isna().any(axis=1)
            | (bars.close <= 0)
            | (bars.low > bars[["open", "close"]].min(axis=1))
            | (bars.high < bars[["open", "close"]].max(axis=1))
            | (bars.volume < 0)
        )
        if invalid.any():
            raise ValueError(f"Invalid OHLCV for {stock.symbol} on {dates[invalid][0].date()}")
        fin, ttm_source = fundamentals(stock, float(bars.close.iloc[-1]), as_of)
        metrics = fin | technical(bars, benchmark)
        metrics["pe_rel_sector"] = None
        flags = list(stock.flags)
        if stock.source == "Yahoo / NSE" and not stock.amfi_bucket:
            flags.append(("market_cap_bucket", "approximate_cap_bucket", None))
        latest = max(stock.annual, key=lambda r: r["period_end"]) if stock.annual else {}
        if latest.get("total_equity") is not None and latest["total_equity"] <= 0:
            flags.append(("debt_to_equity", "negative_equity", latest["total_equity"]))
        if metrics.get("revenue_fy") is not None and metrics["revenue_fy"] < 1e8:
            flags.append(("revenue_fy", "check_revenue_units", metrics["revenue_fy"]))
        if (
            stock.provider_cap
            and metrics["market_cap"]
            and abs(metrics["market_cap"] / stock.provider_cap - 1) > 0.1
        ):
            flags.append(("market_cap", "provider_difference", metrics["market_cap"]))
        if bars.close.pct_change().abs().gt(0.4).any():
            flags.append(
                (
                    "close",
                    "large_adjusted_move",
                    float(bars.close.pct_change().abs().max()),
                )
            )
        for key, meta in CATALOG.metrics.items():
            value = finite(metrics[key])
            lower, upper = meta.valid_range
            if value is not None and (
                (lower is not None and value < lower) or (upper is not None and value > upper)
            ):
                flags.append((key, "outside_valid_range", value))
                value = None
            metrics[key] = value
        issues.extend(
            {"symbol": stock.symbol, "metric_id": k, "issue_code": c, "value": v}
            for k, c, v in flags
        )
        rows.append(
            dict(
                metrics,
                symbol=stock.symbol,
                name=stock.name,
                sector=stock.sector,
                industry=stock.industry,
                market="IN",
                index_codes=stock.indices,
                market_cap_bucket="small",
                price_as_of=dates[-1].date().isoformat(),
                fundamentals_as_of=latest.get("period_end"),
                ttm_as_of=max((q["period_end"] for q in stock.quarters), default=None)
                if ttm_source == "quarterly"
                else latest.get("period_end"),
                fy_label=f"FY{latest['fiscal_year']}" if latest else None,
                is_stale=bool(np.busday_count(dates[-1].date(), as_of) > 5),
                source=stock.source,
                ttm_source=ttm_source,
            )
        )
    by_sector: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        if row["pe_ttm"] is not None:
            by_sector[row["sector"]].append(row["pe_ttm"])
    ranked = sorted(rows, key=lambda r: (-(r["market_cap"] or 0), r["symbol"]))
    for rank, row in enumerate(ranked, 1):
        peers = by_sector[row["sector"]]
        if row["pe_ttm"] is not None and len(peers) >= 5 and median(peers) > 0:
            row["pe_rel_sector"] = finite(row["pe_ttm"] / median(peers))
        large, mid = (8, 20) if row["source"] == "Synthetic fixture" else (100, 250)
        row["market_cap_bucket"] = buckets.get(row["symbol"]) or (
            "large" if rank <= large else "mid" if rank <= mid else "small"
        )
    return rows, issues


def bulk(conn: Connection, table: Any, rows: list[dict[str, Any]]) -> None:
    if rows:
        conn.execute(insert(table), rows)


def publish(
    db: Database,
    stocks: list[SecurityData],
    benchmark: pd.Series,
    source: str,
    *,
    force: bool = False,
    job: str = "publish",
    universe: str = "NIFTY500",
) -> dict[str, Any]:
    started = now()
    if not stocks or benchmark.empty:
        raise ValueError("Provider returned no publishable universe or benchmark")
    as_of = benchmark.index[-1].date()
    rows, issues = build(stocks, benchmark, as_of)
    if not rows:
        raise ValueError("Provider returned no price rows")
    coverage = {
        key: round(100 * sum(r[key] is not None for r in rows) / len(stocks), 2)
        for key in CATALOG.metrics
    }
    run = {
        "id": uid(),
        "job": job,
        "started_at": started,
        "finished_at": now(),
        "status": "published",
        "rows_written": len(rows),
        "data_as_of": as_of.isoformat(),
        "coverage": coverage,
        "errors": [],
        "source": source,
    }
    with db.writer().begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.exec_driver_sql("SELECT pg_advisory_xact_lock(16862026)")
        previous = one(
            conn,
            select(m.etl_runs)
            .where(m.etl_runs.c.status == "published", m.etl_runs.c.source == source)
            .order_by(m.etl_runs.c.finished_at.desc(), m.etl_runs.c.data_as_of.desc())
            .limit(1),
        )
        if previous and not force and previous["data_as_of"] >= run["data_as_of"]:
            run.update(status="no_new_data", rows_written=0)
        if source == "live" and universe != "NIFTY500" and previous:
            outside = (
                select(m.securities.c.symbol)
                .where(
                    m.securities.c.symbol.not_in(
                        select(m.membership.c.symbol).where(m.membership.c.index_code == universe)
                    )
                )
                .limit(1)
            )
            if conn.scalar(outside) is not None:
                run.update(
                    status="blocked",
                    rows_written=0,
                    errors=["Use a separate database for a narrower live universe."],
                )
        if previous:
            dropped = [key for key in CORE if previous["coverage"].get(key, 0) - coverage[key] > 15]
            if dropped:
                run.update(
                    status="blocked",
                    rows_written=0,
                    errors=["Coverage dropped: " + ", ".join(dropped)],
                )
        if run["status"] == "published":
            for table in (
                m.snapshot,
                m.membership,
                m.prices,
                m.annual,
                m.quarterly,
                m.dividends,
                m.securities,
                m.index_prices,
            ):
                conn.execute(delete(table))
            bulk(conn, m.snapshot, rows)
            for s in stocks:
                conn.execute(
                    insert(m.securities).values(
                        symbol=s.symbol,
                        name=s.name,
                        sector=s.sector,
                        industry=s.industry,
                        isin=s.isin,
                        series=s.series,
                        market="IN",
                        is_active=True,
                    )
                )
                bulk(
                    conn,
                    m.membership,
                    [
                        {
                            "symbol": s.symbol,
                            "index_code": i,
                            "as_of": as_of.isoformat(),
                        }
                        for i in s.indices
                    ],
                )
                if not s.bars.empty:
                    bulk(
                        conn,
                        m.prices,
                        [
                            {
                                "symbol": s.symbol,
                                "trade_date": d.date().isoformat(),
                                "open": float(o),
                                "high": float(h),
                                "low": float(low),
                                "close": float(c),
                                "volume": float(v),
                                "source": s.source,
                            }
                            for d, o, h, low, c, v in s.bars[
                                ["open", "high", "low", "close", "volume"]
                            ].itertuples()
                        ],
                    )
                for table, records in [
                    (m.annual, s.annual),
                    (m.quarterly, s.quarters),
                    (m.dividends, s.dividends),
                ]:
                    bulk(conn, table, [dict(r, symbol=s.symbol) for r in records])
            bulk(
                conn,
                m.index_prices,
                [
                    {
                        "index_code": "NIFTY50",
                        "trade_date": d.date().isoformat(),
                        "close": float(v),
                    }
                    for d, v in benchmark.items()
                ],
            )
        conn.execute(insert(m.etl_runs).values(**run))
        bulk(conn, m.issues, [dict(x, id=uid(), run_id=run["id"]) for x in issues])
    return run


def data_status(db: Database) -> dict[str, Any]:
    with db.app.connect() as conn:
        runs = [
            dict(r)
            for r in conn.execute(
                select(m.etl_runs)
                .order_by(m.etl_runs.c.finished_at.desc(), m.etl_runs.c.data_as_of.desc())
                .limit(25)
            ).mappings()
        ]
        published = one(
            conn,
            select(m.etl_runs)
            .where(m.etl_runs.c.status == "published")
            .order_by(m.etl_runs.c.finished_at.desc(), m.etl_runs.c.data_as_of.desc())
            .limit(1),
        )
        count = conn.scalar(select(func.count()).select_from(m.snapshot))
        problems = [
            dict(r)
            for r in conn.execute(
                select(m.issues).where(m.issues.c.run_id == (published or {}).get("id")).limit(200)
            ).mappings()
        ]
        return {
            "source": (published or {}).get("source", db.cfg.data_source),
            "data_as_of": (published or {}).get("data_as_of"),
            "universe_size": count,
            "coverage": (published or {}).get("coverage", {}),
            "runs": runs,
            "issues": problems,
        }
