"use client";

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { apiClient, type CreateResearchBody } from "@/lib/api/client";
import { Button } from "@/components/ui/button";

const DEPTH_OPTIONS: { value: NonNullable<CreateResearchBody["depth"]>; label: string }[] = [
  { value: "fast", label: "Hızlı (Fast)" },
  { value: "standard", label: "Standart (Standard)" },
  { value: "deep", label: "Derin (Deep)" },
];

const SAMPLE_QUESTIONS: { label: string; question: string; depth: NonNullable<CreateResearchBody["depth"]> }[] = [
  {
    label: "EdgeFace vs GhostFaceNet",
    question: "Mobil cihazlar için yüz tanıma modelleri EdgeFace ve GhostFaceNet'i doğruluk, boyut ve gecikme açısından karşılaştır.",
    depth: "standard",
  },
  {
    label: "Çok Ajanlı Sistemler",
    question: "Çok ajanlı yapay zeka sistemlerinde planlama ve kaynak doğrulama adımlarının avantaj ve risklerini analiz et.",
    depth: "deep",
  },
  {
    label: "İstemci Önbellekleme",
    question: "İstemci taraflı durum yönetiminde sunucu verisi önbellekleme yaklaşımlarının farklarını özetle.",
    depth: "fast",
  },
];

