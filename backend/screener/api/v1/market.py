from typing import Annotated, Any, Literal

from fastapi import APIRouter, BackgroundTasks, HTTPException, Query, Request
from pydantic import ConfigDict, Field
from sqlalchemy import select

from screener.api.v1.accounts import address
from screener.api.v1.types import DataStatus, PricePoint, Statement, Stock
from screener.catalog import CATALOG, Metric
from screener.core.auth import audit, rate, require
from screener.data.etl.snapshot import data_status
from screener.db import models as m
from screener.db.session import one
from screener.dsl.models import Screen, Strict
from screener.engine.executor import Result, execute, explain_symbol
from screener.engine.explain import Explanation
from screener.nlp.models import ParseResult

router = APIRouter()


class RunInput(Strict):
    model_config = ConfigDict(
        json_schema_extra={"examples": [{"screen": {"limit": 5}, "page_size": 5}]}
    )
    screen: Screen
    page: int = Field(default=1, ge=1, le=10000)
    page_size: int = Field(default=20, ge=1, le=200)


class ExplainInput(Strict):
    screen: Screen
    symbol: str = Field(min_length=1, max_length=80)


class ParseInput(Strict):
    message: str = Field(min_length=1, max_length=500)
    screen: Screen = Screen()


@router.get("/metrics", response_model=list[Metric])
def metrics(request: Request) -> list[Metric]:
    rate(request, "catalog:" + address(request), 60, 60)
    return list(CATALOG.metrics.values())


@router.get("/concepts")
def concepts(request: Request) -> dict[str, Any]:
    rate(request, "catalog:" + address(request), 60, 60)
    return CATALOG.concepts


@router.post("/screens/run", response_model=Result)
def run(body: RunInput, request: Request) -> Result:
    a = require(request)
    rate(request, "run:" + a.id, 120, 60)
    return execute(request.app.state.db, body.screen, body.page, body.page_size)


@router.post("/screens/explain", response_model=Explanation)
def explain(body: ExplainInput, request: Request) -> Explanation:
    a = require(request)
    rate(request, "explain:" + a.id, 120, 60)
    return explain_symbol(request.app.state.db, body.screen, body.symbol.upper())


@router.post("/screens/parse", response_model=ParseResult)
def parse(body: ParseInput, request: Request) -> ParseResult:
    a = require(request)
    rate(request, "language:" + a.id, 20, 60)
    rate(
        request,
        "language-day:" + a.id,
        request.app.state.db.cfg.llm_daily_cap_per_user,
        86400,
    )
    return request.app.state.parser.parse(body.message, body.screen)[0]


@router.get("/data/status", response_model=DataStatus)
def status(request: Request) -> Any:
    require(request)
    return data_status(request.app.state.db)


@router.get("/stocks", response_model=list[Stock])
def search(request: Request, q: Annotated[str, Query(max_length=100)] = "") -> Any:
    require(request)
    with request.app.state.db.app.connect() as conn:
        query = select(m.snapshot).where(
            m.snapshot.c.symbol.icontains(q, autoescape=True)
            | m.snapshot.c.name.icontains(q, autoescape=True)
        )
        return [
            as_stock(dict(r))
            for r in conn.execute(query.order_by(m.snapshot.c.symbol).limit(50)).mappings()
        ]


def as_stock(row: dict[str, Any]) -> Stock:
    return Stock(
        **{
            k: row[k]
            for k in (
                "symbol",
                "name",
                "sector",
                "source",
                "price_as_of",
                "fundamentals_as_of",
            )
        },
        metrics={k: row[k] for k in CATALOG.metrics},
    )


@router.get("/stocks/{symbol}", response_model=Stock)
def stock(symbol: str, request: Request) -> Stock:
    require(request)
    with request.app.state.db.app.connect() as conn:
        row = one(conn, select(m.snapshot).where(m.snapshot.c.symbol == symbol.upper()))
        if not row:
            raise HTTPException(404, "Stock not found.")
        return as_stock(row)


@router.get("/stocks/{symbol}/prices", response_model=list[PricePoint])
def prices(
    symbol: str, request: Request, range: Literal["1m", "3m", "6m", "1y", "2y"] = "1y"
) -> Any:
    stock(symbol, request)
    with request.app.state.db.app.connect() as conn:
        points = list(
            conn.execute(
                select(m.prices.c.trade_date, m.prices.c.close)
                .where(m.prices.c.symbol == symbol.upper())
                .order_by(m.prices.c.trade_date)
            )
        )
        values = [r.close for r in points]
        return [
            PricePoint(
                date=r.trade_date,
                close=r.close,
                sma_50=sum(values[i - 49 : i + 1]) / 50 if i >= 49 else None,
                sma_200=sum(values[i - 199 : i + 1]) / 200 if i >= 199 else None,
            )
            for i, r in enumerate(points)
        ][-{"1m": 21, "3m": 63, "6m": 126, "1y": 252, "2y": 504}[range] :]


@router.get("/stocks/{symbol}/financials", response_model=list[Statement])
def financials(symbol: str, request: Request) -> Any:
    stock(symbol, request)
    with request.app.state.db.app.connect() as conn:
        return [
            dict(r)
            for r in conn.execute(
                select(m.annual.c.fiscal_year, m.annual.c.revenue, m.annual.c.net_income)
                .where(m.annual.c.symbol == symbol.upper())
                .order_by(m.annual.c.fiscal_year)
            ).mappings()
        ]


@router.post("/admin/etl/{job}", status_code=202)
def trigger(
    job: Literal["prices", "fundamentals", "universe", "derive", "quality", "publish", "alerts"],
    request: Request,
    tasks: BackgroundTasks,
) -> dict[str, str]:
    a = require(request, write=True)
    if not a.is_admin:
        raise HTTPException(403, "Administrator access required.")
    with request.app.state.db.app.begin() as conn:
        audit(conn, a.id, "etl_" + job)
    if request.app.state.db.cfg.runtime_mode == "compose":
        request.app.state.cache.redis.rpush("etl:jobs", job)
    else:
        from screener.data.etl.cli import run_job

        tasks.add_task(run_job, request.app.state.db, job, request.app.state.db.cfg.data_source)
    return {"status": "queued", "job": job}
