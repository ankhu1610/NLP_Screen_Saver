"""Market movers: rank the latest session, or compare this week with last week.

Answers questions such as "top performing stocks of the day" or "this week's top 5 against last
week's" deterministically. The language model is not involved: detection is a fixed grammar,
and every number comes from published prices and the metrics snapshot. The answer describes
market activity only and never says whether to trade a stock.
"""

import re
from datetime import date
from itertools import pairwise
from typing import Any, Literal

from pydantic import Field
from sqlalchemy import and_, func, select

from screener.catalog import CATALOG
from screener.db import models as m
from screener.db.session import Database
from screener.dsl.models import Strict, Universe
from screener.engine.compiler import member
from screener.engine.explain import display

# --- Question detection ---------------------------------------------------------------------

Period = Literal["day", "week"]

_DAY = re.compile(
    r"\b(today|today's|todays|of the day|on the day|this session|latest session|"
    r"last session|day's|daily|intraday)\b"
)
_WEEK = re.compile(r"\b(weeks?|week's|weekly)\b")
_LEAD = re.compile(
    r"\b(best|top|biggest|leading|strongest|outperform\w*|perform\w*|gainers?|"
    r"movers?|moved|moving|rall\w*|winners?|standouts?)\b"
)
_MOVERS = re.compile(r"\b(top|biggest|leading) (gainers?|movers?|performers?)\b")
_TOP_N = re.compile(r"\btop\s+(\d{1,2})\b")
# Advice and single-stock questions belong to the regular parser.
_EXCLUDE = re.compile(
    r"\b(buy|sell|hold|recommend\w*|advi[cs]e|price target|should i)\b|\bfx\d{2}\b"
)


def movers_request(message: str) -> tuple[Period, int] | None:
    """Return the period and list length a movers question asks for, or None."""
    text = message.lower().replace("’", "'")
    if _EXCLUDE.search(text):
        return None
    week = bool(_WEEK.search(text))
    if not (_MOVERS.search(text) or ((week or _DAY.search(text)) and _LEAD.search(text))):
        return None
    count = _TOP_N.search(text)
    top = min(10, max(1, int(count[1]))) if count else (5 if week else 3)
    return ("week" if week else "day"), top


# --- Scope and data checks ------------------------------------------------------------------

# Movers answers always cover the NIFTY 50, whatever universe the current screen uses.
NIFTY50 = Universe(market="IN", index="NIFTY50")
# A one-session move larger than this usually means a split, bonus or demerger that the price
# feed has not adjusted. It matches the ETL's `large_adjusted_move` data-quality check.
SUSPECT_MOVE = 0.4


def _jumps(rows: dict[str, tuple[float, float]], days: list[str]) -> bool:
    path = [rows[d][0] for d in days if d in rows]
    return any(a > 0 and abs(b / a - 1) > SUSPECT_MOVE for a, b in pairwise(path))


def _flagged(db: Database, symbols: list[str]) -> set[str]:
    """Stocks the latest published ETL run flagged for an unadjusted-looking price move."""
    runs, issues = m.etl_runs.c, m.issues.c
    with db.app.connect() as conn:
        run = conn.scalar(
            select(runs.id)
            .where(runs.status == "published")
            .order_by(runs.finished_at.desc(), runs.data_as_of.desc())
            .limit(1)
        )
        if run is None:
            return set()
        return set(
            conn.scalars(
                select(issues.symbol).where(
                    issues.run_id == run,
                    issues.issue_code == "large_adjusted_move",
                    issues.symbol.in_(symbols),
                )
            )
        )


def _notes(suspects: list[str], incomplete: list[str], scope: str) -> list[str]:
    lines = []
    if suspects:
        lines.append(
            f"Left out of {scope}: {', '.join(suspects)}. Their prices moved more than 40% in a "
            "single session, which usually means a split, bonus or demerger that the price feed "
            "has not adjusted yet."
        )
    if incomplete:
        lines.append(
            f"Also left out for missing prices in the period: {', '.join(sorted(incomplete))}."
        )
    return ["", *lines] if lines else []


