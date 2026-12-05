import { useDashboard, type Position } from "../store";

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

function PairCell({ symbol, dimmed }: { symbol: string; dimmed?: boolean }) {
  const src = PAIR_ICONS[symbol];
  return (
    <td className="px-5 py-2">
      <div className="flex items-center gap-2.5">
        {src ? (
          <img src={src} alt={symbol} className="w-6 h-6 rounded-full object-cover shrink-0" />
        ) : (
          <div className="w-6 h-6 rounded-full bg-gray-700 shrink-0" />
        )}
        <span className={`font-medium text-sm ${dimmed ? "text-white/40" : "text-white"}`}>
          {symbol}
        </span>
      </div>
    </td>
  );
}

function pnlColor(val: number) {
  return val > 0 ? "text-green-400" : val < 0 ? "text-red-400" : "text-gray-400";
}

function fmtPrice(price: number) {
  if (price >= 1000) return price.toLocaleString(undefined, { minimumFractionDigits: 2, maximumFractionDigits: 2 });
  if (price >= 1) return price.toFixed(2);
  return price.toFixed(4);
}

function ForceCloseButton({ symbol }: { symbol: string }) {
  const forceClose = useDashboard((s) => s.forceClose);
  const closingSymbol = useDashboard((s) => s.closingSymbol);
  const isClosing = closingSymbol === symbol;
  return (
    <td className="px-3 pr-5 py-2 text-right">
      <button
        onClick={() => !isClosing && forceClose(symbol)}
        disabled={isClosing}
        className="text-gray-500 hover:text-red-400 transition-colors p-1 rounded hover:bg-red-500/10 disabled:opacity-50"
        title={isClosing ? `Closing ${symbol}...` : `Force close ${symbol} by market`}
      >
        <svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round">
          <line x1="4" y1="4" x2="12" y2="12" />
          <line x1="12" y1="4" x2="4" y2="12" />
        </svg>
      </button>
    </td>
  );
}

function PnlDonut({ pnlPct, tpPct, slPct, leverage }: { pnlPct: number; tpPct: number; slPct: number; leverage: number }) {
  const r = 14;
  const stroke = 3;
  const size = (r + stroke) * 2;
  const circumference = 2 * Math.PI * r;

  const lev = leverage > 0 ? leverage : 5;
  const rawPct = pnlPct / lev;
  const inProfit = rawPct >= 0;
  const frac = inProfit
    ? tpPct > 0 ? Math.min(1, rawPct / tpPct) : 0
    : slPct > 0 ? Math.min(1, Math.abs(rawPct) / slPct) : 0;
  const arcLen = circumference * frac;
  const color = inProfit ? "#22c55e" : "#ef4444";
  const pctText = Math.round(frac * 100);

  return (
    <div className="relative flex items-center justify-center" style={{ width: size, height: size }}>
      <svg width={size} height={size} viewBox={`0 0 ${size} ${size}`}>
        <circle
          cx={r + stroke} cy={r + stroke} r={r}
          fill="none" stroke="rgba(255,255,255,0.06)" strokeWidth={stroke}
        />
        <circle
          cx={r + stroke} cy={r + stroke} r={r}
          fill="none" stroke={color} strokeWidth={stroke}
          strokeDasharray={`${arcLen} ${circumference}`}
          strokeLinecap="round"
          transform={`rotate(-90 ${r + stroke} ${r + stroke})`}
        />
      </svg>
      <div className="absolute inset-0 flex items-center justify-center">
        <span className="text-[9px] font-bold tabular-nums" style={{ color }}>
          {pctText}
        </span>
      </div>
    </div>
  );
}

