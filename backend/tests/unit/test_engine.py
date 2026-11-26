import json
from pathlib import Path

import pytest
from sqlalchemy.dialects import postgresql

from screener.catalog import CATALOG
from screener.db.session import Database
from screener.dsl.models import (
    Add,
    Between,
    Category,
    Clause,
    Compare,
    CompareMetric,
    ConceptRef,
    Rank,
    Screen,
    SetLevel,
)
from screener.dsl.patches import apply
from screener.dsl.validator import Invalid, canonical, validate
from screener.engine.compiler import compile_screen
from screener.engine.executor import choices, execute


def single(c) -> Screen:
    return Screen(clauses=[Clause(id="c1.1", group="c1", label="Condition", any_of=[c])])


def test_g01_g02_and_manual_strictness(db: Database, r4: Screen) -> None:
    first = execute(db, r4)
    assert {r.symbol for r in first.rows} == {f"FX{i:02}" for i in range(1, 7)}
    assert len(first.diagnostics.funnel) == 3 and any(
        c.origin == "caveat:low_debt" for c in first.screen.clauses
    )
    narrow, _ = apply(
        first.screen,
        [
            Add(
                op="add_clause",
                label="IT",
                any_of=[Category(field="sector", op="in", values=["Information Technology"])],
            )
        ],
    )
    assert {r.symbol for r in execute(db, narrow).rows} == {"FX01", "FX03", "FX06"}
    strict, _ = apply(first.screen, [SetLevel(op="set_level", group="c2", level="strict")])
    assert 0 < execute(db, strict).total < 6


def test_g03_suggests_a_recounted_relaxation(db: Database, r4: Screen) -> None:
    new, _ = apply(
        r4,
        [
            Add(
                op="add_clause",
                label="Extreme PE",
                any_of=[Compare(metric="pe_ttm", op="gt", value=999)],
            )
        ],
    )
    result = execute(db, new)
    assert result.total == 0 and result.relaxations[0].count == 6
    changed, _ = apply(result.screen, [result.relaxations[0].patch])
    assert execute(db, changed).total == 6


@pytest.mark.parametrize(
    ("condition", "code"),
    [
        (Compare(metric="invented_metric", op="gt", value=1), "UNKNOWN_METRIC"),
        (ConceptRef(concept="unknown"), "UNKNOWN_CONCEPT"),
        (
            Category(field="sector", op="in", values=["Imaginary sector"]),
            "UNKNOWN_VALUE",
        ),
        (Compare(metric="roe", op="eq", value=10), "OP_NOT_ALLOWED"),
        (Compare(metric="roe", op="gt", value=3, unit="crore"), "UNIT_INCOMPATIBLE"),
        (Compare(metric="rsi_14", op="gt", value=101), "VALUE_OUT_OF_RANGE"),
        (
            Compare(metric="market_cap", op="lt", value=1e308, unit="trillion"),
            "VALUE_OUT_OF_RANGE",
        ),
        (CompareMetric(left="roe", op="gt", right="market_cap"), "UNIT_INCOMPATIBLE"),
    ],
)
def test_validator_rejects_invalid_conditions(db, condition, code) -> None:
    with pytest.raises(Invalid) as exc:
        validate(single(condition), choices(db))
    assert exc.value.code == code


def test_conflict_and_concept_in_or(db) -> None:
    cats = choices(db)
    a = Compare(metric="pe_ttm", op="gt", value=30)
    b = Compare(metric="pe_ttm", op="lt", value=10)
    both, _ = apply(single(a), [Add(op="add_clause", label="second", any_of=[b])])
    with pytest.raises(Invalid, match="cannot both"):
        validate(both, cats)
    with pytest.raises(Invalid, match=r"alone|own"):
        validate(
            Screen(
                clauses=[
                    Clause(
                        id="c1",
                        group="c1",
                        label="mixed",
                        any_of=[a, ConceptRef(concept="quality")],
                    )
                ]
            ),
            cats,
        )


def test_units_warnings_and_normalization(db) -> None:
    cats = choices(db)
    for c, code in [
        (Between(metric="roe", low=20, high=5), "BETWEEN_INVERTED"),
        (Compare(metric="roe", op="gt", value=0.15), "PCT_SCALE_SUSPECT"),
        (Compare(metric="debt_to_equity", op="lt", value=0.5), "LENDER_CAVEAT"),
    ]:
        assert code in {w["code"] for w in validate(single(c), cats).warnings}
    raw = single(Compare(metric="market_cap", op="gt", value=20000, unit="crore"))
    norm = validate(raw, cats).screen
    assert norm.clauses[0].any_of[0].value == 20000 * 1e7
    assert canonical(norm) == canonical(validate(norm, cats).screen)


def sql_examples():
    conditions = [ConceptRef(concept=key) for key in CATALOG.concepts]
    conditions.extend(
        [
            Rank(metric="roe", side="top", within="sector", pct=10),
            Rank(metric="pe_ttm", side="bottom", within="universe", pct=15),
            Between(metric="rsi_14", low=30, high=70),
            CompareMetric(left="close", op="gt", right="sma_200"),
            Category(field="index_codes", op="in", values=["NIFTY50"]),
            Compare(metric="market_cap", op="gt", value=1, unit="crore"),
        ]
    )
    cats = {
        "sector": {"Financial Services"},
        "market_cap_bucket": {"small", "mid", "large"},
        "index_codes": {"NIFTY50"},
        "industry": set(),
    }
    output = []
    for c in conditions:
        model = validate(single(c), cats).screen
        query = compile_screen(model, "postgresql")
        from sqlalchemy import select

        stmt = select(query.table.c.symbol).where(query.matches()).limit(model.limit)
        compiled = stmt.compile(dialect=postgresql.dialect())
        output.append(
            {
                "condition": c.model_dump(),
                "sql": str(compiled),
                "parameters": compiled.params,
            }
        )
    return output


def test_30_postgres_compilations_match_reviewed_snapshots() -> None:
    expected = json.loads((Path(__file__).parents[1] / "fixtures/sql.json").read_text())
    assert len(expected) == 30
    assert sql_examples() == expected
