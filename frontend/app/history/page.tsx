"use client";

import { useEffect, useState } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { Button } from "@/components/ui/button";
import { apiClient, DEPTH_LABELS, type ReportListItem } from "@/lib/api/client";

const SEARCH_DEBOUNCE_MS = 300;

export default function HistoryPage() {
  const queryClient = useQueryClient();
  const [searchQuery, setSearchQuery] = useState("");
  const [appliedQuery, setAppliedQuery] = useState("");
  const [deleteError, setDeleteError] = useState<string | null>(null);

  // Arama kutusu her tuşta istek atmasın.
  useEffect(() => {
    const timer = setTimeout(() => setAppliedQuery(searchQuery), SEARCH_DEBOUNCE_MS);
    return () => clearTimeout(timer);
  }, [searchQuery]);

  const reportsQuery = useQuery({
    queryKey: ["reports", appliedQuery],
    queryFn: () => apiClient.listReports({ query: appliedQuery }),
  });

  const deleteMutation = useMutation({
    mutationFn: (item: ReportListItem) => apiClient.deleteReport(item.id),
    onMutate: () => setDeleteError(null),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["reports"] }),
    onError: () => setDeleteError("Kayıt silinemedi. Lütfen tekrar dene."),
  });

  const items = reportsQuery.data?.items ?? [];
  const total = reportsQuery.data?.total ?? 0;
  const loading = reportsQuery.isPending;
  const error = reportsQuery.isError
    ? "Geçmiş araştırmalar yüklenemedi. API çalışıyor mu?"
    : deleteError;
  const deletingId = deleteMutation.isPending ? deleteMutation.variables.id : null;

  function handleDelete(item: ReportListItem) {
    if (!window.confirm("Bu araştırma geçmişten silinsin mi?")) return;
    deleteMutation.mutate(item);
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
          placeholder="Soru veya başlıkta ara..."
          aria-label="Geçmiş araştırmalarda ara"
          className="w-full rounded-md border bg-background px-3 py-2 text-sm focus:outline-none focus:ring-2 focus:ring-ring"
        />
        {searchQuery && (
          <Button type="button" variant="outline" size="sm" onClick={() => setSearchQuery("")}>
            Temizle
          </Button>
        )}
      </div>

      {error && (
        <div role="alert" className="rounded-lg border border-destructive p-4 text-sm text-destructive">
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-lg border p-8 text-center text-sm text-muted-foreground">
          Yükleniyor...
        </div>
      ) : items.length === 0 && !error ? (
        <div className="rounded-lg border p-8 text-center text-sm text-muted-foreground">
          {appliedQuery.trim()
            ? "Arama kriterine uygun araştırma kaydı bulunamadı."
            : "Henüz tamamlanmış bir araştırma yok."}
        </div>
      ) : (
        <div className="space-y-3">
          <p className="text-xs text-muted-foreground">{total} kayıt</p>
          {items.map((item) => (
            <div
              key={item.id}
              className="flex flex-wrap items-start justify-between gap-4 rounded-lg border p-4"
            >
              <div className="min-w-0 flex-1 space-y-1.5">
                <div className="flex flex-wrap items-center gap-2 text-xs text-muted-foreground">
                  <span className="font-mono">{item.job_id.slice(0, 8)}</span>
                  <span>•</span>
                  <span>
                    {new Date(item.created_at).toLocaleDateString("tr-TR", {
                      day: "2-digit",
                      month: "short",
                      year: "numeric",
                    })}
                  </span>
                  {item.depth && (
                    <>
                      <span>•</span>
                      <span>{DEPTH_LABELS[item.depth]}</span>
                    </>
                  )}
                </div>
                <p className="text-sm font-medium leading-snug">{item.question}</p>
                {item.summary && (
                  <p className="line-clamp-2 text-xs text-muted-foreground">{item.summary}</p>
                )}
              </div>

              <div className="flex items-center gap-2">
                <Button
                  nativeButton={false}
                  render={<Link href={`/reports/${encodeURIComponent(item.id)}`} />}
                  variant="outline"
                  size="sm"
                >
                  Raporu Aç
                </Button>
                <Button
                  type="button"
                  variant="destructive"
                  size="sm"
                  disabled={deletingId === item.id}
                  onClick={() => handleDelete(item)}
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
