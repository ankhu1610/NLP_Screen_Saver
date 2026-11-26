import json
from pathlib import Path

from sqlalchemy import select

from screener.db import models as m
from screener.engine.executor import explain_symbol
from tests.fixtures.explanation_snapshot import rendered


def test_ten_rendered_explanations_match_the_day_one_snapshot(db, r4) -> None:
    expected = Path(__file__).parents[1] / "fixtures/explanations.json"
    assert rendered(db, r4) == json.loads(expected.read_text(encoding="utf-8"))


def test_g04_shows_the_four_percent_miss(db, r4) -> None:
    exp = explain_symbol(db, r4, "FX07")
    assert not exp.matched and exp.groups[0].label == "low debt"
    ev = exp.groups[0].conditions[0]
    assert ev.actual == 0.52 and round(ev.margin_pct) == -4 and "4.0%" in ev.text


def test_each_numeric_value_matches_the_snapshot_and_groups_have_evidence(db, r4) -> None:
    with db.ro.connect() as conn:
        for i in range(1, 41):
            symbol = f"FX{i:02}"
            row = (
                conn.execute(select(m.snapshot).where(m.snapshot.c.symbol == symbol))
                .mappings()
                .one()
            )
            exp = explain_symbol(db, r4, symbol)
            for group in exp.groups:
                assert group.conditions
                for ev in group.conditions:
                    if ev.metric:
                        assert ev.actual == row[ev.metric]
    assert "stale" in explain_symbol(db, r4, "FX40").summary
    assert explain_symbol(db, r4, "FX14").groups[0].conditions[0].passed is None
