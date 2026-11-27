let starting: Promise<void> | null = null;

/** Start the mock API once; every caller waits for the same worker. */
export function startMocks(): Promise<void> {
  starting ??= (async () => {
    try {
      const { setupWorker } = await import("msw/browser");
      const { handlers } = await import("./handlers");
      await setupWorker(...handlers).start({ onUnhandledFrame: "bypass" });
    } catch (error) {
      console.warn("Mock API could not start", error);
    }
  })();
  return starting;
}
