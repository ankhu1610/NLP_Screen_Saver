"""Ship real NIFTY 50 data to a free host as one checked SQLite file.

`package` runs in the nightly GitHub Actions job after the live NIFTY 50 publish. It copies the
database into a single compact file and refuses to ship it unless the checks below pass.

`install` runs when the web service starts. It downloads that file from the repository's
release, checks it again, and falls back to the synthetic fixture when anything is wrong, so
the site always starts. It prints the data source the app must run with ("live" or "fixture")
on stdout; every other message goes to stderr.
"""

import argparse
import json
import os
import re
import sqlite3
import sys
from datetime import date
from pathlib import Path
from typing import Any

import httpx

from screener.config import Settings

TAG = "nifty50-data"
ASSET = "nifty50.sqlite3"
MIN_STOCKS = 45  # of 50; a few constituents may lack data on a given night
MIN_SESSIONS = 15  # the weekly comparison needs three calendar weeks of prices
MAX_BYTES = 200 * 1024 * 1024
_REPO = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")


class SnapshotError(Exception):
    """The snapshot is missing, unreadable or fails a check."""


def verify(path: Path, min_total: int = 0) -> dict[str, Any]:
    """Check that a file is a published live database covering the NIFTY 50 and summarise it.

    `min_total` sets how many stocks the whole snapshot must hold (450 for the NIFTY 500 run).
    """
    if not path.is_file() or path.stat().st_size == 0:
        raise SnapshotError(f"{path} is missing or empty")
    try:
        conn = sqlite3.connect(f"file:{path.as_posix()}?mode=ro", uri=True)
    except sqlite3.Error as exc:
        raise SnapshotError(f"{path} cannot be opened: {exc}") from exc
    try:
        if conn.execute("PRAGMA quick_check").fetchone() != ("ok",):
            raise SnapshotError("integrity check failed")
        run = conn.execute(
            "SELECT source, data_as_of FROM etl_runs WHERE status = 'published' "
            "ORDER BY finished_at DESC, data_as_of DESC LIMIT 1"
        ).fetchone()
        if run is None:
            raise SnapshotError("no published run")
        source, as_of = run
        if source != "live":
            raise SnapshotError(f"latest published run uses {source} data, not live data")
        # Exact list membership: a text match on NIFTY50 would also count every NIFTY500 row.
        stocks = conn.execute(
            "SELECT COUNT(*) FROM metrics_snapshot WHERE EXISTS "
            "(SELECT 1 FROM json_each(index_codes) WHERE value = 'NIFTY50')"
        ).fetchone()[0]
        sessions = conn.execute("SELECT COUNT(DISTINCT trade_date) FROM prices_daily").fetchone()[0]
        total = conn.execute("SELECT COUNT(*) FROM metrics_snapshot").fetchone()[0]
    except sqlite3.Error as exc:
        raise SnapshotError(f"unexpected database layout: {exc}") from exc
    finally:
        conn.close()
    if stocks < MIN_STOCKS:
        raise SnapshotError(f"only {stocks} NIFTY 50 stocks published, need {MIN_STOCKS}")
    if total < min_total:
        raise SnapshotError(f"only {total} stocks published, need {min_total}")
    if sessions < MIN_SESSIONS:
        raise SnapshotError(f"only {sessions} price sessions, need {MIN_SESSIONS}")
    age = (date.today() - date.fromisoformat(str(as_of)[:10])).days
    return {
        "data_as_of": str(as_of)[:10],
        "age_days": age,
        "total": total,
        "stocks": stocks,
        "sessions": sessions,
    }


def package(source: Path, out: Path, min_total: int = 0) -> dict[str, Any]:
    """Write a compact single-file copy of a published database and verify it."""
    out.parent.mkdir(parents=True, exist_ok=True)
    out.unlink(missing_ok=True)
    conn = sqlite3.connect(source)
    try:
        # VACUUM INTO folds any write-ahead log into one self-contained file.
        conn.execute("VACUUM INTO ?", (str(out),))
    finally:
        conn.close()
    return verify(out, min_total)


