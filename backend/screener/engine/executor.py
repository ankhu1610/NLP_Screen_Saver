from collections import defaultdict
from typing import Any

from sqlalchemy import ColumnElement, Connection, and_, case, func, select

from screener.catalog import CATALOG
from screener.core.metrics import ZERO_RESULTS
from screener.db import models as m
from screener.db.session import Database
from screener.dsl.models import (
    Between,
    Compare,
    CompareMetric,
    Rank,
    Remove,
    Screen,
    SetLevel,
    Strict,
)
from screener.dsl.patches import apply
from screener.dsl.validator import Invalid, validate
from screener.engine.compiler import Compiled, compile_screen
from screener.engine.explain import Explanation, explanation


class Row(Strict):
    symbol: str
    name: str
    sector: str
    values: dict[str, float | None]
    explanation: Explanation


class Step(Strict):
    group: str
    label: str
    remaining: int
    failed: int
    missing: int


class Diagnostics(Strict):
    universe: int
    eligible: int
    stale: int
    funnel: list[Step]


class Relaxation(Strict):
    label: str
    count: int
    patch: Remove | SetLevel


class Result(Strict):
    screen: Screen
    rows: list[Row]
    total: int
    page: int
    page_size: int
    data_as_of: str | None
    diagnostics: Diagnostics
    warnings: list[dict[str, str]]
    columns: list[str]
    relaxations: list[Relaxation]


def choices(db: Database) -> dict[str, set[str]]:
    with db.ro.connect() as conn:
        return category_values(conn)


def category_values(conn: Connection) -> dict[str, set[str]]:
    return {
        "sector": set(conn.scalars(select(m.snapshot.c.sector).distinct()))
        | {"Financial Services"},
        "industry": set(conn.scalars(select(m.snapshot.c.industry).distinct())),
        "index_codes": {"NIFTY50", "NIFTY100", "NIFTY500"},
        "market_cap_bucket": {"large", "mid", "small"},
    }


def columns(screen: Screen) -> list[str]:
    used = []
    for cl in screen.clauses:
        for c in cl.any_of:
            if isinstance(c, (Compare, Between, Rank)):
                used.append(c.metric)
            elif isinstance(c, CompareMetric):
                used.extend([c.left, c.right])
    return list(
        dict.fromkeys(["market_cap", *used, *(s.metric for s in screen.sort), *screen.columns])
    )


def annual_rows(conn: Connection, symbols: list[str]) -> dict[str, list[dict[str, Any]]]:
    series: dict[str, list[dict[str, Any]]] = defaultdict(list)
    if symbols:
        for r in conn.execute(
            select(
                m.annual.c.symbol,
                m.annual.c.fiscal_year,
                m.annual.c.revenue,
                m.annual.c.net_income,
            )
            .where(m.annual.c.symbol.in_(symbols))
            .order_by(m.annual.c.fiscal_year)
        ).mappings():
            series[r["symbol"]].append(dict(r))
    return series


def funnel(conn: Connection, query: Compiled, screen: Screen) -> tuple[Diagnostics, str | None]:
    tab = query.table

    def count(expr: Any) -> Any:
        return func.coalesce(func.sum(case((expr, 1), else_=0)), 0)

    fields = [
        count(tab.c.in_universe),
        count(tab.c.eligible),
        func.max(tab.c.price_as_of),
    ]
    so_far: ColumnElement[bool] = tab.c.eligible
    groups = list(query.groups.items())
    for group, _ in groups:
        flag = query.group_flag(group)
        fields.extend([count(and_(so_far, flag.is_(False))), count(and_(so_far, flag.is_(None)))])
        so_far = and_(so_far, flag)
    row = conn.execute(select(*fields).select_from(tab)).one()
    remaining = row[1]
    steps = []
    for i, (group, indices) in enumerate(groups):
        failed, missing = row[3 + 2 * i : 5 + 2 * i]
        remaining -= failed + missing
        steps.append(
            Step(
                group=group,
                label=screen.clauses[indices[0]].label,
                remaining=remaining,
                failed=failed,
                missing=missing,
            )
        )
    return Diagnostics(universe=row[0], eligible=row[1], stale=row[0] - row[1], funnel=steps), row[
        2
    ]


