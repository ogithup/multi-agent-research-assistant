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

function dotClass(type: string): string {
  if (type === "completed" || type === "agent_finished") return "bg-success";
  if (type === "failed" || type === "cancelled") return "bg-destructive";
  if (type === "source_found") return "bg-warning";
  return "bg-primary";
}

export function AgentTimeline({ events }: AgentTimelineProps) {
  return (
    <section className="space-y-3 surface p-4">
      <div className="flex items-center justify-between">
        <h2 className="text-sm font-semibold">Ajan Zaman Çizelgesi</h2>
        <span className="text-xs text-muted-foreground">{events.length} olay</span>
      </div>

      {events.length === 0 ? (
        <p className="text-xs text-muted-foreground">Ajan olayları bekleniyor...</p>
      ) : (
        <ul className="relative space-y-1.5 text-xs before:absolute before:bottom-2 before:left-[7px] before:top-2 before:w-px before:bg-border">
          {events.map((ev) => (
            <li
              key={ev.id}
              className="relative flex items-start justify-between gap-3 py-1.5 pl-6 pr-1"
            >
              <span
                aria-hidden
                className={`absolute left-0 top-2 size-[15px] rounded-full border-[3px] border-card ${dotClass(ev.type)}`}
              />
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
