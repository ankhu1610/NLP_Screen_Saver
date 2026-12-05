"""Fetch public data into a local, date-keyed cache. Never substitute fixtures for live rows."""

import hashlib
import io
import json
import logging
import math
import time
import zipfile
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pandas as pd
import yfinance as yf

from screener.catalog import CATALOG_DIR, read_yaml
from screener.config import ROOT
from screener.data.providers.base import SecurityData
from screener.db.models import FIN_FIELDS

INDEX_URL = "https://www.niftyindices.com/IndexConstituent/ind_nifty{}list.csv"
BHAV_URL = "https://nsearchives.nseindia.com/content/cm/BhavCopy_NSE_CM_0_0_0_{}_F_0000.csv.zip"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; NLScreener/1.0)"}
CACHE = ROOT / "data/raw"


class Breaker:
    """Stops a live run only when the provider keeps failing after cooling down.

    Five consecutive failures pause the run so a brief outage or rate limit can clear; the
    run stops, keeping the previous snapshot, only when failures return after three pauses.
    A single bad ticker never stops the run: its data is flagged missing and the run goes on.
    """

    def __init__(
        self,
        limit: int = 5,
        cooldowns: int = 3,
        pause: float = 120.0,
        sleep: Any = time.sleep,
    ) -> None:
        self.limit, self.cooldowns, self.pause, self.sleep = limit, cooldowns, pause, sleep
        self.consecutive = 0
        self.used = 0

    def success(self) -> None:
        self.consecutive = 0

    def failure(self) -> None:
        self.consecutive += 1
        if self.consecutive < self.limit:
            return
        if self.used >= self.cooldowns:
            raise RuntimeError(
                f"Provider failures persisted after {self.cooldowns} pauses. "
                "Previous snapshot retained."
            )
        self.used += 1
        logging.getLogger(__name__).warning(
            "%d consecutive provider failures; pausing %.0f s (pause %d of %d)",
            self.consecutive,
            self.pause,
            self.used,
            self.cooldowns,
        )
        self.sleep(self.pause)
        self.consecutive = 0


def amfi_buckets(as_of: date) -> dict[str, str]:
    """Read the most recently completed half year's AMFI classification by ISIN."""
    end = date(as_of.year, 6, 30) if as_of.month > 6 else date(as_of.year - 1, 12, 31)
    path = CACHE / ("amfi-" + end.isoformat() + ".xlsx")
    month = "Jun" if end.month == 6 else "Dec"
    filename = f"AverageMarketCapitalization{end.day}{month}{end.year}.xlsx"
    if path.exists():
        content = path.read_bytes()
    else:
        try:
            response = httpx.get(
                "https://portal.amfiindia.com/spages/" + filename,
                headers=HEADERS,
                timeout=15,
                follow_redirects=True,
            )
            response.raise_for_status()
            content = response.content
        except httpx.HTTPError:
            return {}
    if not zipfile.is_zipfile(io.BytesIO(content)):
        return {}
    sheet = pd.read_excel(io.BytesIO(content), header=None, dtype=str, engine="openpyxl")
    header = next((i for i, row in sheet.iterrows() if "ISIN" in row.values), None)
    if header is None:
        return {}
    labels = sheet.loc[header].fillna("").str.strip()
    bucket = next(
        (col for col, label in labels.items() if label.lower().startswith("categori")), None
    )
    if bucket is None:
        return {}
    isin = labels[labels == "ISIN"].index[0]
    result = {}
    for code, category in sheet.loc[header + 1 :, [isin, bucket]].itertuples(
        index=False, name=None
    ):
        value = str(category).strip().lower().split(" cap")[0]
        if isinstance(code, str) and value in {"small", "mid", "large"}:
            result[code.strip()] = value
    if result and not path.exists():
        path.write_bytes(content)
    return result


def constituents(index: str) -> pd.DataFrame:
    number = {"NIFTY500": "500", "NIFTY100": "100", "NIFTY50": "50"}[index]
    path = CACHE / (date.today().strftime("%Y-%m") + "-universe-" + number + ".csv")
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists():
        content = path.read_bytes()
    else:
        try:
            response = httpx.get(
                INDEX_URL.format(number),
                headers=HEADERS,
                timeout=12,
                follow_redirects=True,
            )
            response.raise_for_status()
            content = response.content
        except httpx.HTTPError:
            if index != "NIFTY500":
                raise
            content = (CATALOG_DIR / "universe_nifty500.csv").read_bytes()
    frame = pd.read_csv(io.BytesIO(content), dtype=str)
    required = {"Company Name", "Industry", "Symbol", "Series", "ISIN Code"}
    if (
        not required.issubset(frame.columns)
        or frame.empty
        or frame[list(required)].isna().any().any()
    ):
        raise ValueError("Constituent file is empty or missing a required NSE field")
    if not path.exists():
        path.write_bytes(content)
    return frame


