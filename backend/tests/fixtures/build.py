"""Rebuild the deterministic fixture or print its canonical snapshot checksum."""

import hashlib
import json

from screener.data.etl.snapshot import build
from screener.data.providers.fixture import fixture


def snapshot_hash() -> str:
    rows, benchmark = fixture()
    result, _ = build(rows, benchmark, benchmark.index[-1].date())
    data = json.dumps(
        sorted(result, key=lambda r: r["symbol"]),
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    )
    return hashlib.sha256(data.encode()).hexdigest()


if __name__ == "__main__":
    print(snapshot_hash())
