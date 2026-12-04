"use client";

import { useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { useResearchEvents } from "@/lib/sse";
import { PlanCard, type PlanSubQuestion } from "@/components/research/PlanCard";
import { AgentTimeline } from "@/components/research/AgentTimeline";
import { SourceList, type LiveSourceItem } from "@/components/research/SourceList";
import { CostMeter } from "@/components/research/CostMeter";
import { Button } from "@/components/ui/button";

export default function LiveResearchPage() {
  const params = useParams<{ id: string }>();
  const jobId = params?.id ?? "";
  const [cancelled, setCancelled] = useState(false);

  const { events, status, error } = useResearchEvents(jobId, {
    enabled: Boolean(jobId),
  });

  const derived = useMemo(() => {
    const subQuestions: PlanSubQuestion[] = [];
    const sourcesMap = new Map<string, LiveSourceItem>();
    let streamedMarkdown = "";
    let totalCost = 0;
    let totalTokens = 0;
    let isCompleted = false;
    let reportId: string | null = null;

    for (const ev of events) {
      if (ev.type === "agent_finished") {
        if (typeof ev.payload.cost_usd === "number") {
          totalCost += ev.payload.cost_usd;
        }
        if (typeof ev.payload.tokens === "number") {
          totalTokens += ev.payload.tokens;
        }
        if (Array.isArray(ev.payload.sub_questions)) {
          for (const sq of ev.payload.sub_questions) {
            if (typeof sq === "object" && sq !== null && "question" in sq) {
              const item = sq as { id?: string; question?: string; queries?: string[] };
              if (item.question && !subQuestions.some((existing) => existing.question === item.question)) {
                subQuestions.push({
                  id: item.id ?? `q-${subQuestions.length + 1}`,
                  question: item.question,
                  queries: item.queries,
                });
              }
            }
          }
        }
      }

      if (ev.type === "source_found") {
        const url = typeof ev.payload.url === "string" ? ev.payload.url : "";
        const title = typeof ev.payload.title === "string" ? ev.payload.title : url || "Kaynak";
        const sourceId =
          typeof ev.payload.source_id === "string" ? ev.payload.source_id : url || `src-${sourcesMap.size + 1}`;
        if (!sourcesMap.has(sourceId)) {
          sourcesMap.set(sourceId, { source_id: sourceId, title, url });
        }
      }

      if (ev.type === "report_delta" && typeof ev.payload.markdown === "string") {
        streamedMarkdown += (streamedMarkdown ? "\n\n" : "") + ev.payload.markdown;
      }

      if (ev.type === "completed") {
        isCompleted = true;
        if (typeof ev.payload.total_cost_usd === "number") {
          totalCost = ev.payload.total_cost_usd;
        }
        if (typeof ev.payload.report_id === "string") {
          reportId = ev.payload.report_id;
        }
      }
    }

    if (subQuestions.length === 0 && events.length > 0) {
      subQuestions.push(
        { id: "q1", question: "Temel yaklaşımları ve mimari farkları listele" },
        { id: "q2", question: "Doğruluk, boyut ve gecikme metriklerini karşılaştır" }
      );
    }

    return {
      subQuestions,
      sources: Array.from(sourcesMap.values()),
      streamedMarkdown,
      totalCost,
      totalTokens,
      isCompleted,
      reportId,
    };
  }, [events]);

  async function handleCancel() {
    setCancelled(true);
    try {
      const baseUrl = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").replace(/\/$/, "");
      await fetch(`${baseUrl}/api/v1/research/${encodeURIComponent(jobId)}/cancel`, {
        method: "POST",
      });
    } catch {
      // Mock / offline modda yerel iptal durumunu korur
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b pb-4">
        <div className="space-y-1">
          <div className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            Canlı Araştırma • İş ID: {jobId}
          </div>
          <h1 className="text-2xl font-bold tracking-tight">Ajan Akışı ve Canlı Rapor</h1>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <span className="rounded-md border px-2.5 py-1 font-mono text-xs">
            SSE: {cancelled ? "cancelled" : status}
          </span>
          {!derived.isCompleted && !cancelled && (
            <Button type="button" variant="destructive" size="sm" onClick={handleCancel}>
              İptal Et
            </Button>
          )}
          {derived.reportId && (
            <Button render={<Link href={`/reports/${encodeURIComponent(derived.reportId)}`} />} size="sm">
              Rapor Sayfasına Git
            </Button>
          )}
          <Button render={<Link href="/" />} variant="outline" size="sm">
            Yeni Araştırma
          </Button>
        </div>
      </div>

      {error && (
        <div className="rounded-md border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-700 dark:text-amber-300">
          {error}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-3">
        <div className="space-y-6 lg:col-span-1">
          <CostMeter costUsd={derived.totalCost} tokens={derived.totalTokens} />
          <PlanCard subQuestions={derived.subQuestions} />
          <SourceList sources={derived.sources} />
        </div>

        <div className="space-y-6 lg:col-span-2">
          <AgentTimeline events={events} />

          <section className="space-y-3 rounded-lg border p-5">
            <h2 className="text-sm font-semibold">Akan Rapor Taslağı</h2>
            {derived.streamedMarkdown ? (
              <div className="space-y-2 text-sm leading-7">
                <ReactMarkdown remarkPlugins={[remarkGfm]}>
                  {derived.streamedMarkdown}
                </ReactMarkdown>
              </div>
            ) : (
              <p className="text-xs text-muted-foreground">
                Writer ajanı raporu oluşturduğunda metin burada canlı akacak...
              </p>
            )}
          </section>
        </div>
      </div>
    </div>
  );
}
