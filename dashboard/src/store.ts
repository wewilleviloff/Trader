import { create } from "zustand";

export interface Position {
  symbol: string;
  side: "Buy" | "Sell";
  qty: number;
  entryPrice: number;
  markPrice: number;
  pnlPct: number;
  pnlUsd: number;
  heldMin: number;
  slPct: number;
  tpPct: number;
  breakeven: boolean;
  totalFeeUsd?: number;
  bePnlUsd?: number | null;
}

export interface FilterDisabled {
  session?: boolean;
  impulse?: boolean;
  atrExhaustion?: boolean;
  gate?: boolean;
  rsi?: boolean;
}

export interface PairInfo {
  symbol: string;
  inPosition: boolean;
  m5: string;
  htf: string;
  h1: string;
  h4?: string;
  h1d?: string;
  funding?: number;
  h1Flat?: boolean;
  score: number;
  scoreDir: string;
  price: number | null;
  atrExhausted?: boolean;
  whaleState?: string | null;   // "block" | "boost" | null
  sessionState?: string | null; // "quiet" | "boost" | null
  rsiBlockedBuy?: boolean;      // RSI blocks Buy (>=65 or 50-65 dead zone)
  rsiBlockedSell?: boolean;     // RSI blocks Sell (45-55 dead zone)
  impulseBlocked?: boolean;     // 1H RSI extreme (OB/OS) blocks entry
  impulseRsi1h?: number | null; // 1H RSI value for impulse filter display
  filterDisabled?: FilterDisabled; // white in UI when true
}

export interface Stats {
  total: number;
  wins: number;
  losses: number;
  winRate: number;
  totalPnl: number;
  grossProfit: number;
  grossLoss: number;
  avgHoldMin: number;
  tradesBySymbol: Record<string, number>;
  tradesWlBySymbol: Record<string, { wins: number; losses: number }>;
  tradesPerHour: number;
}

export interface WrPoint {
  timestamp: number;
  winRate: number;
  total: number;
  wins: number;
  losses: number;
  pnl: number;
}

export interface PnlPoint {
  timestamp: number;
  cumulativePnl: number;
  total: number;
  pnl: number;
}

export interface Settings {
  leverage: number;
  positionUsd: number;
  maxBuy: number;
  maxSell: number;
  scanInterval: number;
  monitorInterval: number;
  cbPauseSec: number;
}

export interface CbInfo {
  remaining: number;
  total: number;
}

interface DashboardStore {
  connected: boolean;
  botRunning: boolean;
  balance: number;
  totalPnl: number;
  positions: Position[];
  stats: Stats;
  pairsMonitor: PairInfo[];
  scanInterval: number;
  monitorInterval: number;
  cbPauseSec: number;
  scanDeadline: number;
  monDeadline: number;
  prevScanDeadline: number;
  cbPerSymbol: Record<string, CbInfo>;
  mode: string;
  leverage: number;
  positionUsd: number;
  maxPositions: number;
  maxBuy: number;
  maxSell: number;
  logLines: string[];
  version: number;
  closingSymbol: string | null;
  wrHistory: WrPoint[];
  wrPeriod: string;
  pnlHistory: PnlPoint[];
  pnlPeriod: string;
  connect: () => void;
  disconnect: () => void;
  startBot: () => void;
  stopBot: () => void;
  forceClose: (symbol: string) => void;
  updateSettings: (s: Partial<Settings>) => Promise<boolean>;
  fetchWrHistory: (period: string) => Promise<void>;
  fetchPnlHistory: (period: string) => Promise<void>;
}

let ws: WebSocket | null = null;
let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

const WS_URL =
  import.meta.env.DEV
    ? `ws://${window.location.hostname}:5173/ws`
    : `ws://${window.location.host}/ws`;

