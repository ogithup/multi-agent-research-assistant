"use client";

import { useState } from "react";
import { useMutation } from "@tanstack/react-query";
import { FileUp } from "lucide-react";
import { apiClient } from "@/lib/api/client";

const MAX_BYTES = 20 * 1024 * 1024; // FR-09

export function PdfUpload() {
  const [file, setFile] = useState<File | null>(null);
  const [localError, setLocalError] = useState<string | null>(null);

  const upload = useMutation({
    mutationFn: (selected: File) => apiClient.uploadPdf(selected),
  });

  function handleSelect(selected: File | null) {
    upload.reset();
    setFile(null);
    setLocalError(null);
    if (!selected) return;
    if (selected.size > MAX_BYTES) {
      setLocalError("PDF en fazla 20 MB olabilir.");
      return;
    }
    setFile(selected);
  }

  return (
    <section className="space-y-3 surface p-5">
      <div className="flex items-start gap-3">
        <span className="flex size-9 shrink-0 items-center justify-center rounded-lg bg-accent text-accent-foreground">
          <FileUp className="size-4" />
        </span>
        <div>
        <h2 className="text-sm font-semibold">PDF Kaynak Yükle</h2>
        <p className="text-xs text-muted-foreground">
          En fazla 20 MB. Yüklenen dosya hesabına kaydedilir; araştırmalara bağlanması sonraki
          adımda eklenecek.
        </p>
        </div>
      </div>

      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (file && !upload.isPending) upload.mutate(file);
        }}
        className="flex flex-col gap-3 rounded-lg border border-dashed bg-muted/30 p-3 sm:flex-row sm:items-center"
      >
        <input
          type="file"
          accept="application/pdf,.pdf"
          aria-label="PDF dosyası seç"
          onChange={(e) => handleSelect(e.target.files?.[0] ?? null)}
          className="block flex-1 text-sm text-muted-foreground file:mr-3 file:rounded-md file:border file:border-border file:bg-card file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-foreground hover:file:bg-muted"
        />
        <button
          type="submit"
          disabled={!file || upload.isPending}
          className="rounded-lg bg-primary px-4 py-2 text-sm font-medium text-primary-foreground transition hover:bg-primary/90 disabled:cursor-not-allowed disabled:opacity-40"
        >
          {upload.isPending ? "Yükleniyor..." : "PDF Yükle"}
        </button>
      </form>

      {localError && (
        <p role="alert" className="text-xs text-destructive">
          {localError}
        </p>
      )}
      {upload.isError && (
        <p role="alert" className="text-xs text-destructive">
          PDF şu an yüklenemedi. Lütfen daha sonra tekrar dene.
        </p>
      )}
      {upload.isSuccess && (
        <p className="rounded-md border bg-muted/50 px-3 py-2 text-xs">
          &quot;{upload.data.filename}&quot; yüklendi ({Math.max(1, Math.round(upload.data.size_bytes / 1024))} KB).
        </p>
      )}
    </section>
  );
}
