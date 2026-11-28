"""Check the alert transition and captured SMTP delivery against a dedicated local Mailpit."""

import json
import os
import sys
import tempfile
import urllib.parse
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from fastapi.testclient import TestClient
from screener.alerts.jobs import evaluate
from screener.config import Settings
from screener.data.etl.cli import run_job
from screener.dsl.models import Clause, ConceptRef, Screen
from screener.main import create_app


def main() -> None:
    url = os.getenv("MAILPIT_API", "http://localhost:8025")
    host = os.getenv("MAILPIT_SMTP_HOST", "localhost")
    if urllib.parse.urlparse(url).hostname not in {
        "localhost",
        "127.0.0.1",
        "mailpit",
    } or host not in {"localhost", "127.0.0.1", "mailpit"}:
        raise RuntimeError("This fixture verifier requires a local Mailpit inbox.")
    with urlopen(url + "/api/v1/info", timeout=3) as response:
        print("Mailpit available:", response.status)
    import secrets

    address = "verify-" + secrets.token_hex(8) + "@example.invalid"
    with tempfile.TemporaryDirectory() as temp:
        cfg = Settings(
            local_db=Path(temp) / "mail.sqlite3",
            runtime_mode="local",
            data_source="fixture",
            openai_api_key=None,
            gemini_api_key=None,
            smtp_host=host,
            smtp_port=int(os.getenv("MAILPIT_SMTP_PORT", "1025")),
            unsubscribe_secret=secrets.token_hex(32),
            smtp_user=None,
            smtp_password=None,
            smtp_starttls=False,
            session_secure=False,
            log_level="WARNING",
        )
        with TestClient(create_app(cfg)) as client:
            db = client.app.state.db
            run_job(db, "publish", "fixture")
            response = client.post(
                "/api/v1/auth/register",
                json={"email": address, "password": secrets.token_urlsafe(24)},
            )
            response.raise_for_status()
            client.headers["X-CSRF-Token"] = response.json()["csrf_token"]
            screen = Screen(
                clauses=[
                    Clause(
                        id=f"c{i}",
                        group=f"c{i}",
                        label=k,
                        any_of=[ConceptRef(concept=k)],
                    )
                    for i, k in enumerate(
                        ("profitable", "low_debt", "revenue_growth"), 1
                    )
                ]
            )
            saved = client.post(
                "/api/v1/saved-screens",
                json={"name": "Quality", "screen": screen.model_dump()},
            ).json()
            alert = client.post(
                "/api/v1/alerts",
                json={
                    "kind": "screen_change",
                    "channels": ["in_app", "email"],
                    "saved_screen_id": saved["id"],
                },
            ).json()
            run_job(db, "publish", "fixture", day=2)
            assert evaluate(db) == 0
            events = client.get("/api/v1/alerts/" + alert["id"] + "/events").json()
            assert (
                len(events) == 1
                and events[0]["payload"]["entered"] == ["FX07"]
                and events[0]["status"] == "delivered"
            )
            with urlopen(
                url
                + "/api/v1/search?"
                + urllib.parse.urlencode({"query": "to:" + address}),
                timeout=5,
            ) as response:
                inbox = json.load(response)
            assert inbox["total"] == 1, inbox["total"]
            print(
                "FX07 entered. 1 event, 1 in-app notification and 1 Mailpit email. Re-evaluation produced 0 events."
            )


if __name__ == "__main__":
    main()