# --- Daily report ---------------------------------------------------------------------------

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
    split_suspects: list[str] = Field(default_factory=list)
    incomplete: list[str] = Field(default_factory=list)

    def summary(self) -> str:
        if not self.session or not self.lenses:
            return f"No completed market session is available for the {_index_name(self.index)}."
        head = (
            f"Market movers in the {_index_name(self.index)} for {_day(self.session)}"
            + (f" (vs {_day(self.previous_session)})" if self.previous_session else "")
            + f", {self.compared} stocks compared. {_DISCLAIMER}"
        )
        lines = [head, *_notes(self.split_suspects, self.incomplete, "these rankings")]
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


_DISCLAIMER = "These rankings describe price and volume activity only, not future returns."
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


def daily_movers(db: Database, top: int = 3, universe: Universe = NIFTY50) -> DailyMovers:
    stocks = _universe(db, universe)
    session, previous, closes = _sessions(db, list(stocks))
    values: dict[LensId, dict[str, float]] = {lens: {} for lens in _LABELS}
    # Snapshot measures span a year of prices, so a flagged move anywhere in it distorts them.
    suspects = _flagged(db, list(stocks))
    incomplete = []
    for symbol, row in stocks.items():
        today, before = (
            closes.get(symbol, {}).get(session or ""),
            closes.get(symbol, {}).get(previous or ""),
        )
        if symbol in suspects:
            continue
        if not (today and before and before[0] > 0):
            incomplete.append(symbol)
        elif abs(today[0] / before[0] - 1) > SUSPECT_MOVE:
            suspects.add(symbol)
            continue
        else:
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
        split_suspects=sorted(suspects),
        incomplete=incomplete,
    )


# --- Weekly comparison ----------------------------------------------------------------------

WeekLensId = Literal["return", "traded_value", "up_days", "volume_change"]
_WEEK_LABELS: dict[WeekLensId, str] = {
    "return": "Weekly return",
    "traded_value": "Total traded value",
    "up_days": "Most up days",
    "volume_change": "Volume vs the week before",
}


class WeekEntry(Strict):
    symbol: str
    name: str
    sector: str
    value: float
    text: str
    other_week: str


class WeekLens(Strict):
    id: WeekLensId
    label: str
    this_week: list[WeekEntry] = Field(max_length=10)
    last_week: list[WeekEntry] = Field(max_length=10)


class Climber(Strict):
    symbol: str
    name: str
    last_rank: int
    this_rank: int
    this_return: float


class WeeklyMovers(Strict):
    index: str
    week: list[str]
    previous_week: list[str]
    week_complete: bool
    compared: int
    lenses: list[WeekLens]
    in_both: list[str]
    climbers: list[Climber]
    split_suspects: list[str] = Field(default_factory=list)
    incomplete: list[str] = Field(default_factory=list)

    def summary(self) -> str:
        if not self.week or not self.previous_week or not self.lenses:
            return (
                "Two completed weeks of prices are needed for a weekly comparison in the "
                f"{_index_name(self.index)}."
            )
        this = "this week" if self.week_complete else "this week so far"
        lines = [
            f"Weekly movers in the {_index_name(self.index)}: {this} ({_span(self.week)}) vs "
            f"last week ({_span(self.previous_week)}), {self.compared} stocks compared. "
            + _DISCLAIMER,
            *_notes(self.split_suspects, self.incomplete, "the weekly comparison"),
        ]
        returns = self.lenses[0]
        for title, entries in (
            (f"Weekly return, top {len(returns.this_week)} {this}", returns.this_week),
            (f"Weekly return, top {len(returns.last_week)} last week", returns.last_week),
        ):
            lines += ["", title + ":"]
            lines += [
                f"{i}. {e.name} ({e.symbol}) {e.text} · {e.other_week}"
                for i, e in enumerate(entries, 1)
            ]
        lines.append("")
        lines.append(
            "In both weeks' top lists: " + ", ".join(self.in_both)
            if self.in_both
            else "No stock is in both weeks' top lists, so leadership changed hands."
        )
        if self.climbers:
            lines.append(
                "Biggest climbers in weekly return rank: "
                + " · ".join(
                    f"{c.symbol} #{c.last_rank} → #{c.this_rank} ({_pct(c.this_return)})"
                    for c in self.climbers
                )
            )
        for lens in self.lenses[1:]:
            lines += ["", lens.label + ":"]
            lines.append("This week: " + " · ".join(f"{e.symbol} {e.text}" for e in lens.this_week))
            lines.append("Last week: " + " · ".join(f"{e.symbol} {e.text}" for e in lens.last_week))
        return "\n".join(lines)


