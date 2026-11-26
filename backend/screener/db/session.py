import sqlite3
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    URL,
    Connection,
    Engine,
    Table,
    create_engine,
    event,
    inspect,
    select,
)
from sqlalchemy.pool import NullPool

from screener.catalog import CATALOG
from screener.config import Settings
from screener.db import models as m


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def uid() -> str:
    return uuid4().hex


def owned(table: Table, user_id: str) -> Any:
    return select(table).where(table.c.user_id == user_id)


def one(conn: Connection, query: Any) -> dict[str, Any] | None:
    row = conn.execute(query).mappings().first()
    return dict(row) if row else None


class Database:
    def __init__(self, cfg: Settings) -> None:
        self.cfg = cfg
        self.etl: Engine | None
        if cfg.runtime_mode == "local":
            cfg.local_db.parent.mkdir(parents=True, exist_ok=True)
            url = URL.create("sqlite", database=str(cfg.local_db))
            self.app = create_engine(url, connect_args={"timeout": 8})
            self.etl = self.app
            self.ro = create_engine(url, poolclass=NullPool)
            event.listen(self.app, "connect", self._sqlite_init)
            event.listen(self.ro, "connect", self._sqlite_ro)
            event.listen(self.ro, "begin", lambda conn: conn.exec_driver_sql("BEGIN"))
        else:

            def connect(secret: Any) -> Engine:
                if not secret:
                    raise ValueError("Compose database connection is missing")
                return create_engine(
                    secret.get_secret_value(),
                    pool_pre_ping=True,
                    connect_args={"connect_timeout": cfg.health_timeout_seconds},
                )

            self.app = connect(cfg.database_url_app)
            self.ro = connect(cfg.database_url_ro).execution_options(
                isolation_level="REPEATABLE READ"
            )
            self.etl = connect(cfg.database_url_etl) if cfg.database_url_etl else None

    @staticmethod
    def _sqlite_init(conn: sqlite3.Connection, _: Any) -> None:
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=8000")

    @staticmethod
    def _sqlite_ro(conn: sqlite3.Connection, _: Any) -> None:
        conn.execute("PRAGMA query_only=ON")
        # Initialize the read-only JSON virtual table before installing the relation allowlist.
        conn.execute("SELECT value FROM json_each('[]')").fetchall()
        allowed = {"metrics_snapshot", "financials_annual", "json_each"}

        def authorize(
            action: int,
            table: str | None,
            column: str | None,
            schema: str | None,
            trigger: str | None,
        ) -> int:
            if action == sqlite3.SQLITE_READ and table not in allowed:
                return sqlite3.SQLITE_DENY
            return sqlite3.SQLITE_OK

        conn.set_authorizer(authorize)

    def initialize(self) -> None:
        if self.cfg.runtime_mode == "local":
            m.metadata.create_all(self.app)
        CATALOG.check_columns(
            {c["name"] for c in inspect(self.app).get_columns("metrics_snapshot")}
        )

    def writer(self) -> Engine:
        if self.etl is None:
            raise RuntimeError("This process has no market-data writer connection")
        return self.etl

    def close(self) -> None:
        for engine in {self.app, self.etl, self.ro} - {None}:
            if engine is not None:
                engine.dispose()
