"use client";

import React from "react";

export type ReportStatusKind =
  | "error"
  | "empty"
  | "budget_warning"
  | "budget_exceeded"
  | "cancelled";

interface ReportStatusBannerProps {
  kind: ReportStatusKind;
  message?: string;
  onRetry?: () => void;
  className?: string;
}

const STATUS_META: Record<
  ReportStatusKind,
  { title: string; defaultMessage: string; tone: string }
> = {
  error: {
    title: "Rapor yüklenirken hata oluştu",
    defaultMessage:
      "Servisle bağlantı kurulamadı. Lütfen bağlantını kontrol edip tekrar dene.",
    tone: "border-destructive/50 bg-destructive/10 text-destructive",
  },
  empty: {
    title: "Henüz rapor içeriği yok",
    defaultMessage:
      "Bu araştırma için görüntülenecek bulgu veya kaynak bulunamadı.",
    tone: "border-border bg-muted/60 text-muted-foreground",
  },
  budget_warning: {
    title: "Bütçe sınırına yaklaşıldı (%90+)",
    defaultMessage:
      "Maliyet koruması devreye girdi; bazı ek doğrulama/Critic adımları atlanmış olabilir.",
    tone: "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-300",
  },
  budget_exceeded: {
    title: "Bütçe sınırı aşıldı",
    defaultMessage:
      "İşlem üst bütçeye ulaştığı için kısmi rapor üretildi.",
    tone: "border-amber-500/50 bg-amber-500/15 text-amber-900 dark:text-amber-200",
  },
  cancelled: {
    title: "Araştırma iptal edildi",
    defaultMessage:
      "İşlem kullanıcı tarafından durduruldu; varsa kısmi sonuçlar korunur.",
    tone: "border-border bg-muted text-foreground",
  },
};

export function ReportStatusBanner({
  kind,
  message,
  onRetry,
  className = "",
}: ReportStatusBannerProps) {
  const meta = STATUS_META[kind];

  return (
    <div
      role="alert"
      className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border px-4 py-3 ${meta.tone} ${className}`}
    >
      <div className="space-y-0.5">
        <p className="text-sm font-semibold">{meta.title}</p>
        <p className="text-xs opacity-90">{message || meta.defaultMessage}</p>
      </div>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="rounded-lg border bg-background px-3 py-1.5 text-xs font-medium text-foreground transition hover:bg-muted"
        >
          Tekrar Dene
        </button>
      )}
    </div>
  );
}

export default ReportStatusBanner;
