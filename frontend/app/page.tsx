"use client";

import { useEffect, useRef, useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation, useQuery } from "@tanstack/react-query";
import { apiClient, type CreateResearchBody } from "@/lib/api/client";
import { Button } from "@/components/ui/button";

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
    depth: "quick",
  },
];

const DEPTH_OPTIONS: { value: NonNullable<CreateResearchBody["depth"]>; label: string }[] = [
  { value: "quick", label: "Hızlı (Quick)" },
  { value: "standard", label: "Standart (Standard)" },
  { value: "deep", label: "Derin (Deep)" },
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
      if (query.state.status === "error") {
        return false;
      }
      const status = query.state.data?.status;
      if (status === "completed" || status === "failed" || status === "cancelled") {
        return false;
      }
      return 1500;
    },
  });

  // The router keeps this page mounted but hidden, and effects run again when it is shown.
  // Remember the redirect so that coming back does not jump to the old report.
  const openedReport = useRef<string | null>(null);

  useEffect(() => {
    const data = statusQuery.data;
    if (data?.status === "completed" && data.report_id && openedReport.current !== data.report_id) {
      openedReport.current = data.report_id;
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
    !statusQuery.isError &&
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
        <div className="rounded-md border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
          Hata: {createMutation.error.message}
        </div>
      )}

      {statusQuery.isError && (
        <div role="alert" className="rounded-md border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
          Araştırma durumu alınamadı: {statusQuery.error.message}
        </div>
      )}

      {(currentStatus === "failed" || currentStatus === "cancelled") && (
        <div role="alert" className="rounded-md border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
          {currentStatus === "failed" ? "Araştırma başarısız oldu." : "Araştırma iptal edildi."}
        </div>
      )}

      {jobId && (
        <div className="rounded-lg border p-4 text-sm space-y-1">
          <div className="font-medium">İş Kimliği: {jobId}</div>
          <div className="text-muted-foreground">
            Durum: <span className="font-semibold text-foreground">{currentStatus ?? "queued"}</span>
          </div>
          {statusQuery.data?.cost_usd !== undefined && (
            <div className="text-muted-foreground">
              Tahmini Maliyet: ${statusQuery.data.cost_usd.toFixed(2)}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
