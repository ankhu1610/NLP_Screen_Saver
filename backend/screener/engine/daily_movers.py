"""Daily movers: rank the latest market session across several price and volume measures.

Answers questions such as "top performing stocks of the day" deterministically. The language
model is not involved: detection is a fixed grammar, and every number comes from published
prices and the metrics snapshot. The answer describes market activity only and never says
whether to trade a stock.
"""

import re
from datetime import date
from typing import Literal

from pydantic import Field
from sqlalchemy import and_, func, select

from screener.catalog import CATALOG
from screener.db import models as m
from screener.db.session import Database
from screener.dsl.models import Strict, Universe
from screener.engine.compiler import member
from screener.engine.explain import display

# --- Question detection ---------------------------------------------------------------------

_DAY = re.compile(
    r"\b(today|today's|todays|of the day|on the day|this session|latest session|"
    r"last session|day's|daily|intraday)\b"
)
_LEAD = re.compile(
    r"\b(best|top|biggest|leading|strongest|outperform\w*|perform\w*|gainers?|"
    r"movers?|moved|moving|rall\w*|winners?|standouts?)\b"
)
_MOVERS = re.compile(r"\b(top|biggest|leading) (gainers?|movers?|performers?)\b")
# Advice and single-stock questions belong to the regular parser.
_EXCLUDE = re.compile(
    r"\b(buy|sell|hold|recommend\w*|advi[cs]e|price target|should i)\b|\bfx\d{2}\b"
)


def asks_for_daily_movers(message: str) -> bool:
    text = message.lower().replace("’", "'")
    if _EXCLUDE.search(text):
        return False
    return bool(_MOVERS.search(text) or (_DAY.search(text) and _LEAD.search(text)))


# --- Report model ---------------------------------------------------------------------------

LensId = Literal["day_gain", "traded_value", "volume_surge", "near_high", "momentum_1m", "trend"]
_SNAPSHOT_METRICS = (
    "volume_ratio_20d",
    "pct_below_52w_high",
    "return_1m",
    "price_vs_sma200",
    "rsi_14",
)


class Mover(Strict):
    symbol: str
    name: str
    sector: str
    value: float
    text: str


class Lens(Strict):
    id: LensId
    label: str
    movers: list[Mover] = Field(max_length=10)


class BroadMover(Strict):
    symbol: str
    name: str
    sector: str
    score: float = Field(ge=0, le=100)
    measures: int
    change_pct: float | None
    rsi_14: float | None


class DailyMovers(Strict):
    index: str
    session: str | None
    previous_session: str | None
    compared: int
    broad: list[BroadMover]
    lenses: list[Lens]

    def summary(self) -> str:
        if not self.session or not self.lenses:
            return f"No completed market session is available for the {_index_name(self.index)}."
        head = (
            f"Market movers in the {_index_name(self.index)} for {_day(self.session)}"
            + (f" (vs {_day(self.previous_session)})" if self.previous_session else "")
            + f", {self.compared} stocks compared. These rankings describe price and volume"
            " activity only, not future returns."
        )
        lines = [head]
        if self.broad:
            lines.append("")
            lines.append("Strong across several measures (average percentile):")
            for b in self.broad:
                extra = [f"day {_pct(b.change_pct)}"] if b.change_pct is not None else []
                if b.rsi_14 is not None:
                    extra.append(
                        f"RSI {b.rsi_14:.0f}" + (" (overbought zone)" if b.rsi_14 >= 70 else "")
                    )
                lines.append(
                    f"• {b.name} ({b.symbol}) · {b.score:.0f} across {b.measures} measures · "
                    + " · ".join(extra)
                )
        for lens in self.lenses:
            lines.append("")
            lines.append(lens.label + ":")
            lines.append(" · ".join(f"{mv.symbol} {mv.text}" for mv in lens.movers))
        return "\n".join(lines)


# --- Calculation ----------------------------------------------------------------------------

_LABELS: dict[LensId, str] = {
    "day_gain": "Biggest gain on the day",
    "traded_value": "Highest traded value on the day",
    "volume_surge": "Unusual volume vs 20-day average",
    "near_high": "Closest to 52-week high",
    "momentum_1m": "Strongest 1-month return",
    "trend": "Furthest above 200-day average",
}
_SNAPSHOT_LENSES: tuple[tuple[LensId, str], ...] = (
    ("volume_surge", "volume_ratio_20d"),
    ("near_high", "pct_below_52w_high"),
    ("momentum_1m", "return_1m"),
    ("trend", "price_vs_sma200"),
)
# Lenses where a lower value is the stronger reading.
_ASCENDING: set[LensId] = {"near_high"}