function OpenRow({ p, leverage }: { p: Position; leverage: number }) {
  return (
    <tr className="transition-colors hover:bg-purple-500/[0.06] h-[50px]">
      <PairCell symbol={p.symbol} />
      <td className="px-3 py-2 text-right text-gray-400 text-sm tabular-nums">
        ${fmtPrice(p.markPrice)}
      </td>
      <td className="px-3 py-2 text-center">
        <span
          className={`inline-block px-2.5 py-0.5 rounded text-[11px] font-bold tracking-wide ${
            p.side === "Buy" ? "text-green-400" : "text-red-400"
          }`}
          style={{
            backgroundColor:
              p.side === "Buy"
                ? "rgba(34,197,94,0.15)"
                : "rgba(239,68,68,0.15)",
          }}
        >
          {p.side === "Buy" ? "LONG" : "SHORT"}
        </span>
      </td>
      <td className="px-3 py-2 text-right text-gray-300 text-sm tabular-nums">
        ${(p.qty * p.markPrice).toFixed(2)}
      </td>
      <td className="px-3 py-2 text-right text-gray-300 text-sm tabular-nums">
        {fmtPrice(p.entryPrice)}
      </td>
      <td className={`px-3 py-2 text-right font-medium text-sm tabular-nums ${pnlColor(p.pnlPct)}`}>
        {p.pnlPct >= 0 ? "+" : ""}{p.pnlPct.toFixed(2)}%
      </td>
      <td className={`px-3 py-2 text-right font-medium text-sm tabular-nums ${pnlColor(p.pnlUsd)}`}>
        ${p.pnlUsd >= 0 ? "+" : ""}{p.pnlUsd.toFixed(2)}
      </td>
      <td className="px-1 py-2 text-center">
        <div className="flex justify-center">
          <PnlDonut pnlPct={p.pnlPct} tpPct={p.tpPct} slPct={p.slPct} leverage={leverage} />
        </div>
      </td>
      <td className="px-3 py-2 text-right text-sm tabular-nums text-gray-400">
        ${p.totalFeeUsd != null ? p.totalFeeUsd.toFixed(4) : "—"}
      </td>
      <td className={`px-3 py-2 text-right text-sm tabular-nums ${pnlColor(p.bePnlUsd ?? 0)}`}>
        {p.bePnlUsd != null ? `${p.bePnlUsd >= 0 ? "+" : ""}$${p.bePnlUsd.toFixed(2)}` : "—"}
      </td>
      <td className="px-3 py-2 text-center text-gray-400 text-sm">
        {p.heldMin.toFixed(1)}m
      </td>
      <td className="px-3 py-2 text-center">
        {p.breakeven ? (
          <span className="text-green-400">&#x2713;</span>
        ) : (
          <span className="text-gray-600">—</span>
        )}
      </td>
      <ForceCloseButton symbol={p.symbol} />
    </tr>
  );
}

export default function PositionsTable() {
  const positions = useDashboard((s) => s.positions);
  const leverage = useDashboard((s) => s.leverage);

  return (
    <div className="card">
      <h2 className="card-title px-5 pt-4 pb-4">Open Positions</h2>

      <div className="overflow-x-auto pb-5">
        {positions.length === 0 ? (
          <div
            className="mx-5 mb-5 rounded-lg text-center text-sm text-gray-500 py-8"
            style={{ background: "rgba(139,92,246,0.08)" }}
          >
            waiting for signal
          </div>
        ) : (
          <table className="w-full min-w-full text-sm border-separate border-spacing-0 table-fixed">
            <thead>
              <tr className="text-gray-500 text-[11px] uppercase tracking-wider">
                <th className="px-5 py-2 text-left font-medium">Symbol</th>
                <th className="px-3 py-2 text-right font-medium">Price</th>
                <th className="px-3 py-2 text-center font-medium">Side</th>
                <th className="px-3 py-2 text-right font-medium">Size</th>
                <th className="px-3 py-2 text-right font-medium">Entry</th>
                <th className="px-3 py-2 text-right font-medium">PnL %</th>
                <th className="px-3 py-2 text-right font-medium">PnL $</th>
                <th className="px-1 py-2 text-center font-medium w-10"></th>
                <th className="px-3 py-2 text-right font-medium">Commission</th>
                <th className="px-3 py-2 text-right font-medium">BE PnL</th>
                <th className="px-3 py-2 text-center font-medium">Held</th>
                <th className="px-3 py-2 text-center font-medium">BE</th>
                <th className="px-3 pr-5 py-2 text-right font-medium w-10"></th>
              </tr>
            </thead>
            <tbody>
              {positions.map((p) => (
                <OpenRow key={p.symbol} p={p} leverage={leverage} />
              ))}
            </tbody>
          </table>
        )}
      </div>
    </div>
  );
}
