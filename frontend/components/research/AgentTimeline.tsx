"use client";

import type { ResearchStreamEvent } from "@/lib/sse";

export interface AgentTimelineProps {
  events: ResearchStreamEvent[];
}

const AGENT_LABELS: Record<string, string> = {
  planner: "Planner",
  searcher: "Searcher",
  reader: "Reader",
  analyst: "Analyst",
  critic: "Critic",
  writer: "Writer",
};

function formatEventSummary(ev: ResearchStreamEvent): string {
  const agentKey = typeof ev.payload.agent === "string" ? ev.payload.agent : "";
  const agentLabel = AGENT_LABELS[agentKey] ?? agentKey;

  switch (ev.type) {
    case "agent_started":
      return `${agentLabel || "Ajan"} çalışmaya başladı`;
    case "agent_finished": {
      const duration =
        typeof ev.payload.duration_ms === "number"
          ? ` (${(ev.payload.duration_ms / 1000).toFixed(1)} sn)`
          : "";
      return `${agentLabel || "Ajan"} tamamlandı${duration}`;
    }
    case "source_found":
      return `Kaynak bulundu: ${String(ev.payload.title ?? ev.payload.url ?? "Yeni kaynak")}`;
    case "critique":
      return `Critic değerlendirmesi: ${String(ev.payload.verdict ?? "kontrol edildi")}`;
    case "report_delta":
      return "Writer rapor bölümünü yazıyor...";
    case "completed":
      return "Araştırma tamamlandı";
    case "failed":
      return `Hata: ${String(ev.payload.error_code ?? "İş başarısız")}`;
    case "cancelled":
      return "Araştırma iptal edildi";
    default:
      return ev.type;
  }
}

export function AgentTimeline({ events }: AgentTimelineProps) {
  return (
    <section className="space-y-3 rounded-lg border p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Ajan Zaman Çizelgesi</h2>
        <span className="text-xs text-muted-foreground">{events.length} olay</span>
      </div>

      {events.length === 0 ? (
        <p className="text-xs text-muted-foreground">Ajan olayları bekleniyor...</p>
      ) : (
        <ul className="space-y-2 text-xs">
          {events.map((ev) => (
            <li
              key={ev.id}
              className="flex items-start justify-between gap-3 rounded-md border px-3 py-2"
            >
              <span className="font-medium text-foreground">{formatEventSummary(ev)}</span>
              <span className="shrink-0 font-mono text-[11px] text-muted-foreground">
                {new Date(ev.ts).toLocaleTimeString("tr-TR", {
                  hour: "2-digit",
                  minute: "2-digit",
                  second: "2-digit",
                })}
              </span>
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
