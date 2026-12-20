"use client";

import React, { Suspense, useMemo, useState } from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import ReactMarkdown, { type Components } from "react-markdown";
import remarkGfm from "remark-gfm";
import { Button } from "@/components/ui/button";
import { ExportButtons } from "@/components/report/ExportButtons";
import { apiClient, type AskResponse, type ReportResponse } from "@/lib/api/client";

interface ReportSource {
  id?: string | null;
  index: number;
  title: string;
  url: string;
  source_type: string;
}

interface FollowUpItem {
  id: string;
  question: string;
  answer: AskResponse;
}

function toSources(report: ReportResponse): ReportSource[] {
  return report.sources.map((src) => ({
    id: src.id,
    index: src.n,
    title: src.title,
    url: src.url,
    source_type: src.type ?? "web",
  }));
}

// Kaynak adresleri dış sitelerden gelir: yalnızca http(s) bağlantı olarak açılır.
function safeHref(url: string): string | undefined {
  return /^https?:\/\//i.test(url.trim()) ? url.trim() : undefined;
}

function renderTextWithCitations(
  text: string,
  sources: ReportSource[],
  selectedIndex: number | null,
  onSelectCitation: (idx: number) => void
) {
  const parts = text.split(/(\[\d+\])/g);
  return parts.map((part, i) => {
    const match = /^\[(\d+)\]$/.exec(part);
    if (!match) {
      return <React.Fragment key={i}>{part}</React.Fragment>;
    }
    const num = Number(match[1]);
    const hasSource = sources.some((s) => s.index === num);
    const isSelected = selectedIndex === num;

    return (
      <button
        key={i}
        type="button"
        onClick={() => onSelectCitation(num)}
        title={hasSource ? `Kaynak [${num}] bilgisini göster` : `Atıf [${num}]`}
        className={`mx-0.5 inline-flex items-center rounded px-1.5 py-0.5 text-xs font-medium transition ${
          isSelected
            ? "bg-primary text-primary-foreground ring-2 ring-primary/40"
            : hasSource
              ? "bg-primary/15 text-primary hover:bg-primary/25"
              : "bg-muted text-muted-foreground hover:bg-muted/80"
        }`}
      >
        [{num}]
      </button>
    );
  });
}

function withCitations(
  children: React.ReactNode,
  sources: ReportSource[],
  selectedIndex: number | null,
  onSelect: (idx: number) => void
): React.ReactNode {
  return React.Children.map(children, (child) => {
    if (typeof child === "string") {
      return renderTextWithCitations(child, sources, selectedIndex, onSelect);
    }
    if (React.isValidElement<{ children?: React.ReactNode }>(child) && child.props.children) {
      return React.cloneElement(child, {
        children: withCitations(child.props.children, sources, selectedIndex, onSelect),
      });
    }
    return child;
  });
}

function formatSeconds(ms: number): string {
  return `${(ms / 1000).toFixed(1)} sn`;
}

