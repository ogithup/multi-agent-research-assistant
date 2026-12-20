import type { Metadata } from "next";
import Link from "next/link";
import { Inter } from "next/font/google";
import { Providers } from "@/components/providers";
import { ThemeToggle } from "@/components/theme-toggle";
import { LanguageToggle } from "@/components/common/LanguageToggle";
import { BrandMark } from "@/components/brand-mark";
import "./globals.css";

const inter = Inter({ subsets: ["latin"] });

export const metadata: Metadata = {
  title: "Multi-Agent Research Assistant",
  description: "Kaynak doğrulamalı çok ajanlı araştırma asistanı",
};

export default function RootLayout({
  children,
}: Readonly<{
  children: React.ReactNode;
}>) {
  return (
    <html lang="tr" suppressHydrationWarning>
      <body
        className={`${inter.className} min-h-screen bg-background text-foreground antialiased`}
      >
        <Providers>
          <header className="sticky top-0 z-30 border-b bg-background/75 backdrop-blur-md">
            <div className="mx-auto flex max-w-6xl items-center justify-between px-4 py-3">
              <Link href="/" className="flex items-center gap-2.5">
                <BrandMark />
                <span className="leading-tight">
                  <span className="block text-sm font-semibold tracking-tight">
                    MARA
                  </span>
                  <span className="block text-[11px] text-muted-foreground">
                    Multi-Agent Research Assistant
                  </span>
                </span>
              </Link>
              <nav className="flex items-center gap-1.5">
                <Link
                  href="/"
                  className="rounded-lg px-3 py-1.5 text-sm text-muted-foreground transition hover:bg-muted hover:text-foreground"
                >
                  Yeni Araştırma
                </Link>
                <Link
                  href="/history"
                  className="rounded-lg px-3 py-1.5 text-sm text-muted-foreground transition hover:bg-muted hover:text-foreground"
                >
                  Geçmiş
                </Link>
                <LanguageToggle className="mr-1" />
                <ThemeToggle />
              </nav>
            </div>
          </header>
          <main className="mx-auto max-w-6xl px-4 py-10">{children}</main>
        </Providers>
      </body>
    </html>
  );
}
