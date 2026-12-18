/**
 * MARA E2E (S4-FU-1 · sahibi: Furkan). Ayrıntı: e2e/README.md
 *
 * İki mod:
 *   mocked (varsayılan)  Frontend'in prod build'i ayağa kalkar; API isteklerini Playwright
 *                        yakalar (fixtures/mock-api.ts). Docker, anahtar, ağ yok. CI bunu koşar.
 *   stack                `make up` ile çalışan gerçek API + worker + web (USE_FAKE_RUNNER=true).
 *                        E2E_MODE=stack · adres E2E_BASE_URL (varsayılan http://localhost:3000).
 */
import { defineConfig, devices } from "@playwright/test";
import { MOCK_API_ORIGIN, MODE } from "./fixtures/env";

const CI = Boolean(process.env.CI);
const WEB_PORT = Number(process.env.E2E_WEB_PORT ?? 3100);
const PNPM = process.env.PNPM ?? "pnpm";

const baseURL =
  MODE === "stack"
    ? (process.env.E2E_BASE_URL ?? "http://localhost:3000")
    : `http://127.0.0.1:${WEB_PORT}`;

export default defineConfig({
  testDir: MODE === "stack" ? "./tests/stack" : "./tests/mocked",
  outputDir: "./test-results",
  fullyParallel: true,
  forbidOnly: CI,
  retries: CI ? 1 : 0,
  workers: CI ? 2 : undefined,
  timeout: MODE === "stack" ? 180_000 : 30_000,
  expect: { timeout: MODE === "stack" ? 60_000 : 7_000 },
  reporter: CI
    ? [["github"], ["html", { open: "never", outputFolder: "playwright-report" }]]
    : [["list"], ["html", { open: "never", outputFolder: "playwright-report" }]],
  use: {
    baseURL,
    locale: "tr-TR",
    timezoneId: "Europe/Istanbul",
    trace: "retain-on-failure",
    screenshot: "only-on-failure",
    video: CI ? "retain-on-failure" : "off",
    acceptDownloads: true,
  },
  projects: [
    {
      name: `chromium-${MODE}`,
      // E2E_CHANNEL=msedge|chrome: Playwright'ın Chromium'unu indirmeden kurulu tarayıcıyla koş.
      use: { ...devices["Desktop Chrome"], channel: process.env.E2E_CHANNEL || undefined },
    },
  ],
  webServer:
    MODE === "mocked"
      ? {
          // Varsayılan: prod build + next start (CI). Lokalde hızlı deneme için
          // E2E_WEB_COMMAND="pnpm --dir ../frontend dev --port 3100" verilebilir.
          command:
            process.env.E2E_WEB_COMMAND ??
            `${PNPM} --dir ../frontend build && ${PNPM} --dir ../frontend start --port ${WEB_PORT}`,
          url: baseURL,
          timeout: 300_000,
          reuseExistingServer: !CI,
          stdout: "pipe",
          stderr: "pipe",
          env: {
            NEXT_PUBLIC_API_BASE_URL: MOCK_API_ORIGIN,
            NEXT_PUBLIC_API_URL: MOCK_API_ORIGIN,
            NEXT_PUBLIC_ENABLE_MSW: "false",
            NEXT_TELEMETRY_DISABLED: "1",
          },
        }
      : undefined,
});
