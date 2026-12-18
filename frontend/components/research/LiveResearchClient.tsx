"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useResearchEvents, type ResearchStreamEvent } from "@/lib/sse";
import { PlanCard, type PlanSubQuestion } from "@/components/research/PlanCard";
import { AgentTimeline } from "@/components/research/AgentTimeline";
import { SourceList, type LiveSourceItem } from "@/components/research/SourceList";
import { CostMeter } from "@/components/research/CostMeter";
import { Button } from "@/components/ui/button";

export interface LiveResearchClientProps {
  jobId: string;
}

function extractReportMarkdown(events: ResearchStreamEvent[]): string {
  return events
    .filter((ev) => ev.type === "report_delta")
    .map((ev) => {
      if (typeof ev.payload.markdown === "string") return ev.payload.markdown;
      if (typeof ev.payload.delta === "string") return ev.payload.delta;
      if (typeof ev.payload.text === "string") return ev.payload.text;
      return "";
    })
    .join("");
}

function extractSources(events: ResearchStreamEvent[]): LiveSourceItem[] {
  const seen = new Set<string>();
  const list: LiveSourceItem[] = [];
  for (const ev of events) {
    if (ev.type !== "source_found") continue;
    const url = typeof ev.payload.url === "string" ? ev.payload.url : "";
    const title = typeof ev.payload.title === "string" ? ev.payload.title : url;
    const sourceId =
      typeof ev.payload.source_id === "string" ? ev.payload.source_id : url || ev.id;
    const key = url || sourceId;
    if (!key || seen.has(key)) continue;
    seen.add(key);
    list.push({ source_id: sourceId, title, url });
  }
  return list;
}

function extractReportId(events: ResearchStreamEvent[]): string | null {
  for (const ev of events) {
    if (ev.type === "completed" && typeof ev.payload.report_id === "string") {
      return ev.payload.report_id;
    }
  }
  return null;
}

function extractSubQuestions(events: ResearchStreamEvent[]): PlanSubQuestion[] {
  for (const ev of events) {
    if (Array.isArray(ev.payload.sub_questions)) {
      return ev.payload.sub_questions as PlanSubQuestion[];
    }
  }
  return [];
}

function extractCostAndTokens(events: ResearchStreamEvent[]): { costUsd: number; tokens: number } {
  let costUsd = 0;
  let tokens = 0;
  for (const ev of events) {
    if (typeof ev.payload.cost_usd === "number") {
      costUsd += ev.payload.cost_usd;
    } else if (typeof ev.payload.total_cost_usd === "number") {
      costUsd = Math.max(costUsd, ev.payload.total_cost_usd);
    }
    if (typeof ev.payload.tokens === "number") {
      tokens += ev.payload.tokens;
    }
  }
  return { costUsd, tokens };
}

export function LiveResearchClient({ jobId }: LiveResearchClientProps) {
  const [cancelled, setCancelled] = useState(false);
  const [cancelling, setCancelling] = useState(false);

  const { events, status, error } = useResearchEvents(jobId, {
    enabled: Boolean(jobId) && !cancelled,
  });

  const subQuestions = useMemo(() => extractSubQuestions(events), [events]);
  const sources = useMemo(() => extractSources(events), [events]);
  const reportMarkdown = useMemo(() => extractReportMarkdown(events), [events]);
  const { costUsd, tokens } = useMemo(() => extractCostAndTokens(events), [events]);

  const isCompleted = useMemo(
    () => events.some((ev) => ev.type === "completed"),
    [events]
  );

  async function handleCancel() {
    if (!jobId || cancelling || cancelled) return;
    setCancelling(true);
    try {
      const baseUrl = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").replace(/\/$/, "");
      await fetch(`${baseUrl}/api/v1/research/${encodeURIComponent(jobId)}/cancel`, {
        method: "POST",
      });
    } catch {
      // Backend/MSW erişilemezse yerel iptal durumuna geçilir
    } finally {
      setCancelled(true);
      setCancelling(false);
    }
  }

  const reportId = useMemo(() => extractReportId(events), [events]);
  const effectiveStatus = cancelled ? "cancelled" : status;
  const STATUS_LABELS: Record<string, string> = {
    idle: "bekliyor",
    connecting: "bağlanıyor",
    reconnecting: "yeniden bağlanıyor",
    open: "canlı",
    closed: "bağlantı kapandı",
    error: "hata",
    cancelled: "iptal edildi",
  };
  const statusLabel = isCompleted
    ? "tamamlandı"
    : (STATUS_LABELS[effectiveStatus] ?? effectiveStatus);

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b pb-4">
        <div className="space-y-1">
          <div className="flex items-center gap-2">
            <h1 className="text-2xl font-bold tracking-tight">Canlı Araştırma</h1>
            <span className="rounded-md border bg-card px-2 py-0.5 font-mono text-xs text-muted-foreground">
              {jobId}
            </span>
          </div>
          <p className="text-xs text-muted-foreground">
            Durum:{" "}
            <span className="inline-flex items-center gap-1.5 rounded-full bg-accent px-2 py-0.5 font-mono font-medium text-accent-foreground">
              <span
                className={`size-1.5 rounded-full ${isCompleted ? "bg-success" : effectiveStatus === "cancelled" ? "bg-destructive" : "animate-pulse bg-primary"}`}
              />
              {statusLabel}
            </span>
          </p>
        </div>

        <div className="flex items-center gap-2">
          {isCompleted && reportId && (
            <Button
              nativeButton={false}
              render={<Link href={`/reports/${encodeURIComponent(reportId)}`} />}
              size="sm"
            >
              Raporu Görüntüle
            </Button>
          )}
          <Button
            type="button"
            variant="destructive"
            size="sm"
            disabled={cancelled || cancelling || isCompleted}
            onClick={handleCancel}
          >
            {cancelled ? "İptal Edildi" : cancelling ? "İptal Ediliyor..." : "İptal Et"}
          </Button>
        </div>
      </div>

      {error && !cancelled && (
        <div className="rounded-md border border-destructive/50 bg-destructive/10 p-3 text-xs text-destructive">
          {error}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-2">
          <PlanCard subQuestions={subQuestions} />
          <AgentTimeline events={events} />

          <section className="space-y-3 surface p-4">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold">Akan Rapor Taslağı</h2>
              <span className="text-xs text-muted-foreground">
                {reportMarkdown ? `${reportMarkdown.length} karakter` : "Bekleniyor"}
              </span>
            </div>
            {reportMarkdown ? (
              <pre className="whitespace-pre-wrap rounded-lg border bg-muted/40 p-4 font-sans text-sm leading-relaxed">
                {reportMarkdown}
              </pre>
            ) : (
              <p className="text-xs text-muted-foreground">
                Writer ajanı rapor bölümünü oluşturduğunda burada akacak...
              </p>
            )}
          </section>
        </div>

        <div className="space-y-6">
          <CostMeter costUsd={costUsd} tokens={tokens} />
          <SourceList sources={sources} />
        </div>
      </div>
    </div>
  );
}