def bhavcopy(day: date) -> pd.DataFrame:
    path = CACHE / (day.isoformat() + "-bhav.zip")
    path.parent.mkdir(parents=True, exist_ok=True)
    if not path.exists():
        response = httpx.get(BHAV_URL.format(day.strftime("%Y%m%d")), headers=HEADERS, timeout=15)
        response.raise_for_status()
        path.write_bytes(response.content)
    with zipfile.ZipFile(path) as archive:
        csv = next(n for n in archive.namelist() if n.lower().endswith(".csv"))
        with archive.open(csv) as stream:
            frame = pd.read_csv(stream, low_memory=False)
    fields = [
        "TradDt",
        "ISIN",
        "TckrSymb",
        "SctySrs",
        "OpnPric",
        "HghPric",
        "LwPric",
        "ClsPric",
        "TtlTradgVol",
    ]
    return frame[fields].rename(
        columns=dict(
            zip(
                fields,
                [
                    "date",
                    "isin",
                    "symbol",
                    "series",
                    "open",
                    "high",
                    "low",
                    "close",
                    "volume",
                ],
                strict=True,
            )
        )
    )


def _positive(value: Any) -> float | None:
    if value is None:
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    return number if math.isfinite(number) and number > 0 else None


def fill_missing_eps(
    rows: list[dict[str, Any]], shares_fallback: float | None = None
) -> list[dict[str, Any]]:
    """Derive missing eps_diluted from net_income when Yahoo omits statement EPS."""
    known = [
        (date.fromisoformat(row["period_end"]), sh)
        for row in rows
        if (sh := _positive(row.get("shares_out"))) is not None
    ]
    fallback = _positive(shares_fallback)
    for row in rows:
        if row.get("eps_diluted") is None and row.get("net_income") is not None:
            # Prefer current shares_fallback so EPS matches split/bonus-adjusted prices and dividends.
            shares = fallback or _positive(row.get("shares_out"))
            if shares is None and known:
                end = date.fromisoformat(row["period_end"])
                shares = min(known, key=lambda item: abs((item[0] - end).days))[1]
            if shares is not None:
                eps = float(row["net_income"]) / shares
                if math.isfinite(eps):
                    row["eps_diluted"] = eps
    return rows


def statements(
    frames: list[pd.DataFrame],
    mapping: dict[str, list[str]],
    shares_fallback: float | None = None,
) -> list[dict[str, Any]]:
    periods = sorted(set().union(*(frame.columns for frame in frames)), reverse=True)
    rows = []
    for period in periods:
        end = pd.Timestamp(period)
        row: dict[str, Any] = {
            "period_end": end.date().isoformat(),
            "fiscal_year": end.year,
            "source": "Yahoo financial statements",
        }
        for k in FIN_FIELDS:
            values = (
                f.at[label, period]
                for f in frames
                for label in mapping[k]
                if label in f.index and period in f.columns
            )
            value = next(
                (float(v) for v in values if pd.notna(v) and math.isfinite(float(v))), None
            )
            row[k] = abs(value) if k == "capex" and value is not None else value
        rows.append(row)
    return fill_missing_eps(rows, shares_fallback)


def history(tickers: list[str]) -> dict[str, pd.DataFrame]:
    output = {}
    missing = []
    directory = CACHE / date.today().isoformat()
    directory.mkdir(parents=True, exist_ok=True)

    def path(ticker: str) -> Path:
        return directory / (hashlib.sha256(ticker.encode()).hexdigest()[:20] + ".csv")

    for ticker in tickers:
        if path(ticker).exists():
            output[ticker] = pd.read_csv(path(ticker), index_col=0, parse_dates=True)
        else:
            missing.append(ticker)
    for start in range(0, len(missing), 50):
        batch = missing[start : start + 50]
        raw = yf.download(
            batch,
            period="2y",
            auto_adjust=True,
            actions=True,
            group_by="ticker",
            multi_level_index=True,
            threads=False,
            progress=False,
            timeout=12,
        )
        for ticker in batch:
            if ticker not in raw.columns.get_level_values(0):
                continue
            frame = raw[ticker].copy()
            frame.columns = [str(c).lower() for c in frame.columns]
            frame = frame.dropna(subset=["open", "high", "low", "close", "volume"])
            frame.index = pd.to_datetime(frame.index).tz_localize(None)
            if not frame.empty:
                output[ticker] = frame
                frame.to_csv(path(ticker))
        if start + 50 < len(missing):
            time.sleep(1)
    return output