function HowGeneratedPanel({ reportId, partial }: { reportId: string; partial: boolean }) {
  const [open, setOpen] = useState(true);
  const trace = useQuery({
    queryKey: ["report-trace", reportId],
    queryFn: () => apiClient.getReportTrace(reportId),
    retry: false,
  });

  const steps = trace.data?.steps ?? [];
  const totals = steps.reduce(
    (acc, s) => ({
      cost: acc.cost + s.cost_usd,
      tokens: acc.tokens + s.tokens,
      ms: acc.ms + s.duration_ms,
    }),
    { cost: 0, tokens: 0, ms: 0 }
  );

  return (
    <section className="space-y-4 surface p-5">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h2 className="text-lg font-semibold">Nasıl üretildi?</h2>
          <p className="text-xs text-muted-foreground">
            Ajan adımları, süre, token ve maliyet dökümü
          </p>
        </div>
        {steps.length > 0 && (
          <button
            type="button"
            onClick={() => setOpen((prev) => !prev)}
            className="rounded-lg border bg-background px-3 py-1.5 text-xs font-medium hover:bg-muted"
          >
            {open ? "Detayları Gizle" : "Detayları Göster"}
          </button>
        )}
      </div>

      {partial && (
        <p className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
          Bu rapor kısmi: iş bütçesi dolduğu için eldeki kaynaklarla tamamlandı.
        </p>
      )}

      {trace.isLoading && <p className="text-xs text-muted-foreground">Yükleniyor...</p>}
      {trace.isError && (
        <p className="text-xs text-muted-foreground">
          Bu rapor için üretim dökümü şu an kullanılamıyor.
        </p>
      )}

      {steps.length > 0 && (
        <>
          <div className="grid grid-cols-3 gap-3">
            <div className="rounded-lg border bg-background p-3">
              <div className="text-[11px] text-muted-foreground">Toplam maliyet</div>
              <div className="mt-0.5 text-sm font-semibold">${totals.cost.toFixed(3)}</div>
            </div>
            <div className="rounded-lg border bg-background p-3">
              <div className="text-[11px] text-muted-foreground">Toplam süre</div>
              <div className="mt-0.5 text-sm font-semibold">{formatSeconds(totals.ms)}</div>
            </div>
            <div className="rounded-lg border bg-background p-3">
              <div className="text-[11px] text-muted-foreground">Token</div>
              <div className="mt-0.5 text-sm font-semibold">
                {totals.tokens.toLocaleString("tr-TR")}
              </div>
            </div>
          </div>

          {open && (
            <ol className="grid grid-cols-1 gap-3 md:grid-cols-3">
              {steps.map((step, idx) => (
                <li key={idx} className="space-y-1 rounded-lg border bg-background p-3.5 text-xs">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-sm font-semibold capitalize">
                      {idx + 1}. {step.agent}
                    </span>
                    <span className="rounded bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
                      {formatSeconds(step.duration_ms)}
                    </span>
                  </div>
                  <p className="text-muted-foreground">
                    {step.tokens.toLocaleString("tr-TR")} token · ${step.cost_usd.toFixed(3)}
                  </p>
                  {step.output_preview && (
                    <p className="line-clamp-3 leading-relaxed text-muted-foreground">
                      {step.output_preview}
                    </p>
                  )}
                </li>
              ))}
            </ol>
          )}
        </>
      )}
    </section>
  );
}

