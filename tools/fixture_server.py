"""Own a temporary seeded local API for browser and load acceptance gates."""

import os
import socket
import subprocess
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from urllib.request import urlopen

ROOT = Path(__file__).resolve().parents[1]
PY = (
    ROOT / "backend/.venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
)


@contextmanager
def fixture_server() -> Iterator[str]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    origin = f"http://127.0.0.1:{port}"
    with tempfile.TemporaryDirectory() as tmp:
        stop = Path(tmp) / "shutdown"
        env = {
            **os.environ,
            "NL_E2E_STOP_FILE": str(stop),
            "NL_E2E_DB": str(Path(tmp) / "fixture.sqlite3"),
            "E2E_PORT": str(port),
        }
        server = subprocess.Popen([str(PY), str(ROOT / "tools/e2e_server.py")], env=env)
        try:
            for _ in range(120):
                if server.poll() is not None:
                    raise RuntimeError("Fixture server exited before readiness.")
                try:
                    with urlopen(origin + "/readyz", timeout=1):
                        break
                except OSError:
                    time.sleep(0.25)
            else:
                raise RuntimeError("Fixture server readiness timed out.")
            yield origin
        finally:
            stop.touch()
            try:
                server.wait(timeout=15)
            except subprocess.TimeoutExpired:
                if os.name == "nt":
                    subprocess.run(
                        ["taskkill", "/PID", str(server.pid), "/T", "/F"], check=True
                    )
                else:
                    server.kill()
                server.wait(timeout=5)
