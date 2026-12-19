/** Testler ve playwright.config.ts'in paylaştığı ayarlar. */
export const MODE: "mocked" | "stack" = process.env.E2E_MODE === "stack" ? "stack" : "mocked";

/** mocked modda frontend bu adrese istek atar; hiçbir süreç dinlemez, Playwright yakalar. */
export const MOCK_API_ORIGIN = (process.env.E2E_MOCK_API_ORIGIN ?? "http://127.0.0.1:8999").replace(
  /\/$/,
  "",
);

/** stack modda gerçek API (sağlık kontrolü ve auth yoklaması için). */
export const STACK_API_URL = (process.env.E2E_API_URL ?? "http://localhost:8000").replace(/\/$/, "");