def weekly_movers(db: Database, top: int = 5, universe: Universe = NIFTY50) -> WeeklyMovers:
    stocks = _universe(db, universe)
    weeks, closes = _weeks(db, list(stocks))
    suspects: set[str] = set()
    incomplete: list[str] = []
    if len(weeks) == 3:
        # Every measure needs both weeks in full plus the close that each week starts from.
        needed = [weeks[2][-1], *weeks[1], *weeks[0]]
        window = sorted(d for w in weeks for d in w)
        suspects = _flagged(db, list(stocks))
        for symbol in stocks:
            rows = closes.get(symbol, {})
            if symbol in suspects:
                continue
            if _jumps(rows, window):
                suspects.add(symbol)
            elif any(d not in rows for d in needed):
                incomplete.append(symbol)
        stocks = {s: v for s, v in stocks.items() if s not in suspects and s not in incomplete}
    empty = WeeklyMovers(
        index=universe.index,
        week=[],
        previous_week=[],
        week_complete=False,
        compared=len(stocks),
        lenses=[],
        in_both=[],
        climbers=[],
    )
    if len(weeks) < 3:
        return empty
    # Each week is measured against the one before it: weeks[0] vs [1], weeks[1] vs [2].
    stats = [
        {s: _week_stats(closes.get(s, {}), weeks[i], weeks[i + 1]) for s in stocks} for i in (0, 1)
    ]
    ranks: list[dict[WeekLensId, dict[str, int]]] = [{}, {}]
    orders: list[dict[WeekLensId, list[str]]] = [{}, {}]
    for i in (0, 1):
        for lens in _WEEK_LABELS:
            scored = [s for s in stocks if lens in stats[i][s]]
            order = sorted(
                scored,
                key=lambda s: (
                    -stats[i][s][lens],
                    -stats[i][s].get("return", float("-inf")),
                    s,
                ),
            )
            orders[i][lens] = order
            ranks[i][lens] = {s: n for n, s in enumerate(order, 1)}

    def entry(lens: WeekLensId, i: int, symbol: str) -> WeekEntry:
        other = 1 - i
        value = stats[i][symbol][lens]
        label = "last week" if other == 1 else "this week"
        if lens in stats[other][symbol]:
            rank = ranks[other][lens][symbol]
            then = _week_format(lens, stats[other][symbol][lens], len(weeks[other]))
            other_text = f"{label} {then} (#{rank})"
        else:
            other_text = f"{label} no data"
        return WeekEntry(
            symbol=symbol,
            name=stocks[symbol]["name"],
            sector=stocks[symbol]["sector"],
            value=value,
            text=_week_format(lens, value, len(weeks[i])),
            other_week=other_text,
        )

    lenses = [
        WeekLens(
            id=lens,
            label=label,
            this_week=[entry(lens, 0, s) for s in orders[0][lens][:top]],
            last_week=[entry(lens, 1, s) for s in orders[1][lens][:top]],
        )
        for lens, label in _WEEK_LABELS.items()
        if orders[0][lens] and orders[1][lens]
    ]
    if not lenses or lenses[0].id != "return":
        return empty
    leaders = set(orders[0]["return"][:top]) & set(orders[1]["return"][:top])
    now, before = ranks[0]["return"], ranks[1]["return"]
    climbers = sorted(
        (s for s in now if s in before and before[s] > now[s]),
        key=lambda s: (now[s] - before[s], now[s], s),
    )[:3]
    return WeeklyMovers(
        index=universe.index,
        week=weeks[0],
        previous_week=weeks[1],
        week_complete=date.fromisoformat(weeks[0][-1]).weekday() >= 4,
        compared=len(stocks) + len(suspects) + len(incomplete),
        split_suspects=sorted(suspects),
        incomplete=incomplete,
        lenses=lenses,
        in_both=[s for s in orders[0]["return"] if s in leaders],
        climbers=[
            Climber(
                symbol=s,
                name=stocks[s]["name"],
                last_rank=before[s],
                this_rank=now[s],
                this_return=stats[0][s]["return"],
            )
            for s in climbers
        ],
    )


