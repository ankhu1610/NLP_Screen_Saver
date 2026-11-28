import json
import re

from sqlalchemy import select

from screener.db import models as m
from screener.dsl.models import Universe
from screener.engine.daily_movers import asks_for_daily_movers, daily_movers

BASE = "/api/v1"
QUESTION = (
    "tell me best performing stock of the day not only in terms of value but with good "
    "variety in the answer in different different parameters"
)


def test_daily_performance_questions_are_detected_and_advice_or_filters_are_not() -> None:
    for text in [QUESTION, "top gainers", "What moved today?", "Today's top performers"]:
        assert asks_for_daily_movers(text), text
    for text in [
        "Should I buy today's top gainer?",
        "How did FX01 perform today?",
        "Find profitable companies with low debt",
        "RSI below 30",
        "stocks with daily volume above 2",
    ]:
        assert not asks_for_daily_movers(text), text


def test_daily_movers_rank_one_session_across_six_measures(db) -> None:
    report = daily_movers(db, Universe())
    assert report.session == "2026-11-20" and report.previous_session == "2026-11-19"
    assert report.compared > 30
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


def test_day_gain_matches_the_published_closing_prices(db) -> None:
    leader = daily_movers(db, Universe()).lenses[0].movers[0]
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


def test_smaller_index_compares_only_its_members(db) -> None:
    assert (
        daily_movers(db, Universe(index="NIFTY50")).compared
        <= daily_movers(db, Universe()).compared
    )


def test_chat_answers_daily_movers_and_keeps_the_current_screen(signed) -> None:
    conv = signed.post(BASE + "/conversations", json={}).json()
    url = BASE + "/conversations/" + conv["id"] + "/messages"
    signed.post(url, json={"message": "Find profitable companies with low debt"})
    before = signed.get(BASE + "/conversations/" + conv["id"]).json()["screen"]
    chunks = signed.post(url, json={"message": QUESTION}).text.strip().split("\n\n")
    events = {c.splitlines()[0][7:]: json.loads(c.splitlines()[1][6:]) for c in chunks}
    assert "results" not in events and "daily_movers" in events
    text = events["message"]["text"]
    assert "Biggest gain on the day" in text and "Closest to 52-week high" in text
    assert not re.search(r"\b(buy|sell|hold|target|recommend)\b|best stock", text, re.I)
    assert events["done"]["conversation"]["screen"] == before
