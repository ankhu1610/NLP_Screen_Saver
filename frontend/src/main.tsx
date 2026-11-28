import { useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import {
  BrowserRouter,
  Link,
  NavLink,
  Navigate,
  Route,
  Routes,
  useNavigate,
  useParams,
} from "react-router-dom";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import {
  SlidersHorizontal,
  Bookmark,
  Bell,
  Database,
  UserRound,
  Check,
  X,
} from "lucide-react";
import {
  api,
  ApiError,
  blank,
  messageOf,
  niceDate,
  setCsrf,
  type Account,
  type Metric,
  type DataStatus,
  type Notice,
} from "./lib/api";
import { Screener } from "./routes/Screener";
import { SavedScreens, Alerts, HealthPage } from "./routes/Library";
import { AccountPage, Access } from "./routes/Account";
import { StockDrawer } from "./components/StockDrawer";
import "./styles.css";
const client = new QueryClient({
  defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } },
});
function StockRoute() {
  const { symbol } = useParams(),
    go = useNavigate();
  return (
    <StockDrawer
      symbol={symbol || ""}
      screen={blank}
      onClose={() => go("/screener")}
    />
  );
}
function App() {
  const qc = useQueryClient(),
    nav = useNavigate(),
    [toast, setToast] = useState(""),
    [demoAvailable, setDemoAvailable] = useState(false);
  const auth = useQuery({
    queryKey: ["account"],
    staleTime: Infinity,
    queryFn: async () => {
      try {
        const me = await api<Account>("/auth/me");
        setCsrf(me.csrf_token);
        return me;
      } catch (e) {
        if (!(e instanceof ApiError && e.status === 401)) throw e;
      }
      const cfg = await api<{ demo_access: boolean }>("/config");
      // The demo workspace exists only for the synthetic fixture, not for live data.
      setDemoAvailable(cfg.demo_access);
      if (cfg.demo_access && !sessionStorage.getItem("nl-signed-out")) {
        const me = await api<Account>("/auth/demo", "POST", {});
        setCsrf(me.csrf_token);
        return me;
      }
      return null;
    },
  });
  const me = auth.data;
  const metrics = useQuery({
    queryKey: ["metrics"],
    queryFn: () => api<Metric[]>("/metrics"),
    staleTime: Infinity,
  });
  const data = useQuery({
    queryKey: ["data-status"],
    queryFn: () => api<DataStatus>("/data/status"),
    enabled: !!me,
  });
  const notes = useQuery({
    queryKey: ["notices"],
    queryFn: () => api<Notice[]>("/notifications"),
    enabled: !!me,
    refetchInterval: 60000,
  });
  const unread = notes.data?.filter((n) => !n.read_at).length || 0;
  useEffect(() => {
    if (toast) {
      const t = window.setTimeout(() => setToast(""), 3500);
      return () => window.clearTimeout(t);
    }
  }, [toast]);
  function start(a: Account) {
    qc.clear();
    setCsrf(a.csrf_token);
    sessionStorage.removeItem("nl-signed-out");
    qc.setQueryData(["account"], a);
    nav("/screener");
  }
  function logout() {
    sessionStorage.setItem("nl-signed-out", "1");
    setCsrf(null);
    qc.clear();
    qc.setQueryData(["account"], null);
    nav("/login");
  }
  const links = [
    ["/screener", "Screener", SlidersHorizontal],
    ["/saved-screens", "Saved screens", Bookmark],
    ["/alerts", "Alerts", Bell],
    ["/data-health", "Data health", Database],
  ] as const;
  return (
    <div className="app">
      <a className="skip" href="#main">
        Skip to content
      </a>
      <header className="topbar">
        <div className="topbar-inner">
          <Link to="/screener" className="brand">
            <img alt="" src="/mark.svg" />
            <span>NL Screener</span>
          </Link>
          {me && (
            <nav aria-label="Primary">
              {links.map(([to, label, Icon]) => (
                <NavLink key={to} to={to}>
                  <Icon size={16} />
                  <span>{label}</span>
                  {label === "Alerts" && unread > 0 && (
                    <b className="count">{unread}</b>
                  )}
                </NavLink>
              ))}
            </nav>
          )}
          <div className="nav-end">
            {data.data && (
              <span className="source-pill">
                <i />
                {data.data.source === "fixture"
                  ? "Fixture data"
                  : "End-of-day data"}
              </span>
            )}
            {me && (
              <NavLink to="/account" aria-label="Account" className="avatar">
                <UserRound size={17} />
              </NavLink>
            )}
          </div>
        </div>
      </header>
      <main id="main">
        {auth.error || metrics.error ? (
          <div className="error" role="alert">
            {messageOf(auth.error || metrics.error)}{" "}
            <button
              onClick={() => {
                void auth.refetch();
                void metrics.refetch();
              }}
            >
              Retry
            </button>
          </div>
        ) : auth.isPending || metrics.isPending ? (
          <div className="loading">Opening workspace…</div>
        ) : !me ? (
          <div className="access">
            <Access onAccount={start} />
            {demoAvailable ? (
              <button
                className="text-btn"
                onClick={async () => {
                  try {
                    start(await api<Account>("/auth/demo", "POST", {}));
                  } catch (e) {
                    setToast(messageOf(e));
                  }
                }}
              >
                Open fixture workspace
              </button>
            ) : null}
          </div>
        ) : (
          <Routes>
            <Route
              path="/screener"
              element={
                <Screener
                  account={me}
                  metrics={metrics.data || []}
                  notify={setToast}
                />
              }
            />
            <Route
              path="/saved-screens"
              element={<SavedScreens notify={setToast} />}
            />
            <Route path="/alerts" element={<Alerts notify={setToast} />} />
            <Route
              path="/data-health"
              element={<HealthPage metrics={metrics.data || []} />}
            />
            <Route path="/stock/:symbol" element={<StockRoute />} />
            <Route
              path="/account"
              element={
                <AccountPage account={me} onAccount={start} logout={logout} />
              }
            />
            <Route path="/login" element={<Access onAccount={start} />} />
            <Route path="*" element={<Navigate to="/screener" replace />} />
          </Routes>
        )}
      </main>
      <footer>
        <div>
          <Database size={13} />
          {data.data?.source === "fixture"
            ? "Synthetic fixture"
            : data.data
              ? "Yahoo / NSE"
              : "NSE equity research"}
          {data.data?.data_as_of && (
            <>
              <span>·</span>As of {niceDate(data.data.data_as_of)}
            </>
          )}
        </div>
        <div>
          Information only, not investment advice.<span>·</span>
          <a href="/api/docs">API docs</a>
        </div>
      </footer>
      {toast && (
        <div className="toast" role="status">
          <Check size={16} />
          {toast}
          <button
            onClick={() => setToast("")}
            aria-label="Dismiss notification"
          >
            <X size={14} />
          </button>
        </div>
      )}
    </div>
  );
}
createRoot(document.getElementById("root")!).render(
  <QueryClientProvider client={client}>
    <BrowserRouter>
      <App />
    </BrowserRouter>
  </QueryClientProvider>,
);
