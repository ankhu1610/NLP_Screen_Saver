import { defineConfig } from "@playwright/test";
import { existsSync, mkdirSync, mkdtempSync } from "node:fs";
import { resolve, join } from "node:path";
const root = resolve(".."),
  win = process.platform === "win32";
const cache = join(root, ".cache", "browser-tests");
mkdirSync(cache, { recursive: true });
process.env.NL_E2E_DB ??= join(
  mkdtempSync(join(cache, "run-")),
  "market.sqlite3",
);
const port = process.env.E2E_PORT || "8816",
  compose = process.env.E2E_COMPOSE === "1",
  url = compose ? "http://127.0.0.1:8080" : "http://127.0.0.1:" + port;
const python = join(
  root,
  "backend",
  ".venv",
  win ? "Scripts/python.exe" : "bin/python",
);
const chrome =
  process.env.PLAYWRIGHT_CHROMIUM_EXECUTABLE ||
  (win && existsSync("C:/Program Files/Google/Chrome/Application/chrome.exe")
    ? "C:/Program Files/Google/Chrome/Application/chrome.exe"
    : undefined);
export default defineConfig({
  testDir: "./e2e",
  workers: 1,
  retries: 0,
  timeout: 45000,
  reporter: "list",
  use: {
    baseURL: url,
    viewport: { width: 1440, height: 960 },
    launchOptions: { executablePath: chrome },
    trace: "retain-on-failure",
  },
  webServer: compose
    ? undefined
    : {
        command: '"' + python + '" "../tools/e2e_server.py"',
        url: url + "/readyz",
        reuseExistingServer: false,
        timeout: 60000,
        env: { NL_E2E_DB: process.env.NL_E2E_DB, E2E_PORT: port },
      },
});
