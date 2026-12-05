import { useEffect } from "react";
import { useDashboard } from "./store";
import Header from "./components/Header";
import { MetricCards } from "./components/Header";
import PositionsTable from "./components/PositionsTable";
import StatsPanel from "./components/StatsPanel";
import PairsMonitor from "./components/PairsMonitor";
import SettingsPanel from "./components/SettingsPanel";
import WinRateChart from "./components/WinRateChart";
import PnlChart from "./components/PnlChart";
import LogViewer from "./components/LogViewer";

export default function App() {
  const connect = useDashboard((s) => s.connect);

  useEffect(() => {
    connect();
  }, [connect]);

  return (
    <div className="min-h-screen flex flex-col">
      <Header />

      <main
        className="flex-1 p-5 max-w-[1440px] mx-auto w-full flex flex-col gap-5"
        style={{ overflowAnchor: "none" }}
      >
        {/* Row 1 — Positions */}
        <div>
          <PositionsTable />
        </div>

        {/* Row 2 — Metrics + Stats + Settings + Pairs Monitor */}
        <div className="grid grid-cols-1 lg:grid-cols-[1fr_1fr_1fr_1fr_2fr] gap-4">
          <MetricCards />
          <StatsPanel />
          <SettingsPanel />
          <PairsMonitor />
        </div>

        {/* Row 3 — Charts */}
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          <PnlChart />
          <WinRateChart />
        </div>

        {/* Row 4 — Log */}
        <LogViewer />
      </main>
    </div>
  );
}
