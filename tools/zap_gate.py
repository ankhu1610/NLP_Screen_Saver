"""Fail the passive baseline gate if its JSON report includes a high-risk alert."""

import json
import sys
from pathlib import Path

if __name__ == "__main__":
    report = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    findings = [
        a["name"]
        for site in report["site"]
        for a in site["alerts"]
        if int(a["riskcode"]) >= 3
    ]
    print("High-severity passive findings:", len(findings))
    for finding in findings:
        print(finding)
    raise SystemExit(bool(findings))
