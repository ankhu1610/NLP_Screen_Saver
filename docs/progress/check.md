# Shared engineering check

26 November 2026. The command ran in the project root using GNU Make on Windows. Paths to the workspace and user profile are normalized for portability.

```text
python tools/project.py check
+ <workspace>/backend\.venv\Scripts\python.exe -m ruff check screener tests
All checks passed!
+ <workspace>/backend\.venv\Scripts\python.exe -m ruff format --check screener tests
63 files already formatted
+ <workspace>/backend\.venv\Scripts\python.exe -m mypy screener/dsl screener/engine
Success: no issues found in 8 source files
+ <workspace>/backend\.venv\Scripts\python.exe -m pytest -q
.......................................                                  [100%]
39 passed in 12.21s
+ <workspace>/frontend\node_modules\.bin\eslint.cmd . --max-warnings=0
+ <workspace>/frontend\node_modules\.bin\prettier.cmd --check .
Checking formatting...
All matched files use Prettier code style!
+ <workspace>/frontend\node_modules\.bin\tsc.cmd --noEmit
+ <workspace>/frontend\node_modules\.bin\vite.cmd build
vite v7.3.8 building client environment for production...
transforming...
✓ 2426 modules transformed.
rendering chunks...
computing gzip size...
dist/index.html                                                     0.75 kB │ gzip:   0.44 kB
dist/assets/dm-sans-latin-wght-normal-Xz1IZZA0.woff2               36.93 kB
dist/assets/bricolage-grotesque-latin-wght-normal-DLoelf7F.woff2   41.34 kB
dist/assets/index-DPTdpn5O.css                                     21.29 kB │ gzip:   6.03 kB
dist/assets/index-BwRJvUbi.js                                     413.71 kB │ gzip: 128.13 kB
dist/assets/charts-DD6XPh4b.js                                    464.86 kB │ gzip: 133.15 kB
✓ built in 3.20s
+ <workspace>/backend\.venv\Scripts\python.exe -c import json,sys; from pathlib import Path; from screener.main import create_app; Path(sys.argv[1]).write_text(json.dumps(create_app().openapi(),sort_keys=True,indent=2)+'\n', encoding='utf-8') <workspace>/.cache\openapi.json
+ <workspace>/frontend\node_modules\.bin\openapi-typescript.cmd <workspace>/.cache\openapi.json -o <workspace>/.cache\api-types.ts
✨ openapi-typescript 7.13.0
🚀 <workspace>/.cache\openapi.json → <workspace>/.cache\api-types.ts [77.2ms]
OpenAPI and TypeScript contracts match.
```
