"""Rebuild the deterministic fixture or print its canonical snapshot checksum."""

import hashlib
import json
from typing import Any

from screener.data.etl.snapshot import build
from screener.data.providers.fixture import fixture

# Floats are compared to 10 significant digits. Platforms sum the same numbers in a different
# order, so the last binary digit can differ (Windows and Linux disagreed in the 16th digit of
# one 20-day average). Ten digits still detects any real change to the fixture or its metrics.
DIGITS = 10


def canonical(value: Any) -> Any:
    if isinstance(value, float):
        return float(f"{value:.{DIGITS}g}")
    if isinstance(value, dict):
        return {k: canonical(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [canonical(v) for v in value]
    return value


def snapshot_hash() -> str:
    rows, benchmark = fixture()
    result, _ = build(rows, benchmark, benchmark.index[-1].date())
    data = json.dumps(
        canonical(sorted(result, key=lambda r: r["symbol"])),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(data.encode()).hexdigest()


if __name__ == "__main__":
    print(snapshot_hash())