def download(repo: str, dest: Path, token: str | None, client: httpx.Client) -> None:
    """Fetch the release asset through the GitHub API (works for public and private repos)."""
    if not _REPO.match(repo):
        raise SnapshotError("DATA_SNAPSHOT_REPO must look like owner/name")
    headers = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2022-11-28"}
    if token:
        headers["Authorization"] = "Bearer " + token
    release = client.get(
        f"https://api.github.com/repos/{repo}/releases/tags/{TAG}", headers=headers
    )
    if release.status_code != 200:
        raise SnapshotError(f"release {TAG} unavailable (HTTP {release.status_code})")
    asset = next((a for a in release.json().get("assets", []) if a.get("name") == ASSET), None)
    if asset is None:
        raise SnapshotError(f"release {TAG} has no {ASSET}")
    # httpx drops the Authorization header when the download redirects to another host.
    with client.stream(
        "GET", asset["url"], headers={**headers, "Accept": "application/octet-stream"}
    ) as response:
        if response.status_code != 200:
            raise SnapshotError(f"asset download failed (HTTP {response.status_code})")
        size = 0
        with dest.open("wb") as handle:
            for chunk in response.iter_bytes():
                size += len(chunk)
                if size > MAX_BYTES:
                    raise SnapshotError("asset is larger than expected")
                handle.write(chunk)


def install(cfg: Settings, client: httpx.Client | None = None) -> str:
    """Put a database at cfg.local_db and return the data source it holds."""
    target = cfg.local_db
    target.parent.mkdir(parents=True, exist_ok=True)
    staged = target.with_name(target.name + ".download")
    try:
        if not cfg.data_snapshot_repo:
            raise SnapshotError("DATA_SNAPSHOT_REPO is not set")
        token = cfg.data_snapshot_token.get_secret_value() if cfg.data_snapshot_token else None
        with client or httpx.Client(timeout=60, follow_redirects=True) as http:
            download(cfg.data_snapshot_repo, staged, token, http)
        info = verify(staged)
        for leftover in (target, *_sidecars(target)):
            leftover.unlink(missing_ok=True)
        os.replace(staged, target)
        _log(
            f"Installed live data as of {info['data_as_of']}: {info['total']} stocks, "
            f"{info['stocks']} of them in the NIFTY 50."
        )
        if info["age_days"] > 5:
            _log(f"The data is {info['age_days']} days old; check the nightly data workflow.")
        return "live"
    except (SnapshotError, httpx.HTTPError, OSError) as exc:
        staged.unlink(missing_ok=True)
        _log(f"Live data unavailable ({exc}). Starting with the synthetic fixture instead.")
        return _fixture(cfg)


def _fixture(cfg: Settings) -> str:
    from screener.data.etl.cli import run_job
    from screener.db.session import Database

    for leftover in (cfg.local_db, *_sidecars(cfg.local_db)):
        leftover.unlink(missing_ok=True)
    db = Database(cfg.model_copy(update={"runtime_mode": "local", "data_source": "fixture"}))
    try:
        db.initialize()
        run_job(db, "publish", "fixture")
    finally:
        db.close()
    return "fixture"


def _sidecars(path: Path) -> list[Path]:
    return [path.with_name(path.name + suffix) for suffix in ("-wal", "-shm", "-journal")]


def _log(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = cli.add_subparsers(dest="action", required=True)
    pack = sub.add_parser("package", help="copy and verify a published database")
    pack.add_argument("source", type=Path)
    pack.add_argument("out", type=Path)
    pack.add_argument("--min-total", type=int, default=0, help="stocks the snapshot must hold")
    check = sub.add_parser("verify", help="verify a packaged database")
    check.add_argument("path", type=Path)
    sub.add_parser("install", help="download the nightly database or fall back to the fixture")
    args = cli.parse_args()
    try:
        if args.action == "package":
            print(json.dumps(package(args.source, args.out, args.min_total)))
        elif args.action == "verify":
            print(json.dumps(verify(args.path)))
        else:
            print(install(Settings()))
    except SnapshotError as exc:
        _log(f"Snapshot rejected: {exc}")
        raise SystemExit(1) from exc


if __name__ == "__main__":
    main()
