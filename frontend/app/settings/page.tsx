"use client";

import React, { useState } from "react";
import { useRouter } from "next/navigation";
import {
  clearAuthSession,
  getMemoryEnabled,
  getUserEmail,
  refreshAccessToken,
  setMemoryEnabled,
} from "@/lib/auth";

export default function SettingsPage() {
  const router = useRouter();
  const [email] = useState<string | null>(() =>
    typeof window !== "undefined" ? getUserEmail() : null
  );
  const [memoryEnabled, setMemoryState] = useState<boolean>(() =>
    typeof window !== "undefined" ? getMemoryEnabled() : true
  );
  const [statusMessage, setStatusMessage] = useState<string | null>(null);

  function handleMemoryToggle() {
    const next = !memoryEnabled;
    setMemoryState(next);
    setMemoryEnabled(next);
    setStatusMessage(
      next
        ? "Uzun dönem hafıza etkinleştirildi."
        : "Uzun dönem hafıza devre dışı bırakıldı."
    );
  }

  async function handleRefreshToken() {
    const nextToken = await refreshAccessToken();
    setStatusMessage(
      nextToken
        ? "Oturum token'ı başarıyla yenilendi."
        : "Aktif refresh token bulunamadı veya demo moddasın."
    );
  }

  function handleLogout() {
    clearAuthSession();
    router.push("/login");
  }

  return (
    <main className="mx-auto max-w-3xl space-y-6 p-6">
      <header className="space-y-1 border-b pb-4">
        <h1 className="text-2xl font-semibold tracking-tight">Ayarlar</h1>
        <p className="text-sm text-muted-foreground">
          Hesap oturumu ve uzun dönem hafıza tercihlerini yönetin.
        </p>
      </header>

      {statusMessage && (
        <div className="rounded-lg border bg-muted/60 px-4 py-2.5 text-xs text-foreground">
          {statusMessage}
        </div>
      )}

      <section className="space-y-4 rounded-xl border bg-card p-5 shadow-sm">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold">Uzun Dönem Hafıza</h2>
            <p className="text-xs text-muted-foreground">
              Önceki benzer raporların yeni araştırmalarda bağlam olarak kullanılmasını kontrol eder.
            </p>
          </div>
          <button
            type="button"
            onClick={handleMemoryToggle}
            className={`rounded-lg px-4 py-2 text-xs font-medium transition ${
              memoryEnabled
                ? "bg-primary text-primary-foreground"
                : "border bg-background text-foreground hover:bg-muted"
            }`}
          >
            {memoryEnabled ? "Açık" : "Kapalı"}
          </button>
        </div>
      </section>

      <section className="space-y-4 rounded-xl border bg-card p-5 shadow-sm">
        <div>
          <h2 className="text-base font-semibold">Oturum Bilgisi</h2>
          <p className="text-xs text-muted-foreground">
            Aktif kullanıcı: {email || "Misafir / Demo Oturum"}
          </p>
        </div>
        <div className="flex flex-wrap gap-3">
          <button
            type="button"
            onClick={handleRefreshToken}
            className="rounded-lg border bg-background px-4 py-2 text-xs font-medium hover:bg-muted"
          >
            Token Yenile
          </button>
          <button
            type="button"
            onClick={handleLogout}
            className="rounded-lg border border-destructive/50 bg-destructive/10 px-4 py-2 text-xs font-medium text-destructive hover:bg-destructive/20"
          >
            Çıkış Yap
          </button>
        </div>
      </section>
    </main>
  );
}
