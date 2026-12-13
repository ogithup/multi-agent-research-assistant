"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation } from "@tanstack/react-query";
import { apiClient, type CreateResearchBody } from "@/lib/api/client";
import { Button } from "@/components/ui/button";
import { HistoryPanel } from "@/components/research/HistoryPanel";
import { PdfUpload } from "@/components/research/PdfUpload";

type DepthValue = NonNullable<CreateResearchBody["depth"]>;

const DEPTH_OPTIONS: { value: DepthValue; label: string }[] = [
  { value: "quick", label: "Hızlı (Quick)" },
  { value: "standard", label: "Standart (Standard)" },
  { value: "deep", label: "Derin (Deep)" },
];

const SAMPLE_QUESTIONS: {
  label: string;
  question: string;
  depth: DepthValue;
}[] = [
  {
    label: "EdgeFace vs GhostFaceNet",
    question:
      "Mobil cihazlar için yüz tanıma modelleri EdgeFace ve GhostFaceNet'i doğruluk, boyut ve gecikme açısından karşılaştır.",
    depth: "standard",
  },
  {
    label: "Çok Ajanlı Sistemler",
    question:
      "Çok ajanlı yapay zeka sistemlerinde planlama ve kaynak doğrulama adımlarının avantaj ve risklerini analiz et.",
    depth: "deep",
  },
  {
    label: "İstemci Önbellekleme",
    question:
      "İstemci taraflı durum yönetiminde sunucu verisi önbellekleme yaklaşımlarının farklarını özetle.",
    depth: "quick",
  },
];

export default function HomePage() {
  const router = useRouter();
  const [question, setQuestion] = useState("");
  const [depth, setDepth] = useState<DepthValue>("standard");

  const createMutation = useMutation({
    mutationFn: (body: CreateResearchBody) => apiClient.createResearch(body),
    onSuccess: (data) => {
      router.push(`/research/${encodeURIComponent(data.job_id)}`);
    },
  });

  function handleSubmit(e: React.FormEvent) {
    e.preventDefault();
    const trimmed = question.trim();
    if (!trimmed) return;
    createMutation.mutate({ question: trimmed, depth });
  }

  return (
    // Geniş ekranda sayfa, solda geçmiş paneline yer açmak için ortak kapsayıcıdan taşar.
    <div className="flex flex-col gap-6 lg:relative lg:left-1/2 lg:w-[min(72rem,calc(100vw-3rem))] lg:-translate-x-1/2 lg:flex-row-reverse lg:items-start">
      <div className="min-w-0 flex-1 space-y-6">
        <div className="space-y-2">
          <h1 className="text-2xl font-bold tracking-tight">
            Yeni Araştırma Başlat
          </h1>
          <p className="text-sm text-muted-foreground">
            Araştırma sorunuzu yazın ve derinlik seviyesini seçin. Çok ajanlı
            sistem kaynakları tarayıp doğrulayarak yapılandırılmış rapor
            oluşturur.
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

        <form
          onSubmit={handleSubmit}
          className="space-y-4 rounded-lg border p-5"
        >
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

          <Button
            type="submit"
            disabled={createMutation.isPending || !question.trim()}
          >
            {createMutation.isPending
              ? "Başlatılıyor..."
              : "Araştırmayı Başlat"}
          </Button>
        </form>

        <PdfUpload />

        {createMutation.isError && (
          <div className="rounded-md border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
            Hata: {createMutation.error.message}
          </div>
        )}
      </div>

      <div className="lg:w-64 lg:shrink-0">
        <HistoryPanel />
      </div>
    </div>
  );
}
