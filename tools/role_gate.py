"""Verify database-role grants in the Compose worker against the installed schema."""

from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from sqlalchemy import select, update
from sqlalchemy.exc import DBAPIError
from screener.config import Settings
from screener.db import models as m
from screener.db.session import Database


def main() -> None:
    db = Database(Settings())
    if db.cfg.runtime_mode != "compose":
        raise SystemExit("This check requires the PostgreSQL service roles.")
    try:
        with db.ro.connect() as conn:
            assert (
                conn.exec_driver_sql("SHOW default_transaction_read_only").scalar()
                == "on"
            )
            assert conn.exec_driver_sql("SHOW statement_timeout").scalar() == "2s"
        for engine, stmt in [
            (db.ro, select(m.users.c.id).limit(0)),
            (
                db.ro,
                update(m.snapshot)
                .where(m.snapshot.c.symbol == "")
                .values(is_stale=True),
            ),
            (
                db.app,
                update(m.snapshot)
                .where(m.snapshot.c.symbol == "")
                .values(is_stale=True),
            ),
            (db.writer(), select(m.users.c.id).limit(0)),
        ]:
            with engine.connect() as conn:
                try:
                    conn.execute(stmt)
                except DBAPIError as error:
                    assert error.orig.sqlstate in {"25006", "42501"}
                else:
                    raise AssertionError(
                        "The service role accepted a prohibited operation."
                    )
        print("PostgreSQL role restrictions and two-second statement timeout verified.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
