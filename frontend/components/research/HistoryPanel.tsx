"use client";

import Link from "next/link";
import { useQuery } from "@tanstack/react-query";
import { apiClient, DEPTH_LABELS } from "@/lib/api/client";

const PANEL_SIZE = 20;

/** Ana ekranın solundaki geçmiş listesi: en yeni araştırma en üstte. */
export function HistoryPanel() {
  const reportsQuery = useQuery({
    queryKey: ["reports", "panel"],
    queryFn: () => apiClient.listReports({ pageSize: PANEL_SIZE }),
    // Yeni biten bir araştırmadan dönünce liste hemen güncel olsun.
    refetchOnMount: "always",
  });

  const items = reportsQuery.data?.items ?? [];
  const total = reportsQuery.data?.total ?? 0;

  return (
    <aside
      aria-label="Geçmiş araştırmalar"
      className="space-y-3 rounded-lg border p-3"
    >
      <h2 className="px-2 text-xs font-medium uppercase tracking-wider text-muted-foreground">
        Geçmiş
      </h2>

      {reportsQuery.isPending ? (
        <p className="px-2 text-sm text-muted-foreground">Yükleniyor...</p>
      ) : reportsQuery.isError ? (
        <p role="alert" className="px-2 text-sm text-destructive">
          Geçmiş yüklenemedi.
        </p>
      ) : items.length === 0 ? (
        <p className="px-2 text-sm text-muted-foreground">
          Henüz araştırma yok.
        </p>
      ) : (
        <ul className="max-h-[60vh] space-y-1 overflow-y-auto">
          {items.map((item) => (
            <li key={item.id}>
              <Link
                href={`/reports/${encodeURIComponent(item.id)}`}
                title={item.question}
                className="block rounded-md px-2 py-1.5 hover:bg-muted focus:outline-none focus:ring-2 focus:ring-ring"
              >
                <span className="line-clamp-2 text-sm leading-snug">
                  {item.question}
                </span>
                <span className="text-xs text-muted-foreground">
                  {new Date(item.created_at).toLocaleDateString("tr-TR", {
                    day: "2-digit",
                    month: "short",
                  })}
                  {item.depth && ` • ${DEPTH_LABELS[item.depth]}`}
                </span>
              </Link>
            </li>
          ))}
        </ul>
      )}

      <Link
        href="/history"
        className="block px-2 text-sm underline underline-offset-4"
      >
        Tümünü gör{total > 0 ? ` (${total})` : ""}
      </Link>
    </aside>
  );
}
