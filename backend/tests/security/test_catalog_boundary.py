import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError

from screener.catalog import CATALOG
from screener.db import models as m
from screener.dsl.models import Clause, Compare, Screen
from screener.dsl.validator import Invalid, validate
from screener.engine.compiler import compile_screen


@given(
    st.lists(
        st.tuples(
            st.sampled_from([*CATALOG.metrics, "unrecognized_column"]),
            st.sampled_from(["gt", "gte", "lt", "lte"]),
            st.integers(0, 100),
        ),
        min_size=1,
        max_size=4,
    )
)
@settings(max_examples=1000, deadline=None, derandomize=True)
def test_only_catalog_columns_can_reach_compiled_predicates(conditions) -> None:
    screen = Screen(
        clauses=[
            Clause(
                id="c1",
                group="c1",
                label="sample",
                any_of=[Compare(metric=m, op=o, value=v) for m, o, v in conditions],
            )
        ]
    )
    try:
        validated = validate(screen, {})
    except Invalid:
        return
    compiled = compile_screen(validated.screen, "postgresql")
    stmt = select(compiled.table.c.symbol).where(compiled.matches())
    sql = str(stmt)
    assert "unrecognized_column" not in sql and "users." not in sql
    assert all("metrics_snapshot." + m in sql for m, _, _ in conditions)
    assert stmt.compile().params


def test_screen_reader_cannot_read_accounts_or_modify_market_data(db) -> None:
    with db.ro.connect() as conn:
        with pytest.raises(DBAPIError):
            conn.execute(select(m.users))
        with pytest.raises(DBAPIError):
            conn.execute(update(m.snapshot).values(is_stale=True))
