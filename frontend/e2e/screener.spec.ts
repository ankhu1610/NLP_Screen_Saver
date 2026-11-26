import { test, expect, type Page } from "@playwright/test";
import { execFileSync } from "node:child_process";
import { resolve } from "node:path";
const example = "Profitable, low-debt companies";

test("a visitor can start a demo and execute the example screen in the API docs", async ({
  page,
}) => {
  await page.goto("/api/docs");
  for (const path of ["/api/v1/auth/demo", "/api/v1/screens/run"]) {
    const operation = page
      .locator(".opblock")
      .filter({ has: page.locator('[data-path="' + path + '"]') });
    await operation.locator(".opblock-summary-control").click();
    await operation.getByRole("button", { name: "Try it out" }).click();
    const response = page.waitForResponse(
      (r) =>
        new URL(r.url()).pathname === path && r.request().method() === "POST",
    );
    await operation
      .getByRole("button", { name: "Execute", exact: true })
      .click();
    const received = await response;
    expect(received.status()).toBe(path.endsWith("/demo") ? 201 : 200);
    if (path.endsWith("/run")) {
      expect((await received.json()).rows).toHaveLength(5);
    }
  }
});

async function open(page: Page) {
  await page.goto("/screener");
  await expect(
    page.getByRole("heading", { name: "Stock screener", exact: true }),
  ).toBeVisible();
}
async function golden(page: Page) {
  await open(page);
  await page.getByRole("button", { name: example }).click();
  await expect(
    page.getByRole("heading", { name: "6 matches", exact: true }),
  ).toBeVisible();
}
async function say(page: Page, text: string) {
  await page.getByLabel("Ask about stocks").fill(text);
  await page.getByRole("button", { name: "Send message" }).click();
}
test("register, sign in and screen six fixture companies", async ({ page }) => {
  await open(page);
  await page.getByRole("link", { name: "Account", exact: true }).click();
  await page
    .getByRole("button", { name: "Create an account", exact: true })
    .click();
  const email = "journey-" + Date.now() + "@example.invalid",
    password = "fixture account passphrase";
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Register", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Stock screener", exact: true }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Account", exact: true }).click();
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await page.getByLabel("Email", { exact: true }).fill(email);
  await page.getByLabel("Password", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Sign in", exact: true }).click();
  await page.getByRole("button", { name: example }).click();
  await expect(
    page.getByRole("heading", { name: "6 matches", exact: true }),
  ).toBeVisible();
  await expect(page.locator("tbody tr")).toHaveCount(6);
});
test("strict chip edits stay on the deterministic patch endpoint", async ({
  page,
}) => {
  await golden(page);
  const calls: string[] = [];
  page.on("request", (r) => calls.push(r.url()));
  await page.getByLabel("low debt strictness").selectOption("strict");
  await expect(
    page.getByRole("heading", { name: "3 matches", exact: true }),
  ).toBeVisible();
  expect(calls.some((url) => url.endsWith("/patch"))).toBeTruthy();
  expect(calls.some((url) => url.endsWith("/messages"))).toBeFalsy();
});
test("chat refinement can be undone", async ({ page }) => {
  await golden(page);
  await say(page, "Only Information Technology");
  await expect(
    page.getByRole("heading", { name: "3 matches", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Undo", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "6 matches", exact: true }),
  ).toBeVisible();
});
test("why-not shows matching evidence, figures and charts", async ({
  page,
}) => {
  await golden(page);
  await say(page, "Why isn't FX07 here?");
  await page.getByRole("button", { name: /FX07 · View evidence/ }).click();
  const drawer = page.getByRole("dialog");
  await expect(drawer.getByText(/4.0% outside the limit/)).toBeVisible();
  await expect(drawer.getByText("Price history")).toBeVisible();
  await page.keyboard.press("Escape");
  await expect(drawer).toHaveCount(0);
});
test("saved screen reopens in a conversation", async ({ page }) => {
  await golden(page);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  await page.getByLabel("Screen name").fill("Quality compounders");
  await page.getByRole("button", { name: "Save screen", exact: true }).click();
  await page.getByRole("link", { name: "Saved screens" }).click();
  await expect(
    page.getByRole("heading", { name: "Quality compounders" }),
  ).toBeVisible();
  await page.getByRole("link", { name: "Run screen" }).click();
  await expect(
    page.getByRole("heading", { name: "6 matches", exact: true }),
  ).toBeVisible();
});
test("confirmed alert reports the day-two entrant once", async ({ page }) => {
  await golden(page);
  await say(
    page,
    "Save this as Day two and alert me when a new stock qualifies",
  );
  await page.getByRole("button", { name: "Confirm alert" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  const backend = resolve("../backend"),
    python = resolve(
      backend,
      ".venv",
      process.platform === "win32" ? "Scripts/python.exe" : "bin/python",
    );
  function day(n: string) {
    if (process.env.E2E_COMPOSE === "1") {
      execFileSync(
        "docker",
        [
          "compose",
          "exec",
          "-T",
          "worker",
          "python",
          "-m",
          "screener.data.etl.cli",
          "run",
          "publish",
          "--source",
          "fixture",
          "--day",
          n,
          "--force",
        ],
        { cwd: resolve("..") },
      );
      return;
    }
    execFileSync(
      python,
      [
        "-m",
        "screener.data.etl.cli",
        "run",
        "publish",
        "--source",
        "fixture",
        "--day",
        n,
        "--force",
      ],
      {
        cwd: backend,
        env: {
          ...process.env,
          LOCAL_DB: process.env.NL_E2E_DB,
          RUNTIME_MODE: "local",
          SMTP_HOST: "",
        },
      },
    );
  }
  try {
    day("2");
    day("2");
    await page.getByRole("link", { name: /^Alerts/ }).click();
    await expect(
      page.getByText("Entered: FX07. Left: none.", { exact: true }),
    ).toHaveCount(1);
  } finally {
    day("1");
  }
});
test("advice questions return factual metrics", async ({ page }) => {
  await open(page);
  await say(page, "Should I buy FX01?");
  await expect(page.getByText(/I can show financial metrics/)).toBeVisible();
  await expect(page.locator(".turn.assistant")).not.toContainText(
    /\b(buy|sell|recommend)\b/i,
  );
});
test("offline grammar and manual filters work on a narrow viewport", async ({
  page,
}) => {
  await page.setViewportSize({ width: 768, height: 900 });
  await open(page);
  await say(page, "ROE above 15%");
  await expect(page.locator(".turn.assistant")).toContainText("stocks match");
  await page.getByRole("button", { name: /Results ·/ }).click();
  await page.getByRole("button", { name: "Add filter" }).click();
  await page.getByLabel("Metric", { exact: true }).selectOption("rsi_14");
  await page.getByLabel("Value", { exact: true }).fill("35");
  await page.getByRole("button", { name: "Apply filter" }).click();
  await expect(page.getByRole("dialog")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Remove RSI (14) ≥ 35" }),
  ).toBeVisible();
});
test("user-provided names are rendered as text", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", (e) => errors.push(e.message));
  await open(page);
  await page.getByRole("button", { name: "Save", exact: true }).click();
  const name = "<research-note>comparison</research-note>";
  await page.getByLabel("Screen name").fill(name);
  await page.getByRole("button", { name: "Save screen", exact: true }).click();
  await page.getByRole("link", { name: "Saved screens" }).click();
  await expect(page.getByRole("heading", { name, exact: true })).toBeVisible();
  await expect(page.locator("research-note")).toHaveCount(0);
  expect(errors).toEqual([]);
});
