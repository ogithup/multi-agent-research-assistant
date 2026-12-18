"use client";

import React from "react";
import { useI18n } from "@/lib/i18n/provider";

export function LanguageToggle({ className = "" }: { className?: string }) {
  const { locale, setLocale } = useI18n();

  return (
    <div
      role="group"
      aria-label="Dil seçimi / Language selector"
      className={`inline-flex items-center rounded-lg border bg-background p-0.5 text-xs ${className}`}
    >
      <button
        type="button"
        onClick={() => setLocale("tr")}
        aria-pressed={locale === "tr"}
        className={`rounded-md px-2.5 py-1 font-medium transition ${
          locale === "tr"
            ? "bg-primary text-primary-foreground"
            : "text-muted-foreground hover:text-foreground"
        }`}
      >
        TR
      </button>
      <button
        type="button"
        onClick={() => setLocale("en")}
        aria-pressed={locale === "en"}
        className={`rounded-md px-2.5 py-1 font-medium transition ${
          locale === "en"
            ? "bg-primary text-primary-foreground"
            : "text-muted-foreground hover:text-foreground"
        }`}
      >
        EN
      </button>
    </div>
  );
}

export default LanguageToggle;
