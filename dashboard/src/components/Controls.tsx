import { useDashboard } from "../store";

export default function Controls() {
  const { botRunning, connected, startBot, stopBot } = useDashboard();

  return (
    <div className="flex items-center justify-center gap-4 py-4">
      <button
        onClick={startBot}
        disabled={!connected || botRunning}
        className="px-6 py-2 rounded-lg font-semibold text-sm transition-all
          bg-green-600 hover:bg-green-500 text-white
          disabled:bg-gray-700 disabled:text-gray-500 disabled:cursor-not-allowed"
      >
        Start
      </button>
      <button
        onClick={stopBot}
        disabled={!connected || !botRunning}
        className="px-6 py-2 rounded-lg font-semibold text-sm transition-all
          bg-red-600 hover:bg-red-500 text-white
          disabled:bg-gray-700 disabled:text-gray-500 disabled:cursor-not-allowed"
      >
        Stop
      </button>
    </div>
  );
}
