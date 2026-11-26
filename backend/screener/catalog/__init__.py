from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, ConfigDict
from sqlalchemy.sql.elements import ColumnElement
from sqlalchemy.sql.selectable import FromClause

from screener.config import ROOT

CATALOG_DIR = ROOT / "catalog"


def read_yaml(name: str) -> Any:
    return yaml.safe_load((CATALOG_DIR / name).read_text(encoding="utf-8"))


class Metric(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    id: str
    label: str
    group: str
    unit: str
    period: str
    formula: str
    source: str
    valid_range: tuple[float | None, float | None]
    decimals: int
    higher_is_better: bool | None
    synonyms: list[str]
    caveats: list[dict[str, str]] = []


class Catalog:
    def __init__(self, directory: Path = CATALOG_DIR) -> None:
        raw = yaml.safe_load((directory / "metrics.yaml").read_text(encoding="utf-8"))
        self.version = str(raw["version"])
        entries = [Metric.model_validate(item) for item in raw["metrics"]]
        self.metrics = {entry.id: entry for entry in entries}
        if len(self.metrics) != len(entries):
            raise ValueError("Duplicate catalog metric")
        self.concepts = read_yaml("concepts.yaml")["concepts"]

    def column(self, metric: str, table: FromClause) -> ColumnElement[Any]:
        if metric not in self.metrics:
            raise ValueError("Unknown catalog column")
        return table.c[metric]

    def check_columns(self, names: set[str]) -> None:
        missing = self.metrics.keys() - names
        if missing:
            raise RuntimeError("Missing snapshot columns: " + ", ".join(sorted(missing)))


CATALOG = Catalog()
