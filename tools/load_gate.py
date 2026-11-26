"""Run the load thresholds and verify the fixed-window quota on an isolated catalog."""

import json
import os
import shutil
import subprocess
from urllib.error import HTTPError
from urllib.request import urlopen

from fixture_server import ROOT, fixture_server


def main() -> None:
    binary = shutil.which("k6") or str(
        ROOT / ".tools/k6" / ("k6.exe" if os.name == "nt" else "k6")
    )
    with fixture_server() as origin:
        base = origin + "/api/v1"
        subprocess.run(
            [binary, "run", str(ROOT / "infra/load.js")],
            env={**os.environ, "SCREENER_BASE_URL": base},
            check=True,
        )
        for count in range(1, 62):
            try:
                with urlopen(base + "/metrics", timeout=3) as response:
                    response.read()
                    assert response.status == 200
            except HTTPError as error:
                assert count == 61 and error.code == 429
                assert int(error.headers["Retry-After"]) > 0
                assert json.load(error)["status"] == 429
                print(
                    f"Catalog request {count} returned HTTP 429, Retry-After {error.headers['Retry-After']}."
                )
                return
        raise RuntimeError("Catalog quota did not reject the 61st request.")


if __name__ == "__main__":
    main()
