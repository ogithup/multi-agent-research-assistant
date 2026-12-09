"use client";

import React, { Suspense, useEffect, useMemo, useState } from "react";
import { useParams } from "next/navigation";
import { startMocks } from "@/mocks/browser";
const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

interface ReportSource {
  id?: string | number;
  index?: number;
  title?: string;
  url?: string;
  source_type?: string;
  type?: string;
  domain?: string;
  quote?: string;
  snippet?: string;
  excerpt?: string;
  published_at?: string;
}

interface ComparisonRow {
  topic?: string;
  aspect?: string;
  optionA?: string;
  optionB?: string;
  summary?: string;
  sourceIndex?: number;
}

interface ReportPayload {
  id?: string;
  title?: string;
  query?: string;
  summary?: string;
  markdown?: string;
  content?: string;
  sections?: Array<{ heading?: string; title?: string; body?: string; text?: string }>;
  sources?: ReportSource[];
  citations?: ReportSource[];
  comparison?: ComparisonRow[];
  comparison_table?: ComparisonRow[];
}

const FALLBACK_SOURCES: ReportSource[] = [
  {
    index: 1,
    title: "Çok Ajanlı Araştırma Mimarileri ve Doğrulama Teknikleri",
    url: "https://example.org/multi-agent-research",
    source_type: "academic",
    quote:
      "Çapraz doğrulama ve kaynak alıntısı içeren çok ajanlı sentez adımları, halüsinasyon oranını tek geçişli özetlemeye kıyasla belirgin şekilde düşürür.",
    published_at: "2025",
  },
  {
    index: 2,
    title: "Üretim Ortamında Bütçe Korumalı LLM Yönlendirme Rehberi",
    url: "https://example.org/llm-budget-routing",
    source_type: "docs",
    quote:
      "Basit sınıflandırma ve ön filtreleme adımlarında hafif modellerin kullanılması, iş başına maliyeti korurken yanıt gecikmesini azaltır.",
    published_at: "2025",
  },
  {
    index: 3,
    title: "Güncel Araç Çağrıları ve Canlı Kaynak Karşılaştırması",
    url: "https://example.org/live-source-comparison",
    source_type: "web",
    quote:
      "Canlı arama sonuçları ile statik dokümantasyonun birlikte değerlendirilmesi, zamana duyarlı teknik kararlarda güncel bağlam sağlar.",
    published_at: "2026",
  },
];

const FALLBACK_COMPARISON: ComparisonRow[] = [
  {
    aspect: "Doğruluk ve Atıf İzlenebilirliği",
    optionA: "Kaynak alıntılı çok ajanlı sentez — her iddia ilgili kaynağa bağlanır",
    optionB: "Tek adımlı özet — kaynak bağlamı ve alıntı detayı sınırlıdır",
    sourceIndex: 1,
  },
  {
    aspect: "Maliyet ve Hız Dengesi",
    optionA: "Hafif model + bütçe üst sınırı — öngörülebilir düşük harcama",
    optionB: "Tüm adımlarda ağır model — daha yüksek token maliyeti",
    sourceIndex: 2,
  },
  {
    aspect: "Güncellik Kapsamı",
    optionA: "Canlı kaynak + yapılandırılmış referans — güncel sinyalleri yakalar",
    optionB: "Yalnızca statik referans — yeni değişimleri kaçırabilir",
    sourceIndex: 3,
  },
];

