from typing import Any

import numpy as np
import pandas as pd


def technical(bars: pd.DataFrame, benchmark: pd.Series) -> dict[str, Any]:
    close = bars.close.astype(float)
    last = float(close.iloc[-1])
    ret = np.log(close).diff()
    change = close.diff()
    gains = change.clip(lower=0).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    losses = (-change.clip(upper=0)).ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    rsi = 100 * gains / (gains + losses)
    sma50, sma200 = close.rolling(50).mean(), close.rolling(200).mean()
    macd = close.ewm(span=12, adjust=False).mean() - close.ewm(span=26, adjust=False).mean()
    ranges = pd.concat(
        [
            bars.high - bars.low,
            (bars.high - close.shift()).abs(),
            (bars.low - close.shift()).abs(),
        ],
        axis=1,
    ).max(axis=1)
    atr = ranges.ewm(alpha=1 / 14, adjust=False, min_periods=14).mean()
    high, low = bars.high.tail(252), bars.low.tail(252)
    crosses = ((sma50 > sma200) & (sma50.shift() <= sma200.shift())).tail(252).to_numpy()
    positions = np.flatnonzero(crosses)
    aligned = pd.concat([ret, np.log(benchmark).diff()], axis=1, join="inner").dropna().tail(252)
    variance = aligned.iloc[:, 1].var()
    beta = (
        aligned.iloc[:, 0].cov(aligned.iloc[:, 1]) / variance
        if len(aligned) >= 200 and variance > 0
        else None
    )
    result = {
        "close": last,
        "sma_50": sma50.iloc[-1],
        "sma_200": sma200.iloc[-1],
        "price_vs_sma200": 100 * (last / sma200.iloc[-1] - 1),
        "rsi_14": rsi.iloc[-1],
        "macd_hist": (macd - macd.ewm(span=9, adjust=False).mean()).iloc[-1],
        "atr_14_pct": 100 * atr.iloc[-1] / last,
        "volatility_1y": ret.rolling(252).std().iloc[-1] * np.sqrt(252) * 100,
        "beta_1y": beta,
        "pct_below_52w_high": 100 * (1 - last / high.max()),
        "pct_above_52w_low": 100 * (last / low.min() - 1),
        "days_since_52w_high": len(high)
        - 1
        - int(np.flatnonzero(high.to_numpy() == high.max())[-1]),
        "days_since_golden_cross": len(crosses) - 1 - int(positions[-1])
        if positions.size
        else None,
        "volume_ratio_20d": bars.volume.iloc[-1] / bars.volume.rolling(20).mean().iloc[-1]
        if bars.volume.tail(20).sum() > 0
        else None,
        "avg_traded_value_20d": (close * bars.volume).rolling(20).mean().iloc[-1],
    }
    for name, sessions in [
        ("return_1m", 21),
        ("return_3m", 63),
        ("return_6m", 126),
        ("return_1y", 252),
    ]:
        result[name] = (
            100 * (last / close.iloc[-sessions - 1] - 1) if len(close) > sessions else None
        )
    if len(close) < 252:
        for key in ("pct_below_52w_high", "pct_above_52w_low", "days_since_52w_high"):
            result[key] = None
    return result
