import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, CircleAlert, MinusCircle } from "lucide-react";
import {
  ResponsiveContainer,
  LineChart,
  Line,
  BarChart,
  Bar,
  XAxis,
  YAxis,
  Tooltip,
  CartesianGrid,
} from "recharts";
import { Dialog } from "./Dialog";
import {
  api,
  fmt,
  niceDate,
  type Explanation,
  type Schema,
  type Screen,
} from "../lib/api";
export function StockDrawer({
  symbol,
  screen,
  onClose,
}: {
  symbol: string;
  screen: Screen;
  onClose: () => void;
}) {
  const info = useQuery({
    queryKey: ["stock", symbol],
    queryFn: () => api<Schema["Stock"]>("/stocks/" + symbol),
  });
  const evidence = useQuery({
    queryKey: ["evidence", symbol, screen],
    queryFn: () =>
      api<Explanation>("/screens/explain", "POST", { symbol, screen }),
  });
  const prices = useQuery({
    queryKey: ["prices", symbol],
    queryFn: () =>
      api<Schema["PricePoint"][]>("/stocks/" + symbol + "/prices?range=1y"),
  });
  const years = useQuery({
    queryKey: ["financials", symbol],
    queryFn: () =>
      api<Schema["Statement"][]>("/stocks/" + symbol + "/financials"),
  });
  const s = info.data,
    exp = evidence.data;
  return (
    <Dialog title={symbol} onClose={onClose} drawer>
      {info.error || evidence.error || prices.error || years.error ? (
        <p role="alert">Stock details could not be loaded.</p>
      ) : null}
      {s && (
        <>
          <div className="stock-head">
            <span className="tag">{s.sector}</span>
            <h2>{s.name}</h2>
            <p>
              {fmt(s.metrics.close, "inr")}{" "}
              <span className="muted">
                at close · {niceDate(s.price_as_of)}
              </span>
            </p>
          </div>
          <div className="stock-stats">
            {[
              ["Market cap", fmt(s.metrics.market_cap, "inr")],
              ["P/E", fmt(s.metrics.pe_ttm, "ratio")],
              ["ROE", fmt(s.metrics.roe, "pct", 1)],
            ].map(([label, val]) => (
              <div key={label}>
                <small>{label}</small>
                <strong>{val}</strong>
              </div>
            ))}
          </div>
        </>
      )}
      {exp && (
        <section>
          <h3>Screen evidence</h3>
          <p>{exp.summary}</p>
          {exp.groups.map((g) => (
            <details key={g.group} className="evidence" open>
              <summary>
                {g.passed === true ? (
                  <CheckCircle2 size={16} />
                ) : g.passed === false ? (
                  <CircleAlert size={16} />
                ) : (
                  <MinusCircle size={16} />
                )}
                <b>{g.label}</b>
                <span>
                  {g.passed == null ? "No data" : g.passed ? "Meets" : "Fails"}
                </span>
              </summary>
              {g.conditions.map((c, i) => (
                <div className="evidence-row" key={i}>
                  <span>{c.text}</span>
                  <small>
                    {c.passed == null
                      ? "No data"
                      : c.passed
                        ? "Meets"
                        : "Fails"}{" "}
                    · {niceDate(c.as_of)} · {c.source}
                  </small>
                </div>
              ))}
            </details>
          ))}
        </section>
      )}
      {prices.data?.length ? (
        <section>
          <h3>
            Price history <small>1 year · ₹</small>
          </h3>
          <div className="chart-legend">
            <i />
            Close <i />
            SMA 50 <i />
            SMA 200
          </div>
          <ResponsiveContainer width="100%" height={160}>
            <LineChart data={prices.data}>
              <CartesianGrid vertical={false} stroke="#dfe8e2" />
              <XAxis dataKey="date" hide />
              <YAxis
                width={40}
                tick={{ fontSize: 11 }}
                domain={["auto", "auto"]}
              />
              <Tooltip />
              <Line
                dataKey="close"
                stroke="#146255"
                dot={false}
                isAnimationActive={false}
              />
              <Line
                dataKey="sma_50"
                stroke="#a96b21"
                dot={false}
                isAnimationActive={false}
              />
              <Line
                dataKey="sma_200"
                stroke="#697aa4"
                dot={false}
                isAnimationActive={false}
              />
            </LineChart>
          </ResponsiveContainer>
        </section>
      ) : null}
      {years.data?.length ? (
        <section>
          <h3>
            Annual financials <small>₹ crore</small>
          </h3>
          <div className="chart-legend">
            <i />
            Revenue <i />
            Net income
          </div>
          <ResponsiveContainer width="100%" height={145}>
            <BarChart
              data={years.data.slice(-4).map((r) => ({
                year: "FY" + r.fiscal_year,
                Revenue: r.revenue == null ? null : r.revenue / 1e7,
                "Net income": r.net_income == null ? null : r.net_income / 1e7,
              }))}
            >
              <XAxis dataKey="year" tick={{ fontSize: 11 }} />
              <Tooltip />
              <Bar dataKey="Revenue" fill="#5d9e90" isAnimationActive={false} />
              <Bar
                dataKey="Net income"
                fill="#ae7d38"
                isAnimationActive={false}
              />
            </BarChart>
          </ResponsiveContainer>
        </section>
      ) : null}
      <small className="provenance">{exp?.provenance}</small>
    </Dialog>
  );
}
