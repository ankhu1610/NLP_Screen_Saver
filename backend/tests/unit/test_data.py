from pathlib import Path

import pandas as pd
import pytest
from sqlalchemy import select

from screener.catalog import CATALOG, read_yaml
from screener.data.etl.derive import annual_change, streak, trailing
from screener.data.etl.indicators import technical
from screener.data.etl.snapshot import build, publish
from screener.data.providers.fixture import fixture
from screener.data.providers.live import statements
from screener.db import models as m
from screener.db.session import Database
from tests.fixtures.build import snapshot_hash
from tests.unit.reference_indicators import reference


def test_sorted_snapshot_matches_reviewed_fingerprint() -> None:
    assert (
        snapshot_hash()
        == (Path(__file__).parents[1] / "fixtures/snapshot.sha256").read_text().strip()
    )


def test_amfi_classification_takes_precedence_and_missing_coverage_is_flagged() -> None:
    stocks, benchmark = fixture()
    for stock in stocks[:2]:
        stock.source = "Yahoo / NSE"
    stocks[0].amfi_bucket = "small"
    rows, issues = build(stocks[:2], benchmark, benchmark.index[-1].date())
    assert [r["market_cap_bucket"] for r in rows] == ["small", "large"]
    assert [
        (q["symbol"], q["issue_code"]) for q in issues if q["metric_id"] == "market_cap_bucket"
    ] == [(stocks[1].symbol, "approximate_cap_bucket")]


def test_fixture_has_required_edges_and_count() -> None:
    stocks, b = fixture()
    rows, _ = build(stocks, b, b.index[-1].date())
    assert len(rows) == 40 and len(CATALOG.metrics) == 53 and len(CATALOG.concepts) == 24
    assert rows[6]["debt_to_equity"] == 0.52
    assert rows[7]["revenue_growth_streak"] == 2
    assert rows[8]["net_income_positive_years"] == 2
    assert rows[13]["debt_to_equity"] is None
    assert rows[16]["pe_ttm"] is None and rows[17]["pe_ttm"] == 400
    assert rows[19]["days_since_golden_cross"] == 3
    assert rows[20]["rsi_14"] < 30 and rows[21]["pct_below_52w_high"] == 0
    assert rows[-1]["is_stale"]
    assert (
        len([r for r in rows if r["sector"] == "Financial Services" and r["debt_to_equity"] > 5])
        == 4
    )
    assert stocks[18].bars.close.pct_change().min() > -0.4
    assert trailing(stocks[15])[1] == "annual"


def test_indicators_agree_with_independent_loops_for_all_stocks() -> None:
    stocks, b = fixture()
    for s in stocks:
        actual = technical(s.bars, b)
        expected = reference(s.bars.close.tolist(), s.bars.high.tolist(), s.bars.low.tolist())
        for key, value in expected.items():
            assert actual[key] == pytest.approx(value, abs=1e-9, rel=0, nan_ok=True)


def test_short_history_and_year_gaps_do_not_manufacture_metrics() -> None:
    stocks, b = fixture()
    values = technical(stocks[0].bars.tail(1), b)
    assert values["pct_below_52w_high"] is None and values["beta_1y"] is None
    assert annual_change(10, -2) is None
    assert (
        streak(
            [{"fiscal_year": 2026, "revenue": 3}, {"fiscal_year": 2024, "revenue": 1}],
            "revenue",
        )
        == 0
    )


def test_republish_is_atomic_and_coverage_loss_retains_old_snapshot(
    db: Database,
) -> None:
    stocks, b = fixture(2)
    for s in stocks:
        s.annual = []
        s.quarters = []
    assert publish(db, stocks, b, "fixture")["status"] == "blocked"
    with db.ro.connect() as conn:
        assert (
            conn.scalar(select(m.snapshot.c.debt_to_equity).where(m.snapshot.c.symbol == "FX07"))
            == 0.52
        )
    stocks, b = fixture(2)
    assert publish(db, stocks, b, "fixture")["status"] == "published"
    assert publish(db, stocks, b, "fixture")["status"] == "no_new_data"


def test_provider_breaker_pauses_before_it_stops_and_single_failures_never_stop() -> None:
    from screener.data.providers.live import Breaker

    pauses: list[float] = []
    breaker = Breaker(limit=5, cooldowns=3, pause=120, sleep=pauses.append)
    for _ in range(200):  # an isolated bad ticker between good ones never adds up
        breaker.failure()
        breaker.success()
    assert pauses == []
    for _ in range(15):  # three bursts of five: each one pauses, then the run continues
        breaker.failure()
    assert pauses == [120, 120, 120]
    for _ in range(4):
        breaker.failure()
    with pytest.raises(RuntimeError, match="after 3 pauses"):
        breaker.failure()


def test_statements_derive_missing_eps_and_preserve_reported_values() -> None:
    fields = read_yaml("yf_fields.yaml")
    periods = [pd.Timestamp("2026-09-30"), pd.Timestamp("2026-06-30"), pd.Timestamp("2025-12-31")]
    inc = pd.DataFrame(
        {
            periods[0]: [100.0, 20.0, None],
            periods[1]: [90.0, -15.0, None],
            periods[2]: [80.0, 16.0, 42.5],
        },
        index=["Total Revenue", "Net Income", "Diluted EPS"],
    )
    bal = pd.DataFrame(
        {
            periods[0]: [5.0],
            periods[2]: [4.0],
        },
        index=["Ordinary Shares Number"],
    )

    # Current share count takes precedence so derived EPS matches post-action prices.
    rows = statements([inc, bal], fields, shares_fallback=10.0)
    assert [r["eps_diluted"] for r in rows] == pytest.approx([2.0, -1.5, 42.5])

    # Without shares_fallback, Q2 (June) borrows the nearest balance-sheet share count (Sept).
    rows_bal = statements([inc, bal], fields)
    assert [r["eps_diluted"] for r in rows_bal] == pytest.approx([4.0, -3.0, 42.5])

    # Without any positive share count, missing EPS stays None rather than failing.
    rows_no_shares = statements([inc], fields, shares_fallback=0)
    assert rows_no_shares[0]["eps_diluted"] is None and rows_no_shares[2]["eps_diluted"] == 42.5


def test_publish_skips_constituents_with_empty_price_frames(db: Database) -> None:
    stocks, b = fixture()
    stocks[0].bars = pd.DataFrame()
    report = publish(db, stocks, b, "fixture", force=True)
    assert report["status"] == "published"
    assert report["rows_written"] == len(stocks) - 1
