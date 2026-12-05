import { useEffect, useState } from "react";
import { useDashboard } from "../store";

function SonarIcon({ active }: { active: boolean }) {
  if (!active) return null;
  return (
    <div className="relative w-6 h-6 flex items-center justify-center shrink-0">
      <span
        className="absolute w-5 h-5 rounded-full sonar-ring"
        style={{ border: "2px solid rgba(139,92,246,0.6)" }}
      />
      <span
        className="absolute w-5 h-5 rounded-full sonar-ring-delay"
        style={{ border: "2px solid rgba(139,92,246,0.4)" }}
      />
      <span
        className="w-2.5 h-2.5 rounded-full"
        style={{ background: "#8b5cf6" }}
      />
    </div>
  );
}

function CountdownBar({
  label,
  deadline,
  intervalSec,
  color,
}: {
  label: string;
  deadline: number;
  intervalSec: number;
  color: string;
}) {
  const [now, setNow] = useState(Date.now());

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 80);
    return () => clearInterval(id);
  }, []);

  const intervalMs = intervalSec * 1000;
  const remaining = Math.max(0, deadline - now);
  const fraction = intervalMs > 0 ? Math.min(1, remaining / intervalMs) : 0;
  const displaySec = (remaining / 1000).toFixed(1);

  return (
    <div className="flex items-center gap-1.5">
      <span className="text-xs uppercase tracking-wider text-gray-500 shrink-0">
        {label}
      </span>
      <div className="relative h-1.5 w-24 rounded-full bg-white/5 overflow-hidden">
        <div
          className="absolute inset-y-0 left-0 rounded-full"
          style={{
            width: `${fraction * 100}%`,
            backgroundColor: color,
            opacity: fraction < 0.1 ? 0.4 : 1,
            transition: fraction > 0.95 ? "width 0.3s ease-out" : "none",
          }}
        />
      </div>
      <span className="text-xs tabular-nums text-gray-500 w-8 text-right">
        {`${displaySec}s`}
      </span>
    </div>
  );
}


function StatusDot({
  connected,
  running,
}: {
  connected: boolean;
  running: boolean;
}) {
  const color = connected
    ? running
      ? "bg-green-500 shadow-green-500/50"
      : "bg-yellow-500 shadow-yellow-500/50"
    : "bg-red-500 shadow-red-500/50";
  const label = connected ? (running ? "LIVE" : "IDLE") : "OFF";

  return (
    <div className="flex items-center gap-1.5">
      <span className={`w-2 h-2 rounded-full shadow-[0_0_6px] ${color}`} />
      <span className="text-[10px] tracking-widest text-gray-400 font-medium">
        {label}
      </span>
    </div>
  );
}

function LogoIcon() {
  return (
    <svg width="28" height="28" viewBox="0 0 28 28" fill="none">
      <defs>
        <linearGradient id="logoGrad" x1="0" y1="0" x2="28" y2="28">
          <stop offset="0%" stopColor="#8b5cf6" />
          <stop offset="100%" stopColor="#6366f1" />
        </linearGradient>
      </defs>
      <circle cx="14" cy="14" r="13" stroke="url(#logoGrad)" strokeWidth="2" fill="rgba(139,92,246,0.1)" />
      <text x="14" y="18" textAnchor="middle" fill="#a78bfa" fontSize="11" fontWeight="800" fontFamily="Inter, system-ui, sans-serif">
        AP
      </text>
    </svg>
  );
}

function TradesDonut({
  total,
  wins,
  losses,
}: {
  total: number;
  wins: number;
  losses: number;
}) {
  const r = 62;
  const stroke = 10;
  const size = (r + stroke) * 2;
  const circumference = 2 * Math.PI * r;

  const winFrac = total > 0 ? wins / total : 0;
  const lossFrac = total > 0 ? losses / total : 0;
  const winLen = circumference * winFrac;
  const lossLen = circumference * lossFrac;
  const cx = r + stroke;
  const cy = r + stroke;

  return (
    <div className="relative flex items-center justify-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle cx={cx} cy={cy} r={r} fill="none" stroke="rgba(255,255,255,0.05)" strokeWidth={stroke} />
        {total > 0 && (
          <>
            <circle
              cx={cx} cy={cy} r={r}
              fill="none" stroke="#22c55e" strokeWidth={stroke}
              strokeDasharray={`${winLen} ${circumference - winLen}`}
              transform={`rotate(-90 ${cx} ${cy})`}
            />
            <circle
              cx={cx} cy={cy} r={r}
              fill="none" stroke="#ef4444" strokeWidth={stroke}
              strokeDasharray={`${lossLen} ${circumference - lossLen}`}
              strokeDashoffset={-winLen}
              transform={`rotate(-90 ${cx} ${cy})`}
            />
          </>
        )}
      </svg>
      <div className="absolute inset-0 flex flex-col items-center justify-center">
        <span className="text-2xl font-bold text-white tabular-nums leading-none">
          {total}
        </span>
        <div className="flex gap-1.5 mt-1">
          <span className="text-[11px] font-semibold tabular-nums" style={{ color: "#22c55e" }}>{wins}W</span>
          <span className="text-[11px] font-semibold tabular-nums" style={{ color: "#ef4444" }}>{losses}L</span>
        </div>
      </div>
    </div>
  );
}

