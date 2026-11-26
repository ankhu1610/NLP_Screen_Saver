"""Run the Linux API with per-instance Prometheus aggregation."""

import os
import sys
import tempfile

if __name__ == "__main__":
    os.environ["PROMETHEUS_MULTIPROC_DIR"] = tempfile.mkdtemp(prefix="screener-metrics-")
    os.execv(
        sys.executable,
        [
            sys.executable,
            "-m",
            "gunicorn",
            "screener.main:create_app()",
            "--worker-class",
            "uvicorn_worker.UvicornWorker",
            "--workers",
            "2",
            "--bind",
            "0.0.0.0:8000",
            "--timeout",
            "60",
        ],
    )
