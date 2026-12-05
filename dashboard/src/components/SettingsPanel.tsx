import { useDashboard } from "../store";
import { useEffect, useState } from "react";

const inputCls =
  "no-spin w-16 px-2 py-1 rounded-lg text-white text-right text-xs " +
  "border border-purple-500/20 focus:border-purple-500/50 outline-none transition-colors";

const inputStyle = { background: "rgba(255,255,255,0.05)" };

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex justify-between items-center gap-2">
      <label className="text-gray-500 text-sm">{label}</label>
      {children}
    </div>
  );
}

export default function SettingsPanel() {
  const leverage = useDashboard((s) => s.leverage);
  const positionUsd = useDashboard((s) => s.positionUsd);
  const maxBuy = useDashboard((s) => s.maxBuy);
  const maxSell = useDashboard((s) => s.maxSell);
  const scanInterval = useDashboard((s) => s.scanInterval);
  const monitorInterval = useDashboard((s) => s.monitorInterval);
  const cbPauseSec = useDashboard((s) => s.cbPauseSec);
  const updateSettings = useDashboard((s) => s.updateSettings);

  const [lev, setLev] = useState(leverage);
  const [pos, setPos] = useState(positionUsd);
  const [buy, setBuy] = useState(maxBuy);
  const [sell, setSell] = useState(maxSell);
  const [scan, setScan] = useState(scanInterval);
  const [mon, setMon] = useState(monitorInterval);
  const [cb, setCb] = useState(cbPauseSec);
  const [status, setStatus] = useState<"idle" | "ok" | "err">("idle");

  useEffect(() => {
    setLev(leverage);
    setPos(positionUsd);
    setBuy(maxBuy);
    setSell(maxSell);
    setScan(scanInterval);
    setMon(monitorInterval);
    setCb(cbPauseSec);
  }, [leverage, positionUsd, maxBuy, maxSell, scanInterval, monitorInterval, cbPauseSec]);

  const handleApply = async () => {
    const ok = await updateSettings({
      leverage: lev,
      positionUsd: pos,
      maxBuy: buy,
      maxSell: sell,
      scanInterval: scan,
      monitorInterval: mon,
      cbPauseSec: cb,
    });
    setStatus(ok ? "ok" : "err");
    setTimeout(() => setStatus("idle"), 2000);
  };

  return (
    <div className="card flex flex-col">
      <h2 className="card-title px-5 pt-4 pb-2">Settings</h2>
      <div className="flex flex-col items-center justify-center flex-1 px-5 pb-4">
        <div className="space-y-2 text-xs w-full max-w-[200px]">
          <Row label="Leverage">
            <input type="number" min={1} max={20} value={lev}
              onChange={(e) => setLev(Number(e.target.value) || 1)}
              className={inputCls} style={inputStyle} />
          </Row>
          <Row label="Pos ($)">
            <input type="number" min={1} step={5} value={pos}
              onChange={(e) => setPos(Number(e.target.value) || 1)}
              className={inputCls} style={inputStyle} />
          </Row>
          <Row label="Max Buy">
            <input type="number" min={1} max={3} value={buy}
              onChange={(e) => setBuy(Number(e.target.value) || 1)}
              className={inputCls} style={inputStyle} />
          </Row>
          <Row label="Max Sell">
            <input type="number" min={1} max={3} value={sell}
              onChange={(e) => setSell(Number(e.target.value) || 1)}
              className={inputCls} style={inputStyle} />
          </Row>

          <div className="border-t border-gray-800 my-1" />

          <Row label="Scan (s)">
            <input type="number" min={5} max={120} value={scan}
              onChange={(e) => setScan(Number(e.target.value) || 20)}
              className={inputCls} style={inputStyle} />
          </Row>
          <Row label="Monitor (s)">
            <input type="number" min={1} max={30} value={mon}
              onChange={(e) => setMon(Number(e.target.value) || 2)}
              className={inputCls} style={inputStyle} />
          </Row>
          <Row label="CB Pause (s)">
            <input type="number" min={10} max={3600} step={10} value={cb}
              onChange={(e) => setCb(Number(e.target.value) || 120)}
              className={inputCls} style={inputStyle} />
          </Row>
        </div>

        <button
          onClick={handleApply}
          className={
            "mt-3 w-full max-w-[200px] py-1.5 rounded-lg text-xs font-semibold text-white transition-all " +
            (status === "ok"
              ? "bg-green-600"
              : status === "err"
                ? "bg-red-600"
                : "bg-gradient-to-r from-violet-600 to-purple-600 hover:from-violet-500 hover:to-purple-500")
          }
        >
          {status === "ok" ? "Saved" : status === "err" ? "Error" : "Apply"}
        </button>
      </div>
    </div>
  );
}
