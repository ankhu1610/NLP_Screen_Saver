import { useCallback, useEffect, useRef, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useSearchParams } from "react-router-dom";
import {
  Sparkles,
  SendHorizontal,
  MessageSquareText,
  Undo2,
  Plus,
  ChevronRight,
  Layers3,
  TrendingUp,
  ChartNoAxesColumn,
  Activity,
  Coins,
  Scale,
} from "lucide-react";
import {
  api,
  blank,
  messageOf,
  stream,
  type Account,
  type Conversation,
  type Explanation,
  type Metric,
  type Result,
  type Schema,
  type Patch,
  type Saved,
} from "../lib/api";
import { Results } from "../components/Results";
import { StockDrawer } from "../components/StockDrawer";
import {
  SaveAlert,
  FilterEditor,
  type Confirmation,
} from "../components/Editors";
import { Button } from "../components/ui/Button";
const examples = [
  {
    icon: Layers3,
    label: "Profitable, low-debt companies",
    text: "Find profitable companies with low debt and increasing revenue",
  },
  {
    icon: TrendingUp,
    label: "Growing revenue",
    text: "Show companies with increasing revenue",
  },
  {
    icon: Coins,
    label: "High-dividend stocks",
    text: "Find high dividend stocks",
  },
  {
    icon: Activity,
    label: "Oversold stocks",
    text: "Show stocks with RSI below 30",
  },
  { icon: Scale, label: "P/E below 20", text: "Find stocks with P/E below 20" },
  {
    icon: ChartNoAxesColumn,
    label: "High return on equity",
    text: "Find companies with ROE above 15%",
  },
];
export function Screener({
  account,
  metrics,
  notify,
}: {
  account: Account;
  metrics: Metric[];
  notify: (m: string) => void;
}) {
  const [params, setParams] = useSearchParams(),
    savedId = params.get("saved"),
    cache = useQueryClient();
  const q = useQuery({
    queryKey: ["workspace", account.id, savedId],
    staleTime: Infinity,
    queryFn: async () => {
      let c: Conversation;
      if (savedId) {
        const s = await api<Saved>("/saved-screens/" + savedId);
        c = await api<Conversation>("/conversations", "POST", {
          screen: s.screen,
          title: s.name,
        });
      } else {
        const list = await api<Conversation[]>("/conversations");
        c =
          list[0] ||
          (await api<Conversation>("/conversations", "POST", {
            screen: blank,
          }));
      }
      const r = await api<Result>("/screens/run", "POST", {
        screen: c.screen,
        page_size: 10,
      });
      return { c, r };
    },
  });
  const [text, setText] = useState(""),
    [stage, setStage] = useState(""),
    [tab, setTab] = useState<"chat" | "screen">("chat"),
    [filter, setFilter] = useState<string | null>(null),
    [stock, setStock] = useState<string | null>(null),
    [confirmation, setConfirmation] = useState<Confirmation | null>(null),
    [options, setOptions] = useState<string[]>([]),
    [evidence, setEvidence] = useState<Explanation | null>(null),
    [pending, setPending] = useState(""),
    [error, setError] = useState("");
  const input = useRef<HTMLTextAreaElement>(null),
    end = useRef<HTMLDivElement>(null);
  const data = q.data,
    conv = data?.c,
    res = data?.r,
    busy = !!stage,
    key = ["workspace", account.id, savedId];
  useEffect(() => {
    function focus(e: KeyboardEvent) {
      if (
        e.key === "/" &&
        !["INPUT", "TEXTAREA", "SELECT"].includes(
          (e.target as HTMLElement).tagName,
        ) &&
        !document.querySelector("dialog[open]")
      ) {
        e.preventDefault();
        input.current?.focus();
      }
    }
    window.addEventListener("keydown", focus);
    return () => window.removeEventListener("keydown", focus);
  }, []);
  useEffect(() => {
    if (conv?.messages.length || stage)
      end.current?.scrollIntoView({ block: "nearest" });
  }, [conv?.messages.length, stage]);
  const openStock = useCallback((s: string) => setStock(s), []);
  function update(c: Conversation, r: Result) {
    cache.setQueryData(key, { c, r });
  }
  async function recover(id: string) {
    const stored = await api<Conversation>("/conversations/" + id);
    const result = await api<Result>("/screens/run", "POST", {
      screen: stored.screen,
      page_size: res?.page_size || 10,
    });
    update(stored, result);
  }
  async function send(message: string) {
    if (!conv || !res || busy || !message.trim()) return;
    setText("");
    setStage("Understanding");
    setPending(message);
    setOptions([]);
    setEvidence(null);
    setError("");
    let latest = res;
    try {
      await stream(
        "/conversations/" + conv.id + "/messages",
        { message: message.trim(), revision: conv.revision },
        (event, payload) => {
          if (event === "status") {
            const st = (payload as { stage: string }).stage;
            setStage(
              {
                parsing: "Understanding",
                validating: "Checking conditions",
                running: "Screening",
                explaining: "Preparing evidence",
              }[st] || st,
            );
          }
          if (event === "results") latest = payload as Result;
          if (event === "confirm") setConfirmation(payload as Confirmation);
          if (event === "explanation") setEvidence(payload as Explanation);
          if (event === "clarification")
            setOptions((payload as { options: string[] }).options);
          if (event === "suggestions")
            setOptions((payload as { items: string[] }).items);
          if (event === "done")
            update(
              (payload as { conversation: Conversation }).conversation,
              latest,
            );
        },
      );
    } catch (e) {
      setError(messageOf(e));
      setText(message);
      await recover(conv.id).catch(() => undefined);
    } finally {
      setStage("");
      setPending("");
    }
  }
  async function change(patches: Patch[], undo = false) {
    if (!conv || busy) return false;
    setStage("Updating filters");
    setError("");
    try {
      const v = await api<Schema["Updated"]>(
        "/conversations/" + conv.id + "/patch",
        "POST",
        { patches, undo, revision: conv.revision },
      );
      update(v.conversation, v.results);
      setEvidence(null);
      return true;
    } catch (e) {
      setError(messageOf(e));
      await recover(conv.id).catch(() => undefined);
      return false;
    } finally {
      setStage("");
    }
  }
  async function page(n: number) {
    if (!conv || !res) return;
    setStage("Loading rows");
    try {
      update(
        conv,
        await api<Result>("/screens/run", "POST", {
          screen: conv.screen,
          page: n,
          page_size: res.page_size,
        }),
      );
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setStage("");
    }
  }
  async function fresh() {
    if (busy) return;
    setStage("Opening workspace");
    try {
      const c = await api<Conversation>("/conversations", "POST", {
        screen: blank,
      });
      const r = await api<Result>("/screens/run", "POST", {
        screen: c.screen,
        page_size: 10,
      });
      cache.setQueryData(["workspace", account.id, null], { c, r });
      setParams({});
      setText("");
      setOptions([]);
      setError("");
      setEvidence(null);
    } catch (e) {
      setError(messageOf(e));
    } finally {
      setStage("");
    }
  }
  if (q.isPending)
    return <div className="loading">Opening your screening workspace…</div>;
  if (q.error || !conv || !res)
    return (
      <div className="error" role="alert">
        {messageOf(q.error)} <Button onClick={() => q.refetch()}>Retry</Button>
      </div>
    );
  return (
    <>
      <div className="workspace-head">
        <div>
          <div className="breadcrumb">
            <span className="mini-line" />
            NSE equity research
          </div>
          <h1>Stock screener</h1>
          <p>Explore Indian equities with plain-language filters.</p>
        </div>
        <Button onClick={fresh} disabled={busy}>
          <Plus size={16} />
          New screen
        </Button>
      </div>
      <div className="mobile-tabs">
        <button aria-pressed={tab === "chat"} onClick={() => setTab("chat")}>
          Conversation
        </button>
        <button
          aria-pressed={tab === "screen"}
          onClick={() => setTab("screen")}
        >
          Results · {res.total}
        </button>
      </div>
      {error && (
        <p role="alert" className="error">
          {error}
        </p>
      )}
      <div className={"workspace show-" + tab}>
        <section className="panel chat-panel" aria-label="Conversation">
          <header className="pane-title">
            <span className="section-icon">
              <MessageSquareText size={17} />
            </span>
            <h2>Conversation</h2>
          </header>
          <div className="chat-scroll">
            {!conv.messages.length && !pending ? (
              <div className="chat-empty">
                <div className="spark-tile">
                  <Sparkles size={23} />
                </div>
                <h3>What are you looking for?</h3>
                <p>
                  Describe a company in your own words, or start with an
                  example.
                </p>
                <div className="example-list">
                  {examples.map(({ icon: Icon, label, text: t }) => (
                    <button key={label} disabled={busy} onClick={() => send(t)}>
                      <Icon size={16} />
                      <span>{label}</span>
                      <ChevronRight size={14} />
                    </button>
                  ))}
                </div>
              </div>
            ) : (
              <div className="turns">
                {conv.messages.map((m, i) => (
                  <div key={i} className={"turn " + m.role}>
                    <small>{m.role === "user" ? "You" : "NL Screener"}</small>
                    <p>{m.text}</p>
                    {m.diff?.length ? (
                      <div className="diff">
                        {m.diff.map((d, j) => (
                          <span key={j}>{d}</span>
                        ))}
                      </div>
                    ) : null}
                    {m.unsupported?.length ? (
                      <p className="hint">
                        Unavailable data · {m.unsupported.join(", ")}
                      </p>
                    ) : null}
                    {i === conv.messages.length - 1 && m.diff?.length ? (
                      <button
                        className="text-btn"
                        disabled={busy}
                        onClick={() => change([], true)}
                      >
                        <Undo2 size={13} />
                        Undo
                      </button>
                    ) : null}
                  </div>
                ))}
                {pending && (
                  <div className="turn user">
                    <small>You</small>
                    <p>{pending}</p>
                  </div>
                )}
                {evidence && (
                  <button
                    className="evidence-card"
                    onClick={() => setStock(evidence.symbol)}
                  >
                    <strong>{evidence.symbol} · View evidence</strong>
                    <span>
                      {evidence.groups
                        .filter((g) => g.passed !== true)
                        .map((g) => g.label)
                        .join(", ") || evidence.summary}
                    </span>
                  </button>
                )}
                {options.length > 0 && (
                  <div className="followups">
                    {options.map((o) => (
                      <button key={o} onClick={() => send(o)} disabled={busy}>
                        {o}
                      </button>
                    ))}
                  </div>
                )}
              </div>
            )}
            <div ref={end} />
          </div>
          <form
            className="composer"
            onSubmit={(e) => {
              e.preventDefault();
              void send(text);
            }}
          >
            <label htmlFor="prompt" className="sr-only">
              Ask about stocks
            </label>
            <textarea
              ref={input}
              id="prompt"
              rows={2}
              maxLength={500}
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="Ask about stocks…"
              disabled={busy}
              onKeyDown={(e) => {
                if (
                  e.key === "Enter" &&
                  !e.shiftKey &&
                  !e.nativeEvent.isComposing
                ) {
                  e.preventDefault();
                  void send(text);
                }
              }}
            />
            <div>
              <small aria-live="polite">
                {stage || text.length + " / 500"}
              </small>
              <Button
                variant="primary"
                type="submit"
                aria-label="Send message"
                disabled={busy || !text.trim()}
              >
                <SendHorizontal size={16} />
              </Button>
            </div>
          </form>
        </section>
        <Results
          data={res}
          metrics={metrics}
          busy={busy}
          onStock={openStock}
          onPage={page}
          onPatch={(p) => {
            void change(p);
          }}
          onFilter={(g) => setFilter(g || "")}
          onSave={() =>
            setConfirmation({
              action: "save_screen",
              payload: { screen: conv.screen, name: conv.title },
            })
          }
          onAlert={() =>
            setConfirmation({
              action: "create_alert",
              payload: { screen: conv.screen, name: conv.title },
            })
          }
        />
      </div>
      {filter !== null && (
        <FilterEditor
          group={filter || undefined}
          screen={conv.screen}
          metrics={metrics}
          apply={change}
          onClose={() => setFilter(null)}
        />
      )}
      {stock && (
        <StockDrawer
          symbol={stock}
          screen={conv.screen}
          onClose={() => setStock(null)}
        />
      )}
      {confirmation && (
        <SaveAlert
          confirmation={confirmation}
          onClose={() => setConfirmation(null)}
          onSaved={(msg) => {
            notify(msg);
            void cache.invalidateQueries({ queryKey: ["library"] });
          }}
        />
      )}
    </>
  );
}