function connectWS(set: (partial: Partial<DashboardStore>) => void) {
  if (ws && (ws.readyState === WebSocket.OPEN || ws.readyState === WebSocket.CONNECTING)) {
    return;
  }

  ws = new WebSocket(WS_URL);

  ws.onopen = () => {
    set({ connected: true });
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
  };

  ws.onmessage = (ev) => {
    try {
      const data = JSON.parse(ev.data);
      const now = Date.now();
      const serverNow: number = (data.serverNow ?? 0) * 1000;
      const offset = serverNow > 0 ? now - serverNow : 0;

      const scanInt = (data.scanInterval ?? 20) * 1000;
      const monInt = (data.monitorInterval ?? 2) * 1000;
      const lastScan = (data.lastScanTs ?? 0) * 1000 + offset;
      const lastMon = (data.lastMonitorTs ?? 0) * 1000 + offset;

      const newScanDL = lastScan > 0 ? lastScan + scanInt : 0;
      const newMonDL = lastMon > 0 ? lastMon + monInt : 0;

      const prev = useDashboard.getState();
      set({
        balance: data.balance ?? 0,
        positions: data.positions ?? [],
        pairsMonitor: data.pairsMonitor ?? [],
        stats: data.stats ?? {},
        scanInterval: data.scanInterval ?? 20,
        monitorInterval: data.monitorInterval ?? 2,
        cbPauseSec: data.cbPauseSec ?? 120,
        scanDeadline: newScanDL,
        monDeadline: newMonDL,
        prevScanDeadline: prev.scanDeadline !== newScanDL ? prev.scanDeadline : prev.prevScanDeadline,
        cbPerSymbol: data.cbPerSymbol ?? {},
        botRunning: data.botRunning ?? false,
        mode: data.mode ?? "",
        leverage: data.leverage ?? 0,
        positionUsd: data.positionUsd ?? 0,
        maxPositions: data.maxPositions ?? 0,
        maxBuy: data.maxBuy ?? 2,
        maxSell: data.maxSell ?? 2,
        totalPnl: data.totalPnl ?? 0,
        logLines: data.logLines ?? [],
        version: data.version ?? 0,
      });
    } catch {
      /* ignore parse errors */
    }
  };

  ws.onclose = () => {
    set({ connected: false });
    ws = null;
    reconnectTimer = setTimeout(() => connectWS(set), 3000);
  };

  ws.onerror = () => {
    ws?.close();
  };
}

export const useDashboard = create<DashboardStore>()((set) => ({
  connected: false,
  botRunning: false,
  balance: 0,
  totalPnl: 0,
  positions: [],
  stats: {} as Stats,
  pairsMonitor: [],
  scanInterval: 20,
  monitorInterval: 2,
  cbPauseSec: 120,
  scanDeadline: 0,
  monDeadline: 0,
  prevScanDeadline: 0,
  cbPerSymbol: {},
  mode: "",
  leverage: 0,
  positionUsd: 0,
  maxPositions: 0,
  maxBuy: 2,
  maxSell: 2,
  logLines: [],
  version: 0,
  closingSymbol: null,
  wrHistory: [],
  wrPeriod: "day",
  pnlHistory: [],
  pnlPeriod: "day",

  connect: () => connectWS(set),

  updateSettings: async (s) => {
    try {
      const r = await fetch("/api/settings", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(s),
      });
      return r.ok;
    } catch {
      return false;
    }
  },

  fetchWrHistory: async (period) => {
    try {
      const r = await fetch(`/api/winrate-history?period=${period}`);
      const data = (await r.json()) as WrPoint[];
      set({ wrHistory: data, wrPeriod: period });
    } catch {
      set({ wrHistory: [] });
    }
  },

  fetchPnlHistory: async (period) => {
    try {
      const r = await fetch(`/api/pnl-history?period=${period}`);
      const data = (await r.json()) as PnlPoint[];
      set({ pnlHistory: data, pnlPeriod: period });
    } catch {
      set({ pnlHistory: [] });
    }
  },

  disconnect: () => {
    if (reconnectTimer) {
      clearTimeout(reconnectTimer);
      reconnectTimer = null;
    }
    ws?.close();
    ws = null;
    set({ connected: false });
  },

  startBot: () => {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: "start" }));
    }
  },

  stopBot: () => {
    if (ws && ws.readyState === WebSocket.OPEN) {
      ws.send(JSON.stringify({ action: "stop" }));
    }
  },

  forceClose: (symbol: string) => {
    if (ws && ws.readyState === WebSocket.OPEN) {
      set({ closingSymbol: symbol });
      ws.send(JSON.stringify({ action: "force_close", symbol }));
      setTimeout(() => {
        useDashboard.getState().closingSymbol === symbol &&
          set({ closingSymbol: null });
      }, 10000);
    }
  },
}));