def live(universe: str = "NIFTY500") -> tuple[list[SecurityData], pd.Series]:
    members = constituents(universe)
    benchmark = history(["^NSEI"]).get("^NSEI")
    if benchmark is None or benchmark.empty:
        raise RuntimeError("Yahoo returned no NIFTY 50 benchmark. Previous snapshot retained.")
    bars = history([s + ".NS" for s in members.Symbol])
    membership = {k: set(constituents(k)["ISIN Code"]) for k in ("NIFTY50", "NIFTY100")}
    last_day = benchmark.index[-1].date()
    buckets = amfi_buckets(last_day)
    try:
        bhav = bhavcopy(last_day)
    except (httpx.HTTPError, ValueError, zipfile.BadZipFile):
        bhav = pd.DataFrame()
    stocks = []
    breaker = Breaker()
    for r in members.to_dict("records"):
        symbol = str(r["Symbol"])
        ticker = symbol + ".NS"
        frame = bars.get(ticker, pd.DataFrame())
        nse = (
            bhav[(bhav["isin"] == r["ISIN Code"]) & (bhav["series"] == r["Series"])]
            if not bhav.empty
            else bhav
        )
        flags = []
        if frame.empty and not nse.empty:
            frame = nse.set_index(pd.to_datetime(nse.date))[
                ["open", "high", "low", "close", "volume"]
            ]
            flags.append(("close", "latest_unadjusted_bhavcopy", float(frame.close.iloc[-1])))
        elif not frame.empty and not nse.empty and frame.index[-1].date() == last_day:
            if abs(frame.close.iloc[-1] / nse.close.iloc[-1] - 1) > 0.005:
                flags.append(("close", "bhavcopy_difference", float(nse.close.iloc[-1])))
        cache = (
            CACHE
            / date.today().isoformat()
            / (hashlib.sha256(ticker.encode()).hexdigest()[:20] + ".json")
        )
        if cache.exists():
            data = json.loads(cache.read_text(encoding="utf-8"))
            annual_shares = data["years"][0].get("shares_out") if data["years"] else None
            fill_missing_eps(data["years"], data["shares"])
            fill_missing_eps(data["quarters"], data["shares"] or annual_shares)
        else:
            data = {
                "years": [],
                "quarters": [],
                "shares": None,
                "industry": r["Industry"],
                "cap": None,
            }
            for attempt in range(4):
                try:
                    t = yf.Ticker(ticker)
                    info = t.info
                    data.update(
                        shares=info.get("sharesOutstanding"),
                        industry=info.get("industry") or r["Industry"],
                        cap=info.get("marketCap"),
                    )
                    if info.get("financialCurrency") == "INR":
                        fields = read_yaml("yf_fields.yaml")
                        shares = info.get("sharesOutstanding")
                        years = statements(
                            [t.income_stmt, t.balance_sheet, t.cashflow],
                            fields,
                            shares_fallback=shares,
                        )
                        annual_shares = years[0].get("shares_out") if years else None
                        quarters = statements(
                            [
                                t.quarterly_income_stmt,
                                t.quarterly_balance_sheet,
                                t.quarterly_cashflow,
                            ],
                            fields,
                            shares_fallback=shares or annual_shares,
                        )
                        data.update(years=years, quarters=quarters)
                    cache.write_text(json.dumps(data, allow_nan=False), encoding="utf-8")
                    breaker.success()
                    break
                except Exception as error:
                    if (
                        "429" in str(error) or "ratelimit" in type(error).__name__.lower()
                    ) and attempt < 3:
                        time.sleep(30 * 2**attempt)
                        continue
                    logging.getLogger(__name__).warning(
                        "Financial data unavailable for %s (%s)", symbol, type(error).__name__
                    )
                    flags.append(("revenue_fy", "provider_unavailable", None))
                    breaker.failure()
                    break
            time.sleep(1)
        dividends = [
            {"ex_date": d.date().isoformat(), "amount": float(v)}
            for d, v in frame.get("dividends", pd.Series(dtype=float)).items()
            if v > 0
        ]
        stocks.append(
            SecurityData(
                symbol,
                str(r["Company Name"]),
                str(r["Industry"]),
                data["industry"],
                str(r["ISIN Code"]),
                str(r["Series"]),
                ["NIFTY500"] + [k for k, ids in membership.items() if r["ISIN Code"] in ids],
                frame,
                data["years"],
                data["quarters"],
                dividends,
                data["shares"] or (data["years"][0].get("shares_out") if data["years"] else None),
                "Yahoo / NSE",
                data["cap"],
                flags,
                buckets.get(str(r["ISIN Code"])),
            )
        )
    return stocks, benchmark.close
