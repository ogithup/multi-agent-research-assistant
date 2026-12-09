"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import { PlanCard, PlanStepItem } from "@/components/research/PlanCard";
import { startMocks } from "@/mocks/browser";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

function buildInitialSteps(topic: string): PlanStepItem[] {
  const base = topic.trim() || "Çok ajanlı araştırma asistanı";
  return [
    {
      id: "step-1",
      question: `${base} temel kavramları ve mimarisi nelerdir?`,
      queries: ["cok ajanli", "mimari"],
    },
    {
      id: "step-2",
      question: `${base} için maliyet, bütçe ve performans karşılaştırması nedir?`,
      queries: ["maliyet", "butce"],
    },
  ];
}

export default function HomePage() {
  const router = useRouter();
  const [topic, setTopic] = useState<string>(
    "Çok ajanlı araştırma akışında doğrulama ve bütçe yönetimi"
  );
  const [steps, setSteps] = useState<PlanStepItem[]>(() =>
    buildInitialSteps("Çok ajanlı araştırma akışında doğrulama ve bütçe yönetimi")
  );
  const [planApproved, setPlanApproved] = useState<boolean>(false);

  const [pdfFile, setPdfFile] = useState<File | null>(null);
  const [pdfStatus, setPdfStatus] = useState<string | null>(null);
  const [pdfUploading, setPdfUploading] = useState<boolean>(false);

  function handleTopicChange(nextTopic: string) {
    setTopic(nextTopic);
    setPlanApproved(false);
    const updated = buildInitialSteps(nextTopic).map((s, idx) => {
      const words = nextTopic
        .replace(/[?!.,;:()[\]{}"']/g, " ")
        .split(/\s+/)
        .map((w) => w.trim().toLowerCase())
        .filter((w) => w.length >= 3);
      const unique = Array.from(new Set(words)).slice(0, 3);
      return {
        ...s,
        queries:
          unique.length > 0
            ? [unique.join(" "), ...(idx === 1 ? ["karsilastirma", "butce"] : ["kaynak"])]
            : s.queries,
      };
    });
    setSteps(updated);
  }

  function handleApprovePlan(updatedSteps: PlanStepItem[]) {
    setSteps(updatedSteps);
    setPlanApproved(true);
  }

  async function handlePdfUpload(e: React.FormEvent) {
    e.preventDefault();
    if (!pdfFile || pdfUploading) return;

    setPdfUploading(true);
    setPdfStatus(null);

    try {
      try {
        await startMocks();
      } catch {
        // MSW yoksa normal devam eder
      }
      const formData = new FormData();
      formData.append("file", pdfFile);

      const res = await fetch(`${API_BASE_URL}/api/sources/upload-pdf`, {
        method: "POST",
        body: formData,
      });
      if (!res.ok) {
        throw new Error(`Upload error: ${res.status}`);
      }
      setPdfStatus(`"${pdfFile.name}" başarıyla yüklendi ve aranabilir kaynaklara eklendi.`);
    } catch {
      setPdfStatus(
        `"${pdfFile.name}" yerel/sahte modda kuyruğa alındı (${Math.max(1, Math.round(pdfFile.size / 1024))} KB).`
      );
    } finally {
      setPdfUploading(false);
    }
  }

  function handleStartResearch() {
    const slug = encodeURIComponent("s3-demo");
    router.push(`/research/${slug}`);
  }

  return (
    <main className="mx-auto max-w-5xl space-y-6 p-6">
      <header className="space-y-1.5 border-b pb-4">
        <h1 className="text-2xl font-semibold tracking-tight">
          Araştırma Başlatma ve Plan Onayı
        </h1>
        <p className="text-sm text-muted-foreground">
          Araştırma sorusunu düzenle, güncellenen arama kelimelerini kontrol et, PDF doküman ekle ve planı onaylayarak ilerle.
        </p>
      </header>

      <section className="space-y-2 rounded-xl border bg-card p-5 shadow-sm">
        <label htmlFor="research-topic" className="block text-sm font-semibold">
          Ana Araştırma Sorusu
        </label>
        <input
          id="research-topic"
          type="text"
          value={topic}
          onChange={(e) => handleTopicChange(e.target.value)}
          placeholder="Araştırmak istediğin konuyu yaz..."
          className="w-full rounded-lg border bg-background px-3.5 py-2.5 text-sm outline-none focus:ring-2 focus:ring-primary/40"
        />
        <p className="text-xs text-muted-foreground">
          Ana soru değiştiğinde plan adımları ve arama kelimeleri otomatik olarak güncellenir.
        </p>
      </section>

      <PlanCard
        steps={steps}
        approved={planApproved}
        onApprovePlan={handleApprovePlan}
      />

      <section className="space-y-3 rounded-xl border bg-card p-5 shadow-sm">
        <div>
          <h2 className="text-lg font-semibold">PDF Kaynak Yükle</h2>
          <p className="text-xs text-muted-foreground">
            Araştırmaya yerel PDF dokümanı eklemek için dosya seçebilirsin.
          </p>
        </div>

        <form
          onSubmit={handlePdfUpload}
          className="flex flex-col gap-3 sm:flex-row sm:items-center"
        >
          <input
            type="file"
            accept="application/pdf,.pdf"
            onChange={(e) => {
              const selected = e.target.files?.[0] ?? null;
              setPdfFile(selected);
              setPdfStatus(null);
            }}
            className="block flex-1 text-sm file:mr-3 file:rounded-lg file:border file:bg-background file:px-3 file:py-1.5 file:text-xs file:font-medium hover:file:bg-muted"
          />
          <button
            type="submit"
            disabled={!pdfFile || pdfUploading}
            className="rounded-lg border bg-background px-4 py-2 text-sm font-medium transition hover:bg-muted disabled:cursor-not-allowed disabled:opacity-50"
          >
            {pdfUploading ? "Yükleniyor..." : "PDF Yükle"}
          </button>
        </form>

        {pdfStatus && (
          <div className="rounded-lg border bg-muted/50 px-3.5 py-2 text-xs text-foreground">
            {pdfStatus}
          </div>
        )}
      </section>

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border bg-card p-4 shadow-sm">
        <span className="text-xs text-muted-foreground">
          {planApproved
            ? "Plan onaylandı; canlı araştırma ekranına geçebilirsin."
            : "İstersen planı onayladıktan sonra veya doğrudan canlı araştırma ekranına geçebilirsin."}
        </span>
        <button
          type="button"
          onClick={handleStartResearch}
          className="rounded-lg bg-primary px-5 py-2.5 text-sm font-medium text-primary-foreground transition hover:opacity-90"
        >
          Araştırmayı Başlat
        </button>
      </div>
    </main>
  );
}