def _week_stats(
    rows: dict[str, tuple[float, float]], week: list[str], prior: list[str]
) -> dict[WeekLensId, float]:
    out: dict[WeekLensId, float] = {}
    days = [d for d in week if d in rows]
    if not days:
        return out
    out["traded_value"] = sum(rows[d][0] * rows[d][1] for d in days)
    base = prior[-1] if prior and prior[-1] in rows else None
    if base and week[-1] in rows and rows[base][0] > 0:
        out["return"] = (rows[week[-1]][0] / rows[base][0] - 1) * 100
        path = [rows[base][0], *(rows[d][0] for d in days)]
        out["up_days"] = float(sum(b > a for a, b in pairwise(path)))
    earlier = [rows[d][1] for d in prior if d in rows and rows[d][1] > 0]
    if earlier:
        out["volume_change"] = (sum(rows[d][1] for d in days) / len(days)) / (
            sum(earlier) / len(earlier)
        )
    return out


def _weeks(
    db: Database, symbols: list[str]
) -> tuple[list[list[str]], dict[str, dict[str, tuple[float, float]]]]:
    """Group the latest market sessions into calendar weeks, newest first (up to three)."""
    if not symbols:
        return [], {}
    p = m.prices.c
    with db.app.connect() as conn:
        dates = [
            str(d)
            for d in conn.scalars(
                select(p.trade_date)
                .where(p.symbol.in_(symbols))
                .distinct()
                .order_by(p.trade_date.desc())
                .limit(25)
            )
        ]
        weeks: list[list[str]] = []
        keys: list[tuple[int, int]] = []
        for day in dates:
            key = date.fromisoformat(day[:10]).isocalendar()[:2]
            if not keys or keys[-1] != key:
                if len(weeks) == 3:
                    break
                keys.append(key)
                weeks.append([])
            weeks[-1].insert(0, day)
        closes = _closes(conn, symbols, [d for w in weeks for d in w])
    return weeks, closes


# --- Shared data access ---------------------------------------------------------------------


def _universe(db: Database, universe: Universe) -> dict[str, dict[str, Any]]:
    snap = m.snapshot
    with db.ro.connect() as conn:
        return {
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


def _sessions(
    db: Database, symbols: list[str]
) -> tuple[str | None, str | None, dict[str, dict[str, tuple[float, float]]]]:
    """Use one market session for the whole universe, never each stock's own last trade."""
    if not symbols:
        return None, None, {}
    p = m.prices.c
    # Daily prices are readable by the application role only; these are plain SELECTs.
    with db.app.connect() as conn:
        session = conn.scalar(select(func.max(p.trade_date)).where(p.symbol.in_(symbols)))
        previous = (
            conn.scalar(
                select(func.max(p.trade_date)).where(p.symbol.in_(symbols), p.trade_date < session)
            )
            if session
            else None
        )
        closes = _closes(conn, symbols, [str(d) for d in (session, previous) if d])
    return (str(session) if session else None), (str(previous) if previous else None), closes


def _closes(
    conn: Any, symbols: list[str], days: list[str]
) -> dict[str, dict[str, tuple[float, float]]]:
    p = m.prices.c
    out: dict[str, dict[str, tuple[float, float]]] = {}
    for symbol, day, close, volume in conn.execute(
        select(p.symbol, p.trade_date, p.close, p.volume).where(
            p.symbol.in_(symbols), p.trade_date.in_(days)
        )
    ):
        if close is not None:
            out.setdefault(symbol, {})[str(day)] = (float(close), float(volume or 0))
    return out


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


def _week_format(lens: WeekLensId, value: float, sessions: int) -> str:
    if lens == "return":
        return _pct(value)
    if lens == "traded_value":
        return display(value, "avg_traded_value_20d")
    if lens == "up_days":
        return f"{value:.0f}/{sessions} up days"
    return f"{value:.2f}x"


def _pct(value: float | None) -> str:
    return "no data" if value is None else f"{value:+.2f}%"


def _day(value: str | None) -> str:
    if not value:
        return "no session"
    parsed = date.fromisoformat(value[:10])
    return f"{parsed.day} {parsed:%b %Y}"


def _span(days: list[str]) -> str:
    first, last = date.fromisoformat(days[0][:10]), date.fromisoformat(days[-1][:10])
    if first == last:
        return f"{last.day} {last:%b %Y}"
    if first.month == last.month:
        return f"{first.day}–{last.day} {last:%b %Y}"
    return f"{first.day} {first:%b} – {last.day} {last:%b %Y}"


def _index_name(index: str) -> str:
    return index.replace("NIFTY", "NIFTY ")
