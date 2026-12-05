import { useEffect, useRef, useState } from "react";
import { useDashboard, type CbInfo } from "../store";

const MAX_SCORE = 180;  // EMA+MOM+5M+HTF+MACD+ADX+VOL+SR+BB+PULL+VWAP+CNDL+1H+whale

function CbBanner({ cb }: { cb: CbInfo }) {
  const [now, setNow] = useState(Date.now());
  const startRemaining = useRef(cb.remaining);
  const startTs = useRef(Date.now());

  useEffect(() => {
    startRemaining.current = cb.remaining;
    startTs.current = Date.now();
  }, [cb.remaining]);

  useEffect(() => {
    const id = setInterval(() => setNow(Date.now()), 100);
    return () => clearInterval(id);
  }, []);

  const elapsed = (now - startTs.current) / 1000;
  const live = Math.max(0, startRemaining.current - elapsed);
  const effectiveTotal = cb.total > 0 ? cb.total : Math.max(1, startRemaining.current);
  const fraction = effectiveTotal > 0 ? Math.min(1, live / effectiveTotal) : 0;

  const mins = Math.floor(live / 60);
  const secs = Math.floor(live % 60);
  const display = mins > 0 ? `${mins}m${secs.toString().padStart(2, "0")}s` : `${secs}s`;

  if (live <= 0) {
    return (
      <span
        className="inline-block mt-0.5 px-1.5 py-px rounded text-[9px] font-bold tracking-wide text-gray-500"
        style={{ backgroundColor: "rgba(107,114,128,0.2)" }}
      >
        Waiting
      </span>
    );
  }

  return (
    <div
      className="flex items-center gap-2 mt-0.5 py-1 px-2 rounded animate-pulse"
      style={{ background: "rgba(239,68,68,0.08)", border: "1px solid rgba(239,68,68,0.15)" }}
    >
      <span className="text-[9px] font-bold text-red-400 tracking-wider">CB</span>
      <div className="relative h-1 w-12 rounded-full bg-red-950/60 overflow-hidden">
        <div
          className="absolute inset-y-0 left-0 rounded-full bg-red-500"
          style={{ width: `${fraction * 100}%` }}
        />
      </div>
      <span className="text-[9px] tabular-nums text-red-400 font-medium">{display}</span>
    </div>
  );
}
const PAIR_ICONS: Record<string, string> = {
  BTCUSDT: "/btc.svg",
  ETHUSDT: "/eth.png",
  DOGEUSDT: "/doge.png",
  XAUTUSDT: "/xau.png",
  XAGUSDT: "/xag.png",
  AAVEUSDT: "/aave.svg",
  NEARUSDT: "/near.svg",
  DOTUSDT: "/dot.svg",
  "1000PEPEUSDT": "/pepe.png",
  HBARUSDT: "/hbar.svg",
  HYPEUSDT: "/hype.png",
};

function PairIcon({ symbol }: { symbol: string }) {
  const src = PAIR_ICONS[symbol];
  if (!src) {
    return (
      <div className="w-7 h-7 rounded-full bg-gray-700 flex items-center justify-center shrink-0">
        <span className="text-[9px] font-bold text-gray-400">{symbol.slice(0, 2)}</span>
      </div>
    );
  }
  return (
    <img
      src={src}
      alt={symbol}
      className="w-7 h-7 rounded-full shrink-0 object-cover"
    />
  );
}

const DOT_SIZE = "w-3 h-3";

function TrendDot({ trend, label }: { trend: string | undefined; label: string }) {
  const t = (trend || "flat").toLowerCase();
  const bg =
    t === "up" ? "bg-green-400" : t === "down" ? "bg-red-400" : "bg-yellow-400";
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className={`inline-block ${DOT_SIZE} rounded-full ${bg}`} />
      <span className="text-[9px] text-gray-500">{label}</span>
    </div>
  );
}

function AtrExDot({ exhausted, disabled }: { exhausted: boolean; disabled?: boolean }) {
  const dotCl = disabled
    ? "bg-white/60"
    : exhausted
      ? "bg-red-500 animate-pulse"
      : "bg-gray-600";
  const textCl = disabled ? "text-white/70" : "text-gray-500";
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className={`inline-block ${DOT_SIZE} rounded-full ${dotCl}`} />
      <span className={`text-[8px] whitespace-nowrap ${textCl}`}>ATR ex.</span>
    </div>
  );
}

