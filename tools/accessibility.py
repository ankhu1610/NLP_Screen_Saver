"""Measure a seeded fixture workspace with Lighthouse accessibility audits."""

import json
import os
import subprocess

from fixture_server import ROOT, fixture_server


def main() -> None:
    out = ROOT / ".cache/lighthouse.json"
    out.parent.mkdir(exist_ok=True)
    env = dict(os.environ)
    if os.name == "nt":
        env.setdefault(
            "CHROME_PATH", "C:/Program Files/Google/Chrome/Application/chrome.exe"
        )
    with fixture_server() as origin:
        subprocess.run(
            [
                "node",
                str(ROOT / "frontend/node_modules/lighthouse/cli/index.js"),
                origin + "/screener",
                "--only-categories=accessibility",
                "--quiet",
                "--chrome-flags=--headless --no-sandbox --disable-gpu",
                "--output=json",
                "--output-path=" + str(out),
            ],
            env=env,
            check=True,
        )
    report = json.loads(out.read_text(encoding="utf-8"))
    score = report["categories"]["accessibility"]["score"] * 100
    print(f"Lighthouse accessibility: {score:.0f}/100")
    print(
        "Failed audits:",
        [k for k, a in report["audits"].items() if a.get("score") == 0],
    )
    if score < 90:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
