// Runs per day for the last 14 days, stacked by outcome. One axis, thin rounded bars with a 2 px
// gap between segments, recessive grid, legend, a hover tooltip per day, and a table view.
import { Table2, BarChart3 } from "lucide-react";
import { useEffect, useMemo, useRef, useState } from "react";
import { formatDay } from "../lib/format";
import { Button } from "./ui";

type Row = { day: string; status: string; n: number };
const SERIES = [
  { key: "completed", label: "Completed", color: "var(--chart-completed)" },
  { key: "other", label: "Escalated or other", color: "var(--chart-other)" },
  { key: "waiting", label: "Waiting (approval or details)", color: "var(--chart-waiting)" },
  { key: "failed", label: "Failed or rejected", color: "var(--chart-failed)" },
] as const;
type SeriesKey = (typeof SERIES)[number]["key"];

function bucket(status: string): SeriesKey {
  if (status === "completed") return "completed";
  if (status === "awaiting_approval" || status === "needs_clarification" || status === "running" || status === "received") return "waiting";
  if (status === "failed" || status === "rejected" || status === "cancelled") return "failed";
  return "other";
}

/** The n days ending at `today` (YYYY-MM-DD, the server's business date). */
function lastDays(n: number, today: string | null | undefined): string[] {
  const end = today ? new Date(`${today}T12:00:00Z`) : new Date();
  const fmt = new Intl.DateTimeFormat("en-CA", { timeZone: today ? "UTC" : "Asia/Kolkata" });
  const out: string[] = [];
  for (let i = n - 1; i >= 0; i--) out.push(fmt.format(new Date(end.getTime() - i * 86_400_000)));
  return out;
}

/** The element's rendered width, so SVG text stays at its real size at any width. */
function useWidth<T extends HTMLElement>(fallback: number) {
  const ref = useRef<T>(null);
  const [width, setWidth] = useState(fallback);
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const observer = new ResizeObserver(([entry]) => entry && setWidth(Math.max(280, Math.round(entry.contentRect.width))));
    observer.observe(el);
    return () => observer.disconnect();
  }, []);
  return { ref, width };
}

