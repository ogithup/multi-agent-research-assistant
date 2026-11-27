"use client";

import { useEffect, useState } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { ThemeProvider } from "next-themes";

export function Providers({ children }: { children: React.ReactNode }) {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            staleTime: 30_000,
            refetchOnWindowFocus: false,
          },
        },
      })
  );

  useEffect(() => {
    if (typeof window === "undefined") {
      return;
    }

    const shouldMock =
      process.env.NEXT_PUBLIC_ENABLE_MSW !== "false" &&
      process.env.NODE_ENV === "development";

    if (!shouldMock) {
      return;
    }

    async function initMsw() {
      try {
        const { setupWorker } = await import("msw/browser");
        const { handlers } = await import("../mocks/handlers");
        const worker = setupWorker(...handlers);
        await worker.start();
      } catch {
        // Fallback when worker cannot start
      }
    }

    void initMsw();
  }, []);

  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    </ThemeProvider>
  );
}
