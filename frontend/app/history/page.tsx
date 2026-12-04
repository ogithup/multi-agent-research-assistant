"use client";

import { useEffect, useMemo, useState } from "react";
import Link from "next/link";
import { Button } from "@/components/ui/button";

export interface HistoryItem {
  id: string;
  reportId?: string;
  question: string;
  depth: "fast" | "standard" | "deep";
  status: "completed" | "running" | "failed" | "cancelled";
  costUsd: number;
  createdAt: string;
}

const INITIAL_HISTORY: HistoryItem[] = [
  {
    id: "job-101",
    reportId: "rep-101",
    question:
      "Mobil cihazlar için yüz tanıma modelleri EdgeFace ve GhostFaceNet'i doğruluk, boyut ve gecikme açısından karşılaştır.",
    depth: "standard",
    status: "completed",
    costUsd: 0.34,
    createdAt: "2026-12-03T18:20:00Z",
  },
  {
    id: "job-102",
    reportId: "rep-102",
    question:
      "Çok ajanlı yapay zeka sistemlerinde planlama ve kaynak doğrulama adımlarının avantaj ve risklerini analiz et.",
    depth: "deep",
    status: "completed",
    costUsd: 0.52,
    createdAt: "2026-12-02T14:05:00Z",
  },
  {
    id: "job-103",
    question:
      "İstemci taraflı durum yönetiminde sunucu verisi önbellekleme yaklaşımlarının farklarını özetle.",
    depth: "fast",
    status: "cancelled",
    costUsd: 0.08,
    createdAt: "2026-12-01T11:40:00Z",
  },
];

const STATUS_LABELS: Record<HistoryItem["status"], string> = {
  completed: "Tamamlandı",
  running: "Çalışıyor",
  failed: "Hatalı",
  cancelled: "İptal Edildi",
};

function normalizeDepth(val: unknown): HistoryItem["depth"] {
  if (val === "fast" || val === "standard" || val === "deep") return val;
  return "standard";
}

function normalizeStatus(val: unknown): HistoryItem["status"] {
  if (val === "completed" || val === "running" || val === "failed" || val === "cancelled") {
    return val;
  }
  return "completed";
}

export default function HistoryPage() {
  const [items, setItems] = useState<HistoryItem[]>(INITIAL_HISTORY);
  const [searchQuery, setSearchQuery] = useState("");
  const [deletingId, setDeletingId] = useState<string | null>(null);

  useEffect(() => {
    let active = true;
    const baseUrl = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").replace(/\/$/, "");
    const params = new URLSearchParams({ page: "1" });
    if (searchQuery.trim()) {
      params.set("query", searchQuery.trim());
    }

    fetch(`${baseUrl}/api/v1/reports?${params.toString()}`)
      .then((res) => (res.ok ? res.json() : null))
      .then((data: unknown) => {
        if (!active || !data) return;
        const rawList = Array.isArray(data)
          ? data
          : typeof data === "object" && "items" in data && Array.isArray((data as { items: unknown }).items)
            ? (data as { items: unknown[] }).items
            : null;

        if (!rawList || rawList.length === 0) return;

        const mapped: HistoryItem[] = rawList
          .filter((row): row is Record<string, unknown> => typeof row === "object" && row !== null)
          .map((row, index) => ({
            id: String(row.id ?? row.job_id ?? `job-${index + 1}`),
            reportId: typeof row.report_id === "string" ? row.report_id : typeof row.id === "string" ? row.id : undefined,
            question: String(row.question ?? row.title ?? "Araştırma kaydı"),
            depth: normalizeDepth(row.depth),
            status: normalizeStatus(row.status),
            costUsd: typeof row.cost_usd === "number" ? row.cost_usd : 0,
            createdAt: typeof row.created_at === "string" ? row.created_at : new Date().toISOString(),
          }));

        setItems(mapped);
      })
      .catch(() => {
        // API erisilemezse mevcut/ornek liste korunur
      });

    return () => {
      active = false;
    };
  }, [searchQuery]);

  const filteredItems = useMemo(() => {
    const q = searchQuery.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) =>
        item.question.toLowerCase().includes(q) ||
        item.id.toLowerCase().includes(q) ||
        item.depth.toLowerCase().includes(q)
    );
  }, [items, searchQuery]);

  async function handleDelete(id: string) {
    setDeletingId(id);
    try {
      const baseUrl = (process.env.NEXT_PUBLIC_API_BASE_URL ?? "").replace(/\/$/, "");
      await fetch(`${baseUrl}/api/v1/reports/${encodeURIComponent(id)}`, {
        method: "DELETE",
      });
    } catch {
      // Backend/MSW erisilemezse yerel listeden kaldirilir
    } finally {
      setItems((prev) => prev.filter((item) => item.id !== id));
      setDeletingId(null);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4 border-b pb-4">
        <div className="space-y-1">
          <h1 className="text-2xl font-bold tracking-tight">Geçmiş Araştırmalar</h1>
          <p className="text-sm text-muted-foreground">
            Önceki araştırmalarını görüntüle, sorularda ara veya kayıtları sil.
          </p>
        </div>
        <Button nativeButton={false} render={<Link href="/" />} size="sm">
          Yeni Araştırma
        </Button>
      </div>

      <div className="flex items-center gap-3">
        <input
          type="search"
          value={searchQuery}
          onChange={(e) => setSearchQuery(e.target.value)}
          placeholder="Sorularda veya iş kimliğinde ara..."
          aria-label="Geçmiş araştırmalarda ara"
          className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
        />
        {searchQuery && (
          <Button type="button" variant="outline" size="sm" onClick={() => setSearchQuery("")}>
            Temizle
          </Button>
        )}
      </div>

      {filteredItems.length === 0 ? (
        <div className="rounded-lg border p-8 text-center text-sm text-muted-foreground">
          Arama kriterine uygun araştırma kaydı bulunamadı.
        </div>
      ) : (
        <div className="space-y-3">
          {filteredItems.map((item) => (
            <div
              key={item.id}
              className="flex flex-wrap items-start justify-between gap-4 rounded-lg border p-4"
            >
              <div className="min-w-0 flex-1 space-y-1.5">
                <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  <span className="font-mono">{item.id}</span>
                  <span>•</span>
                  <span>{STATUS_LABELS[item.status]}</span>
                  <span>•</span>
                  <span className="uppercase">{item.depth}</span>
                  <span>•</span>
                  <span className="font-mono">${item.costUsd.toFixed(2)}</span>
                  <span>•</span>
                  <span>
                    {new Date(item.createdAt).toLocaleDateString("tr-TR", {
                      day: "2-digit",
                      month: "short",
                      year: "numeric",
                    })}
                  </span>
                </div>
                <p className="text-sm font-medium leading-snug">{item.question}</p>
              </div>

              <div className="flex items-center gap-2">
                {item.status === "completed" && item.reportId ? (
                  <Button
                    nativeButton={false}
                    render={<Link href={`/reports/${encodeURIComponent(item.reportId)}`} />}
                    variant="outline"
                    size="sm"
                  >
                    Raporu Aç
                  </Button>
                ) : (
                  <Button
                    nativeButton={false}
                    render={<Link href={`/research/${encodeURIComponent(item.id)}`} />}
                    variant="outline"
                    size="sm"
                  >
                    Akışı Gör
                  </Button>
                )}
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  disabled={deletingId === item.id}
                  onClick={() => handleDelete(item.id)}
                >
                  {deletingId === item.id ? "Siliniyor..." : "Sil"}
                </Button>
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
