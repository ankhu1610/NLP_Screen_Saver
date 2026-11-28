import json
import re

from sqlalchemy import delete, insert, select, update

from screener.db import models as m
from screener.db.session import uid
from screener.engine.daily_movers import daily_movers, movers_request, weekly_movers

BASE = "/api/v1"
QUESTION = (
    "tell me best performing stock of the day not only in terms of value but with good "
    "variety in the answer in different different parameters"
)
WEEKLY = (
    "do similar comparison for this week best performing to previous week best performing of top 5"
)
ADVICE = re.compile(r"\b(buy|sell|hold|target|recommend)\b|best stock", re.I)


def nifty50(db) -> set[str]:
    with db.app.connect() as conn:
        return set(
            conn.scalars(
                select(m.membership.c.symbol).where(m.membership.c.index_code == "NIFTY50")
            )
        )


def symbols_in(report) -> set[str]:
    out = {b.symbol for b in getattr(report, "broad", [])}
    for lens in report.lenses:
        out |= {e.symbol for e in getattr(lens, "movers", [])}
        out |= {e.symbol for e in getattr(lens, "this_week", [])}
        out |= {e.symbol for e in getattr(lens, "last_week", [])}
    return out


def chat(signed, message: str) -> dict:
    conv = signed.post(BASE + "/conversations", json={}).json()
    url = BASE + "/conversations/" + conv["id"] + "/messages"
    chunks = signed.post(url, json={"message": message}).text.strip().split("\n\n")
    events = {c.splitlines()[0][7:]: json.loads(c.splitlines()[1][6:]) for c in chunks}
    events["before"] = conv["screen"]
    return events


# --- Detection ------------------------------------------------------------------------------


def test_daily_performance_questions_are_detected_and_advice_or_filters_are_not() -> None:
    for text in [QUESTION, "top gainers", "What moved today?", "Today's top performers"]:
        assert movers_request(text) == ("day", 3), text
    for text in [
        "Should I buy today's top gainer?",
        "How did FX01 perform today?",
        "Find profitable companies with low debt",
        "RSI below 30",
        "stocks with daily volume above 2",
        "revenue growth over 52 weeks",
        "Should I buy this week's top gainer?",
    ]:
        assert movers_request(text) is None, text


def test_weekly_questions_and_requested_list_length_are_detected() -> None:
    assert movers_request(WEEKLY) == ("week", 5)
    assert movers_request("weekly top performers") == ("week", 5)
    assert movers_request("top 7 gainers today") == ("day", 7)
    assert movers_request("top 40 movers this week") == ("week", 10)


# --- Daily ----------------------------------------------------------------------------------


def test_daily_movers_rank_the_nifty50_session_across_six_measures(db) -> None:
    report = daily_movers(db)
    assert report.index == "NIFTY50" and report.compared == len(nifty50(db))
    assert report.session == "2026-11-20" and report.previous_session == "2026-11-19"
    assert [lens.id for lens in report.lenses] == [
        "day_gain",
        "traded_value",
        "volume_surge",
        "near_high",
        "momentum_1m",
        "trend",
    ]
    for lens in report.lenses:
        values = [mv.value for mv in lens.movers]
        assert len(values) == 3
        assert values == sorted(values, reverse=lens.id != "near_high")
    assert len(report.broad) == 3
    assert all(0 <= b.score <= 100 and b.measures >= 4 for b in report.broad)
    assert symbols_in(report) <= nifty50(db)
    assert report.split_suspects == [] and report.incomplete == []


def test_day_gain_matches_the_published_closing_prices(db) -> None:
    leader = daily_movers(db).lenses[0].movers[0]
    with db.app.connect() as conn:
        closes = dict(
            conn.execute(
                select(m.prices.c.trade_date, m.prices.c.close).where(
                    m.prices.c.symbol == leader.symbol,
                    m.prices.c.trade_date.in_(["2026-11-19", "2026-11-20"]),
                )
            ).all()
        )
    expected = (closes["2026-11-20"] / closes["2026-11-19"] - 1) * 100
    assert abs(leader.value - expected) < 1e-9