function WhaleDot({ state }: { state: string | null | undefined }) {
  const bg =
    state === "block" ? "bg-blue-500 animate-pulse" : state === "boost" ? "bg-yellow-400" : "bg-gray-600";
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className={`inline-block ${DOT_SIZE} rounded-full ${bg}`} />
      <span className="text-[8px] text-gray-500 whitespace-nowrap">Whale</span>
    </div>
  );
}

function SessionDot({ state, disabled }: { state: string | null | undefined; disabled?: boolean }) {
  const isBlock = state === "block";
  const bg = disabled
    ? "bg-white/60"
    : isBlock
      ? "bg-red-500 animate-pulse"
      : state === "quiet"
        ? "bg-blue-500"
        : state === "boost"
          ? "bg-yellow-400"
          : "bg-gray-600";
  const textCl = disabled ? "text-white/70" : isBlock ? "text-red-400 font-semibold" : "text-gray-500";
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className={`inline-block ${DOT_SIZE} rounded-full ${bg}`} />
      <span className={`text-[8px] whitespace-nowrap ${textCl}`}>
        {disabled ? "Sess." : isBlock ? "BLOCK" : "Sess."}
      </span>
    </div>
  );
}

function RsiBlockDot({ blockedBuy, blockedSell, disabled }: { blockedBuy: boolean; blockedSell: boolean; disabled?: boolean }) {
  const bg = disabled
    ? "bg-white/60"
    : blockedSell
      ? "bg-red-500 animate-pulse"
      : blockedBuy
        ? "bg-green-500 animate-pulse"
        : "bg-gray-600";
  const textCl = disabled ? "text-white/70" : blockedSell ? "text-red-400 font-semibold" : blockedBuy ? "text-green-400 font-semibold" : "text-gray-500";
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className={`inline-block ${DOT_SIZE} rounded-full ${bg}`} />
      <span className={`text-[8px] whitespace-nowrap ${textCl}`}>RSI</span>
    </div>
  );
}

function Rsi1hBlockDot({ blocked, rsi1h, disabled }: { blocked: boolean; rsi1h: number | null; disabled?: boolean }) {
  const label = rsi1h != null ? String(rsi1h) : "—";
  const bg = disabled ? "bg-white/60" : blocked ? "bg-purple-500 animate-pulse" : "bg-gray-600";
  const textCl = disabled ? "text-white/70" : blocked ? "text-purple-400 font-semibold" : "text-gray-500";
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className={`inline-block ${DOT_SIZE} rounded-full ${bg}`} />
      <span className={`text-[8px] whitespace-nowrap ${textCl}`}>{label}</span>
    </div>
  );
}

function GateDot({ blocked, disabled }: { blocked: boolean; disabled?: boolean }) {
  const bg = disabled ? "bg-white/60" : blocked ? "bg-orange-500 animate-pulse" : "bg-gray-600";
  const textCl = disabled ? "text-white/70" : blocked ? "text-orange-400 font-semibold" : "text-gray-500";
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className={`inline-block ${DOT_SIZE} rounded-full ${bg}`} />
      <span className={`text-[8px] whitespace-nowrap ${textCl}`}>Gate</span>
    </div>
  );
}

const FUNDING_BLOCK_LONG = 0.01;   // funding > 0.01% → block Sell (red)
const FUNDING_BLOCK_SHORT = -0.01; // funding < -0.01% → block Buy (green)

function FundingDot({ funding }: { funding: number | undefined }) {
  const val = funding ?? 0;
  const blockSell = val > FUNDING_BLOCK_LONG;
  const blockBuy = val < FUNDING_BLOCK_SHORT;
  const bg = blockSell ? "bg-red-500" : blockBuy ? "bg-green-500" : "bg-gray-600";
  const textCl = blockSell ? "text-red-400" : blockBuy ? "text-green-400" : "text-gray-500";
  const label = val !== 0 ? `${val >= 0 ? "+" : ""}${val.toFixed(2)}%` : "—";
  return (
    <div className="flex flex-col items-center gap-0.5">
      <span className={`inline-block ${DOT_SIZE} rounded-full ${bg}`} />
      <span className={`text-[8px] whitespace-nowrap ${textCl}`}>{label}</span>
    </div>
  );
}