function ReportDetailContent() {
  const params = useParams<{ id: string }>();
  const reportId = params?.id ?? "";

  const [selectedSourceIdx, setSelectedSourceIdx] = useState<number | null>(null);
  const [sourceTypeFilter, setSourceTypeFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [followUpInput, setFollowUpInput] = useState<string>("");
  const [followUps, setFollowUps] = useState<FollowUpItem[]>([]);

  const reportQuery = useQuery({
    queryKey: ["report", reportId],
    queryFn: () => apiClient.getReport(reportId),
    enabled: Boolean(reportId),
  });
  const report = reportQuery.data;

  const askMutation = useMutation({
    mutationFn: (question: string) => apiClient.askReport(reportId, question),
    onSuccess: (answer, question) => {
      setFollowUps((prev) => [...prev, { id: `${Date.now()}-${prev.length}`, question, answer }]);
      setFollowUpInput("");
    },
  });

  const sources = useMemo<ReportSource[]>(() => (report ? toSources(report) : []), [report]);

  const availableTypes = useMemo(() => {
    const set = new Set<string>(["all"]);
    sources.forEach((s) => set.add(s.source_type));
    return Array.from(set);
  }, [sources]);

  const filteredSources = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    return sources.filter((src) => {
      const typeOk = sourceTypeFilter === "all" || src.source_type === sourceTypeFilter;
      if (!q) return typeOk;
      return typeOk && `${src.title} ${src.url}`.toLowerCase().includes(q);
    });
  }, [sources, sourceTypeFilter, searchQuery]);

  const activeSource = useMemo(
    () => (selectedSourceIdx === null ? null : sources.find((s) => s.index === selectedSourceIdx)),
    [selectedSourceIdx, sources]
  );

  const markdownComponents = useMemo<Components>(() => {
    const cite = (children: React.ReactNode) =>
      withCitations(children, sources, selectedSourceIdx, setSelectedSourceIdx);
    return {
      h1: ({ children }) => (
        <h1 className="mb-3 text-2xl font-semibold tracking-tight">{children}</h1>
      ),
      h2: ({ children }) => (
        <h2 className="mt-6 text-xl font-semibold tracking-tight first:mt-0">{children}</h2>
      ),
      p: ({ children }) => <p className="my-3 text-sm leading-7">{cite(children)}</p>,
      li: ({ children }) => <li>{cite(children)}</li>,
      ul: ({ children }) => <ul className="my-3 list-disc space-y-1 pl-6 text-sm">{children}</ul>,
      ol: ({ children }) => (
        <ol className="my-3 list-decimal space-y-1 pl-6 text-sm">{children}</ol>
      ),
      table: ({ children }) => (
        <div className="my-4 overflow-x-auto">
          <table className="w-full border-collapse border text-left text-sm">{children}</table>
        </div>
      ),
      th: ({ children }) => <th className="border bg-muted/50 px-3 py-2 font-semibold">{children}</th>,
      td: ({ children }) => <td className="border px-3 py-2">{cite(children)}</td>,
    };
  }, [sources, selectedSourceIdx]);

  function handleFollowUpSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = followUpInput.trim();
    if (!trimmed || askMutation.isPending) return;
    askMutation.mutate(trimmed);
  }

  if (reportQuery.isLoading) {
    return (
      <div className="mx-auto max-w-6xl space-y-4 p-6 text-sm text-muted-foreground">
        Rapor verileri yükleniyor...
      </div>
    );
  }

  if (reportQuery.isError || !report) {
    return (
      <div className="mx-auto max-w-6xl space-y-4 p-6">
        <div className="rounded-md border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
          Rapor yüklenirken hata oluştu: {reportQuery.error?.message ?? "rapor bulunamadı"}
        </div>
        <Button nativeButton={false} render={<Link href="/" />} variant="outline" size="sm">
          Yeni Araştırmaya Dön
        </Button>
      </div>
    );
  }

  const activeHref = activeSource ? safeHref(activeSource.url) : undefined;

  return (
    <div className="mx-auto max-w-6xl space-y-6">
      <header className="space-y-3 border-b pb-5">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-3xl font-bold tracking-tight">
            {report.title || report.question}
          </h1>
          <span className="rounded-md bg-muted px-2.5 py-1 text-xs font-medium text-muted-foreground">
            Rapor ID: {report.id}
          </span>
        </div>
        <p className="text-sm text-muted-foreground">Soru: {report.question}</p>
        <ExportButtons
          reportId={reportId}
          markdownContent={report.markdown}
          title={report.title || report.question}
        />
      </header>

      <HowGeneratedPanel reportId={reportId} partial={Boolean(report.partial)} />

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <section className="surface p-5 lg:col-span-2">
          <ReactMarkdown remarkPlugins={[remarkGfm]} components={markdownComponents}>
            {report.markdown}
          </ReactMarkdown>
        </section>

        <aside className="space-y-4 self-start surface p-5">
          <div className="flex items-center justify-between border-b pb-2">
            <h2 className="text-base font-semibold">Seçili Atıf</h2>
            {selectedSourceIdx !== null && (
              <button
                type="button"
                onClick={() => setSelectedSourceIdx(null)}
                className="text-xs text-muted-foreground hover:text-foreground"
              >
                Temizle
              </button>
            )}
          </div>

          {activeSource ? (
            <div className="space-y-3">
              <div className="flex items-center gap-2">
                <span className="rounded bg-primary px-2 py-0.5 text-xs font-semibold text-primary-foreground">
                  [{activeSource.index}]
                </span>
                <span className="rounded bg-muted px-2 py-0.5 text-xs uppercase text-muted-foreground">
                  {activeSource.source_type}
                </span>
              </div>
              <p className="text-sm font-medium">{activeSource.title || "Başlıksız Kaynak"}</p>
              {activeHref ? (
                <a
                  href={activeHref}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-block break-all text-xs text-primary underline underline-offset-4"
                >
                  {activeSource.url}
                </a>
              ) : (
                <span className="break-all text-xs text-muted-foreground">{activeSource.url}</span>
              )}
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">
              Rapor metnindeki <span className="font-semibold">[1]</span> gibi atıflara tıklayarak
              ilgili kaynağın bilgisini burada görebilirsin.
            </p>
          )}
        </aside>
      </div>

      <section className="space-y-4 surface p-5">
        <div>
          <h2 className="text-lg font-semibold">Takip sorusu sor</h2>
          <p className="text-xs text-muted-foreground">
            Bu rapordaki bulgular ve kaynaklarla ilgili ek bir soru sorabilirsin.
          </p>
        </div>

        <form onSubmit={handleFollowUpSubmit} className="flex flex-col gap-2 sm:flex-row">
          <input
            type="text"
            value={followUpInput}
            onChange={(e) => setFollowUpInput(e.target.value)}
            placeholder="Örn: Hangi model daha düşük gecikme sunuyor?"
            aria-label="Takip sorusu"
            className="flex-1 rounded-lg border bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-primary/40"
          />
          <button
            type="submit"
            disabled={askMutation.isPending || !followUpInput.trim()}
            className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition hover:opacity-90 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {askMutation.isPending ? "Gönderiliyor..." : "Soruyu Gönder"}
          </button>
        </form>

        {askMutation.isError && (
          <p role="alert" className="text-xs text-destructive">
            Takip sorusu şu an yanıtlanamadı. Lütfen daha sonra tekrar dene.
          </p>
        )}

        {followUps.length > 0 && (
          <div className="space-y-3 pt-1">
            {followUps.map((item) => (
              <div key={item.id} className="space-y-1.5 rounded-lg border bg-background p-3.5 text-sm">
                <div className="flex items-center justify-between gap-2">
                  <span className="font-semibold">Soru: {item.question}</span>
                  <span className="rounded bg-muted px-2 py-0.5 text-[11px] text-muted-foreground">
                    ${item.answer.cost_usd.toFixed(3)}
                  </span>
                </div>
                <div className="text-xs leading-relaxed text-foreground/90">
                  <ReactMarkdown remarkPlugins={[remarkGfm]}>
                    {item.answer.answer_markdown}
                  </ReactMarkdown>
                </div>
                {item.answer.sources.length > 0 && (
                  <ul className="space-y-0.5 text-xs text-muted-foreground">
                    {item.answer.sources.map((src) => {
                      const href = safeHref(src.url);
                      return (
                        <li key={src.n}>
                          [{src.n}]{" "}
                          {href ? (
                            <a
                              href={href}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="underline underline-offset-4 hover:text-primary"
                            >
                              {src.title}
                            </a>
                          ) : (
                            src.title
                          )}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-4 surface p-5">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <h2 className="text-lg font-semibold">
            Kaynaklar ({filteredSources.length}/{sources.length})
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            {availableTypes.map((typeKey) => (
              <button
                key={typeKey}
                type="button"
                onClick={() => setSourceTypeFilter(typeKey)}
                className={`rounded-full px-3 py-1 text-xs font-medium capitalize transition ${
                  sourceTypeFilter === typeKey
                    ? "bg-primary text-primary-foreground"
                    : "bg-muted text-muted-foreground hover:bg-muted/80"
                }`}
              >
                {typeKey === "all" ? "Tümü" : typeKey.replace("_", " ")}
              </button>
            ))}
          </div>
        </div>

        <input
          type="text"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Kaynak başlığı veya URL içinde ara..."
          aria-label="Kaynaklarda ara"
          className="w-full rounded-lg border bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-primary/40"
        />

        <ul className="space-y-3">
          {filteredSources.map((src) => {
            const href = safeHref(src.url);
            return (
              <li
                key={src.index}
                id={`source-${src.index}`}
                className={`scroll-mt-20 rounded-lg border p-3.5 transition ${
                  selectedSourceIdx === src.index ? "border-primary bg-primary/5" : "bg-background"
                }`}
              >
                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    onClick={() => setSelectedSourceIdx(src.index)}
                    className="rounded bg-primary/15 px-2 py-0.5 text-xs font-semibold text-primary hover:bg-primary/25"
                  >
                    [{src.index}]
                  </button>
                  <span className="rounded bg-muted px-2 py-0.5 text-[11px] uppercase text-muted-foreground">
                    {src.source_type.replace("_", " ")}
                  </span>
                </div>
                <p className="mt-1.5 text-sm font-medium">{src.title || "Başlıksız Kaynak"}</p>
                {href ? (
                  <a
                    href={href}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-1.5 inline-block break-all text-xs text-primary underline underline-offset-4"
                  >
                    {src.url}
                  </a>
                ) : (
                  <span className="mt-1.5 inline-block break-all text-xs text-muted-foreground">
                    {src.url}
                  </span>
                )}
              </li>
            );
          })}
          {filteredSources.length === 0 && (
            <li className="rounded-lg border border-dashed p-6 text-center text-sm text-muted-foreground">
              Seçili filtreye uygun kaynak bulunamadı.
            </li>
          )}
        </ul>
      </section>
    </div>
  );
}

export default function ReportDetailPage() {
  return (
    <Suspense
      fallback={<div className="p-6 text-sm text-muted-foreground">Rapor yükleniyor...</div>}
    >
      <ReportDetailContent />
    </Suspense>
  );
}