def test_unadjusted_split_is_left_out_of_every_list_and_named(db) -> None:
    symbol = daily_movers(db).lenses[0].movers[0].symbol
    with db.app.begin() as conn:
        conn.execute(
            update(m.prices)
            .where(m.prices.c.symbol == symbol, m.prices.c.trade_date == "2026-11-20")
            .values(close=m.prices.c.close / 2, volume=m.prices.c.volume * 2)
        )
    daily, weekly = daily_movers(db), weekly_movers(db)
    for report in (daily, weekly):
        assert report.split_suspects == [symbol]
        assert symbol not in symbols_in(report)
        assert "split, bonus or demerger" in report.summary()


def test_stock_flagged_by_the_published_run_is_left_out(db) -> None:
    symbol = daily_movers(db).broad[0].symbol
    with db.app.begin() as conn:
        run = conn.scalar(select(m.etl_runs.c.id).where(m.etl_runs.c.status == "published"))
        conn.execute(
            insert(m.issues).values(
                id=uid(),
                run_id=run,
                symbol=symbol,
                metric_id="close",
                issue_code="large_adjusted_move",
                value=0.5,
            )
        )
    for report in (daily_movers(db), weekly_movers(db)):
        assert symbol in report.split_suspects and symbol not in symbols_in(report)


def test_missing_session_price_is_reported_instead_of_ranked(db) -> None:
    symbol = sorted(nifty50(db))[0]
    with db.app.begin() as conn:
        conn.execute(
            delete(m.prices).where(
                m.prices.c.symbol == symbol, m.prices.c.trade_date == "2026-11-20"
            )
        )
    daily, weekly = daily_movers(db), weekly_movers(db)
    assert symbol in daily.incomplete
    assert symbol not in {mv.symbol for mv in daily.lenses[0].movers}
    assert symbol in weekly.incomplete and symbol not in symbols_in(weekly)
    assert "missing prices" in weekly.summary()


# --- Weekly ---------------------------------------------------------------------------------


def test_weekly_movers_compare_two_complete_calendar_weeks(db) -> None:
    report = weekly_movers(db)
    assert report.index == "NIFTY50" and report.compared == len(nifty50(db))
    assert report.week == [f"2026-11-{d}" for d in (16, 17, 18, 19, 20)]
    assert report.previous_week[-1] == "2026-11-13" and report.week_complete
    assert [lens.id for lens in report.lenses] == [
        "return",
        "traded_value",
        "up_days",
        "volume_change",
    ]
    for lens in report.lenses:
        assert len(lens.this_week) == len(lens.last_week) == 5
        assert [e.value for e in lens.this_week] == sorted(
            (e.value for e in lens.this_week), reverse=True
        )
    leaders = report.lenses[0]
    assert set(report.in_both) <= {e.symbol for e in leaders.this_week}
    assert set(report.in_both) <= {e.symbol for e in leaders.last_week}
    assert all(c.this_rank < c.last_rank for c in report.climbers)
    assert symbols_in(report) <= nifty50(db)


def test_weekly_return_matches_the_published_friday_closes(db) -> None:
    leader = weekly_movers(db).lenses[0].this_week[0]
    with db.app.connect() as conn:
        closes = dict(
            conn.execute(
                select(m.prices.c.trade_date, m.prices.c.close).where(
                    m.prices.c.symbol == leader.symbol,
                    m.prices.c.trade_date.in_(["2026-11-13", "2026-11-20"]),
                )
            ).all()
        )
    expected = (closes["2026-11-20"] / closes["2026-11-13"] - 1) * 100
    assert abs(leader.value - expected) < 1e-9


# --- Chat -----------------------------------------------------------------------------------


def test_chat_answers_daily_movers_for_nifty50_and_keeps_a_nifty500_screen(signed) -> None:
    events = chat(signed, QUESTION)
    assert events["before"]["universe"]["index"] == "NIFTY500"
    assert "results" not in events and events["daily_movers"]["index"] == "NIFTY50"
    text = events["message"]["text"]
    assert text.startswith("Market movers in the NIFTY 50")
    assert "Biggest gain on the day" in text and not ADVICE.search(text)
    assert events["done"]["conversation"]["screen"] == events["before"]


def test_chat_answers_weekly_comparison_and_keeps_the_current_screen(signed) -> None:
    events = chat(signed, WEEKLY)
    assert "results" not in events and events["weekly_movers"]["index"] == "NIFTY50"
    text = events["message"]["text"]
    assert "Weekly return, top 5 this week" in text and "top 5 last week" in text
    assert not ADVICE.search(text)
    assert events["done"]["conversation"]["screen"] == events["before"]
