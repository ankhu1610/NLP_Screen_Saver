import argparse
import signal
import tempfile
import time
from pathlib import Path

from apscheduler.schedulers.blocking import BlockingScheduler
from prometheus_client import start_http_server

from screener.alerts.operations import inspect_operations
from screener.config import Settings
from screener.core.state import State
from screener.data.etl.cli import run_job
from screener.db.session import Database

HEARTBEAT = Path(tempfile.gettempdir()) / "nl-screener-worker.heartbeat"


def main() -> None:
    args = argparse.ArgumentParser()
    args.add_argument("--check", action="store_true")
    if args.parse_args().check:
        raise SystemExit(
            0 if HEARTBEAT.is_file() and time.time() - HEARTBEAT.stat().st_mtime < 45 else 1
        )
    cfg = Settings()
    db = Database(cfg)
    db.initialize()
    state = State(cfg)
    metrics_server = start_http_server(9101)[0] if cfg.runtime_mode == "compose" else None
    scheduler = BlockingScheduler(
        timezone="Asia/Kolkata",
        job_defaults={"coalesce": True, "max_instances": 1, "misfire_grace_time": 1800},
    )

    def task(job: str) -> None:
        run_job(db, job, cfg.data_source)

    def heartbeat() -> None:
        HEARTBEAT.touch()
        if state.redis is not None:
            job = state.redis.lpop("etl:jobs")
            if job in {
                "prices",
                "fundamentals",
                "universe",
                "derive",
                "quality",
                "publish",
                "alerts",
            }:
                scheduler.add_job(task, args=[job])

    scheduler.add_job(inspect_operations, "interval", minutes=15, args=[db, state])
    scheduler.add_job(heartbeat, "interval", seconds=10)
    scheduler.add_job(task, "cron", day_of_week="mon-fri", hour=18, minute=45, args=["prices"])
    scheduler.add_job(task, "cron", day_of_week="mon-fri", hour=19, minute=15, args=["alerts"])
    scheduler.add_job(task, "cron", day_of_week="sun", hour=10, args=["fundamentals"])
    scheduler.add_job(task, "cron", day=1, hour=9, args=["universe"])
    signal.signal(signal.SIGTERM, lambda *_: scheduler.shutdown(wait=True))
    HEARTBEAT.touch()
    try:
        scheduler.start()
    finally:
        if metrics_server is not None:
            metrics_server.shutdown()
            metrics_server.server_close()
        db.close()


if __name__ == "__main__":
    main()
