"use client";

import { useState } from "react";
import { useRouter } from "next/navigation";
import { useMutation } from "@tanstack/react-query";
import { apiClient, type CreateResearchBody } from "@/lib/api/client";
import { useI18n } from "@/lib/i18n/provider";
import { HistoryPanel } from "@/components/research/HistoryPanel";
import { PdfUpload } from "@/components/research/PdfUpload";
import { AgentPipeline } from "@/components/research/AgentPipeline";
import { ArrowRight, Gauge, Layers, Loader2, Lightbulb, Telescope } from "lucide-react";

type DepthValue = NonNullable<CreateResearchBody["depth"]>;

const DEPTH_OPTIONS: {
  value: DepthValue;
  label: string;
  hint: string;
  icon: typeof Gauge;
}[] = [
  { value: "quick", label: "Hızlı", hint: "3–4 alt soru · 4 kaynak", icon: Gauge },
  { value: "standard", label: "Standart", hint: "4–6 alt soru · 8 kaynak", icon: Layers },
  { value: "deep", label: "Derin", hint: "6–8 alt soru · 12 kaynak", icon: Telescope },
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
  const { locale } = useI18n();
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
    // The report is written in the language picked with the TR/EN switch.
    createMutation.mutate({ question: trimmed, depth, lang: locale });
  }

  return (
    // Geniş ekranda sayfa, solda geçmiş paneline yer açmak için ortak kapsayıcıdan taşar.
    <div className="flex flex-col gap-8 lg:flex-row-reverse lg:items-start">
      <div className="min-w-0 flex-1 space-y-6">
        <div className="space-y-4">
          <span className="inline-flex items-center gap-1.5 rounded-full border bg-card/70 px-3 py-1 text-xs font-medium text-muted-foreground shadow-sm">
            <span className="size-1.5 rounded-full bg-success" />
            6 ajan · kaynak doğrulamalı rapor
          </span>
          <h1 className="text-3xl font-bold tracking-tight sm:text-4xl">
            Yeni <span className="brand-text">Araştırma</span> Başlat
          </h1>
          <p className="max-w-2xl text-[15px] leading-relaxed text-muted-foreground">
            Araştırma sorunuzu yazın ve derinlik seviyesini seçin. Çok ajanlı
            sistem kaynakları tarayıp doğrulayarak yapılandırılmış rapor
            oluşturur.
          </p>
          <AgentPipeline />
        </div>

        <form onSubmit={handleSubmit} className="surface space-y-5 p-6">
          <div className="space-y-2">
            <label htmlFor="question" className="text-sm font-semibold">
              Araştırma Sorusu
            </label>
            <textarea
              id="question"
              rows={4}
              required
              value={question}
              onChange={(e) => setQuestion(e.target.value)}
              placeholder="Örn: Mobil cihazlar için yüz tanıma modelleri EdgeFace ve GhostFaceNet'i karşılaştır"
              className="w-full resize-none rounded-lg border bg-background px-4 py-3 text-sm leading-relaxed shadow-inner shadow-black/[0.02] transition focus:border-primary focus:outline-none focus:ring-4 focus:ring-primary/15"
            />
            <div className="flex flex-wrap items-center gap-2 pt-1">
              <span className="flex items-center gap-1 text-xs font-medium text-muted-foreground">
                <Lightbulb className="size-3.5" /> Örnek sorular:
              </span>
              {SAMPLE_QUESTIONS.map((sample) => (
                <button
                  key={sample.label}
                  type="button"
                  onClick={() => {
                    setQuestion(sample.question);
                    setDepth(sample.depth);
                  }}
                  className="rounded-full border bg-secondary/60 px-3 py-1 text-xs font-medium text-secondary-foreground transition hover:border-primary/40 hover:bg-secondary"
                >
                  {sample.label}
                </button>
              ))}
            </div>
          </div>

          <div className="space-y-2">
            <span className="text-sm font-semibold">Araştırma Derinliği</span>
            <div
              role="radiogroup"
              aria-label="Araştırma Derinliği"
              className="grid gap-2 sm:grid-cols-3"
            >
              {DEPTH_OPTIONS.map((opt) => {
                const active = depth === opt.value;
                return (
                  <button
                    key={opt.value}
                    type="button"
                    role="radio"
                    aria-checked={active}
                    onClick={() => setDepth(opt.value)}
                    className={`flex items-center gap-3 rounded-lg border px-3 py-2.5 text-left transition ${
                      active
                        ? "border-primary bg-accent ring-4 ring-primary/10"
                        : "bg-background hover:border-primary/40 hover:bg-muted/60"
                    }`}
                  >
                    <span
                      className={`flex size-8 shrink-0 items-center justify-center rounded-md ${
                        active
                          ? "brand-gradient text-white"
                          : "bg-muted text-muted-foreground"
                      }`}
                    >
                      <opt.icon className="size-4" />
                    </span>
                    <span>
                      <span className="block text-sm font-semibold">{opt.label}</span>
                      <span className="block text-xs text-muted-foreground">{opt.hint}</span>
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-3 border-t pt-4">
            <p className="text-xs text-muted-foreground">
              Her iddia kaynağına [n] atıfıyla bağlanır; Critic eksik atıfı geri çevirir.
            </p>
            <button
              type="submit"
              disabled={createMutation.isPending || !question.trim()}
              className="brand-gradient inline-flex h-10 items-center gap-2 rounded-lg px-5 text-sm font-semibold text-white shadow-lg shadow-primary/25 transition hover:brightness-110 disabled:cursor-not-allowed disabled:opacity-50"
            >
              {createMutation.isPending ? (
                <>
                  <Loader2 className="size-4 animate-spin" /> Başlatılıyor...
                </>
              ) : (
                <>
                  Araştırmayı Başlat <ArrowRight className="size-4" />
                </>
              )}
            </button>
          </div>
        </form>

        <PdfUpload />

        {createMutation.isError && (
          <div className="rounded-lg border border-destructive/50 bg-destructive/10 p-4 text-sm text-destructive">
            Hata: {createMutation.error.message}
          </div>
        )}
      </div>

      <div className="lg:sticky lg:top-24 lg:w-72 lg:shrink-0">
        <HistoryPanel />
      </div>
    </div>
  );
}
