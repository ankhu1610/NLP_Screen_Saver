"""Cross-platform entry point for setup, development, verification and the Compose demo."""

import argparse
import json
import os
import secrets
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
BACK = ROOT / "backend"
WEB = ROOT / "frontend"
WIN = os.name == "nt"
PY = BACK / ".venv" / ("Scripts/python.exe" if WIN else "bin/python")
UV = shutil.which("uv") or str(ROOT / ".tools/uv/bin" / ("uv.exe" if WIN else "uv"))
PNPM = shutil.which("pnpm.cmd" if WIN else "pnpm") or "pnpm"
MAKE = shutil.which("make") or shutil.which("mingw32-make") or "make"


def run(
    command: list[str | Path], cwd: Path = ROOT, env: dict[str, str] | None = None
) -> None:
    args = [str(a) for a in command]
    print("+ " + " ".join(args), flush=True)
    subprocess.run(
        args,
        cwd=cwd,
        env={**os.environ, "PYTHONIOENCODING": "utf-8", **(env or {})},
        check=True,
    )


def configure() -> None:
    file = ROOT / ".env"
    content = (file if file.exists() else ROOT / ".env.example").read_text(
        encoding="utf-8"
    )
    lines = content.splitlines()
    for name in (
        "POSTGRES_PASSWORD",
        "APP_DB_PASSWORD",
        "RO_DB_PASSWORD",
        "ETL_DB_PASSWORD",
        "UNSUBSCRIBE_SECRET",
    ):
        idx = next((i for i, s in enumerate(lines) if s.startswith(name + "=")), None)
        if idx is None:
            lines.append(name + "=" + secrets.token_hex(32))
        elif not lines[idx].partition("=")[2].strip():
            lines[idx] = name + "=" + secrets.token_hex(32)
    updated = "\n".join(lines) + "\n"
    if not file.exists() or updated != content:
        with tempfile.NamedTemporaryFile(
            "w", dir=ROOT, encoding="utf-8", delete=False
        ) as stage:
            stage.write(updated)
        Path(stage.name).replace(file)
    if not WIN:
        file.chmod(0o600)
    print("Local environment configured.")


def web_bin(name: str, *args: str) -> None:
    run([WEB / "node_modules/.bin" / (name + (".cmd" if WIN else "")), *args], WEB)


def bootstrap() -> None:
    configure()
    run([UV, "sync", "--frozen"], BACK)
    run([PNPM, "install", "--frozen-lockfile"], WEB)


def etl(
    source: str = "fixture",
    day: int = 1,
    force: bool = False,
    env: dict[str, str] | None = None,
) -> None:
    run(
        [
            PY,
            "-m",
            "screener.data.etl.cli",
            "run",
            "publish",
            "--source",
            source,
            "--universe",
            os.environ.get("UNIVERSE", "NIFTY500"),
            "--day",
            str(day),
            *(["--force"] if force else []),
        ],
        BACK,
        env,
    )


def compose(*args: str) -> None:
    docker = shutil.which("docker")
    if not docker:
        raise RuntimeError(
            "Docker Engine and Compose v2 are required for this command."
        )
    run([docker, "compose", *args])


def check() -> None:
    run([PY, "-m", "ruff", "check", "screener", "tests"], BACK)
    run([PY, "-m", "ruff", "format", "--check", "screener", "tests"], BACK)
    run([PY, "-m", "mypy", "screener/dsl", "screener/engine"], BACK)
    run([PY, "-m", "pytest", "-q"], BACK)
    web_bin("eslint", ".", "--max-warnings=0")
    web_bin("prettier", "--check", ".")
    web_bin("tsc", "--noEmit")
    web_bin("vite", "build")
    export_schema(True)


def export_schema(verify: bool) -> None:
    path = ROOT / "docs/openapi.json"
    cache = ROOT / ".cache"
    cache.mkdir(exist_ok=True)
    new = cache / "openapi.json"
    run(
        [
            PY,
            "-c",
            "import json,sys; from pathlib import Path; from screener.main import create_app; Path(sys.argv[1]).write_text(json.dumps(create_app().openapi(),sort_keys=True,indent=2)+'\\n', encoding='utf-8')",
            new,
        ],
        BACK,
    )
    out = cache / "api-types.ts"
    web_bin("openapi-typescript", str(new), "-o", str(out))
    for fresh, tracked in [(new, path), (out, WEB / "src/lib/api-types.ts")]:
        if verify:
            if not tracked.exists() or tracked.read_text(
                encoding="utf-8"
            ) != fresh.read_text(encoding="utf-8"):
                raise RuntimeError("Generated API contract differs: " + tracked.name)
        else:
            shutil.copyfile(fresh, tracked)
    print("OpenAPI and TypeScript contracts match.")


def local(port: int) -> None:
    configure()
    if not PY.exists() or not (WEB / "node_modules").exists():
        bootstrap()
    if not (WEB / "dist/index.html").exists():
        web_bin("tsc", "--noEmit")
        web_bin("vite", "build")
    run(
        [
            PY,
            "-c",
            "from screener.config import Settings; from screener.db.session import Database; from screener.data.etl.cli import run_job; from screener.alerts.jobs import last_day; d=Database(Settings()); d.initialize(); run_job(d,'publish','fixture') if not last_day(d) and d.cfg.data_source=='fixture' else None; d.close()",
        ],
        BACK,
    )
    print(f"Open http://127.0.0.1:{port}", flush=True)
    run(
        [
            PY,
            "-m",
            "uvicorn",
            "screener.main:create_app",
            "--factory",
            "--host",
            "127.0.0.1",
            "--port",
            str(port),
        ],
        BACK,
    )


