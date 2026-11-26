from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Op = Literal["gt", "gte", "lt", "lte", "eq", "neq"]
Level = Literal["lenient", "default", "strict"]
Index = Literal["NIFTY50", "NIFTY100", "NIFTY500"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, allow_inf_nan=False)


class Compare(Strict):
    kind: Literal["compare"] = "compare"
    metric: str
    op: Op
    value: float
    unit: str | None = None


class Between(Strict):
    kind: Literal["between"] = "between"
    metric: str
    low: float
    high: float
    unit: str | None = None


class CompareMetric(Strict):
    kind: Literal["compare_metric"] = "compare_metric"
    left: str
    op: Op
    right: str
    factor: float = 1


class Rank(Strict):
    kind: Literal["rank"] = "rank"
    metric: str
    within: Literal["universe", "sector"]
    side: Literal["top", "bottom"]
    pct: float = Field(ge=1, le=50)


class Category(Strict):
    kind: Literal["category"] = "category"
    field: Literal["sector", "industry", "market_cap_bucket", "index_codes"]
    op: Literal["in", "not_in"]
    values: list[str] = Field(min_length=1, max_length=30)


class ConceptRef(Strict):
    kind: Literal["concept"] = "concept"
    concept: str
    level: Level = "default"


Condition = Annotated[
    Compare | Between | CompareMetric | Rank | Category | ConceptRef,
    Field(discriminator="kind"),
]


class DraftClause(Strict):
    label: str = Field(min_length=1, max_length=120)
    any_of: list[Condition] = Field(min_length=1, max_length=4)


class Clause(DraftClause):
    id: str = Field(pattern=r"^c[1-9][0-9]*(\.[1-9][0-9]*)?$")
    group: str = Field(pattern=r"^c[1-9][0-9]*$")
    origin: str = "user"


class Universe(Strict):
    market: Literal["IN"] = "IN"
    index: Index = "NIFTY500"


class SortKey(Strict):
    metric: str
    direction: Literal["asc", "desc"]


class Screen(Strict):
    dsl_version: Literal["1.0"] = "1.0"
    universe: Universe = Universe()
    clauses: list[Clause] = Field(default_factory=list, max_length=12)
    sort: list[SortKey] = Field(
        default_factory=lambda: [SortKey(metric="market_cap", direction="desc")],
        max_length=3,
    )
    limit: int = Field(default=50, ge=1, le=200)
    columns: list[str] = Field(default_factory=list, max_length=10)


class Add(DraftClause):
    op: Literal["add_clause"]


class Remove(Strict):
    op: Literal["remove_group"]
    group: str


class Replace(DraftClause):
    op: Literal["replace_group"]
    group: str


class SetLevel(Strict):
    op: Literal["set_level"]
    group: str
    level: Level


class SetUniverse(Strict):
    op: Literal["set_universe"]
    index: Index


class SetSort(Strict):
    op: Literal["set_sort"]
    sort: list[SortKey] = Field(min_length=1, max_length=3)


class SetLimit(Strict):
    op: Literal["set_limit"]
    limit: int = Field(ge=1, le=200)


class AddColumns(Strict):
    op: Literal["add_columns"]
    columns: list[str] = Field(min_length=1, max_length=10)


class Reset(Strict):
    op: Literal["reset"]


class RemoveCaveat(Strict):
    op: Literal["remove_caveat"]
    group: str


Patch = Annotated[
    Add
    | Remove
    | Replace
    | SetLevel
    | SetUniverse
    | SetSort
    | SetLimit
    | AddColumns
    | Reset
    | RemoveCaveat,
    Field(discriminator="op"),
]
