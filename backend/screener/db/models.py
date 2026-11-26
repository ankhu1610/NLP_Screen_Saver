from typing import Any

from sqlalchemy import (
    JSON,
    Boolean,
    Column,
    Float,
    ForeignKey,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import ARRAY

from screener.catalog import CATALOG

metadata = MetaData()


def key(name: str = "id") -> Column[Any]:
    return Column(name, String, primary_key=True)


def field(name: str, typ: Any = String, *, nullable: bool = False) -> Column[Any]:
    return Column(name, typ, nullable=nullable)


def ref(name: str, dest: str, *, nullable: bool = False, pk: bool = False) -> Column[Any]:
    return Column(
        name,
        String,
        ForeignKey(dest, ondelete="CASCADE"),
        nullable=nullable,
        primary_key=pk,
    )


securities = Table(
    "securities",
    metadata,
    key("symbol"),
    field("name"),
    field("isin"),
    field("sector"),
    field("industry"),
    field("series"),
    field("market"),
    field("is_active", Boolean),
)
membership = Table(
    "index_membership",
    metadata,
    ref("symbol", "securities.symbol", pk=True),
    key("index_code"),
    field("as_of"),
)
prices = Table(
    "prices_daily",
    metadata,
    ref("symbol", "securities.symbol", pk=True),
    key("trade_date"),
    *(field(n, Float) for n in ["open", "high", "low", "close", "volume"]),
    field("source"),
)
index_prices = Table(
    "index_prices_daily",
    metadata,
    key("index_code"),
    key("trade_date"),
    field("close", Float),
)
FIN_FIELDS = (
    "revenue",
    "operating_income",
    "ebit",
    "ebitda",
    "interest_expense",
    "net_income",
    "eps_diluted",
    "total_assets",
    "current_assets",
    "current_liabilities",
    "total_debt",
    "cash",
    "total_equity",
    "cfo",
    "capex",
    "shares_out",
)


def statements(name: str) -> Table:
    return Table(
        name,
        metadata,
        ref("symbol", "securities.symbol", pk=True),
        key("period_end"),
        field("fiscal_year", Integer),
        *(field(n, Float, nullable=True) for n in FIN_FIELDS),
        field("source"),
    )


annual = statements("financials_annual")
quarterly = statements("financials_quarterly")
dividends = Table(
    "dividends",
    metadata,
    ref("symbol", "securities.symbol", pk=True),
    key("ex_date"),
    field("amount", Float),
)
snapshot = Table(
    "metrics_snapshot",
    metadata,
    key("symbol"),
    field("name"),
    field("sector"),
    field("industry"),
    field("market"),
    field("index_codes", JSON().with_variant(ARRAY(String()), "postgresql")),
    field("market_cap_bucket"),
    field("price_as_of"),
    field("fundamentals_as_of", nullable=True),
    field("ttm_as_of", nullable=True),
    field("fy_label", nullable=True),
    field("is_stale", Boolean),
    field("source"),
    field("ttm_source"),
    *(field(metric, Float, nullable=True) for metric in CATALOG.metrics),
)
etl_runs = Table(
    "etl_runs",
    metadata,
    key(),
    field("job"),
    field("started_at"),
    field("finished_at"),
    field("status"),
    field("rows_written", Integer),
    field("data_as_of", nullable=True),
    field("coverage", JSON),
    field("errors", JSON),
    field("source"),
)
issues = Table(
    "dq_issues",
    metadata,
    key(),
    ref("run_id", "etl_runs.id"),
    field("symbol"),
    field("metric_id"),
    field("issue_code"),
    field("value", Float, nullable=True),
)
users = Table(
    "users",
    metadata,
    key(),
    Column("email", String, nullable=False, unique=True),
    field("password_hash"),
    field("is_admin", Boolean),
    field("is_demo", Boolean),
    field("created_at"),
)
sessions = Table(
    "sessions",
    metadata,
    key(),
    ref("user_id", "users.id"),
    field("csrf"),
    field("created_at"),
    field("last_seen"),
)
tokens = Table(
    "personal_tokens",
    metadata,
    key(),
    ref("user_id", "users.id"),
    field("name"),
    field("scope"),
    Column("digest", String, nullable=False, unique=True),
    field("created_at"),
)
conversations = Table(
    "conversations",
    metadata,
    key(),
    ref("user_id", "users.id"),
    field("title"),
    field("screen", JSON),
    field("history", JSON),
    field("messages", JSON),
    field("revision", Integer),
    field("created_at"),
    field("updated_at"),
)
saved = Table(
    "saved_screens",
    metadata,
    key(),
    ref("user_id", "users.id"),
    field("name"),
    field("description"),
    field("screen", JSON),
    field("dsl_version"),
    field("catalog_version"),
    field("source_text", Text),
    field("created_at"),
    field("updated_at"),
    UniqueConstraint("user_id", "name"),
)
runs = Table(
    "screen_runs",
    metadata,
    key(),
    ref("saved_screen_id", "saved_screens.id"),
    field("data_as_of"),
    field("symbols", JSON),
    field("result_hash"),
    field("total", Integer),
    field("ran_at"),
    UniqueConstraint("saved_screen_id", "data_as_of"),
)
alerts = Table(
    "alerts",
    metadata,
    key(),
    ref("user_id", "users.id"),
    field("kind"),
    ref("saved_screen_id", "saved_screens.id", nullable=True),
    field("symbol", nullable=True),
    field("condition", JSON, nullable=True),
    field("channels", JSON),
    field("cooldown_days", Integer),
    field("is_active", Boolean),
    field("last_state", Boolean, nullable=True),
    field("last_fired_at", nullable=True),
    field("created_at"),
)
events = Table(
    "alert_events",
    metadata,
    key(),
    ref("alert_id", "alerts.id"),
    field("data_as_of"),
    field("payload", JSON),
    field("status"),
    field("delivered_at", nullable=True),
    UniqueConstraint("alert_id", "data_as_of"),
)
delivery_leases = Table(
    "alert_delivery_leases",
    metadata,
    ref("event_id", "alert_events.id", pk=True),
    field("token"),
    field("expires_at"),
)
notifications = Table(
    "notifications",
    metadata,
    key(),
    ref("user_id", "users.id"),
    ref("alert_event_id", "alert_events.id", nullable=True),
    field("title"),
    field("body", Text),
    field("read_at", nullable=True),
    field("created_at"),
    UniqueConstraint("alert_event_id"),
)
requests = Table(
    "idempotency_keys",
    metadata,
    ref("user_id", "users.id", pk=True),
    key("operation"),
    key("key"),
    field("digest"),
    field("response", JSON),
)
llm_calls = Table(
    "llm_calls",
    metadata,
    key(),
    field("message_hash"),
    field("model"),
    field("prompt_version"),
    field("input_tokens", Integer),
    field("cached_tokens", Integer),
    field("output_tokens", Integer),
    field("latency_ms", Integer),
    field("outcome"),
    field("errors", JSON),
    field("created_at"),
)
audits = Table(
    "audit_log",
    metadata,
    key(),
    ref("user_id", "users.id", nullable=True),
    field("action"),
    field("created_at"),
)