def gate(phase: int) -> None:
    if phase == 0:
        configure()
        compose("up", "-d", "--build", "--wait", "--wait-timeout", "120")
        url = os.getenv("SCREENER_BASE_URL", "http://localhost:8080") + "/readyz"
        with urlopen(url, timeout=5) as response:
            assert json.load(response)["status"] == "ready"
        scan()
    elif phase in {1, 2, 3, 5, 7}:
        tests = {
            1: ["tests/unit/test_data.py"],
            2: ["tests/unit/test_engine.py", "tests/security/test_catalog_boundary.py"],
            3: ["tests/unit/test_explanations.py"],
            5: ["tests/integration/test_accounts_alerts.py"],
            7: ["tests/security", "tests/integration/test_contract.py"],
        }
        run([PY, "-m", "pytest", "-q", *tests[phase]], BACK)
        if phase == 1:
            run(
                [
                    PY,
                    "-m",
                    "screener.data.etl.cli",
                    "run",
                    "publish",
                    "--source",
                    "live",
                    "--universe",
                    "NIFTY50",
                    "--min-core-coverage",
                    "90",
                ],
                BACK,
                {
                    "LOCAL_DB": str(ROOT / ".cache/live-nifty50.sqlite3"),
                    "DATA_SOURCE": "live",
                    "RUNTIME_MODE": "local",
                },
            )
        if phase == 5:
            compose(
                "exec",
                "-T",
                "-e",
                "MAILPIT_API=http://mailpit:8025",
                "-e",
                "MAILPIT_SMTP_HOST=mailpit",
                "worker",
                "python",
                "/app/tools/mailpit_gate.py",
            )
        if phase == 7:
            scan()
            run([sys.executable, ROOT / "tools/load_gate.py"])
    elif phase == 4:
        run([PY, "-m", "pytest", "-q", "tests/unit/test_parser.py"], BACK)
        run([PY, "-m", "tests.eval.run_eval", "--mode", "live", "--enforce"], BACK)
    elif phase == 6:
        web_bin("playwright", "test")
        run([sys.executable, ROOT / "tools/accessibility.py"])
    else:
        for n in range(8):
            gate(n)


def scan() -> None:
    command = shutil.which("gitleaks") or str(
        ROOT / ".tools/gitleaks" / ("gitleaks.exe" if WIN else "gitleaks")
    )
    run([command, "git", "--redact", "--no-banner", "."])
    names = (
        subprocess.check_output(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
            cwd=ROOT,
        )
        .decode("utf-8")
        .split("\0")
    )
    with tempfile.TemporaryDirectory() as tmp:
        for name in filter(None, names):
            src = (ROOT / name).resolve()
            if not src.is_relative_to(ROOT) or not src.is_file():
                continue
            dest = Path(tmp) / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(src, dest)
        run(
            [
                command,
                "dir",
                "--redact",
                "--no-banner",
                "--config",
                ROOT / ".gitleaks.toml",
                tmp,
            ]
        )


def main() -> None:
    cli = argparse.ArgumentParser()
    cli.add_argument("command")
    cli.add_argument("--port", type=int, default=8080)
    args = cli.parse_args()
    command = args.command
    if command == "configure":
        configure()
    elif command == "bootstrap":
        bootstrap()
    elif command == "check":
        check()
    elif command == "scan":
        scan()
    elif command == "schema":
        export_schema(False)
    elif command == "local":
        local(args.port)
    elif command == "up":
        configure()
        compose("up", "-d", "--build", "--wait", "--wait-timeout", "120")
    elif command == "down":
        compose("down")
    elif command in {"seed", "etl-live", "demo-alert"}:
        opts = (
            ["--day", "2"]
            if command == "demo-alert"
            else ["--force"]
            if command == "seed"
            else []
        )
        source = "live" if command == "etl-live" else "fixture"
        compose(
            "exec",
            "-T",
            "worker",
            "python",
            "-m",
            "screener.data.etl.cli",
            "run",
            "publish",
            "--source",
            source,
            "--universe",
            os.getenv("UNIVERSE", "NIFTY500"),
            *opts,
        )
    elif command == "local-demo-alert":
        etl(day=2)
    elif command == "e2e":
        web_bin("playwright", "test")
    elif command in {"eval", "eval-offline"}:
        run(
            [
                PY,
                "-m",
                "tests.eval.run_eval",
                "--mode",
                "live" if command == "eval" else "offline",
            ],
            BACK,
        )
    elif command == "demo":
        with urlopen(
            "http://localhost:" + str(args.port) + "/readyz", timeout=5
        ) as response:
            print(json.load(response))
        print(
            f"Open http://localhost:{args.port}/screener and select the profitable, low-debt example."
        )
    elif command.startswith("gate-P") and command[6:] in tuple(
        str(n) for n in range(9)
    ):
        gate(int(command[6:]))
    else:
        cli.error("Unknown project command")


if __name__ == "__main__":
    try:
        main()
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        print(str(error), file=sys.stderr)
        raise SystemExit(1) from error
