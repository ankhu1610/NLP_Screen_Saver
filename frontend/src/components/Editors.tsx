import { useState, type FormEvent } from "react";
import { Dialog } from "./Dialog";
import { ClauseEditor } from "./ClauseEditor";
import { Button } from "./ui/Button";
import {
  api,
  messageOf,
  type Metric,
  type Patch,
  type Saved,
  type Schema,
  type Screen,
} from "../lib/api";
export function FilterEditor({
  metrics,
  screen,
  group,
  apply,
  onClose,
}: {
  metrics: Metric[];
  screen: Screen;
  group?: string;
  apply: (p: Patch[]) => Promise<boolean>;
  onClose: () => void;
}) {
  const clause = screen.clauses?.find((c) => c.group === group);
  const old = clause?.any_of[0];
  const c = old?.kind === "compare" ? old : null;
  const [id, setId] = useState(c?.metric || "roe"),
    [op, setOp] = useState<Schema["Compare"]["op"]>(c?.op || "gte"),
    [val, setVal] = useState(c ? String(c.value) : ""),
    [unit, setUnit] = useState(""),
    [search, setSearch] = useState(""),
    [busy, setBusy] = useState(false);
  const metric = metrics.find((m) => m.id === id)!;
  const opts = metrics.filter((m) =>
    [m.id, m.label, ...m.synonyms]
      .join(" ")
      .toLowerCase()
      .includes(search.toLowerCase()),
  );
  if (clause && (clause.any_of.length > 1 || old?.kind !== "compare")) {
    return (
      <ClauseEditor
        clause={clause}
        metrics={metrics}
        apply={apply}
        onClose={onClose}
      />
    );
  }
  async function submit(e: FormEvent) {
    e.preventDefault();
    if (!val.trim()) return;
    setBusy(true);
    const cond: Schema["Compare"] = {
      kind: "compare",
      metric: id,
      op,
      value: Number(val),
      unit: unit || null,
    };
    const label =
      metric.label +
      " " +
      { gt: ">", gte: "≥", lt: "<", lte: "≤", eq: "=", neq: "≠" }[op] +
      " " +
      val +
      (unit ? " " + unit : "");
    const ok = await apply([
      group
        ? { op: "replace_group", group, label, any_of: [cond] }
        : { op: "add_clause", label, any_of: [cond] },
    ]);
    setBusy(false);
    if (ok) onClose();
  }
  return (
    <Dialog title={group ? "Edit filter" : "Add filter"} onClose={onClose}>
      <form onSubmit={submit} className="form">
        <label>
          Find a metric
          <input
            autoFocus
            value={search}
            onChange={(e) => {
              setSearch(e.target.value);
              const match = metrics.find((m) =>
                [m.id, m.label, ...m.synonyms]
                  .join(" ")
                  .toLowerCase()
                  .includes(e.target.value.toLowerCase()),
              );
              if (match) {
                setId(match.id);
                setUnit("");
              }
            }}
            placeholder="Search by name or synonym"
          />
        </label>
        <label>
          Metric
          <select
            aria-label="Metric"
            value={id}
            onChange={(e) => {
              setId(e.target.value);
              setUnit("");
            }}
          >
            {opts.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </select>
        </label>
        <p className="form-note">{metric?.formula}</p>
        <div className="fields">
          <label>
            Comparison
            <select
              aria-label="Comparison"
              value={op}
              onChange={(e) => setOp(e.target.value as typeof op)}
            >
              {Object.entries({
                gt: "Above",
                gte: "At least",
                lt: "Below",
                lte: "At most",
                ...(["count", "years", "sessions"].includes(metric?.unit)
                  ? { eq: "Equal to", neq: "Different from" }
                  : {}),
              }).map(([k, v]) => (
                <option value={k} key={k}>
                  {v}
                </option>
              ))}
            </select>
          </label>
          <label>
            Value
            <input
              type="number"
              step="any"
              required
              value={val}
              onChange={(e) => setVal(e.target.value)}
            />
          </label>
        </div>
        {metric?.unit === "inr" && (
          <label>
            Unit
            <select value={unit} onChange={(e) => setUnit(e.target.value)}>
              <option value="">INR</option>
              <option>crore</option>
              <option>lakh</option>
              <option>million</option>
            </select>
          </label>
        )}
        <Button type="submit" variant="primary" disabled={busy || !opts.length}>
          Apply filter
        </Button>
      </form>
    </Dialog>
  );
}
export type Confirmation = {
  action: "save_screen" | "create_alert";
  payload: {
    name: string;
    screen: Screen;
    alert?: Schema["AlertDraft"] | null;
    symbol?: string;
  };
};
export function SaveAlert({
  confirmation,
  onClose,
  onSaved,
}: {
  confirmation: Confirmation;
  onClose: () => void;
  onSaved: (message: string) => void;
}) {
  const p = confirmation.payload,
    wantsAlert = confirmation.action === "create_alert" || !!p.alert;
  const [name, setName] = useState(
      p.name === "Untitled screen" ? "My screen" : p.name,
    ),
    [mail, setMail] = useState(p.alert?.channels?.includes("email") || false),
    [kind, setKind] = useState(p.alert?.kind || "screen_change"),
    [error, setError] = useState(""),
    [busy, setBusy] = useState(false),
    [key] = useState(() => crypto.randomUUID());
  async function save(e: FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError("");
    try {
      let savedId: string | undefined;
      if (kind !== "stock_condition" || !wantsAlert) {
        const list = await api<Saved[]>("/saved-screens");
        const same = list.find(
          (s) =>
            s.name === name.trim() &&
            JSON.stringify(s.screen) === JSON.stringify(p.screen),
        );
        savedId =
          same?.id ||
          (
            await api<Saved>(
              "/saved-screens",
              "POST",
              { name: name.trim(), screen: p.screen },
              { "Idempotency-Key": key + "-screen" },
            )
          ).id;
      }
      if (wantsAlert) {
        const cond = p.alert?.condition;
        await api(
          "/alerts",
          "POST",
          {
            kind,
            saved_screen_id: savedId,
            symbol: kind === "stock_condition" ? p.symbol : undefined,
            condition:
              kind === "stock_condition" && cond
                ? { ...cond, id: "c1.1", group: "c1", origin: "user" }
                : undefined,
            channels: mail ? ["in_app", "email"] : ["in_app"],
          },
          { "Idempotency-Key": key + "-alert" },
        );
      }
      onSaved(wantsAlert ? "Alert created" : "Screen saved");
      onClose();
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog
      title={wantsAlert ? "Create alert" : "Save screen"}
      onClose={onClose}
    >
      <form className="form" onSubmit={save}>
        {kind !== "stock_condition" && (
          <label>
            Screen name
            <input
              autoFocus
              required
              maxLength={80}
              value={name}
              onChange={(e) => setName(e.target.value)}
            />
          </label>
        )}
        {wantsAlert && (
          <>
            {kind === "stock_condition" ? (
              <p>
                <strong>{p.symbol}</strong> · {p.alert?.condition?.label}
              </p>
            ) : (
              <label>
                Notify me when
                <select
                  value={kind}
                  onChange={(e) => setKind(e.target.value as typeof kind)}
                >
                  <option value="screen_change">
                    A stock enters or leaves this screen
                  </option>
                  <option value="screen_digest">
                    The weekly Monday digest is ready
                  </option>
                </select>
              </label>
            )}
            <p className="form-note">
              Notifications appear in Alerts after the next qualifying data
              update.
            </p>
            <label className="checkbox">
              <input
                type="checkbox"
                checked={mail}
                onChange={(e) => setMail(e.target.checked)}
              />
              Also send an email
            </label>
          </>
        )}
        {error && (
          <p role="alert" className="error">
            {error}
          </p>
        )}
        <Button variant="primary" type="submit" disabled={busy}>
          {busy ? "Saving…" : wantsAlert ? "Confirm alert" : "Save screen"}
        </Button>
      </form>
    </Dialog>
  );
}