const SYMBOL_COLORS: Record<string, string> = {
  BTCUSDT: "#f97316",
  XAUTUSDT: "#ca8a04",
  XAGUSDT: "#c0c0c0",
  AAVEUSDT: "#B6509E",
  NEARUSDT: "#e5e7eb",
  DOTUSDT: "#e6007a",
  "1000PEPEUSDT": "#22c55e",
  HBARUSDT: "#3b82f6",
};

const SYMBOL_LABELS: Record<string, string> = {
  BTCUSDT: "BTC",
  XAUTUSDT: "XAU",
  XAGUSDT: "XAG",
  AAVEUSDT: "AAVE",
  NEARUSDT: "NEAR",
  DOTUSDT: "DOT",
  "1000PEPEUSDT": "PEPE",
  HBARUSDT: "HBAR",
};

function adjustBrightness(hex: string, percent: number): string {
  const num = parseInt(hex.replace("#", ""), 16);
  const r = Math.min(255, Math.max(0, ((num >> 16) & 0xff) + Math.round(255 * percent / 100)));
  const g = Math.min(255, Math.max(0, ((num >> 8) & 0xff) + Math.round(255 * percent / 100)));
  const b = Math.min(255, Math.max(0, (num & 0xff) + Math.round(255 * percent / 100)));
  return `#${((r << 16) | (g << 8) | b).toString(16).padStart(6, "0")}`;
}

function DistributionDonutWheel({
  bySymbol,
  wlBySymbol,
}: {
  bySymbol: Record<string, number>;
  wlBySymbol?: Record<string, { wins: number; losses: number }>;
}) {
  const r = 62;
  const stroke = 10;
  const size = (r + stroke) * 2;
  const circumference = 2 * Math.PI * r;
  const cx = r + stroke;
  const cy = r + stroke;

  const entries = Object.entries(bySymbol).filter(([, v]) => v > 0);
  const total = entries.reduce((s, [, v]) => s + v, 0);

  const segments: { key: string; color: string; len: number; offset: number }[] = [];
  const glowArcs: { key: string; color: string; len: number; offset: number }[] = [];
  let offset = 0;
  for (const [sym, cnt] of entries) {
    const baseColor = SYMBOL_COLORS[sym] ?? "#6b7280";
    const symFrac = total > 0 ? cnt / total : 0;
    const symLen = circumference * symFrac;
    const symOffset = offset;
    const wl = wlBySymbol?.[sym];
    if (wl && cnt > 0) {
      const winFrac = wl.wins / cnt;
      const lossFrac = wl.losses / cnt;
      const winLen = symLen * winFrac;
      const lossLen = symLen * lossFrac;
      if (winLen > 0) {
        segments.push({ key: `${sym}-w`, color: adjustBrightness(baseColor, 12), len: winLen, offset });
        offset += winLen;
      }
      if (lossLen > 0) {
        segments.push({ key: `${sym}-l`, color: adjustBrightness(baseColor, -12), len: lossLen, offset });
        offset += lossLen;
      }
    } else {
      segments.push({ key: sym, color: baseColor, len: symLen, offset });
      offset += symLen;
    }
    glowArcs.push({ key: `${sym}-glow`, color: baseColor, len: symLen, offset: symOffset });
  }

  return (
    <div className="relative flex items-center justify-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <defs>
          <filter id="arcGlow" x="-30%" y="-30%" width="160%" height="160%">
            <feGaussianBlur stdDeviation="2" result="blur" />
            <feMerge>
              <feMergeNode in="blur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>
        <circle cx={cx} cy={cy} r={r} fill="none" stroke="rgba(255,255,255,0.05)" strokeWidth={stroke} />
        {segments.map((seg) => (
          <circle
            key={seg.key}
            cx={cx} cy={cy} r={r}
            fill="none"
            stroke={seg.color}
            strokeWidth={stroke}
            strokeDasharray={`${seg.len} ${circumference - seg.len}`}
            strokeDashoffset={-seg.offset}
            transform={`rotate(-90 ${cx} ${cy})`}
          />
        ))}
        {glowArcs.map((arc) => {
          const outerR = r + stroke / 2 + 1.5;
          const outerC = 2 * Math.PI * outerR;
          const outerLen = arc.len / circumference * outerC;
          const outerOff = arc.offset / circumference * outerC;
          const innerR = r - stroke / 2 - 1.5;
          const innerC = 2 * Math.PI * innerR;
          const innerLen = arc.len / circumference * innerC;
          const innerOff = arc.offset / circumference * innerC;
          return (
            <g key={arc.key}>
              <circle
                cx={cx} cy={cy} r={outerR}
                fill="none" stroke={arc.color} strokeWidth={1.5}
                strokeDasharray={`${outerLen} ${outerC - outerLen}`}
                strokeDashoffset={-outerOff}
                transform={`rotate(-90 ${cx} ${cy})`}
              />
              <circle
                cx={cx} cy={cy} r={innerR}
                fill="none" stroke={arc.color} strokeWidth={1.5}
                strokeDasharray={`${innerLen} ${innerC - innerLen}`}
                strokeDashoffset={-innerOff}
                transform={`rotate(-90 ${cx} ${cy})`}
              />
            </g>
          );
        })}
      </svg>
      <span className="absolute text-sm font-bold text-white tabular-nums">{total}</span>
    </div>
  );
}