function ScoreDonut({ score, dir }: { score: number; dir: string }) {
  const r = 18;
  const stroke = 4;
  const size = (r + stroke) * 2;
  const circumference = 2 * Math.PI * r;
  const frac = MAX_SCORE > 0 ? Math.min(1, score / MAX_SCORE) : 0;
  const arcLen = circumference * frac;

  const d = dir.toLowerCase();
  const arcColor =
    d === "l" || d === "long" ? "#22c55e" : d === "s" || d === "short" ? "#ef4444" : "#6b7280";

  if (score <= 0) {
    return (
      <div className="flex items-center justify-center" style={{ width: size, height: size }}>
        <span className="text-gray-600 text-xs">—</span>
      </div>
    );
  }

  return (
    <div className="relative flex items-center justify-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle
          cx={r + stroke} cy={r + stroke} r={r}
          fill="none" stroke="rgba(255,255,255,0.06)" strokeWidth={stroke}
        />
        <circle
          cx={r + stroke} cy={r + stroke} r={r}
          fill="none" stroke={arcColor} strokeWidth={stroke}
          strokeDasharray={`${arcLen} ${circumference}`}
          strokeLinecap="round"
          transform={`rotate(-90 ${r + stroke} ${r + stroke})`}
        />
      </svg>
      <div className="absolute inset-0 flex items-center justify-center">
        <span className="text-[11px] font-bold tabular-nums" style={{ color: arcColor }}>
          {score}
        </span>
      </div>
    </div>
  );
}

export default function PairsMonitor() {
  const pairs = useDashboard((s) => s.pairsMonitor);
  const cbPerSymbol = useDashboard((s) => s.cbPerSymbol);

  return (
    <div className="card">
      <h2 className="card-title px-5 pt-4 pb-2">Pairs Monitor</h2>

      <div className="space-y-0.5 pb-3">
        {pairs.length === 0 ? (
          <p className="px-5 py-10 text-center text-gray-600 text-sm">
            Waiting for data…
          </p>
        ) : (
          pairs.map((p) => (
            <div
              key={p.symbol}
              className="flex items-center px-5 py-2.5 transition-colors hover:bg-purple-500/[0.06]"
            >
              <div className="flex items-center gap-3 w-[180px] shrink-0">
                <PairIcon symbol={p.symbol} />
                <div className="min-w-0">
                  <div className="flex items-center gap-2">
                    <span className="font-medium text-sm text-white">{p.symbol}</span>
                  </div>
                  {p.inPosition ? (
                    <span
                      className="inline-block mt-0.5 px-1.5 py-px rounded text-[9px] font-bold tracking-wide text-purple-300"
                      style={{ backgroundColor: "rgba(168,85,247,0.2)" }}
                    >
                      IN POS
                    </span>
                  ) : (cbPerSymbol[p.symbol]?.remaining ?? 0) > 0.5 ? (
                    <CbBanner cb={cbPerSymbol[p.symbol]} />
                  ) : (
                    <span
                      className="inline-block mt-0.5 px-1.5 py-px rounded text-[9px] font-bold tracking-wide text-gray-500"
                      style={{ backgroundColor: "rgba(107,114,128,0.2)" }}
                    >
                      Waiting
                    </span>
                  )}
                </div>
              </div>

              <div className="flex items-center justify-center gap-2.5 flex-1">
                <TrendDot trend={p.m5} label="5M" />
                <TrendDot trend={p.htf} label="15M" />
                <TrendDot trend={p.h1} label="1H" />
                <TrendDot trend={p.h4} label="4H" />
                <TrendDot trend={p.h1d} label="1D" />
                <div className="w-px h-5 bg-gray-700 mx-1" />
                <AtrExDot exhausted={!!p.atrExhausted} disabled={p.filterDisabled?.atrExhaustion} />
                <WhaleDot state={p.whaleState} />
                <SessionDot state={p.sessionState} disabled={p.filterDisabled?.session} />
                <GateDot
                  blocked={
                    (p.scoreDir === "L" && p.m5 !== "up" && p.htf !== "up") ||
                    (p.scoreDir === "S" && p.m5 !== "down" && p.htf !== "down")
                  }
                  disabled={p.filterDisabled?.gate}
                />
                <RsiBlockDot blockedBuy={!!p.rsiBlockedBuy} blockedSell={!!p.rsiBlockedSell} disabled={p.filterDisabled?.rsi} />
                <Rsi1hBlockDot blocked={!!p.impulseBlocked} rsi1h={p.impulseRsi1h ?? null} disabled={p.filterDisabled?.impulse} />
                <FundingDot funding={p.funding} />
              </div>

              <div className="ml-4">
                <ScoreDonut score={p.score} dir={p.scoreDir} />
              </div>
            </div>
          ))
        )}
      </div>
    </div>
  );
}
