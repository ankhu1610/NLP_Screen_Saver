from datetime import date

import numpy as np
import pandas as pd

from screener.catalog import read_yaml
from screener.data.providers.base import SecurityData

DAY1 = date(2026, 11, 20)
DAY2 = date(2026, 11, 23)


def fixture(day: int = 1) -> tuple[list[SecurityData], pd.Series]:
    specs = read_yaml("fixture.yaml")
    dates = pd.bdate_range(end=DAY1, periods=520)
    if day == 2:
        dates = dates.append(pd.DatetimeIndex([pd.Timestamp(DAY2)]))
    rng = np.random.default_rng(1626)
    bench_values = 22_000 * np.exp(np.cumsum(rng.normal(0.0003, 0.008, len(dates))))
    benchmark = pd.Series(bench_values, index=dates)
    stocks = []
    for i, spec in enumerate(specs, 1):
        rng = np.random.default_rng(461000 + i)
        path = (100 + 19 * i) * np.exp(np.cumsum(rng.normal(0.00045, 0.014, len(dates))))
        if i == 20:
            path = np.full(len(dates), 100.0)
            path[300:500] = 90.0
            path[500:] = 90.0
            path[516:] = 93.0
            path[315] = 110.0
        if i == 21:
            path[-35:] = np.linspace(path[-36], path[-36] * 0.63, 35)
        if i == 22:
            path[-1] = path[:-1].max() * 1.05
        if i == 19:
            # A 1:5 split on session 260. Adjust pre-split historical quotes to the current share basis.
            raw_close = path.copy()
            raw_close[:260] *= 5
            path = np.where(np.arange(len(dates)) < 260, raw_close / 5, raw_close)
        opens = path * (1 + 0.003 * np.sin(np.arange(len(path)) + i))
        frame = pd.DataFrame(
            {
                "open": opens,
                "high": np.maximum(opens, path) * 1.009,
                "low": np.minimum(opens, path) * 0.991,
                "close": path,
                "volume": np.random.default_rng(82300 + i).integers(250_000, 9_800_000, len(path)),
            },
            index=dates,
        )
        if i == 22:
            frame.iloc[-1, frame.columns.get_loc("high")] = path[-1]
            frame.iloc[-1, frame.columns.get_loc("open")] = path[-1]
        if i == 40:
            frame = frame.iloc[:-8]
        current_close = float(frame.close.iloc[-1])
        shares = (1250 - i * 18) * 1e6
        debt_ratio = spec["debt"]
        if i == 7 and day == 2:
            debt_ratio = 0.48
        records = []
        for offset, year in enumerate(range(2022, 2027)):
            if i == 16 and year < 2025:
                continue
            revenue = (58000 - 790 * i) * 1e7 * 1.12 ** (offset - 4)
            if i == 8 and year == 2023:
                revenue *= 1.28
            if i == 15 and year == 2026:
                revenue = 0
            income = revenue * (0.056 + i % 8 * 0.014)
            if (i == 9 and year == 2024) or i == 17:
                income = -max(income, 1e7)
            if i == 18:
                income = shares * current_close / 400
            equity = (58000 - 790 * i) * 1e7 * 0.6
            row = {
                "period_end": f"{year}-03-31",
                "fiscal_year": year,
                "revenue": revenue,
                "net_income": income,
                "operating_income": revenue * 0.18,
                "ebit": revenue * 0.18,
                "ebitda": revenue * 0.22,
                "interest_expense": revenue * 0.014,
                "eps_diluted": income / shares,
                "total_assets": equity * 2.2,
                "current_assets": equity * 0.8,
                "current_liabilities": equity * 0.45,
                "total_debt": equity * debt_ratio,
                "cash": equity * 0.23,
                "total_equity": -equity if i == 14 else equity,
                "cfo": income * 1.12,
                "capex": revenue * 0.025,
                "shares_out": shares,
                "source": "Synthetic statements",
            }
            records.append(row)
        quarters = []
        for end in ["2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]:
            q = dict(records[-1], period_end=end)
            for k in (
                "revenue",
                "net_income",
                "operating_income",
                "eps_diluted",
                "cfo",
                "capex",
                "ebit",
                "ebitda",
                "interest_expense",
            ):
                q[k] /= 4
            quarters.append(q)
        if i == 16:
            quarters = quarters[-2:]
        stocks.append(
            SecurityData(
                f"FX{i:02}",
                spec["name"],
                spec["sector"],
                spec["sector"],
                f"FIXTURE{i:05}",
                "EQ",
                ["NIFTY500"] + (["NIFTY100"] if i <= 22 else []) + (["NIFTY50"] if i <= 12 else []),
                frame,
                records,
                quarters,
                [{"ex_date": "2026-07-15", "amount": current_close * (i % 7) * 0.005}],
                shares,
                "Synthetic fixture",
            )
        )
    return stocks, benchmark
