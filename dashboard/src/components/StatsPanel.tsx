import { useDashboard, type Stats } from "../store";

function fmt(n: number) {
  return n >= 0 ? `+$${n.toFixed(2)}` : `-$${Math.abs(n).toFixed(2)}`;
}

function Metric({
  label,
  value,
  color = "text-white",
  size = "default",
}: {
  label: string;
  value: string;
  color?: string;
  size?: "default" | "sm";
}) {
  return (
    <div>
      <div className="text-gray-500 text-sm leading-tight">{label}</div>
      <div className={`font-semibold ${size === "sm" ? "text-base" : "text-xl"} ${color}`}>{value}</div>
    </div>
  );
}

export default function StatsPanel() {
  const stats: Stats = useDashboard((s) => s.stats) as Stats;
  const totalPnl = useDashboard((s) => s.totalPnl);

  if (!stats || !stats.total) {
    return (
      <div className="card">
        <h2 className="card-title px-5 pt-4 pb-2">Trade Stats</h2>
        <p className="text-gray-600 text-sm text-center py-4">No trades yet</p>
      </div>
    );
  }

  const avgWin = stats.wins > 0 ? stats.grossProfit / stats.wins : 0;
  const avgLoss = stats.losses > 0 ? stats.grossLoss / stats.losses : 0;
  const profitFactor =
    stats.grossLoss !== 0
      ? Math.abs(stats.grossProfit / stats.grossLoss)
      : stats.grossProfit > 0
        ? Infinity
        : 0;
  const wrColor = stats.winRate >= 50 ? "text-green-400" : "text-red-400";
  const pnlColor =
    stats.totalPnl > 0
      ? "text-green-400"
      : stats.totalPnl < 0
        ? "text-red-400"
        : "text-gray-400";
  const openPnlColor =
    totalPnl > 0 ? "text-green-400" : totalPnl < 0 ? "text-red-400" : "text-gray-400";

  return (
    <div className="card flex flex-col">
      <h2 className="card-title px-5 pt-4 pb-2">Trade Stats</h2>
      <div className="grid grid-cols-2 gap-x-3 gap-y-2.5 px-5 pb-4 flex-1 place-content-center">
        <Metric label="Losses" value={String(stats.losses)} color="text-red-400" />
        <Metric label="Total" value={String(stats.total)} />
        <Metric label="Wins" value={String(stats.wins)} color="text-green-400" />
        <Metric label="Win Rate" value={`${stats.winRate.toFixed(1)}%`} color={wrColor} />
        <Metric label="Avg Win" value={fmt(avgWin)} color="text-green-400" />
        <Metric label="Avg Loss" value={fmt(-avgLoss)} color="text-red-400" />
        <Metric label="Total PnL" value={fmt(stats.totalPnl)} color={pnlColor} />
        <Metric label="Open PnL" value={fmt(totalPnl)} color={openPnlColor} />
        <Metric label="PF" value={profitFactor === Infinity ? "∞" : profitFactor.toFixed(2)} size="sm" />
        <Metric label="Avg Hold" value={`${stats.avgHoldMin.toFixed(1)} min`} size="sm" />
      </div>
    </div>
  );
}
