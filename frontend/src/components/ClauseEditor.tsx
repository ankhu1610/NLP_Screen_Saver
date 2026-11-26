import { useState, type FormEvent } from "react";
import { Dialog } from "./Dialog";
import { Button } from "./ui/Button";
import type { Metric, Patch, Schema } from "../lib/api";

type Clause = Schema["Clause"];
type Condition = Clause["any_of"][number];
type Props = {
  clause: Clause;
  metrics: Metric[];
  apply: (patches: Patch[]) => Promise<boolean>;
  onClose: () => void;
};
const comparisons = {
  gt: "Above",
  gte: "At least",
  lt: "Below",
  lte: "At most",
  eq: "Equal to",
  neq: "Different from",
};

function Fields({
  cond,
  metrics,
  n,
}: {
  cond: Condition;
  metrics: Metric[];
  n: number;
}) {
  const metric = (name: string, value: string, label: string) => (
    <label>
      {label}
      <select name={n + name} defaultValue={value}>
        {metrics.map((m) => (
          <option key={m.id} value={m.id}>
            {m.label}
          </option>
        ))}
      </select>
    </label>
  );
  const num = (name: string, value: number, label: string) => (
    <label>
      {label}
      <input
        type="number"
        name={n + name}
        defaultValue={value}
        required
        step="any"
      />
    </label>
  );
  const choose = (
    name: string,
    value: string,
    label: string,
    options: Record<string, string>,
  ) => (
    <label>
      {label}
      <select name={n + name} defaultValue={value}>
        {Object.entries(options).map(([k, v]) => (
          <option key={k} value={k}>
            {v}
          </option>
        ))}
      </select>
    </label>
  );
  switch (cond.kind) {
    case "category":
      return (
        <>
          {choose("op", cond.op, "Match", { in: "Include", not_in: "Exclude" })}
          <label>
            {cond.field.replaceAll("_", " ")} values
            <input
              name={n + "values"}
              defaultValue={cond.values.join(", ")}
              required
            />
          </label>
          <p className="form-note">Separate multiple values with a comma.</p>
        </>
      );
    case "between":
      return (
        <>
          {metric("metric", cond.metric, "Metric")}
          <div className="fields">
            {num("low", cond.low, "Minimum")}
            {num("high", cond.high, "Maximum")}
          </div>
        </>
      );
    case "rank":
      return (
        <>
          {metric("metric", cond.metric, "Metric")}
          {choose("within", cond.within, "Rank within", {
            universe: "Index universe",
            sector: "Sector",
          })}
          <div className="fields">
            {choose("side", cond.side, "Direction", {
              top: "Top",
              bottom: "Bottom",
            })}
            {num("pct", cond.pct, "Percent")}
          </div>
        </>
      );
    case "compare_metric":
      return (
        <>
          {metric("left", cond.left, "Left metric")}
          {choose("op", cond.op, "Comparison", comparisons)}
          {metric("right", cond.right, "Right metric")}
          {num("factor", cond.factor ?? 1, "Right metric multiplier")}
        </>
      );
    case "compare":
      return (
        <>
          {metric("metric", cond.metric, "Metric")}
          {choose("op", cond.op, "Comparison", comparisons)}
          {num("value", cond.value, "Value")}
        </>
      );
    case "concept":
      return choose(
        "level",
        cond.level || "default",
        cond.concept.replaceAll("_", " "),
        { lenient: "Lenient", default: "Default", strict: "Strict" },
      );
    default:
      return null;
  }
}

function read(cond: Condition, data: FormData, n: number): Condition {
  const val = (key: string) => String(data.get(n + key) ?? "");
  const op = () => val("op") as Schema["Compare"]["op"];
  switch (cond.kind) {
    case "category":
      return {
        ...cond,
        op: val("op") as typeof cond.op,
        values: val("values")
          .split(",")
          .map((v) => v.trim())
          .filter(Boolean),
      };
    case "between":
      return {
        ...cond,
        metric: val("metric"),
        low: Number(val("low")),
        high: Number(val("high")),
      };
    case "rank":
      return {
        ...cond,
        metric: val("metric"),
        within: val("within") as typeof cond.within,
        side: val("side") as typeof cond.side,
        pct: Number(val("pct")),
      };
    case "compare_metric":
      return {
        ...cond,
        left: val("left"),
        op: op(),
        right: val("right"),
        factor: Number(val("factor")),
      };
    case "compare":
      return {
        ...cond,
        metric: val("metric"),
        op: op(),
        value: Number(val("value")),
      };
    case "concept":
      return { ...cond, level: val("level") as typeof cond.level };
    default:
      return cond;
  }
}

export function ClauseEditor({ clause, metrics, apply, onClose }: Props) {
  const [busy, setBusy] = useState(false);
  async function submit(e: FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const data = new FormData(e.currentTarget);
    setBusy(true);
    try {
      const ok = await apply([
        {
          op: "replace_group",
          group: clause.group,
          label: String(data.get("label")).trim(),
          any_of: clause.any_of.map((cond, n) => read(cond, data, n)),
        },
      ]);
      if (ok) onClose();
    } finally {
      setBusy(false);
    }
  }
  return (
    <Dialog title="Edit filter" onClose={onClose}>
      <form className="form" onSubmit={submit}>
        <label>
          Filter label
          <input
            name="label"
            defaultValue={clause.label}
            maxLength={120}
            required
          />
        </label>
        {clause.any_of.map((cond, n) => (
          <div key={n} className="form">
            {n > 0 && <strong>Or</strong>}
            <Fields cond={cond} n={n} metrics={metrics} />
          </div>
        ))}
        <Button type="submit" variant="primary" disabled={busy}>
          Apply filter
        </Button>
      </form>
    </Dialog>
  );
}
