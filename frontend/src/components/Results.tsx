import { useMemo } from "react";
import {
  useReactTable,
  getCoreRowModel,
  flexRender,
  type ColumnDef,
} from "@tanstack/react-table";
import {
  ArrowDownWideNarrow,
  Download,
  ChevronLeft,
  ChevronRight,
  SlidersHorizontal,
  BookmarkPlus,
  BellPlus,
  Check,
  X,
  Plus,
  ListFilter,
} from "lucide-react";
import { Button } from "./ui/Button";
import {
  fmt,
  type Result,
  type Metric,
  type Patch,
  type Schema,
} from "../lib/api";
type Row = Schema["Row"];
type Props = {
  data: Result;
  metrics: Metric[];
  busy: boolean;
  onPatch: (p: Patch[]) => void;
  onFilter: (group?: string) => void;
  onPage: (p: number) => void;
  onStock: (s: string) => void;
  onSave: () => void;
  onAlert: () => void;
};
function csv(data: Result, metrics: Metric[]) {
  const esc = (v: unknown) => {
    let s = String(v ?? "");
    if (/^[=+@\t\r]/.test(s) || /^-[^0-9]/.test(s)) s = "'" + s;
    return '"' + s.replaceAll('"', '""') + '"';
  };
  const file = [
    [
      "Symbol",
      "Company",
      "Sector",
      ...data.columns.map(
        (k) =>
          (metrics.find((m) => m.id === k)?.label || k) +
          " (" +
          (metrics.find((m) => m.id === k)?.unit || "") +
          ")",
      ),
    ],
    ...data.rows.map((r) => [
      r.symbol,
      r.name,
      r.sector,
      ...data.columns.map((k) => r.values[k]),
    ]),
  ]
    .map((row) => row.map(esc).join(","))
    .join("\r\n");
  const url = URL.createObjectURL(
    new Blob(["\uFEFF", file], { type: "text/csv;charset=utf-8;" }),
  );
  const a = document.createElement("a");
  a.href = url;
  a.download = "screen-" + data.data_as_of + "-page-" + data.page + ".csv";
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
}
export function Results({
  data,
  metrics,
  busy,
  onPatch,
  onFilter,
  onPage,
  onStock,
  onSave,
  onAlert,
}: Props) {
  const d = data.diagnostics,
    screen = data.screen,
    clauses = screen.clauses || [];
  const groups = [...new Set(clauses.map((c) => c.group))].map((g) =>
    clauses.find((c) => c.group === g)!,
  );
  const defs = useMemo<ColumnDef<Row>[]>(
    () => [
      {
        id: "company",
        header: "Company",
        cell: ({ row }) => (
          <button
            className="company"
            onClick={() => onStock(row.original.symbol)}
          >
            <span
              className={
                "company-icon tone-" +
                (Number(row.original.symbol.replace(/\D/g, "")) % 5 || 0)
              }
            >
              {row.original.name
                .split(" ")
                .slice(0, 2)
                .map((s) => s[0])
                .join("")}
            </span>
            <span>
              <strong>{row.original.name}</strong>
              <small>
                {row.original.symbol} · {row.original.sector}
              </small>
            </span>
          </button>
        ),
      },
      ...data.columns.map((key) => {
        const m = metrics.find((x) => x.id === key);
        return {
          id: key,
          header: m?.label || key,
          cell: ({ row }: { row: { original: Row } }) =>
            fmt(row.original.values[key], m?.unit || "", m?.decimals ?? 2),
        };
      }),
    ],
    [data.columns, metrics, onStock],
  );
  const table = useReactTable({
    data: data.rows,
    columns: defs,
    getCoreRowModel: getCoreRowModel(),
  });
  const totalPages = Math.max(
    1,
    Math.ceil(Math.min(data.total, screen.limit) / data.page_size),
  );
  return (
    <section className="panel results-panel" aria-label="Screen results">
      <header className="pane-title">
        <span className="section-icon">
          <ListFilter size={18} />
        </span>
        <h2>Live screen</h2>
        <label className="universe">
          <span className="sr-only">Universe</span>
          <select
            disabled={busy}
            value={screen.universe.index}
            onChange={(e) =>
              onPatch([
                {
                  op: "set_universe",
                  index: e.target.value as Schema["Universe"]["index"],
                },
              ])
            }
          >
            {["NIFTY500", "NIFTY100", "NIFTY50"].map((v) => (
              <option key={v} value={v}>
                {v.replace("NIFTY", "NIFTY ")}
              </option>
            ))}
          </select>
        </label>
      </header>
      <div className="filter-area">
        <div className="section-label">Screen criteria</div>
        <div className="chips">
          {groups.map((c) => {
            const concept = c.origin.startsWith("concept:");
            return (
              <div key={c.group} className="chip">
                {concept ? (
                  <>
                    <span>{c.label}</span>
                    <select
                      aria-label={c.label + " strictness"}
                      value={c.origin.split("@")[1]}
                      disabled={busy}
                      onChange={(e) =>
                        onPatch([
                          {
                            op: "set_level",
                            group: c.group,
                            level: e.target.value as
                              "strict" | "lenient" | "default",
                          },
                        ])
                      }
                    >
                      {["lenient", "default", "strict"].map((s) => (
                        <option key={s}>{s}</option>
                      ))}
                    </select>
                  </>
                ) : (
                  <button disabled={busy} onClick={() => onFilter(c.group)}>
                    {c.label}
                  </button>
                )}
                <button
                  aria-label={"Remove " + c.label}
                  disabled={busy}
                  onClick={() =>
                    onPatch([{ op: "remove_group", group: c.group }])
                  }
                >
                  <X size={12} />
                </button>
              </div>
            );
          })}
          {clauses
            .filter((c) => c.origin.startsWith("caveat:"))
            .map((c) => (
              <button
                key={c.id}
                className="chip caveat"
                disabled={busy}
                onClick={() =>
                  onPatch([{ op: "remove_caveat", group: c.group }])
                }
              >
                Lenders excluded <X size={12} />
              </button>
            ))}
          <Button
            className="add-filter"
            onClick={() => onFilter()}
            disabled={busy}
          >
            <Plus size={14} />
            Add filter
          </Button>
        </div>
        {groups.some((c) => c.origin.startsWith("concept:")) && (
          <details className="assumptions">
            <summary>View assumptions</summary>
            {clauses.map((c) => (
              <p key={c.id}>
                {c.label} ·{" "}
                {c.any_of
                  .map((v) =>
                    v.kind === "compare"
                      ? (metrics.find((m) => m.id === v.metric)?.label ||
                          v.metric) +
                        " " +
                        {
                          lt: "<",
                          gt: ">",
                          lte: "≤",
                          gte: "≥",
                          eq: "=",
                          neq: "≠",
                        }[v.op] +
                        " " +
                        v.value
                      : v.kind === "category"
                        ? v.values.join(", ")
                        : v.kind.replaceAll("_", " "),
                  )
                  .join(" or ")}
              </p>
            ))}
          </details>
        )}
        {data.warnings.map((w) => (
          <p className="hint" key={w.code}>
            {w.message}{" "}
            {w.code === "LENDER_CAVEAT" && (
              <button
                onClick={() =>
                  onPatch([
                    {
                      op: "add_clause",
                      label: "Lenders excluded",
                      any_of: [
                        {
                          kind: "category",
                          field: "sector",
                          op: "not_in",
                          values: ["Financial Services"],
                        },
                      ],
                    },
                  ])
                }
              >
                Exclude lenders
              </button>
            )}
          </p>
        ))}
      </div>
      <details className="funnel">
        <summary>
          <span>
            <SlidersHorizontal size={14} /> Screening funnel
          </span>
          <b>
            {d.universe} → {data.total} stocks
          </b>
        </summary>
        <div>
          {[
            {
              group: "universe",
              label: "Universe",
              remaining: d.universe,
              failed: 0,
              missing: 0,
            },
            {
              group: "eligible",
              label: "Current prices",
              remaining: d.eligible,
              failed: d.stale,
              missing: 0,
            },
            ...d.funnel,
          ].map((s) => (
            <p key={s.group}>
              <span>{s.label}</span>
              <strong>{s.remaining}</strong>
              <small>
                {s.failed} failed · {s.missing} no data
              </small>
            </p>
          ))}
        </div>
      </details>
      <div className="table-tools">
        <div>
          <h3>
            {data.total} <span>{data.total === 1 ? "match" : "matches"}</span>
          </h3>
          <small>
            {data.total
              ? "Sorted by " +
                (metrics.find((m) => m.id === screen.sort?.[0]?.metric)
                  ?.label || "market cap")
              : "No stocks meet these criteria"}
          </small>
        </div>
        <div className="actions">
          <Button onClick={onSave} disabled={busy}>
            <BookmarkPlus size={15} />
            Save
          </Button>
          <Button onClick={onAlert} disabled={busy}>
            <BellPlus size={15} />
            Alert
          </Button>
          <Button
            variant="icon"
            aria-label="Export visible rows as CSV"
            onClick={() => csv(data, metrics)}
          >
            <Download size={16} />
          </Button>
        </div>
      </div>
      <div className="table-scroll">
        <table>
          <thead>
            {table.getHeaderGroups().map((g) => (
              <tr key={g.id}>
                {g.headers.map((h) => (
                  <th key={h.id}>
                    {h.column.id === "company" ? (
                      "Company"
                    ) : (
                      <button
                        onClick={() =>
                          onPatch([
                            {
                              op: "set_sort",
                              sort: [
                                {
                                  metric: h.column.id,
                                  direction:
                                    screen.sort?.[0]?.metric === h.column.id &&
                                    screen.sort[0].direction === "desc"
                                      ? "asc"
                                      : "desc",
                                },
                              ],
                            },
                          ])
                        }
                        disabled={busy}
                      >
                        {flexRender(h.column.columnDef.header, h.getContext())}
                        {screen.sort?.[0]?.metric === h.column.id && (
                          <ArrowDownWideNarrow size={12} />
                        )}
                      </button>
                    )}
                  </th>
                ))}
              </tr>
            ))}
          </thead>
          <tbody>
            {table.getRowModel().rows.map((r) => (
              <tr key={r.original.symbol}>
                {r.getVisibleCells().map((c) => (
                  <td key={c.id}>
                    {flexRender(c.column.columnDef.cell, c.getContext())}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {!data.rows.length && (
        <div className="empty compact">
          <ListFilter />
          <h3>No matching stocks</h3>
          <p>Adjust a threshold or remove a filter.</p>
        </div>
      )}
      {(data.relaxations || []).length > 0 && (
        <div className="suggestions">
          {data.relaxations.map((r) => (
            <Button key={r.label} onClick={() => onPatch([r.patch])}>
              {r.label} · {r.count} matches
            </Button>
          ))}
        </div>
      )}
      <div className="pagination">
        <span>
          <Check size={14} />
          {data.rows.length} rows on this page
        </span>
        <div>
          <Button
            variant="icon"
            aria-label="Previous page"
            disabled={busy || data.page <= 1}
            onClick={() => onPage(data.page - 1)}
          >
            <ChevronLeft size={15} />
          </Button>
          <small>
            {data.page} / {totalPages}
          </small>
          <Button
            variant="icon"
            aria-label="Next page"
            disabled={busy || data.page >= totalPages}
            onClick={() => onPage(data.page + 1)}
          >
            <ChevronRight size={15} />
          </Button>
        </div>
      </div>
    </section>
  );
}