export default function HomePage() {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const [depth, setDepth] = useState<NonNullable<CreateResearchBody["depth"]>>("standard");
  const [jobId, setJobId] = useState<string | null>(null);

  const createMutation = useMutation({
    mutationFn: (body: CreateResearchBody) => apiClient.createResearch(body),
    onSuccess: (data) => {
      setJobId(data.job_id);
    },
  });

  const statusQuery = useQuery({
    queryKey: ["research-job", jobId],
    queryFn: () => apiClient.getResearch(jobId!),
    enabled: Boolean(jobId),
    refetchInterval: (query) => {
      const status = query.state.data?.status;
      if (status === "completed" || status === "failed" || status === "cancelled") {
        return false;
      }
      return 1500;
    },
  });

  useEffect(() => {
    const data = statusQuery.data;
    if (data?.status === "completed" && data.report_id) {
      router.push(`/reports/${encodeURIComponent(data.report_id)}`);
    }
  }, [statusQuery.data, router]);

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = question.trim();
    if (!trimmed) return;
    setJobId(null);
    createMutation.mutate({ question: trimmed, depth });
  }

  const currentStatus = statusQuery.data?.status;
  const isPolling =
    Boolean(jobId) &&
    currentStatus !== "completed" &&
    currentStatus !== "failed" &&
    currentStatus !== "cancelled";

  return (
    <div className="space-y-6">
      <div className="space-y-2">
        <h1 className="text-2xl font-bold tracking-tight">Yeni Araştırma Başlat</h1>
        <p className="text-sm text-muted-foreground">
          Araştırma sorunuzu yazın ve derinlik seviyesini seçin. Çok ajanlı sistem kaynakları
          tarayıp doğrulayarak yapılandırılmış rapor oluşturur.
        </p>
      </div>

      <div className="space-y-2 rounded-lg border p-4">
        <span className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
          Örnek Sorular
        </span>
        <div className="flex flex-wrap gap-2 pt-1">
          {SAMPLE_QUESTIONS.map((sample) => (
            <Button
              key={sample.label}
              type="button"
              variant="outline"
              size="sm"
              onClick={() => {
                setQuestion(sample.question);
                setDepth(sample.depth);
              }}
            >
              {sample.label}
            </Button>
          ))}
        </div>
      </div>

      <form onSubmit={handleSubmit} className="space-y-4 rounded-lg border p-5">
        <div className="space-y-2">
          <label htmlFor="question" className="text-sm font-medium">
            Araştırma Sorusu
          </label>
          <textarea
            id="question"
            rows={4}
            required
            value={question}
            onChange={(e) => setQuestion(e.target.value)}
            placeholder="Örn: Mobil cihazlar için yüz tanıma modelleri EdgeFace ve GhostFaceNet'i karşılaştır"
            className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
          />
        </div>

        <div className="space-y-2">
          <span className="text-sm font-medium">Araştırma Derinliği</span>
          <div className="flex flex-wrap gap-2">
            {DEPTH_OPTIONS.map((opt) => (
              <Button
                key={opt.value}
                type="button"
                variant={depth === opt.value ? "default" : "outline"}
                size="sm"
                onClick={() => setDepth(opt.value)}
              >
                {opt.label}
              </Button>
            ))}
          </div>
        </div>

        <Button type="submit" disabled={createMutation.isPending || isPolling || !question.trim()}>
          {createMutation.isPending || isPolling ? "Araştırma Çalışıyor..." : "Araştırmayı Başlat"}
        </Button>
      </form>

      {createMutation.isError && (
        <div className="rounded-md border border-destructive/50 bg-destructive/10 p-4
cat << 'EOF' > "app/reports/[id]/page.tsx"
"use client";

import React from "react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useQuery } from "@tanstack/react-query";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";
import { apiClient } from "@/lib/api/client";
import { Button } from "@/components/ui/button";

function linkifyCitations(children: React.ReactNode): React.ReactNode {
  return React.Children.map(children, (child) => {
    if (typeof child === "string") {
      const parts = child.split(/(\[\d+\])/g);
      return parts.map((part, idx) => {
        const match = /^\[(\d+)\]$/.exec(part);
        if (!match) return part;
        const num = match[1];
        return (
          <a
            key={`${num}-${idx}`}
            href={`#source-${num}`}
            className="mx-0.5 font-mono text-xs font-semibold text-primary underline underline-offset-4 hover:opacity-80"
          >
            [{num}]
          </a>
        );
      });
    }
    if (React.isValidElement<{ children?: React.ReactNode }>(child) && child.props.children) {
      return React.cloneElement(child, {
        children: linkifyCitations(child.props.children),
      });
    }
    return child;
  });
}

export default function ReportDetailPage() {
  const params = useParams<{ id: string }>();
  const reportId = params?.id ?? "";

  const reportQuery = useQuery({
    queryKey: ["report", reportId],
    queryFn: () => apiClient.getReport(reportId),
    enabled: Boolean(reportId),
  });

  if (reportQuery.isLoading) {
    return <div className="text-sm text-muted-foreground">Rapor yükleniyor...</div>;
  }

  if (reportQuery.isError) {
    return (
      <div className="space-y-4">
        <div className="rounded-md border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
          Rapor yüklenirken hata oluştu: {reportQuery.error.message}
        </div>
        <Button render={<Link href="/" />} variant="outline" size="sm">
          Yeni Araştırmaya Dön
        </Button>
      </div>
    );
  }

  const report = reportQuery.data;
  if (!report) {
    return null;
  }

  return (
    <article className="space-y-8">
      <div className="flex flex-wrap items-start justify-between gap-4 border-b pb-4">
        <div className="space-y-1">
          <div className="text-xs font-medium uppercase tracking-wider text-muted-foreground">
            Rapor Kimliği: {report.id}
          </div>
          <h1 className="text-2xl font-bold tracking-tight">{report.question}</h1>
        </div>
        <Button render={<Link href="/" />} variant="outline" size="sm">
          Yeni Araştırma
        </Button>
      </div>

      <div className="space-y-4 rounded-lg border p-6 leading-relaxed">
        <ReactMarkdown
          remarkPlugins={[remarkGfm]}
          components={{
            h2: ({ children }) => (
              <h2 className="mt-6 first:mt-0 text-xl font-semibold tracking-tight">{children}</h2>
            ),
            p: ({ children }) => (
              <p className="my-3 text-sm leading-7">{linkifyCitations(children)}</p>
            ),
            li: ({ children }) => <li>{linkifyCitations(children)}</li>,
            ul: ({ children }) => (
              <ul className="my-3 list-disc space-y-1 pl-6 text-sm">{children}</ul>
            ),
            table: ({ children }) => (
              <div className="my-4 overflow-x-auto">
                <table className="w-full border-collapse border text-left text-sm">{children}</table>
              </div>
            ),
            th: ({ children }) => (
              <th className="border bg-muted/50 px-3 py-2 font-semibold">{children}</th>
            ),
            td: ({ children }) => <td className="border px-3 py-2">{linkifyCitations(children)}</td>,
          }}
        >
          {report.markdown}
        </ReactMarkdown>
      </div>

      <section className="space-y-3 rounded-lg border p-5">
        <h2 className="text-base font-semibold">Kaynaklar</h2>
        <ul className="space-y-2 text-sm">
          {report.sources.map((src) => (
            <li
              key={src.n}
              id={`source-${src.n}`}
              className="flex scroll-mt-20 flex-wrap items-baseline gap-2"
            >
              <span className="font-mono text-xs font-semibold">[{src.n}]</span>
              <a
                href={src.url}
                target="_blank"
                rel="noopener noreferrer"
                className="underline underline-offset-4 hover:text-primary"
              >
                {src.title}
              </a>
              <span className="text-xs text-muted-foreground">({src.url})</span>
            </li>
          ))}
        </ul>
      </section>
    </article>
  );
}