def execute(
    db: Database,
    screen: Screen,
    page: int = 1,
    page_size: int = 20,
    *,
    relax: bool = True,
) -> Result:
    with db.ro.connect() as conn:
        cats = category_values(conn)
        checked = validate(screen, cats)
        screen = checked.screen
        compiled = compile_screen(screen, db.ro.dialect.name)
        table = compiled.table
        keys = columns(screen)
        order = [
            (
                CATALOG.column(s.metric, table).asc()
                if s.direction == "asc"
                else CATALOG.column(s.metric, table).desc()
            ).nulls_last()
            for s in screen.sort
        ]
        size = max(1, min(200, page_size))
        offset = (max(1, page) - 1) * size
        diagnostics, date = funnel(conn, compiled, screen)
        total = diagnostics.funnel[-1].remaining if diagnostics.funnel else diagnostics.eligible
        raw = [
            dict(r)
            for r in conn.execute(
                select(table)
                .where(compiled.matches())
                .order_by(*order, table.c.symbol)
                .limit(max(0, min(size, screen.limit - offset)))
                .offset(offset)
            ).mappings()
        ]
        series = annual_rows(conn, [r["symbol"] for r in raw])
        rows = [
            Row(
                symbol=r["symbol"],
                name=r["name"],
                sector=r["sector"],
                values={k: r[k] for k in keys},
                explanation=explanation(screen, compiled, r, series.get(r["symbol"], [])),
            )
            for r in raw
        ]
        suggestions = []
        if relax and total < 3:
            remaining_queries = 16
            for group, indices in compiled.groups.items():
                cl = screen.clauses[indices[0]]
                options: list[Remove | SetLevel] = [Remove(op="remove_group", group=group)]
                if cl.origin.startswith("concept:") and not cl.origin.endswith("@lenient"):
                    options.insert(0, SetLevel(op="set_level", group=group, level="lenient"))
                for patch in options:
                    if not remaining_queries:
                        break
                    remaining_queries -= 1
                    change, _ = apply(screen, [patch])
                    candidate = compile_screen(validate(change, cats).screen, db.ro.dialect.name)
                    n = (
                        conn.scalar(
                            select(func.count())
                            .select_from(candidate.table)
                            .where(candidate.matches())
                        )
                        or 0
                    )
                    if n > total:
                        label = ("Relax " if isinstance(patch, SetLevel) else "Remove ") + cl.label
                        suggestions.append(Relaxation(label=label, count=n, patch=patch))
    if total == 0:
        ZERO_RESULTS.inc()
    return Result(
        screen=screen,
        rows=rows,
        total=total,
        page=page,
        page_size=size,
        data_as_of=date,
        columns=keys,
        diagnostics=diagnostics,
        warnings=checked.warnings,
        relaxations=sorted(suggestions, key=lambda x: -x.count)[:3],
    )


def explain_symbol(db: Database, screen: Screen, symbol: str) -> Explanation:
    with db.ro.connect() as conn:
        normalized = validate(screen, category_values(conn)).screen
        compiled = compile_screen(normalized, db.ro.dialect.name)
        row = (
            conn.execute(select(compiled.table).where(compiled.table.c.symbol == symbol))
            .mappings()
            .first()
        )
        if row is None:
            raise Invalid("UNKNOWN_STOCK", "No security matches that symbol.", "symbol")
        evidence = explanation(
            normalized, compiled, dict(row), annual_rows(conn, [symbol]).get(symbol, [])
        )
        if evidence.matched:
            order = [
                (
                    CATALOG.column(k.metric, compiled.table).asc()
                    if k.direction == "asc"
                    else CATALOG.column(k.metric, compiled.table).desc()
                ).nulls_last()
                for k in normalized.sort
            ]
            visible = (
                select(compiled.table.c.symbol)
                .where(compiled.matches())
                .order_by(*order, compiled.table.c.symbol)
                .limit(normalized.limit)
                .subquery()
            )
            if not conn.scalar(
                select(func.count()).select_from(visible).where(visible.c.symbol == symbol)
            ):
                return evidence.model_copy(
                    update={
                        "summary": evidence.summary
                        + f" Its sorted position falls outside the first {normalized.limit} rows."
                    }
                )
        return evidence


def all_symbols(db: Database, screen: Screen) -> list[str]:
    validated = validate(screen, choices(db)).screen
    compiled = compile_screen(validated, db.ro.dialect.name)
    order = [
        (
            CATALOG.column(s.metric, compiled.table).asc()
            if s.direction == "asc"
            else CATALOG.column(s.metric, compiled.table).desc()
        ).nulls_last()
        for s in validated.sort
    ]
    with db.ro.connect() as conn:
        return list(
            conn.scalars(
                select(compiled.table.c.symbol)
                .where(compiled.matches())
                .order_by(*order, compiled.table.c.symbol)
                .limit(validated.limit)
            )
        )
