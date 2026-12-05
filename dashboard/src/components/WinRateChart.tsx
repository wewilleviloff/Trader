import { useEffect, useMemo, useRef, useState } from "react";
import { useDashboard, type WrPoint } from "../store";

const H = 280;
const PAD = { top: 28, right: 20, bottom: 36, left: 52 };

const GRID_STYLE = "rgba(139,92,246,0.06)";
const GRID_DASH = "4 4";

function formatTime(ts: number, period: string): string {
  const d = new Date(ts * 1000);
  if (period === "day") {
    return d.toLocaleTimeString("en-GB", { hour: "2-digit" });
  }
  return d.toLocaleDateString("en-GB", { day: "2-digit", month: "short" });
}

function buildTimeTicks(minTs: number, maxTs: number, period: string): number[] {
  const step = period === "day" ? 3600 : period === "week" ? 86400 : 86400 * 3;
  const first = Math.ceil(minTs / step) * step;
  const ticks: number[] = [];
  for (let t = first; t <= maxTs; t += step) ticks.push(t);
  return ticks;
}

type Pt = { x: number; y: number };

function linePath(pts: Pt[]): string {
  if (pts.length < 2) return "";
  return pts.map((p, i) => (i === 0 ? `M ${p.x},${p.y}` : `L ${p.x},${p.y}`)).join(" ");
}

function lineAreaPath(pts: Pt[], baseY: number): string {
  if (pts.length < 2) return "";
  const line = linePath(pts);
  return `${line} L ${pts[pts.length - 1].x},${baseY} L ${pts[0].x},${baseY} Z`;
}