export function RunsChart({ rows, today }: { rows: Row[]; today?: string | null }) {
  const [asTable, setAsTable] = useState(false);
  const [hover, setHover] = useState<number | null>(null);
  const { ref, width } = useWidth<HTMLDivElement>(640);
  const days = useMemo(() => {
    const keys = lastDays(14, today);
    const map = new Map(keys.map((d) => [d, { completed: 0, other: 0, waiting: 0, failed: 0 } as Record<SeriesKey, number>]));
    for (const r of rows) {
      const slot = map.get(r.day);
      if (slot) slot[bucket(r.status)] += r.n;
    }
    return keys.map((day) => ({ day, ...map.get(day)! }));
  }, [rows, today]);
  const totals = days.map((d) => SERIES.reduce((n, s) => n + d[s.key], 0));
  const max = Math.max(4, ...totals);
  const step = max <= 8 ? 2 : max <= 20 ? 5 : max <= 50 ? 10 : Math.ceil(max / 50) * 10;
  const top = Math.ceil(max / step) * step;
  const W = width, H = 240, padL = 32, padR = 8, padT = 8, padB = 26;
  const plotW = W - padL - padR, plotH = H - padT - padB;
  const slot = plotW / days.length;
  const barW = Math.min(26, slot * 0.58);
  const y = (v: number) => padT + plotH - (v / top) * plotH;
  const ticks = Array.from({ length: top / step + 1 }, (_, i) => i * step);
  const total = totals.reduce((a, b) => a + b, 0);

  return (
    <div ref={ref}>
      <div className="row-between" style={{ marginBottom: 12 }}>
        <div className="legend" aria-hidden={asTable}>
          {SERIES.map((s) => <span key={s.key}><i style={{ background: s.color }} />{s.label}</span>)}
        </div>
        <Button size="sm" variant="ghost" icon={asTable ? BarChart3 : Table2} onClick={() => setAsTable(!asTable)}>
          {asTable ? "Show chart" : "Show table"}
        </Button>
      </div>
      {asTable ? (
        <div className="table-wrap">
          <table className="data">
            <thead><tr><th>Day</th>{SERIES.map((s) => <th key={s.key} className="right">{s.label}</th>)}<th className="right">Total</th></tr></thead>
            <tbody>
              {days.map((d, i) => (
                <tr key={d.day}><td>{formatDay(d.day)}</td>{SERIES.map((s) => <td key={s.key} className="right num">{d[s.key]}</td>)}<td className="right num strong">{totals[i]}</td></tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : (
        <div style={{ position: "relative" }}>
          <svg className="chart" width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
            aria-label={`Runs per day for the last 14 days, ${total} in total. Use "Show table" for the numbers.`}
            onMouseLeave={() => setHover(null)}>
            {ticks.map((t) => (
              <g key={t}>
                <line className={t === 0 ? "axis" : "grid"} x1={padL} x2={W - padR} y1={y(t)} y2={y(t)} strokeWidth={1} />
                <text x={padL - 8} y={y(t) + 4} textAnchor="end">{t}</text>
              </g>
            ))}
            {days.map((d, i) => {
              const cx = padL + slot * i + slot / 2;
              let base = 0;
              const parts = SERIES.filter((s) => d[s.key] > 0);
              return (
                <g key={d.day} opacity={hover === null || hover === i ? 1 : 0.45}>
                  {parts.map((s, j) => {
                    const v = d[s.key];
                    const y0 = y(base), y1 = y(base + v);
                    base += v;
                    const gap = j > 0 ? 2 : 0;          // 2 px surface gap between stacked segments
                    const h = Math.max(1, y0 - y1 - gap);
                    const isTop = j === parts.length - 1;
                    const r = isTop ? Math.min(4, h, barW / 2) : 0;
                    const x0 = cx - barW / 2, yt = y1;
                    const path = r > 0
                      ? `M${x0},${yt + h} V${yt + r} Q${x0},${yt} ${x0 + r},${yt} H${x0 + barW - r} Q${x0 + barW},${yt} ${x0 + barW},${yt + r} V${yt + h} Z`
                      : `M${x0},${yt} H${x0 + barW} V${yt + h} H${x0} Z`;
                    return <path key={s.key} d={path} fill={s.color} />;
                  })}
                  {(W >= 720 || i % 2 === days.length % 2) && (
                    <text x={cx} y={H - 8} textAnchor="middle">{formatDay(d.day)}</text>
                  )}
                  <rect x={padL + slot * i} y={padT} width={slot} height={plotH} fill="transparent"
                    onMouseEnter={() => setHover(i)} onFocus={() => setHover(i)} tabIndex={-1} />
                </g>
              );
            })}
          </svg>
          {hover !== null && (
            <div role="tooltip" style={{
              position: "absolute", top: 0, left: `${((padL + slot * hover + slot / 2) / W) * 100}%`,
              transform: `translateX(${hover > days.length / 2 ? "-105%" : "5%"})`, pointerEvents: "none",
              background: "var(--surface)", border: "1px solid var(--border)", borderRadius: 10, boxShadow: "var(--shadow-md)",
              padding: "8px 12px", fontSize: 12, minWidth: 170,
            }}>
              <div className="strong" style={{ marginBottom: 4 }}>{formatDay(days[hover]!.day)} · {totals[hover]} runs</div>
              {SERIES.map((s) => (
                <div key={s.key} className="row-between" style={{ gap: 12 }}>
                  <span className="row" style={{ gap: 6 }}><i style={{ width: 8, height: 8, borderRadius: 2, background: s.color, display: "inline-block" }} />{s.label}</span>
                  <span className="num strong">{days[hover]![s.key]}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
