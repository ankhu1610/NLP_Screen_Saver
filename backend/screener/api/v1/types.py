from pydantic import Field

from screener.dsl.models import Clause, Screen, Strict


class SavedScreen(Strict):
    id: str
    user_id: str
    name: str
    description: str
    source_text: str
    screen: Screen
    dsl_version: str
    catalog_version: str
    created_at: str
    updated_at: str


class AlertRecord(Strict):
    id: str
    user_id: str
    kind: str
    saved_screen_id: str | None
    symbol: str | None
    condition: Clause | None
    channels: list[str]
    cooldown_days: int
    is_active: bool
    last_state: bool | None
    last_fired_at: str | None
    created_at: str


class Notification(Strict):
    id: str
    user_id: str
    alert_event_id: str | None
    title: str
    body: str
    read_at: str | None
    created_at: str


class Run(Strict):
    id: str
    job: str
    started_at: str
    finished_at: str
    status: str
    rows_written: int
    data_as_of: str | None
    coverage: dict[str, float]
    errors: list[str]
    source: str


class Issue(Strict):
    id: str
    run_id: str
    symbol: str
    metric_id: str
    issue_code: str
    value: float | None


class DataStatus(Strict):
    source: str
    data_as_of: str | None
    universe_size: int
    coverage: dict[str, float]
    runs: list[Run]
    issues: list[Issue]


class PricePoint(Strict):
    date: str
    close: float
    sma_50: float | None
    sma_200: float | None


class Statement(Strict):
    fiscal_year: int
    revenue: float | None
    net_income: float | None


class Stock(Strict):
    symbol: str
    name: str
    sector: str
    source: str
    price_as_of: str
    fundamentals_as_of: str | None
    metrics: dict[str, float | None]


class Turn(Strict):
    role: str
    text: str
    intent: str | None = None
    diff: list[str] = Field(default_factory=list)
    unsupported: list[str] = Field(default_factory=list)


class Conversation(Strict):
    id: str
    title: str
    screen: Screen
    messages: list[Turn]
    revision: int
    created_at: str
    updated_at: str


class Health(Strict):
    status: str
    checks: dict[str, str]
    data_as_of: str | None
