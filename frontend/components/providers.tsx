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
  const [mswReady, setMswReady] = useState(() => {
    const shouldMock =
      process.env.NEXT_PUBLIC_ENABLE_MSW !== "false" &&
      process.env.NODE_ENV === "development";
    return !shouldMock;
  });

  useEffect(() => {
    const shouldMock =
      process.env.NEXT_PUBLIC_ENABLE_MSW !== "false" &&
      process.env.NODE_ENV === "development";

    if (!shouldMock) {
      return;
    }

    let cancelled = false;
    import("../mocks/browser")
      .then(({ worker }) => worker.start())
      .then(() => {
        if (!cancelled) setMswReady(true);
      })
      .catch(() => {
        if (!cancelled) setMswReady(true);
      });

    return () => {
      cancelled = true;
    };
  }, []);

  return (
    <ThemeProvider attribute="class" defaultTheme="system" enableSystem disableTransitionOnChange>
      <QueryClientProvider client={queryClient}>
        {mswReady ? children : null}
      </QueryClientProvider>
    </ThemeProvider>
  );
}
