"""Independent scalar reference for the indicators that use exponential smoothing."""

import itertools


def ema(values: list[float], alpha: float) -> list[float]:
    result = [values[0]]
    for value in values[1:]:
        result.append(alpha * value + (1 - alpha) * result[-1])
    return result


def reference(close: list[float], high: list[float], low: list[float]) -> dict[str, float]:
    gains = [max(b - a, 0) for a, b in itertools.pairwise(close)]
    losses = [max(a - b, 0) for a, b in itertools.pairwise(close)]
    gain, loss = ema(gains, 1 / 14)[-1], ema(losses, 1 / 14)[-1]
    line = [a - b for a, b in zip(ema(close, 2 / 13), ema(close, 2 / 27), strict=True)]
    ranges = [high[0] - low[0]] + [
        max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        for i in range(1, len(close))
    ]
    return {
        "sma_50": sum(close[-50:]) / 50,
        "sma_200": sum(close[-200:]) / 200,
        "macd_hist": line[-1] - ema(line, 0.2)[-1],
        "rsi_14": 100 * gain / (gain + loss) if gain + loss else float("nan"),
        "atr_14_pct": 100 * ema(ranges, 1 / 14)[-1] / close[-1],
    }
