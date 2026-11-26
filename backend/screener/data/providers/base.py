from dataclasses import dataclass, field
from typing import Any

import pandas as pd


@dataclass
class SecurityData:
    symbol: str
    name: str
    sector: str
    industry: str
    isin: str
    series: str
    indices: list[str]
    bars: pd.DataFrame
    annual: list[dict[str, Any]]
    quarters: list[dict[str, Any]]
    dividends: list[dict[str, Any]]
    shares: float | None
    source: str
    provider_cap: float | None = None
    flags: list[tuple[str, str, float | None]] = field(default_factory=list)
    amfi_bucket: str | None = None
