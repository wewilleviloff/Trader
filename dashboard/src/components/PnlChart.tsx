import { useEffect, useMemo, useRef, useState } from "react";
import { useDashboard, type PnlPoint } from "../store";

const H = 280;
const PAD = { top: 28, right: 20, bottom: 36, left: 56 };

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

function niceSteps(min: number, max: number, targetCount: number): number[] {
  const range = max - min || 1;
  const rawStep = range / targetCount;
  const mag = Math.pow(10, Math.floor(Math.log10(rawStep)));
  const options = [1, 2, 5, 10];
  let step = options[0] * mag;
  for (const o of options) {
    if (o * mag >= rawStep) { step = o * mag; break; }
  }
  const result: number[] = [];
  let v = Math.ceil(min / step) * step;
  while (v <= max) { result.push(v); v += step; }
  return result;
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

export default function PnlChart() {
  const pnlHistory = useDashboard((s) => s.pnlHistory);
  const pnlPeriod = useDashboard((s) => s.pnlPeriod);
  const fetchPnlHistory = useDashboard((s) => s.fetchPnlHistory);
  const containerRef = useRef<HTMLDivElement>(null);
  const [width, setWidth] = useState(500);
  const [hoverIdx, setHoverIdx] = useState<number | null>(null);

  useEffect(() => {
    fetchPnlHistory("day");
  }, [fetchPnlHistory]);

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

  const { points, timeTicks, minTs, maxTs, minPnl, maxPnl, ySteps, zeroY } = useMemo(() => {
    if (pnlHistory.length === 0)
      return {
        points: [] as { x: number; y: number; p: PnlPoint }[],
        timeTicks: [] as number[], minTs: 0, maxTs: 1, minPnl: 0, maxPnl: 1,
        ySteps: [] as number[], zeroY: PAD.top + chartH / 2,
      };

    const minTs = Math.min(...pnlHistory.map((p) => p.timestamp));
    const maxTs = Math.max(...pnlHistory.map((p) => p.timestamp));
    const allPnl = pnlHistory.map((p) => p.cumulativePnl);
    const rawMin = Math.min(0, ...allPnl);
    const rawMax = Math.max(0, ...allPnl);
    const margin = (rawMax - rawMin) * 0.12 || 1;
    const minPnl = rawMin - margin;
    const maxPnl = rawMax + margin;
    const pnlRange = maxPnl - minPnl || 1;

    const tsRange = maxTs - minTs || 1;
    const xScale = (ts: number) => PAD.left + ((ts - minTs) / tsRange) * chartW;
    const yScale = (pnl: number) => PAD.top + chartH - ((pnl - minPnl) / pnlRange) * chartH;
    const zeroY = yScale(0);

    const mapped = pnlHistory.map((p) => ({ x: xScale(p.timestamp), y: yScale(p.cumulativePnl), p }));
    const timeTicks = buildTimeTicks(minTs, maxTs, pnlPeriod);
    const ySteps = niceSteps(rawMin, rawMax, 5);
    if (!ySteps.includes(0)) ySteps.push(0);
    ySteps.sort((a, b) => a - b);

    return { points: mapped, timeTicks, minTs, maxTs, minPnl, maxPnl, ySteps, zeroY };
  }, [pnlHistory, chartW, chartH, pnlPeriod]);

  const tooltipPt = hoverIdx !== null ? points[hoverIdx] : null;
  const ttW = 200;
  const ttH = 58;
  const ttX = tooltipPt ? Math.max(PAD.left, Math.min(tooltipPt.x - ttW / 2, width - PAD.right - ttW)) : 0;
  const ttY = tooltipPt ? (tooltipPt.y - ttH - 14 < PAD.top ? tooltipPt.y + 16 : tooltipPt.y - ttH - 12) : 0;

  const pnlRange = maxPnl - minPnl || 1;
  const yScale = (pnl: number) => PAD.top + chartH - ((pnl - minPnl) / pnlRange) * chartH;
  const tsRange = maxTs - minTs || 1;
  const xScaleOut = (ts: number) => PAD.left + ((ts - minTs) / tsRange) * chartW;

  const pathD = points.length >= 2 ? linePath(points) : "";

  return (
    <div className="card flex flex-col">
      <div className="flex items-center justify-between px-5 py-3">
        <h2 className="card-title !p-0">Total PnL</h2>
        <div className="flex gap-1">
          {(["day", "week", "month"] as const).map((p) => (
            <button
              key={p}
              onClick={() => fetchPnlHistory(p)}
              className={`px-2.5 py-1 rounded-lg text-xs font-medium capitalize ${
                pnlPeriod === p ? "bg-emerald-600 text-white" : "bg-white/5 text-gray-400 hover:bg-white/10"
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
              <clipPath id="clipAbove">
                <rect x={PAD.left} y={PAD.top} width={chartW} height={Math.max(0, zeroY - PAD.top)} />
              </clipPath>
              <clipPath id="clipBelow">
                <rect x={PAD.left} y={zeroY} width={chartW} height={Math.max(0, PAD.top + chartH - zeroY)} />
              </clipPath>
              <linearGradient id="pnlGreenGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="rgba(34,197,94,0.35)" />
                <stop offset="100%" stopColor="rgba(34,197,94,0)" />
              </linearGradient>
              <linearGradient id="pnlRedGrad" x1="0" y1="0" x2="0" y2="1">
                <stop offset="0%" stopColor="rgba(239,68,68,0)" />
                <stop offset="100%" stopColor="rgba(239,68,68,0.35)" />
              </linearGradient>
              <filter id="dotGlow">
                <feGaussianBlur stdDeviation="3" result="blur" />
                <feMerge><feMergeNode in="blur" /><feMergeNode in="SourceGraphic" /></feMerge>
              </filter>
            </defs>

            {/* Y grid */}
            {ySteps.map((v) => {
              const y = yScale(v);
              const isZero = v === 0;
              return (
                <g key={v}>
                  <line
                    x1={PAD.left} y1={y} x2={width - PAD.right} y2={y}
                    stroke={isZero ? "rgba(156,163,175,0.3)" : GRID_STYLE}
                    strokeWidth={isZero ? 1.5 : 1}
                    strokeDasharray={isZero ? undefined : GRID_DASH}
                  />
                  <text x={PAD.left - 8} y={y + 4} fill="#6b7280" fontSize={10} textAnchor="end">
                    ${v.toFixed(v === Math.round(v) ? 0 : 1)}
                  </text>
                </g>
              );
            })}

            {/* X grid */}
            {timeTicks.map((ts) => {
              const x = xScaleOut(ts);
              if (x < PAD.left || x > width - PAD.right) return null;
              return (
                <g key={ts}>
                  <line x1={x} y1={PAD.top} x2={x} y2={PAD.top + chartH} stroke={GRID_STYLE} strokeWidth={1} strokeDasharray={GRID_DASH} />
                  <text x={x} y={H - 6} fill="#6b7280" fontSize={10} textAnchor="middle">{formatTime(ts, pnlPeriod)}</text>
                </g>
              );
            })}

            {/* Green area (above zero) */}
            {points.length >= 2 && (
              <path d={lineAreaPath(points, zeroY)} clipPath="url(#clipAbove)" fill="url(#pnlGreenGrad)" />
            )}
            {/* Red area (below zero) */}
            {points.length >= 2 && (
              <path d={lineAreaPath(points, zeroY)} clipPath="url(#clipBelow)" fill="url(#pnlRedGrad)" />
            )}

            {/* Line — green above zero, red below */}
            {pathD && (
              <>
                <path d={pathD} fill="none" stroke="#22c55e" strokeWidth={2.5} strokeLinecap="round" strokeLinejoin="round" clipPath="url(#clipAbove)" />
                <path d={pathD} fill="none" stroke="#ef4444" strokeWidth={2.5} strokeLinecap="round" strokeLinejoin="round" clipPath="url(#clipBelow)" />
              </>
            )}

            {/* Data dots */}
            {points.map((pt, i) => {
              const color = pt.p.cumulativePnl >= 0 ? "#22c55e" : "#ef4444";
              const isHover = hoverIdx === i;
              return (
                <g key={i} filter={isHover ? "url(#dotGlow)" : undefined}>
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
                  {formatTime(tooltipPt.p.timestamp, pnlPeriod)} — ${tooltipPt.p.cumulativePnl.toFixed(2)}
                </text>
                <text x={ttX + ttW / 2} y={ttY + 42} fill="#9ca3af" fontSize={11} textAnchor="middle">
                  Period: ${tooltipPt.p.pnl.toFixed(2)} | n={tooltipPt.p.total} trades
                </text>
              </g>
            )}
          </svg>
        )}
      </div>
    </div>
  );
}
