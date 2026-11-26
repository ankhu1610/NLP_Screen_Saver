import subprocess
from pathlib import Path

if __name__ == "__main__":
    subprocess.run(
        ["uv", "run", "--frozen", "mypy", "screener/dsl", "screener/engine"],
        cwd=Path(__file__).resolve().parents[1] / "backend",
        check=True,
    )
