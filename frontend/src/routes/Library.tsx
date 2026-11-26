import { useState } from "react";
import { Link } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  Bookmark,
  Bell,
  Copy,
  Code2,
  Pencil,
  Trash2,
  Play,
  CheckCircle2,
  History,
} from "lucide-react";
import {
  api,
  niceDate,
  messageOf,
  type Saved,
  type Alert,
  type Notice,
  type Metric,
  type DataStatus,
} from "../lib/api";
import { Dialog } from "../components/Dialog";
import { Button } from "../components/ui/Button";
export function SavedScreens({ notify }: { notify: (s: string) => void }) {
  const qc = useQueryClient(),
    q = useQuery({
      queryKey: ["library", "saved"],
      queryFn: () => api<Saved[]>("/saved-screens"),
    });
  const [edit, setEdit] = useState<{
      row: Saved;
      action: "rename" | "delete" | "json" | "duplicate";
    } | null>(null),
    [name, setName] = useState(""),
    [err, setErr] = useState(""),
    [busy, setBusy] = useState(false);
  async function submit() {
    if (!edit) return;
    setBusy(true);
    setErr("");
    try {
      if (edit.action === "duplicate")
        await api("/saved-screens", "POST", { screen: edit.row.screen, name });
      else if (edit.action === "rename")
        await api("/saved-screens/" + edit.row.id, "PATCH", { name });
      else await api("/saved-screens/" + edit.row.id, "DELETE");
      await qc.invalidateQueries({ queryKey: ["library"] });
      setEdit(null);
      notify("Saved screens updated");
    } catch (e) {
      setErr(messageOf(e));
    } finally {
      setBusy(false);
    }
  }
  return (
    <>
      <Heading
        title="Saved screens"
        sub="Reopen your screening criteria against the latest snapshot."
      />
      {q.error ? (
        <p className="error">{messageOf(q.error)}</p>
      ) : q.isPending ? (
        <p>Loading saved screens…</p>
      ) : !q.data?.length ? (
        <Empty
          icon={<Bookmark />}
          title="No saved screens yet"
          text="Run a screen, then use Save to keep its criteria."
        />
      ) : (
        <div className="card-grid">
          {q.data.map((s) => (
            <article key={s.id} className="record">
              <span className="section-icon">
                <Bookmark size={18} />
              </span>
              <h2>{s.name}</h2>
              <p>
                {s.screen.universe.index} ·{" "}
                {new Set(s.screen.clauses?.map((c) => c.group)).size} filter
                groups
              </p>
              <small>Updated {niceDate(s.updated_at)}</small>
              <div className="record-actions">
                <Link
                  className="btn btn-primary"
                  to={"/screener?saved=" + s.id}
                >
                  <Play size={14} />
                  Run screen
                </Link>
                {(["rename", "duplicate", "json", "delete"] as const).map(
                  (a, i) => {
                    const Icon = [Pencil, Copy, Code2, Trash2][i];
                    return (
                      <Button
                        key={a}
                        variant="icon"
                        aria-label={a + " " + s.name}
                        onClick={() => {
                          setEdit({ row: s, action: a });
                          setErr("");
                          setName(
                            a === "duplicate" ? s.name + " copy" : s.name,
                          );
                        }}
                      >
                        <Icon size={15} />
                      </Button>
                    );
                  },
                )}
              </div>
            </article>
          ))}
        </div>
      )}
      {edit && (
        <Dialog
          title={
            edit.action === "json"
              ? "Screen definition"
              : edit.action === "delete"
                ? "Delete screen?"
                : edit.action === "duplicate"
                  ? "Duplicate screen"
                  : "Rename screen"
          }
          onClose={() => setEdit(null)}
        >
          {edit.action === "json" ? (
            <pre>{JSON.stringify(edit.row.screen, null, 2)}</pre>
          ) : (
            <form
              className="form"
              onSubmit={(e) => {
                e.preventDefault();
                void submit();
              }}
            >
              {edit.action === "delete" ? (
                <p>Delete “{edit.row.name}” and its alerts?</p>
              ) : (
                <label>
                  Screen name
                  <input
                    required
                    maxLength={80}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                  />
                </label>
              )}
              {err && <p className="error">{err}</p>}
              <Button variant="primary" type="submit" disabled={busy}>
                {edit.action === "delete" ? "Delete screen" : "Save changes"}
              </Button>
            </form>
          )}
        </Dialog>
      )}
    </>
  );
}
export function Heading({ title, sub }: { title: string; sub: string }) {
  return (
    <div className="workspace-head">
      <div>
        <div className="breadcrumb">
          <span className="mini-line" />
          Research workspace
        </div>
        <h1>{title}</h1>
        <p>{sub}</p>
      </div>
    </div>
  );
}
function Empty({
  icon,
  title,
  text,
}: {
  icon: React.ReactNode;
  title: string;
  text: string;
}) {
  return (
    <div className="panel empty">
      <div className="spark-tile">{icon}</div>
      <h2>{title}</h2>
      <p>{text}</p>
      <Link className="btn btn-outline" to="/screener">
        Open screener
      </Link>
    </div>
  );
}
export function Alerts({ notify }: { notify: (s: string) => void }) {
  const qc = useQueryClient(),
    q = useQuery({
      queryKey: ["library", "alerts"],
      queryFn: () => api<Alert[]>("/alerts"),
    }),
    saved = useQuery({
      queryKey: ["library", "saved"],
      queryFn: () => api<Saved[]>("/saved-screens"),
    }),
    notes = useQuery({
      queryKey: ["notices"],
      queryFn: () => api<Notice[]>("/notifications"),
      refetchInterval: 60000,
    });
  const [history, setHistory] = useState<Alert | null>(null),
    [del, setDel] = useState<Alert | null>(null),
    [error, setError] = useState("");
  const events = useQuery({
    queryKey: ["events", history?.id],
    enabled: !!history,
    queryFn: () =>
      api<
        {
          id: string;
          data_as_of: string;
          status: string;
          payload: { title: string; body: string };
        }[]
      >("/alerts/" + history!.id + "/events"),
  });
  async function act(path: string, method: string, data?: unknown) {
    try {
      await api(path, method, data);
      await Promise.all([
        qc.invalidateQueries({ queryKey: ["library"] }),
        qc.invalidateQueries({ queryKey: ["notices"] }),
      ]);
      notify("Alerts updated");
      setDel(null);
    } catch (e) {
      setError(messageOf(e));
    }
  }
  return (
    <>
      <Heading
        title="Alerts"
        sub="Follow changes to your saved screens and stock conditions."
      />
      {(error || q.error) && (
        <p className="error">{error || messageOf(q.error)}</p>
      )}
      {!q.isPending && !q.data?.length ? (
        <Empty
          icon={<Bell />}
          title="No alerts yet"
          text="Create an alert from a screen to follow changes in its results."
        />
      ) : (
        <div className="card-grid">
          {q.data?.map((a) => (
            <article className="record" key={a.id}>
              <span className="tag">{a.is_active ? "Active" : "Paused"}</span>
              <h2>
                {saved.data?.find((s) => s.id === a.saved_screen_id)?.name ||
                  a.symbol}
              </h2>
              <p>
                {a.kind.replaceAll("_", " ")} ·{" "}
                {a.channels.join(", ").replace("in_app", "In-app")}
              </p>
              <div className="record-actions">
                <Button
                  onClick={() =>
                    act("/alerts/" + a.id, "PATCH", { is_active: !a.is_active })
                  }
                >
                  {a.is_active ? "Pause" : "Resume"}
                </Button>
                <Button
                  onClick={() => act("/alerts/" + a.id + "/test", "POST")}
                >
                  Test
                </Button>
                <Button
                  variant="icon"
                  aria-label="Event history"
                  onClick={() => setHistory(a)}
                >
                  <History size={15} />
                </Button>
                <Button
                  variant="icon"
                  aria-label="Delete alert"
                  onClick={() => setDel(a)}
                >
                  <Trash2 size={15} />
                </Button>
              </div>
            </article>
          ))}
        </div>
      )}
      <section className="panel notifications">
        <h2>Notifications</h2>
        {!notes.data?.length ? (
          <p className="muted">No notifications yet.</p>
        ) : (
          notes.data.map((n) => (
            <article key={n.id}>
              <div>
                <strong>{n.title}</strong>
                <p>{n.body}</p>
                <small>{niceDate(n.created_at)}</small>
              </div>
              {!n.read_at && (
                <Button
                  onClick={() =>
                    act("/notifications/" + n.id + "/read", "POST")
                  }
                >
                  <CheckCircle2 size={14} />
                  Mark read
                </Button>
              )}
            </article>
          ))
        )}
      </section>
      {del && (
        <Dialog title="Delete alert?" onClose={() => setDel(null)}>
          <p>This will remove its event history.</p>
          <Button
            variant="primary"
            onClick={() => act("/alerts/" + del.id, "DELETE")}
          >
            Delete alert
          </Button>
        </Dialog>
      )}
      {history && (
        <Dialog title="Alert history" onClose={() => setHistory(null)}>
          {events.data?.length ? (
            events.data.map((e) => (
              <p key={e.id}>
                <b>{e.payload.title}</b>
                <br />
                {e.payload.body}
                <br />
                <small>
                  {niceDate(e.data_as_of)} · {e.status}
                </small>
              </p>
            ))
          ) : (
            <p>No events recorded.</p>
          )}
        </Dialog>
      )}
    </>
  );
}
export function HealthPage({ metrics }: { metrics: Metric[] }) {
  const q = useQuery({
    queryKey: ["data-status"],
    queryFn: () => api<DataStatus>("/data/status"),
  });
  const d = q.data;
  return (
    <>
      <Heading
        title="Data health"
        sub="Inspect snapshot freshness, metric coverage and source quality."
      />
      {q.error ? (
        <p className="error">{messageOf(q.error)}</p>
      ) : !d ? (
        <p>Loading data health…</p>
      ) : (
        <>
          <div className="health-cards">
            {[
              ["Universe", String(d.universe_size) + " securities"],
              ["Snapshot date", niceDate(d.data_as_of)],
              [
                "Data source",
                d.source === "fixture" ? "Synthetic fixture" : "Yahoo / NSE",
              ],
            ].map(([l, v]) => (
              <div className="record" key={l}>
                <small>{l}</small>
                <h2>{v}</h2>
              </div>
            ))}
          </div>
          <section className="panel health-section">
            <h2>Pipeline runs</h2>
            <div className="table-scroll">
              <table>
                <thead>
                  <tr>
                    {["Job", "Status", "Snapshot", "Rows"].map((c) => (
                      <th key={c}>{c}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {d.runs.map((r) => (
                    <tr key={r.id}>
                      <td>{r.job}</td>
                      <td>
                        {r.status}
                        {r.errors.length > 0 && (
                          <small>{r.errors.join(", ")}</small>
                        )}
                      </td>
                      <td>{niceDate(r.data_as_of)}</td>
                      <td>{r.rows_written}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </section>
          <div className="health-layout">
            <section className="panel health-section">
              <h2>Metric coverage</h2>
              {metrics.map((m) => (
                <div className="coverage" key={m.id}>
                  <span>{m.label}</span>
                  <progress max={100} value={d.coverage[m.id] || 0} />
                  <b>{d.coverage[m.id] ?? 0}%</b>
                </div>
              ))}
            </section>
            <section className="panel health-section">
              <h2>Quality issues</h2>
              {d.issues.length ? (
                d.issues.map((i) => (
                  <article className="issue" key={i.id}>
                    <b>{i.symbol}</b>
                    <span>{i.issue_code.replaceAll("_", " ")}</span>
                    <small>{i.metric_id}</small>
                  </article>
                ))
              ) : (
                <p>No issues in this snapshot.</p>
              )}
            </section>
          </div>
        </>
      )}
    </>
  );
}
