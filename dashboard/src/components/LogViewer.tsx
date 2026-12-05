import { useDashboard } from "../store";
import { useRef } from "react";

function lineColor(line: string) {
  if (line.includes("ERROR")) return "text-red-400";
  if (line.includes("WARNING")) return "text-amber-400";
  if (line.includes("OPENED")) return "text-green-400";
  if (line.includes("CLOSED") || line.includes("FORCE CLOSE")) return "text-violet-400";
  return "text-gray-400";
}

export default function LogViewer() {
  const logLines = useDashboard((s) => s.logLines);
  const scrollRef = useRef<HTMLDivElement>(null);

  return (
    <div className="card overflow-hidden flex flex-col !p-0">
      <h2 className="card-title px-4 pt-3 pb-2">Log</h2>
      <div
        ref={scrollRef}
        className="h-56 overflow-y-auto px-3 pb-3 font-mono text-xs leading-relaxed"
        style={{ overflowAnchor: "none" }}
      >
        {logLines.length === 0 ? (
          <p className="text-gray-600 text-center py-16">Waiting for log output...</p>
        ) : (
          [...logLines].reverse().map((line, i) => (
            <div key={logLines.length - 1 - i} className={`whitespace-pre-wrap break-all ${lineColor(line)}`}>
              {line}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
