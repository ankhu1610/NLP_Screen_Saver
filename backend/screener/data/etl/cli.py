import argparse
import json
import time
from typing import Any

from sqlalchemy import insert

from screener.alerts.jobs import evaluate
from screener.config import Settings
from screener.core.metrics import ETL_LATENCY, ETL_STATUS
from screener.data.etl.snapshot import CORE, build, publish
from screener.data.providers.fixture import fixture
from screener.db import models as m
from screener.db.session import Database, now, uid


def run_job(
    db: Database,
    job: str,
    source: str,
    day: int = 1,
    universe: str = "NIFTY500",
    force: bool = False,
) -> dict[str, Any]:
    if job == "alerts":
        return {"events": evaluate(db)}
    started = time.monotonic()
    try:
        if source == "fixture":
            stocks, benchmark = fixture(day)
        else:
            from screener.data.providers.live import live

            stocks, benchmark = live(universe)
        if job in {"quality", "derive"}:
            rows, issues = build(stocks, benchmark, benchmark.index[-1].date())
            return {
                "job": job,
                "rows": len(rows),
                "issues": len(issues),
                "data_as_of": benchmark.index[-1].date().isoformat(),
            }
        report = publish(
            db,
            stocks,
            benchmark,
            source,
            job=job,
            force=force or job == "fundamentals",
            universe=universe,
        )
        ETL_STATUS.labels(job, report["status"]).inc()
        if report["status"] == "published":
            evaluate(db)
        return report
    except Exception as exc:
        ETL_STATUS.labels(job, "failed").inc()
        with db.writer().begin() as conn:
            conn.execute(
                insert(m.etl_runs).values(
                    id=uid(),
                    job=job,
                    started_at=now(),
                    finished_at=now(),
                    status="failed",
                    rows_written=0,
                    data_as_of=None,
                    source=source,
                    coverage={},
                    errors=[type(exc).__name__],
                )
            )
        raise
    finally:
        ETL_LATENCY.labels(job).observe(time.monotonic() - started)


def main() -> None:
    cli = argparse.ArgumentParser()
    cli.add_argument("action", choices=["run"])
    cli.add_argument(
        "job",
        choices=[
            "prices",
            "fundamentals",
            "universe",
            "derive",
            "quality",
            "publish",
            "alerts",
        ],
    )
    cli.add_argument("--source", choices=["fixture", "live"], default=None)
    cli.add_argument("--universe", choices=["NIFTY50", "NIFTY100", "NIFTY500"], default="NIFTY500")
    cli.add_argument("--day", type=int, choices=[1, 2], default=1)
    cli.add_argument("--force", action="store_true")
    cli.add_argument("--min-core-coverage", type=float, default=0, metavar="PERCENT")
    args = cli.parse_args()
    cfg = Settings()
    db = Database(cfg)
    try:
        db.initialize()
        report = run_job(
            db,
            args.job,
            args.source or cfg.data_source,
            args.day,
            args.universe,
            args.force,
        )
        print(json.dumps(report, indent=2))
        if report.get("status") == "blocked" or any(
            report.get("coverage", {}).get(key, 0) < args.min_core_coverage for key in CORE
        ):
            raise SystemExit(1)
    finally:
        db.close()


if __name__ == "__main__":
    main()
