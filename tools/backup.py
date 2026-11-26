"""Write a PostgreSQL custom-format backup of application records to a new file."""

import argparse
import os
import subprocess
from datetime import UTC, datetime
from pathlib import Path

TABLES = (
    "users",
    "sessions",
    "personal_tokens",
    "conversations",
    "saved_screens",
    "screen_runs",
    "alerts",
    "alert_events",
    "alert_delivery_leases",
    "notifications",
    "idempotency_keys",
    "llm_calls",
    "audit_log",
)
ROOT = Path(__file__).resolve().parents[1]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", type=Path)
    directory = parser.parse_args().directory.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / datetime.now(UTC).strftime("screener-app-%Y%m%dT%H%M%S%fZ.dump")
    temporary = path.with_suffix(".part")
    command = [
        "docker",
        "compose",
        "exec",
        "-T",
        "db",
        "pg_dump",
        "--format=custom",
        "--data-only",
        "--no-owner",
        "--username=screener_owner",
        "--dbname=screener",
    ]
    command.extend("--table=public." + table for table in TABLES)
    try:
        with temporary.open("xb") as output:
            if os.name != "nt":
                temporary.chmod(0o600)
            subprocess.run(command, cwd=ROOT, stdout=output, check=True)
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)
    print(path)


if __name__ == "__main__":
    main()
