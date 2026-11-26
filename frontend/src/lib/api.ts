import type { components } from "./api-types";
export type Schema = components["schemas"];
export type Screen = Schema["Screen"];
export type Conversation = Schema["Conversation"];
export type Result = Schema["Result"];
export type Metric = Schema["Metric"];
export type Patch = Schema["Edit"]["patches"] extends (infer P)[] | undefined
  ? P
  : never;
export type Account = Schema["Account"];
export type Explanation = Schema["Explanation"];
export type Saved = Schema["SavedScreen"];
export type Alert = Schema["AlertRecord"];
export type DataStatus = Schema["DataStatus"];
export type Notice = Schema["Notification"];
export const blank: Screen = {
  dsl_version: "1.0",
  universe: { market: "IN", index: "NIFTY500" },
  clauses: [],
  columns: ["pe_ttm", "roe", "debt_to_equity"],
  sort: [{ metric: "market_cap", direction: "desc" }],
  limit: 50,
};
let csrf = "";
export function setCsrf(token: string | null) {
  csrf = token || "";
}
async function request(
  path: string,
  method: string,
  data?: unknown,
  extra: Record<string, string> = {},
) {
  const res = await fetch("/api/v1" + path, {
    method,
    credentials: "same-origin",
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
      ...extra,
    },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  if (!res.ok) {
    const detail = await res.json().catch(() => null);
    throw new ApiError(
      res.status,
      detail?.title || detail?.detail || "Request failed.",
    );
  }
  return res;
}
export class ApiError extends Error {
  constructor(
    public status: number,
    message: string,
  ) {
    super(message);
  }
}
export async function api<T>(
  path: string,
  method = "GET",
  data?: unknown,
  extra?: Record<string, string>,
): Promise<T> {
  const res = await request(path, method, data, extra);
  return res.status === 204 ? (undefined as T) : (res.json() as Promise<T>);
}
export async function stream(
  path: string,
  data: unknown,
  onEvent: (name: string, value: unknown) => void,
) {
  const res = await request(path, "POST", data);
  if (!res.body) throw new Error("The server did not open a response stream.");
  const reader = res.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "",
    completed = false;
  for (;;) {
    const { value, done } = await reader.read();
    buffer += (value || "").replaceAll("\r", "");
    let boundary;
    while ((boundary = buffer.indexOf("\n\n")) >= 0) {
      const block = buffer.slice(0, boundary);
      buffer = buffer.slice(boundary + 2);
      const event = block
        .split("\n")
        .find((s) => s.startsWith("event:"))
        ?.slice(6)
        .trim();
      const payload = block
        .split("\n")
        .filter((s) => s.startsWith("data:"))
        .map((s) => s.slice(5).trimStart())
        .join("\n");
      if (event && payload) {
        const parsed = JSON.parse(payload);
        if (event === "error") throw new Error(parsed.detail);
        onEvent(event, parsed);
        if (event === "done") completed = true;
      }
    }
    if (done) break;
  }
  if (!completed)
    throw new Error(
      "The response was interrupted. Reload the conversation to recover the last saved state.",
    );
}
export function fmt(
  value: number | null | undefined,
  unit: string,
  decimals = 2,
) {
  if (value == null) return "—";
  const n = (v: number, d: number) =>
    new Intl.NumberFormat("en-IN", {
      maximumFractionDigits: d,
      minimumFractionDigits: d,
    }).format(v);
  if (unit === "inr")
    return Math.abs(value) >= 1e7
      ? "₹" + n(value / 1e7, 1) + " Cr"
      : "₹" + n(value, 2);
  if (unit === "inr_per_share") return "₹" + n(value, 2);
  return n(value, decimals) + (unit === "pct" ? "%" : "");
}
export function niceDate(value: string | null | undefined) {
  return value
    ? new Intl.DateTimeFormat("en-IN", {
        day: "numeric",
        month: "short",
        year: "numeric",
        timeZone: "Asia/Kolkata",
      }).format(new Date(value.length === 10 ? value + "T12:00:00Z" : value))
    : "Awaiting data";
}
export function messageOf(error: unknown) {
  return error instanceof Error
    ? error.message
    : "The request could not be completed.";
}
