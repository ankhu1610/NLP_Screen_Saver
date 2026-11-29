import shutil
import sqlite3
from pathlib import Path

import httpx
import pytest
from pydantic import SecretStr

from screener.data import release
from screener.data.release import SnapshotError, install, package, verify

API = "https://api.github.com/repos/owner/repo/releases/tags/" + release.TAG
ASSET_URL = "https://api.github.com/repos/owner/repo/releases/assets/7"


@pytest.fixture(autouse=True)
def small_universe(monkeypatch) -> None:
    # The fixture's NIFTY 50 has 12 companies; the production threshold is 45 of 50.
    monkeypatch.setattr(release, "MIN_STOCKS", 10)


def live_copy(db, folder: Path) -> Path:
    """A packaged copy of the fixture database whose latest run is marked as live data."""
    source = folder / "source.sqlite3"
    shutil.copy2(db.cfg.local_db, source)
    with sqlite3.connect(source) as conn:
        conn.execute("UPDATE etl_runs SET source = 'live' WHERE status = 'published'")
    return source


def github(asset: bytes | None, seen: list[httpx.Request]) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if str(request.url) == API:
            if asset is None:
                return httpx.Response(404)
            return httpx.Response(200, json={"assets": [{"name": release.ASSET, "url": ASSET_URL}]})
        if str(request.url) == ASSET_URL:
            return httpx.Response(200, content=asset)
        return httpx.Response(404)

    return httpx.Client(transport=httpx.MockTransport(handler))


def settings(db, target: Path, **extra):
    return db.cfg.model_copy(
        update={"local_db": target, "data_snapshot_repo": "owner/repo", **extra}
    )


def published_source(path: Path) -> str:
    with sqlite3.connect(path) as conn:
        return conn.execute(
            "SELECT source FROM etl_runs WHERE status = 'published' "
            "ORDER BY finished_at DESC LIMIT 1"
        ).fetchone()[0]


def test_package_refuses_a_fixture_database(db, tmp_path) -> None:
    with pytest.raises(SnapshotError, match="not live data"):
        package(db.cfg.local_db, tmp_path / "out.sqlite3")


def test_package_writes_one_verified_file(db, tmp_path) -> None:
    out = tmp_path / "out.sqlite3"
    info = package(live_copy(db, tmp_path), out)
    assert info["data_as_of"] == "2026-11-20" and info["stocks"] >= 10
    assert info["sessions"] >= release.MIN_SESSIONS
    assert not (tmp_path / "out.sqlite3-wal").exists()


def test_verify_rejects_too_few_stocks_and_unreadable_files(db, tmp_path, monkeypatch) -> None:
    out = tmp_path / "out.sqlite3"
    package(live_copy(db, tmp_path), out)
    monkeypatch.setattr(release, "MIN_STOCKS", 45)
    with pytest.raises(SnapshotError, match="NIFTY 50 stocks"):
        verify(out)
    junk = tmp_path / "junk.sqlite3"
    junk.write_bytes(b"not a database")
    with pytest.raises(SnapshotError):
        verify(junk)


def test_install_uses_the_downloaded_live_snapshot(db, tmp_path) -> None:
    packed = tmp_path / "packed.sqlite3"
    package(live_copy(db, tmp_path), packed)
    target = tmp_path / "site" / "app.sqlite3"
    seen: list[httpx.Request] = []
    cfg = settings(db, target, data_snapshot_token=SecretStr("read-only-test-token"))
    assert install(cfg, github(packed.read_bytes(), seen)) == "live"
    assert published_source(target) == "live"
    assert all(r.headers["Authorization"] == "Bearer read-only-test-token" for r in seen)
    assert not target.with_name(target.name + ".download").exists()


@pytest.mark.parametrize("problem", ["missing_release", "fixture_asset", "corrupt_asset"])
def test_install_falls_back_to_the_fixture_when_the_snapshot_is_unusable(
    db, tmp_path, problem
) -> None:
    asset = {
        "missing_release": None,
        "fixture_asset": Path(db.cfg.local_db).read_bytes(),
        "corrupt_asset": b"not a database",
    }[problem]
    target = tmp_path / "site" / "app.sqlite3"
    assert install(settings(db, target), github(asset, [])) == "fixture"
    assert published_source(target) == "fixture"


def test_install_without_a_valid_repository_never_calls_the_network(db, tmp_path) -> None:
    for repo in (None, "../../evil", "owner/repo?x=1"):
        seen: list[httpx.Request] = []
        target = tmp_path / "site" / "app.sqlite3"
        cfg = settings(db, target, data_snapshot_repo=repo)
        assert install(cfg, github(b"", seen)) == "fixture"
        assert seen == []


def test_package_enforces_the_minimum_number_of_stocks(db, tmp_path) -> None:
    source = live_copy(db, tmp_path)
    info = package(source, tmp_path / "ok.sqlite3", min_total=40)
    assert info["total"] == 40 and info["stocks"] >= 10
    with pytest.raises(SnapshotError, match="only 40 stocks published, need 450"):
        package(source, tmp_path / "small.sqlite3", min_total=450)


def test_nifty500_rows_are_not_counted_as_nifty50(db, tmp_path) -> None:
    source = live_copy(db, tmp_path)
    with sqlite3.connect(source) as conn:
        conn.execute("UPDATE metrics_snapshot SET index_codes = '[\"NIFTY500\"]'")
    with pytest.raises(SnapshotError, match="only 0 NIFTY 50 stocks"):
        package(source, tmp_path / "out.sqlite3")
