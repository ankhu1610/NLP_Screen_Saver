import os

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    generate_latest,
    multiprocess,
)


def scrape() -> bytes:
    if not os.getenv("PROMETHEUS_MULTIPROC_DIR"):
        return generate_latest()
    registry = CollectorRegistry()
    multiprocess.MultiProcessCollector(registry)  # type: ignore[no-untyped-call]  # upstream signature
    return generate_latest(registry)


PARSES = Counter("screener_parse_outcome", "Validated parser attempts", ["mode", "outcome"])
CLARIFICATIONS = Counter("screener_clarification", "Clarifications returned")
ZERO_RESULTS = Counter("screener_zero_result", "Screens returning zero matches")
TOKENS = Counter("screener_llm_tokens", "Provider token usage", ["type"])
PARSE_LATENCY = Histogram("screener_llm_latency_seconds", "Parse attempt latency", ["mode"])
ETL_LATENCY = Histogram("screener_etl_job_duration_seconds", "End-to-end ETL duration", ["job"])
ETL_STATUS = Counter("screener_etl_job_status", "ETL job outcomes", ["job", "status"])
SNAPSHOT_AGE = Gauge(
    "screener_snapshot_age_hours",
    "Age of the most recent closing date",
    multiprocess_mode="mostrecent",
)