function DistributionRows({
  bySymbol,
  wlBySymbol,
  visible,
}: {
  bySymbol: Record<string, number>;
  wlBySymbol?: Record<string, { wins: number; losses: number }>;
  visible: boolean;
}) {
  const entries = Object.entries(bySymbol).filter(([, v]) => v > 0);
  const total = entries.reduce((s, [, v]) => s + v, 0);

  return (
    <div
      className="flex flex-col gap-1 mt-3 w-full max-w-[170px] overflow-hidden transition-[max-height] duration-300 ease-out items-center"
      style={{ maxHeight: visible ? 250 : 0 }}
    >
      {entries.map(([sym], i) => {
        const pct = total > 0 ? ((bySymbol[sym] / total) * 100).toFixed(0) : "0";
        const color = SYMBOL_COLORS[sym] ?? "#6b7280";
        const wl = wlBySymbol?.[sym];
        return (
          <div
            key={sym}
            className="flex items-center justify-between w-full transition-opacity duration-200 ease-out"
            style={{
              opacity: visible ? 1 : 0,
              transitionDelay: visible ? `${i * 50}ms` : "0ms",
            }}
          >
            <div className="flex items-center gap-1.5">
              <span className="w-2.5 h-2.5 rounded-full shrink-0" style={{ background: color }} />
              <span className="text-xs text-gray-400">{SYMBOL_LABELS[sym] ?? sym}</span>
            </div>
            <div className="flex items-center gap-1 min-w-0">
              <span className="text-xs text-gray-300 tabular-nums font-semibold w-7 text-right shrink-0">{pct}%</span>
              {wl && (
                <span className="text-[10px] tabular-nums text-gray-500 shrink-0">
                  (<span style={{ color: "#22c55e" }}>{wl.wins}</span>/<span style={{ color: "#ef4444" }}>{wl.losses}</span>)
                </span>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}

export default function Header() {
  const [now, setNow] = useState(Date.now());
  const {
    connected,
    botRunning,
    balance,
    scanInterval,
    scanDeadline,
    mode,
    leverage,
    startBot,
    stopBot,
  } = useDashboard();

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 80);
    return () => clearInterval(id);
  }, []);

  const scanRemaining = Math.max(0, scanDeadline - now);
  const scanWorking = scanDeadline > 0 && scanRemaining <= 0;

  const toggleBot = () => {
    if (botRunning) stopBot();
    else startBot();
  };
  const toggleDisabled = !connected;

  return (
    <div className="flex flex-col gap-3 px-5 pt-4 pb-2">
      {/* Top bar */}
      <div className="flex items-center justify-between gap-4">
        {/* Left: logo + status */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-2">
            <LogoIcon />
            <span
              className="text-base font-extrabold tracking-widest"
              style={{ color: "#8b5cf6" }}
            >
              AI&thinsp;PROX
            </span>
          </div>
          <StatusDot connected={connected} running={botRunning} />
          {mode && (
            <span
              className="text-[10px] uppercase tracking-wider px-2 py-0.5 rounded font-semibold"
              style={{
                background: "rgba(139,92,246,0.12)",
                color: "#a78bfa",
                border: "1px solid rgba(139,92,246,0.2)",
              }}
            >
              {mode}
            </span>
          )}
        </div>

        {/* Center: countdowns + sonar + CB */}
        <div className="flex items-center gap-3">
          <div className="flex items-center gap-1.5">
            <CountdownBar
              label="Scan"
              deadline={scanDeadline}
              intervalSec={scanInterval}
              color="#8b5cf6"
            />
            <SonarIcon active={scanWorking} />
          </div>
        </div>

        {/* Right: balance + toggle */}
        <div className="flex items-center gap-4">
          <div className="flex items-center gap-3 text-sm">
            <span className="text-gray-500 text-xs">Balance</span>
            <span className="text-white font-semibold tabular-nums">
              ${balance.toFixed(2)}
            </span>
            <span
              className="text-[10px] px-1.5 py-0.5 rounded font-medium tabular-nums"
              style={{ background: "rgba(139,92,246,0.1)", color: "#a78bfa" }}
            >
              {leverage}×
            </span>
          </div>

          <button
            onClick={toggleBot}
            disabled={toggleDisabled}
            className="px-3 py-1 rounded-md text-[11px] font-semibold tracking-wide transition-all disabled:opacity-30 disabled:cursor-not-allowed"
            style={{
              background: botRunning
                ? "rgba(239,68,68,0.15)"
                : "rgba(34,197,94,0.15)",
              color: botRunning ? "#ef4444" : "#22c55e",
              border: `1px solid ${botRunning ? "rgba(239,68,68,0.25)" : "rgba(34,197,94,0.25)"}`,
            }}
          >
            {botRunning ? "■ STOP" : "▶ START"}
          </button>
        </div>
      </div>

    </div>
  );
}

function Speedometer({ value }: { value: number }) {
  const r = 56;
  const stroke = 6;
  const cx = 60;
  const cy = 58;
  const minVal = 0;
  const maxVal = 50;
  const clamped = Math.min(maxVal, Math.max(minVal, value));
  const fraction = maxVal > 0 ? clamped / maxVal : 0;
  const arcLen = Math.PI * r;
  const filledLen = arcLen * fraction;

  const tickStep = 10;
  const ticks: number[] = [];
  for (let v = 0; v <= maxVal; v += tickStep) ticks.push(v);

  return (
    <div className="relative flex items-center justify-center" style={{ width: 160, height: 95 }}>
      <svg viewBox="-10 0 140 95" className="block w-full h-full">
        <defs>
          <linearGradient id="speedoGrad" x1="0" y1="0" x2="1" y2="0">
            <stop offset="0%" stopColor="#22c55e" />
            <stop offset="50%" stopColor="#eab308" />
            <stop offset="100%" stopColor="#ef4444" />
          </linearGradient>
        </defs>
        <path
          d={`M ${cx - r} ${cy} A ${r} ${r} 0 0 0 ${cx + r} ${cy}`}
          fill="none"
          stroke="rgba(255,255,255,0.06)"
          strokeWidth={stroke}
          strokeLinecap="round"
        />
        <path
          d={`M ${cx - r} ${cy} A ${r} ${r} 0 0 0 ${cx + r} ${cy}`}
          fill="none"
          stroke="url(#speedoGrad)"
          strokeWidth={stroke}
          strokeLinecap="round"
          strokeDasharray={`${filledLen} ${arcLen}`}
        />
        {ticks.map((v) => {
          const angle = 180 - (v / maxVal) * 180;
          const rad = (angle * Math.PI) / 180;
          const innerR = r - stroke;
          const outerR = r + 2;
          const x1 = cx + innerR * Math.cos(rad);
          const y1 = cy - innerR * Math.sin(rad);
          const x2 = cx + outerR * Math.cos(rad);
          const y2 = cy - outerR * Math.sin(rad);
          const labelR = r + 12;
          const lx = cx + labelR * Math.cos(rad);
          const ly = cy - labelR * Math.sin(rad);
          const showLabel = v % 50 === 0;
          return (
            <g key={v}>
              <line x1={x1} y1={y1} x2={x2} y2={y2} stroke="rgba(139,92,246,0.3)" strokeWidth={1} />
              {showLabel && (
                <text x={lx} y={ly} fill="#6b7280" fontSize={9} textAnchor="middle" dominantBaseline="middle">
                  {v}
                </text>
              )}
            </g>
          );
        })}
        <text x={cx} y={cy - 2} fill="#e5e7eb" fontSize={18} fontWeight="bold" textAnchor="middle" dominantBaseline="middle">
          {Math.round(clamped)}
        </text>
        <text x={cx} y={cy + 14} fill="#6b7280" fontSize={10} textAnchor="middle" dominantBaseline="middle">
          Trades/h
        </text>
      </svg>
    </div>
  );
}

function MetricCard({
  title,
  children,
}: {
  title: string;
  children: React.ReactNode;
}) {
  return (
    <div className="card flex-1 min-w-0 flex flex-col">
      <h2 className="card-title px-5 pt-4 pb-2">{title}</h2>
      <div className="flex flex-col items-center justify-center text-center flex-1 px-4 pb-4">
        {children}
      </div>
    </div>
  );
}

function TradesCard({ stats }: { stats: { total?: number; wins?: number; losses?: number; tradesBySymbol?: Record<string, number>; tradesWlBySymbol?: Record<string, { wins: number; losses: number }> } }) {
  const [hovered, setHovered] = useState(false);
  const bySymbol = stats?.tradesBySymbol ?? {};
  const wlBySymbol = stats?.tradesWlBySymbol;
  const hasDistribution = Object.keys(bySymbol).length > 0;

  return (
    <div className="card flex-1 min-w-0 flex flex-col">
      <h2 className="card-title px-5 pt-4 pb-2">Trades Info</h2>
      <div
        className="flex flex-col items-center justify-center flex-1 px-4 pb-4"
        onMouseEnter={() => hasDistribution && setHovered(true)}
        onMouseLeave={() => setHovered(false)}
      >
        <div
          className="relative flex items-center justify-center cursor-pointer"
          style={{ minWidth: 126, minHeight: 126 }}
        >
          <div
            className="absolute inset-0 flex items-center justify-center transition-opacity duration-200"
            style={{ opacity: hovered ? 0 : 1 }}
          >
            <TradesDonut
              total={stats.total ?? 0}
              wins={stats.wins ?? 0}
              losses={stats.losses ?? 0}
            />
          </div>
          {hasDistribution && (
            <div
              className="absolute inset-0 flex items-center justify-center transition-opacity duration-200"
              style={{ opacity: hovered ? 1 : 0 }}
            >
              <DistributionDonutWheel bySymbol={bySymbol} wlBySymbol={wlBySymbol} />
            </div>
          )}
        </div>
        {hasDistribution && (
          <DistributionRows bySymbol={bySymbol} wlBySymbol={wlBySymbol} visible={hovered} />
        )}
      </div>
    </div>
  );
}

export function MetricCards() {
  const { stats } = useDashboard();

  const pnlColor = stats.totalPnl > 0 ? "#22c55e" : stats.totalPnl < 0 ? "#ef4444" : "#9ca3af";
  const wrColor = (stats.winRate ?? 0) >= 50 ? "#22c55e" : "#ef4444";

  return (
    <>
      <MetricCard title="Efficiency">
        <div className="flex flex-col gap-7 items-center">
          <div>
            <div className="text-[10px] text-gray-500 uppercase tracking-wider mb-1">Net PnL</div>
            <div
              className="text-4xl font-bold tabular-nums leading-none"
              style={{ color: pnlColor }}
            >
              {stats.totalPnl >= 0 ? "+" : ""}${(stats.totalPnl ?? 0).toFixed(2)}
            </div>
          </div>
          <div>
            <div className="text-[10px] text-gray-500 uppercase tracking-wider mb-1">Win Rate</div>
            <div
              className="text-4xl font-bold tabular-nums leading-none"
              style={{ color: wrColor }}
            >
              {(stats.winRate ?? 0).toFixed(1)}%
            </div>
          </div>
          <Speedometer value={stats.tradesPerHour ?? 0} />
        </div>
      </MetricCard>

      <TradesCard stats={stats} />
    </>
  );
}
