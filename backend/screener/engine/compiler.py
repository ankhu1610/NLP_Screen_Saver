import operator
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from sqlalchemy import and_, func, literal, not_, or_, select
from sqlalchemy.dialects.postgresql import array
from sqlalchemy.sql import ColumnElement
from sqlalchemy.sql.selectable import FromClause, Subquery

from screener.catalog import CATALOG
from screener.db.models import snapshot
from screener.dsl.models import (
    Between,
    Category,
    Compare,
    CompareMetric,
    Condition,
    Rank,
    Screen,
)
from screener.dsl.validator import Invalid, signature

OPS: dict[str, Callable[[Any, Any], ColumnElement[bool]]] = {
    "gt": operator.gt,
    "gte": operator.ge,
    "lt": operator.lt,
    "lte": operator.le,
    "eq": operator.eq,
    "neq": operator.ne,
}


def member(values: list[str], dialect: str) -> ColumnElement[bool]:
    col = snapshot.c.index_codes
    if dialect == "postgresql":
        return col.bool_op("&&")(array(values))
    entries = func.json_each(col).table_valued("value")
    return (
        select(literal(1))
        .select_from(entries)
        .where(entries.c.value.in_(values))
        .correlate(snapshot)
        .exists()
    )


@dataclass
class Compiled:
    table: Subquery
    groups: dict[str, list[int]]
    ranks: dict[str, str]

    def group_flag(self, group: str) -> ColumnElement[bool]:
        return and_(*(self.table.c[f"clause_{i}"] for i in self.groups[group]))

    def matches(self) -> ColumnElement[bool]:
        return and_(self.table.c.eligible, *(self.group_flag(g) for g in self.groups))


def compile_screen(screen: Screen, dialect: str) -> Compiled:
    table = snapshot
    in_index = and_(
        table.c.market == screen.universe.market,
        member([screen.universe.index], dialect),
    )
    eligible = and_(in_index, table.c.is_stale.is_(False))
    selected: list[Any] = [
        table,
        in_index.label("in_universe"),
        eligible.label("eligible"),
    ]
    source: FromClause = table
    ranks: dict[str, ColumnElement[Any]] = {}
    rank_names = {}
    for cl in screen.clauses:
        for c in cl.any_of:
            if not isinstance(c, Rank) or signature(c) in ranks:
                continue
            col = CATALOG.column(c.metric, table)
            order = col.desc() if c.side == "top" else col.asc()
            rank = func.percent_rank().over(
                order_by=order,
                partition_by=table.c.sector if c.within == "sector" else None,
            )
            name = "rank_" + str(len(ranks))
            cte = (
                select(table.c.symbol, (rank * 100).label("percentile"))
                .where(eligible, col.is_not(None))
                .cte(name)
            )
            source = source.outerjoin(cte, table.c.symbol == cte.c.symbol)
            ranks[signature(c)] = cte.c.percentile
            rank_names[signature(c)] = name
            selected.append(cte.c.percentile.label(name))

    def expression(c: Condition) -> ColumnElement[bool]:
        if isinstance(c, Compare):
            return OPS[c.op](CATALOG.column(c.metric, table), c.value)
        if isinstance(c, Between):
            return CATALOG.column(c.metric, table).between(c.low, c.high)
        if isinstance(c, CompareMetric):
            return OPS[c.op](
                CATALOG.column(c.left, table), CATALOG.column(c.right, table) * c.factor
            )
        if isinstance(c, Rank):
            return ranks[signature(c)] <= c.pct
        if isinstance(c, Category):
            columns = {
                "sector": table.c.sector,
                "industry": table.c.industry,
                "market_cap_bucket": table.c.market_cap_bucket,
            }
            hit = (
                member(c.values, dialect)
                if c.field == "index_codes"
                else columns[c.field].in_(c.values)
            )
            return hit if c.op == "in" else not_(hit)
        raise Invalid("UNEXPANDED_CONCEPT", "Validate and expand concepts before execution.")

    groups: dict[str, list[int]] = {}
    for i, cl in enumerate(screen.clauses):
        flags = [expression(c) for c in cl.any_of]
        selected.extend(flag.label(f"condition_{i}_{j}") for j, flag in enumerate(flags))
        selected.append(or_(*flags).label(f"clause_{i}"))
        groups.setdefault(cl.group, []).append(i)
    return Compiled(select(*selected).select_from(source).subquery("evaluated"), groups, rank_names)