function normalizeSourceType(src: ReportSource): string {
  const raw = (src.source_type || src.type || "").toLowerCase().trim();
  if (raw) return raw;
  const url = (src.url || "").toLowerCase();
  if (url.includes("arxiv") || url.includes("doi") || url.includes("academic")) {
    return "academic";
  }
  if (url.includes("docs") || url.includes("github") || url.includes("spec")) {
    return "docs";
  }
  return "web";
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
    const hasSource = sources.some((s, idx) => (s.index ?? idx + 1) === num);
    const isSelected = selectedIndex === num;

    return (
      <button
        key={i}
        type="button"
        onClick={() => onSelectCitation(num)}
        title={hasSource ? `Kaynak [${num}] alıntısını göster` : `Atıf [${num}]`}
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

function ReportDetailContent() {
  const params = useParams<{ id: string }>();
  const reportId = params?.id ?? "demo";

  const [report, setReport] = useState<ReportPayload | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [selectedSourceIdx, setSelectedSourceIdx] = useState<number | null>(1);
  const [sourceTypeFilter, setSourceTypeFilter] = useState<string>("all");
  const [searchQuery, setSearchQuery] = useState<string>("");

  useEffect(() => {
    let active = true;
    async function loadReport() {
      setLoading(true);
      setError(null);
      try {
        try {
          await startMocks();
        } catch {
          // MSW aktif degilse normal fetch devam eder
        }
        const response = await fetch(`${API_BASE_URL}/api/reports/${reportId}`);
        if (!response.ok) {
          throw new Error(`API error (${response.status}): ${response.statusText}`);
        }
        const res = (await response.json()) as ReportPayload;
        if (!active) return;
        setReport(res ?? null);
      } catch {
        if (!active) return;
        setError(
          "Canlı rapor servisine ulaşılamadı; örnek rapor verisi ve atıf/karşılaştırma görünümü gösteriliyor."
        );
        setReport(null);
      } finally {
        if (active) setLoading(false);
      }
    }
    loadReport();
    return () => {
      active = false;
    };
  }, [reportId]);

  const sources = useMemo<ReportSource[]>(() => {
    const rawList =
      (Array.isArray(report?.sources) && report.sources.length > 0
        ? report.sources
        : Array.isArray(report?.citations) && report.citations.length > 0
          ? report.citations
          : FALLBACK_SOURCES) || FALLBACK_SOURCES;

    return rawList.map((src, i) => ({
      ...src,
      index: src.index ?? i + 1,
      source_type: normalizeSourceType(src),
    }));
  }, [report]);

  const availableTypes = useMemo(() => {
    const set = new Set<string>(["all"]);
    sources.forEach((s) => set.add(normalizeSourceType(s)));
    return Array.from(set);
  }, [sources]);

  const filteredSources = useMemo(() => {
    return sources.filter((src) => {
      const typeOk =
        sourceTypeFilter === "all" || normalizeSourceType(src) === sourceTypeFilter;
      const q = searchQuery.trim().toLowerCase();
      if (!q) return typeOk;
      const haystack = [
        src.title,
        src.url,
        src.quote,
        src.snippet,
        src.excerpt,
        src.source_type,
      ]
        .filter(Boolean)
        .join(" ")
        .toLowerCase();
      return typeOk && haystack.includes(q);
    });
  }, [sources, sourceTypeFilter, searchQuery]);

  const activeSource = useMemo(() => {
    if (selectedSourceIdx === null) return null;
    return (
      sources.find((s, i) => (s.index ?? i + 1) === selectedSourceIdx) ?? {
        index: selectedSourceIdx,
        title: `Kaynak #${selectedSourceIdx}`,
        quote: "Bu atıf için doğrudan alıntı metni henüz eklenmemiş.",
        source_type: "web",
      }
    );
  }, [selectedSourceIdx, sources]);

  const comparisonRows = useMemo<ComparisonRow[]>(() => {
    const raw =
      (Array.isArray(report?.comparison_table) && report.comparison_table.length > 0
        ? report.comparison_table
        : Array.isArray(report?.comparison) && report.comparison.length > 0
          ? report.comparison
          : FALLBACK_COMPARISON) || FALLBACK_COMPARISON;
    return raw;
  }, [report]);

  const reportSections = useMemo(() => {
    if (Array.isArray(report?.sections) && report.sections.length > 0) {
      return report.sections.map((sec, idx) => ({
        heading: sec.heading || sec.title || `Bölüm ${idx + 1}`,
        body: sec.body || sec.text || "",
      }));
    }
    const rawBody = report?.markdown || report?.content || report?.summary;
    if (rawBody && rawBody.trim().length > 0) {
      return [
        {
          heading: report?.title || `Araştırma Raporu (#${reportId})`,
          body: rawBody,
        },
      ];
    }
    return [
      {
        heading: "Yönetici Özeti ve Bulgular",
        body: "Çok ajanlı araştırma akışında doğrulama ve kaynak eşleştirme adımları birlikte değerlendirilmiştir [1]. Model profili ve bütçe sınırları sayesinde gereksiz maliyet oluşmadan temel bulgular derlenmiştir [2]. Güncel web ve dokümantasyon sinyalleri karşılaştırmalı olarak incelenmiştir [3].",
      },
      {
        heading: "Atıf Doğrulama ve Risk Notları",
        body: "Metin içindeki [1], [2] ve [3] gibi atıf numaralarına tıklayarak ilgili kaynağın doğrudan alıntısını sağ panelde inceleyebilir, kaynak türüne göre filtreleme yapabilir ve aşağıdaki karşılaştırma tablosundan yaklaşımları yan yana görebilirsin.",
      },
    ];
  }, [report, reportId]);

  if (loading) {
    return (
      <div className="mx-auto max-w-6xl space-y-4 p-6 text-sm text-muted-foreground">
        Rapor verileri yükleniyor...
      </div>
    );
  }

  return (
    <div className="mx-auto max-w-6xl space-y-6 p-6">
      <header className="space-y-2 border-b pb-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h1 className="text-2xl font-semibold tracking-tight">
            {report?.title || `Araştırma Raporu — ${reportId}`}
          </h1>
          <span className="rounded-md bg-muted px-2.5 py-1 text-xs font-medium text-muted-foreground">
            Rapor ID: {reportId}
          </span>
        </div>
        {report?.query && (
          <p className="text-sm text-muted-foreground">Sorgu: {report.query}</p>
        )}
        {error && (
          <div className="rounded-md border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-700 dark:text-amber-300">
            {error}
          </div>
        )}
      </header>

      {/* Ana Rapor Metni + Tıklandığında Alıntı Gösteren Panel */}
      <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
        <div className="space-y-5 lg:col-span-2">
          {reportSections.map((sec, idx) => (
            <section
              key={idx}
              className="space-y-2 rounded-xl border bg-card p-5 shadow-sm"
            >
              <h2 className="text-lg font-semibold">{sec.heading}</h2>
              <p className="whitespace-pre-line text-sm leading-7 text-foreground/90">
                {renderTextWithCitations(
                  sec.body,
                  sources,
                  selectedSourceIdx,
                  (num) => setSelectedSourceIdx(num)
                )}
              </p>
            </section>
          ))}
        </div>

        <aside className="space-y-4 rounded-xl border bg-card p-5 shadow-sm">
          <div className="flex items-center justify-between border-b pb-2">
            <h2 className="text-base font-semibold">Seçili Atıf Alıntısı</h2>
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
                  {normalizeSourceType(activeSource)}
                </span>
              </div>
              <p className="text-sm font-medium">
                {activeSource.title || "Başlıksız Kaynak"}
              </p>
              <blockquote className="rounded-lg border-l-4 border-primary bg-muted/50 p-3 text-xs leading-relaxed text-foreground">
                “
                {activeSource.quote ||
                  activeSource.snippet ||
                  activeSource.excerpt ||
                  "Alıntı metni bulunmuyor."}
                ”
              </blockquote>
              {activeSource.url && (
                <a
                  href={activeSource.url}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="inline-block break-all text-xs text-primary underline underline-offset-4"
                >
                  {activeSource.url}
                </a>
              )}
            </div>
          ) : (
            <p className="text-xs text-muted-foreground">
              Rapor metnindeki <span className="font-semibold">[1]</span> gibi
              atıflara tıklayarak ilgili kaynağın alıntısını burada görebilirsin.
            </p>
          )}
        </aside>
      </div>

      {/* Karşılaştırma Tablosu */}
      <section className="space-y-3 rounded-xl border bg-card p-5 shadow-sm">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-lg font-semibold">Karşılaştırma Tablosu</h2>
          <span className="text-xs text-muted-foreground">
            {comparisonRows.length} ölçüt
          </span>
        </div>
        <div className="overflow-x-auto">
          <table className="w-full border-collapse text-left text-sm">
            <thead>
              <tr className="border-b text-xs uppercase text-muted-foreground">
                <th className="py-2.5 pr-4">Kriter / Konu</th>
                <th className="py-2.5 pr-4">Önerilen Yaklaşım</th>
                <th className="py-2.5 pr-4">Alternatif / Karşıt Durum</th>
                <th className="py-2.5">Atıf</th>
              </tr>
            </thead>
            <tbody className="divide-y">
              {comparisonRows.map((row, idx) => (
                <tr key={idx} className="align-top">
                  <td className="py-3 pr-4 font-medium">
                    {row.aspect || row.topic || `Kriter ${idx + 1}`}
                  </td>
                  <td className="py-3 pr-4 text-foreground/90">
                    {row.optionA || row.summary || "-"}
                  </td>
                  <td className="py-3 pr-4 text-muted-foreground">
                    {row.optionB || "-"}
                  </td>
                  <td className="py-3">
                    {row.sourceIndex ? (
                      <button
                        type="button"
                        onClick={() => setSelectedSourceIdx(row.sourceIndex!)}
                        className="rounded bg-primary/15 px-2 py-0.5 text-xs font-medium text-primary hover:bg-primary/25"
                      >
                        [{row.sourceIndex}]
                      </button>
                    ) : (
                      <span className="text-xs text-muted-foreground">-</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </section>

      {/* Kaynak Filtreleri ve Kaynak Listesi */}
      <section className="space-y-4 rounded-xl border bg-card p-5 shadow-sm">
        <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
          <h2 className="text-lg font-semibold">
            Kaynaklar ({filteredSources.length}/{sources.length})
          </h2>
          <div className="flex flex-wrap items-center gap-2">
            {availableTypes.map((typeKey) => {
              const active = sourceTypeFilter === typeKey;
              return (
                <button
                  key={typeKey}
                  type="button"
                  onClick={() => setSourceTypeFilter(typeKey)}
                  className={`rounded-full px-3 py-1 text-xs font-medium capitalize transition ${
                    active
                      ? "bg-primary text-primary-foreground"
                      : "bg-muted text-muted-foreground hover:bg-muted/80"
                  }`}
                >
                  {typeKey === "all" ? "Tümü" : typeKey}
                </button>
              );
            })}
          </div>
        </div>

        <input
          type="text"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Kaynak başlığı, URL veya alıntı içinde ara..."
          className="w-full rounded-lg border bg-background px-3 py-2 text-sm outline-none focus:ring-2 focus:ring-primary/40"
        />

        <ul className="space-y-3">
          {filteredSources.map((src, idx) => {
            const num = src.index ?? idx + 1;
            const isSelected = selectedSourceIdx === num;
            return (
              <li
                key={src.id ?? `${num}-${idx}`}
                className={`rounded-lg border p-3.5 transition ${
                  isSelected ? "border-primary bg-primary/5" : "bg-background"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => setSelectedSourceIdx(num)}
                      className="rounded bg-primary/15 px-2 py-0.5 text-xs font-semibold text-primary hover:bg-primary/25"
                    >
                      [{num}]
                    </button>
                    <span className="rounded bg-muted px-2 py-0.5 text-[11px] uppercase text-muted-foreground">
                      {normalizeSourceType(src)}
                    </span>
                    {src.published_at && (
                      <span className="text-xs text-muted-foreground">
                        {src.published_at}
                      </span>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={() => setSelectedSourceIdx(num)}
                    className="text-xs font-medium text-primary hover:underline"
                  >
                    Alıntıyı Göster
                  </button>
                </div>
                <p className="mt-1.5 text-sm font-medium">
                  {src.title || "Başlıksız Kaynak"}
                </p>
                {(src.quote || src.snippet || src.excerpt) && (
                  <p className="mt-1 text-xs text-muted-foreground">
                    {src.quote || src.snippet || src.excerpt}
                  </p>
                )}
                {src.url && (
                  <a
                    href={src.url}
                    target="_blank"
                    rel="noopener noreferrer"
                    className="mt-1.5 inline-block break-all text-xs text-primary underline underline-offset-4"
                  >
                    {src.url}
                  </a>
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
      fallback={
        <div className="p-6 text-sm text-muted-foreground">
          Rapor yükleniyor...
        </div>
      }
    >
      <ReportDetailContent />
    </Suspense>
  );
}