export default function WinRateChart() {
  const wrHistory = useDashboard((s) => s.wrHistory);
  const wrPeriod = useDashboard((s) => s.wrPeriod);
  const fetchWrHistory = useDashboard((s) => s.fetchWrHistory);
  const containerRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(500);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  useEffect(() => {
    fetchWrHistory("day");
  }, [fetchWrHistory]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const ro = new ResizeObserver((entries) => {
      for (const e of entries) setWidth(e.contentRect.width);
    });
    ro.observe(el);
    setWidth(el.clientWidth);
    return () => ro.disconnect();
  }, []);

  const chartW = width - PAD.left - PAD.right;
  const chartH = H - PAD.top - PAD.bottom;

  const yLevels: number[] = [];
  for (let v = 0; v <= 100; v += 10) yLevels.push(v);

  const { points, timeTicks, minTs, maxTs } = useMemo(() => {
    const pts = wrHistory.filter((p) => p.total > 0);
    if (pts.length === 0)
      return { points: [] as { x: number; y: number; p: WrPoint }[], timeTicks: [] as number[], minTs: 0, maxTs: 1 };

    const minTs = Math.min(...pts.map((p) => p.timestamp));
    const maxTs = Math.max(...pts.map((p) => p.timestamp));
    const tsRange = maxTs - minTs || 1;
    const xScale = (ts: number) => PAD.left + ((ts - minTs) / tsRange) * chartW;
    const yScale = (wr: number) => PAD.top + chartH - (wr / 100) * chartH;

    const mapped = pts.map((p) => ({ x: xScale(p.timestamp), y: yScale(p.winRate), p }));
    const timeTicks = buildTimeTicks(minTs, maxTs, wrPeriod);

    return { points: mapped, timeTicks, minTs, maxTs };
  }, [wrHistory, chartW, chartH, wrPeriod]);

  const tsRange = maxTs - minTs || 1;
  const xScale = (ts: number) => PAD.left + ((ts - minTs) / tsRange) * chartW;
  const yScale = (wr: number) => PAD.top + chartH - (wr / 100) * chartH;
  const bottomY = PAD.top + chartH;
  const fiftyY = yScale(50);

  const tooltipPt = hoverIdx !== null ? points[hoverIdx] : null;
  const ttW = 200;
  const ttH = 58;
  const ttX = tooltipPt ? Math.max(PAD.left, Math.min(tooltipPt.x - ttW / 2, width - PAD.right - ttW)) : 0;
  const ttY = tooltipPt ? (tooltipPt.y - ttH - 14 < PAD.top ? tooltipPt.y + 16 : tooltipPt.y - ttH - 12) : 0;

  const pathD = points.length >= 2 ? linePath(points) : "";
  const areaPath = points.length >= 2 ? lineAreaPath(points, bottomY) : "";

  return (
    <div className="card flex flex-col">
      <div className="flex items-center justify-between px-5 py-3">
        <h2 className="card-title !p-0">Win Rate</h2>
        <div className="flex gap-1">
          {(["day", "week", "month"] as const).map((p) => (
            <button
              key={p}
              onClick={() => fetchWrHistory(p)}
              className={`px-2.5 py-1 rounded-lg text-xs font-medium capitalize ${
                wrPeriod === p ? "bg-violet-600 text-white" : "bg-white/5 text-gray-400 hover:bg-white/10"
              }`}
            >
              {p}
            </button>
          ))}
        </div>
      </div>
      <div ref={containerRef} className="px-3 pb-3 flex-1">
        {points.length === 0 ? (
          <p className="text-center text-gray-600 text-sm py-12">No trades in this period</p>
        ) : (
          <svg width={width} height={H} className="block">
            <defs>
              <linearGradient id="wrAreaGrad2" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="rgba(139,92,246,0.30)" />
                <stop offset="70%" stopColor="rgba(139,92,246,0.08)" />
                <stop offset="100%" stopColor="rgba(139,92,246,0)" />
              </linearGradient>
              <filter id="wrDotGlow">
                <feGaussianBlur stdDeviation="3" result="blur" />
                <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
            </defs>

            {/* Y grid — 10% steps */}
            {yLevels.map((v) => {
              const y = yScale(v);
              const isFifty = v === 50;
              return (
                <g key={v}>
                  <line
                    x1={PAD.left} y1={y} x2={width - PAD.right} y2={y}
                    stroke={isFifty ? "rgba(156,163,175,0.25)" : GRID_STYLE}
                    strokeWidth={isFifty ? 1.5 : 1}
                    strokeDasharray={isFifty ? undefined : GRID_DASH}
                  />
                  <text x={PAD.left - 8} y={y + 4} fill="#6b7280" fontSize={10} textAnchor="end">
                    {v}%
                  </text>
                </g>
              );
            })}

            {/* X grid */}
            {timeTicks.map((ts) => {
              const x = xScale(ts);
              if (x < PAD.left || x > width - PAD.right) return null;
              return (
                <g key={ts}>
                  <line x1={x} y1={PAD.top} x2={x} y2={bottomY} stroke={GRID_STYLE} strokeWidth={1} strokeDasharray={GRID_DASH} />
                  <text x={x} y={H - 6} fill="#6b7280" fontSize={10} textAnchor="middle">{formatTime(ts, wrPeriod)}</text>
                </g>
              );
            })}

            {/* 50% label */}
            <text x={width - PAD.right + 2} y={fiftyY + 3} fill="rgba(156,163,175,0.5)" fontSize={9} textAnchor="start">
              50%
            </text>

            {/* Area fill */}
            {areaPath && <path d={areaPath} fill="url(#wrAreaGrad2)" />}

            {/* Line */}
            {pathD && (
              <path d={pathD} fill="none" stroke="#8b5cf6" strokeWidth={2.5} strokeLinecap="round" strokeLinejoin="round" />
            )}

            {/* Data dots */}
            {points.map((pt, i) => {
              const color = pt.p.winRate >= 65 ? "#22c55e" : pt.p.winRate < 50 ? "#ef4444" : "#8b5cf6";
              const isHover = hoverIdx === i;
              return (
                <g key={i} filter={isHover ? "url(#wrDotGlow)" : undefined}>
                  <circle
                    cx={pt.x} cy={pt.y} r={isHover ? 7 : 4}
                    fill={color} stroke={isHover ? "rgba(255,255,255,0.9)" : "rgba(0,0,0,0.3)"}
                    strokeWidth={isHover ? 2.5 : 1.5}
                    className="cursor-pointer transition-all"
                    onMouseEnter={() => setHoverIdx(i)} onMouseLeave={() => setHoverIdx(null)}
                  />
                </g>
              );
            })}

            {/* Tooltip */}
            {tooltipPt && (
              <g>
                <rect x={ttX} y={ttY} width={ttW} height={ttH} rx={8}
                  fill="rgba(10,8,20,0.95)" stroke="rgba(139,92,246,0.35)" strokeWidth={1} />
                <text x={ttX + ttW / 2} y={ttY + 22} fill="#e5e7eb" fontSize={12} textAnchor="middle" fontWeight="600">
                  {formatTime(tooltipPt.p.timestamp, wrPeriod)} — WR: {tooltipPt.p.winRate}%
                </text>
                <text x={ttX + ttW / 2} y={ttY + 42} fill="#9ca3af" fontSize={11} textAnchor="middle">
                  {tooltipPt.p.wins}W / {tooltipPt.p.losses}L (n={tooltipPt.p.total}) | ${tooltipPt.p.pnl.toFixed(2)}
                </text>
              </g>
            )}
          </svg>
        )}
      </div>
    </div>
  );
}
