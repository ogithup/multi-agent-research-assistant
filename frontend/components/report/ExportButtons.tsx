"use client";

import React, { useState } from "react";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL ?? "";

interface ExportButtonsProps {
  reportId: string;
  markdownContent?: string;
  title?: string;
  className?: string;
}

function getBearerHeader(): Record<string, string> {
  if (typeof window === "undefined") return {};
  const token = window.localStorage.getItem("mara_access_token");
  return token ? { Authorization: `Bearer ${token}` } : {};
}

export function ExportButtons({
  reportId,
  markdownContent = "",
  title,
  className = "",
}: ExportButtonsProps) {
  const [downloading, setDownloading] = useState<"md" | "pdf" | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);

  async function handleExport(format: "md" | "pdf") {
    if (downloading) return;
    setDownloading(format);
    setFeedback(null);

    const safeName = (title || `report-${reportId}`)
      .toLowerCase()
      .replace(/[^a-z0-9-_]+/g, "-")
      .replace(/^-|-$/g, "");

    try {
      const res = await fetch(
        `${API_BASE_URL}/api/v1/reports/${encodeURIComponent(reportId)}/export?format=${format}`,
        { headers: getBearerHeader() }
      );
      if (!res.ok) {
        throw new Error(`Export failed (${res.status})`);
      }

      const blob = await res.blob();
      const url = window.URL.createObjectURL(blob);
      const anchor = document.createElement("a");
      anchor.href = url;
      anchor.download = `${safeName || "report"}.${format}`;
      document.body.appendChild(anchor);
      anchor.click();
      anchor.remove();
      window.URL.revokeObjectURL(url);

      setFeedback(
        format === "md"
          ? "Markdown raporu indirildi."
          : "PDF dışa aktarımı başlatıldı."
      );
    } catch {
      if (format === "md" && !markdownContent.trim()) {
        // Nothing to save locally: do not download a placeholder file.
        setFeedback("Dışa aktarma başarısız; rapor içeriği bulunamadı.");
      } else if (format === "md") {
        const blob = new Blob([markdownContent], {
          type: "text/markdown;charset=utf-8",
        });
        const url = window.URL.createObjectURL(blob);
        const anchor = document.createElement("a");
        anchor.href = url;
        anchor.download = `${safeName || "report"}.md`;
        document.body.appendChild(anchor);
        anchor.click();
        anchor.remove();
        window.URL.revokeObjectURL(url);
        setFeedback("API yanıt vermedi; Markdown yerel olarak indirildi.");
      } else if (typeof window !== "undefined") {
        window.print();
        setFeedback("PDF servisine ulaşılamadı; yazdırma/PDF penceresi açıldı.");
      }
    } finally {
      setDownloading(null);
    }
  }

  return (
    <div className={`flex flex-wrap items-center gap-2 ${className}`}>
      <button
        type="button"
        onClick={() => handleExport("md")}
        disabled={downloading !== null}
        className="rounded-lg border bg-background px-3.5 py-2 text-xs font-medium transition hover:bg-muted disabled:opacity-50"
      >
        {downloading === "md" ? "MD İndiriliyor..." : "Markdown İndir"}
      </button>
      <button
        type="button"
        onClick={() => handleExport("pdf")}
        disabled={downloading !== null}
        className="rounded-lg bg-primary px-3.5 py-2 text-xs font-medium text-primary-foreground transition hover:opacity-90 disabled:opacity-50"
      >
        {downloading === "pdf" ? "PDF Hazırlanıyor..." : "PDF Dışa Aktar"}
      </button>
      {feedback && (
        <span className="text-xs text-muted-foreground" role="status">
          {feedback}
        </span>
      )}
    </div>
  );
}

export default ExportButtons;
