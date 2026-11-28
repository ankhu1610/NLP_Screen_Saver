"""Start an isolated fixture server for browser verification."""

import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

import uvicorn
from screener.config import Settings
from screener.data.etl.cli import run_job
from screener.db.session import Database
from screener.main import create_app


class UnavailableProvider:
    def complete(self, system: str, dynamic: str) -> tuple[str, dict[str, int]]:
        raise ConnectionError("Provider unavailable in offline browser tests")


if __name__ == "__main__":
    cfg = Settings(
        local_db=Path(os.environ["NL_E2E_DB"]),
        runtime_mode="local",
        data_source="fixture",
        openai_api_key=None,
        gemini_api_key=None,
        demo_access=True,
        session_secure=False,
        smtp_host=None,
        log_level="WARNING",
    )
    db = Database(cfg)
    db.initialize()
    run_job(db, "publish", "fixture", force=True)
    db.close()
    server = uvicorn.Server(
        uvicorn.Config(
            create_app(cfg, UnavailableProvider()),
            host="127.0.0.1",
            port=int(os.environ.get("E2E_PORT", "8816")),
            log_level="warning",
        )
    )
    stop = os.getenv("NL_E2E_STOP_FILE")
    if stop:

        def stop_when_requested() -> None:
            while not Path(stop).exists():
                time.sleep(0.2)
            server.should_exit = True

        threading.Thread(target=stop_when_requested, daemon=True).start()
    server.run()
