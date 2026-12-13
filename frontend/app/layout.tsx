import type { Metadata } from "next";
import Link from "next/link";
import { Inter } from "next/font/google";
import { Providers } from "@/components/providers";
import { ThemeToggle } from "@/components/theme-toggle";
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
          <header className="border-b">
            <div className="mx-auto flex max-w-4xl items-center justify-between px-4 py-3">
              <Link href="/" className="font-semibold tracking-tight">
                Multi-Agent Research Assistant
              </Link>
              <div className="flex items-center gap-4">
                <Link
                  href="/history"
                  className="text-sm text-muted-foreground hover:text-foreground"
                >
                  Geçmiş
                </Link>
                <ThemeToggle />
              </div>
            </div>
          </header>
          <main className="mx-auto max-w-4xl px-4 py-8">{children}</main>
        </Providers>
      </body>
    </html>
  );
}
