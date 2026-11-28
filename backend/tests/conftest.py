import shutil
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from screener.config import Settings
from screener.data.etl.snapshot import publish
from screener.data.providers.fixture import fixture
from screener.db.session import Database
from screener.dsl.models import Clause, ConceptRef, Screen
from screener.main import create_app


@pytest.fixture(scope="session")
def template(tmp_path_factory: pytest.TempPathFactory) -> Path:
    path = tmp_path_factory.mktemp("market") / "fixture.sqlite3"
    db = Database(Settings(local_db=path, runtime_mode="local"))
    db.initialize()
    stocks, benchmark = fixture()
    publish(db, stocks, benchmark, "fixture")
    db.close()
    return path


@pytest.fixture
def db(template: Path, tmp_path: Path) -> Iterator[Database]:
    path = tmp_path / "fixture.sqlite3"
    shutil.copy2(template, path)
    cfg = Settings(
        local_db=path,
        runtime_mode="local",
        data_source="fixture",
        openai_api_key=None,
        gemini_api_key=None,
        smtp_host=None,
        unsubscribe_secret=None,
        demo_access=True,
        session_secure=False,
    )
    db = Database(cfg)
    try:
        yield db
    finally:
        db.close()


@pytest.fixture
def client(db: Database) -> Iterator[TestClient]:
    with TestClient(create_app(db.cfg)) as api:
        yield api


@pytest.fixture
def signed(client: TestClient) -> TestClient:
    res = client.post("/api/v1/auth/demo")
    assert res.status_code == 201
    client.headers.update({"X-CSRF-Token": res.json()["csrf_token"]})
    return client


@pytest.fixture
def r4() -> Screen:
    return Screen(
        clauses=[
            Clause(
                id=f"c{i}.1",
                group=f"c{i}",
                label=name.replace("_", " "),
                any_of=[ConceptRef(concept=name)],
            )
            for i, name in enumerate(("profitable", "low_debt", "revenue_growth"), 1)
        ]
    )