def daily_movers(db: Database, universe: Universe, top: int = 3) -> DailyMovers:
    snap = m.snapshot
    with db.ro.connect() as conn:
        stocks = {
            r["symbol"]: dict(r)
            for r in conn.execute(
                select(
                    snap.c.symbol,
                    snap.c.name,
                    snap.c.sector,
                    *(CATALOG.column(k, snap) for k in _SNAPSHOT_METRICS),
                ).where(
                    and_(
                        snap.c.market == universe.market,
                        member([universe.index], db.ro.dialect.name),
                        snap.c.is_stale.is_(False),
                    )
                )
            ).mappings()
        }
    session, previous, closes = _sessions(db, list(stocks))
    values: dict[LensId, dict[str, float]] = {lens: {} for lens in _LABELS}
    for symbol, row in stocks.items():
        today, before = (
            closes.get(symbol, {}).get(session or ""),
            closes.get(symbol, {}).get(previous or ""),
        )
        if today and before and before[0] > 0:
            values["day_gain"][symbol] = (today[0] / before[0] - 1) * 100
        if today:
            values["traded_value"][symbol] = today[0] * today[1]
        for lens, metric in _SNAPSHOT_LENSES:
            if row[metric] is not None:
                values[lens][symbol] = float(row[metric])

    lenses = []
    percentiles: dict[str, list[float]] = {}
    for lens, scores in values.items():
        if not scores:
            continue
        ordered = sorted(scores, key=lambda s: (scores[s] if lens in _ASCENDING else -scores[s], s))
        for position, symbol in enumerate(ordered):
            share = 1.0 if len(ordered) == 1 else 1 - position / (len(ordered) - 1)
            percentiles.setdefault(symbol, []).append(share * 100)
        lenses.append(
            Lens(
                id=lens,
                label=_LABELS[lens],
                movers=[
                    Mover(
                        symbol=s,
                        name=stocks[s]["name"],
                        sector=stocks[s]["sector"],
                        value=scores[s],
                        text=_format(lens, scores[s]),
                    )
                    for s in ordered[:top]
                ],
            )
        )
    needed = max(1, (len(lenses) + 1) // 2 + 1)
    ranked = sorted(
        (s for s, p in percentiles.items() if len(p) >= needed),
        key=lambda s: (-sum(percentiles[s]) / len(percentiles[s]), s),
    )
    broad = [
        BroadMover(
            symbol=s,
            name=stocks[s]["name"],
            sector=stocks[s]["sector"],
            score=round(sum(percentiles[s]) / len(percentiles[s]), 1),
            measures=len(percentiles[s]),
            change_pct=values["day_gain"].get(s),
            rsi_14=stocks[s]["rsi_14"],
        )
        for s in ranked[:top]
    ]
    return DailyMovers(
        index=universe.index,
        session=session,
        previous_session=previous,
        compared=len(stocks),
        broad=broad,
        lenses=lenses,
    )


def _sessions(
    db: Database, symbols: list[str]
) -> tuple[str | None, str | None, dict[str, dict[str, tuple[float, float]]]]:
    """Use one market session for the whole universe, never each stock's own last trade."""
    if not symbols:
        return None, None, {}
    p = m.prices.c
    # Daily prices are readable by the application role only; this is a plain SELECT.
    with db.app.connect() as conn:
        session = conn.scalar(select(func.max(p.trade_date)).where(p.symbol.in_(symbols)))
        previous = (
            conn.scalar(
                select(func.max(p.trade_date)).where(p.symbol.in_(symbols), p.trade_date < session)
            )
            if session
            else None
        )
        closes: dict[str, dict[str, tuple[float, float]]] = {}
        for symbol, day, close, volume in conn.execute(
            select(p.symbol, p.trade_date, p.close, p.volume).where(
                p.symbol.in_(symbols), p.trade_date.in_([d for d in (session, previous) if d])
            )
        ):
            if close is not None:
                closes.setdefault(symbol, {})[str(day)] = (float(close), float(volume or 0))
    return (str(session) if session else None), (str(previous) if previous else None), closes


# --- Formatting -----------------------------------------------------------------------------


def _format(lens: LensId, value: float) -> str:
    if lens == "day_gain":
        return _pct(value)
    if lens == "traded_value":
        return display(value, "avg_traded_value_20d")
    if lens == "volume_surge":
        return f"{value:.2f}x avg"
    if lens == "near_high":
        return "at high" if value <= 0.05 else f"{value:.1f}% below"
    return _pct(value)


def _pct(value: float | None) -> str:
    return "no data" if value is None else f"{value:+.2f}%"


def _day(value: str | None) -> str:
    if not value:
        return "no session"
    parsed = date.fromisoformat(value[:10])
    return f"{parsed.day} {parsed:%b %Y}"


def _index_name(index: str) -> str:
    return index.replace("NIFTY", "NIFTY ")
