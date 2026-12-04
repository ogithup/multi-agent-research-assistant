export async function startMockWorker(): Promise<void> {
  if (typeof window === "undefined") {
    return;
  }

  try {
    const mswModuleName = "msw/browser";
    const { setupWorker } = (await import(/* webpackIgnore: true */ mswModuleName)) as {
      setupWorker: (...handlers: unknown[]) => {
        start: (options?: { onUnhandledRequest?: "bypass" | "warn" | "error" }) => Promise<unknown>;
      };
    };
    const { handlers } = await import("./handlers");
    const worker = setupWorker(...(Array.isArray(handlers) ? handlers : []));
    await worker.start({ onUnhandledRequest: "bypass" });
  } catch {
    // Tarayicida MSW yuklu degilse sessizce devam et
  }
}

export const startMocks = startMockWorker;
