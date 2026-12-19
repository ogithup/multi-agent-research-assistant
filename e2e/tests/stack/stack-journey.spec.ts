/**
 * Gerçek yığına karşı yolculuk: `make up` (USE_FAKE_RUNNER=true) → E2E_MODE=stack.
 * Gerçek API + arq worker + Postgres + Redis + SSE; LLM yerine deterministik sahte koşucu.
 *
 * Auth (S4-MU-1) ve export (S4-MU-2) uçları 501 dönerken o adımlar "fixme" olarak geçilir,
 * uçlar geldiği gün kendiliğinden koşar.
 */
import { expect, test } from "@playwright/test";
import { STACK_API_URL } from "../../fixtures/env";
import { USER, login, startResearch } from "../../fixtures/flows";

const QUESTION = "E2E: hafif yüz tanıma modellerini LFW ve IJB-C üzerinde karşılaştır.";

test.beforeAll(async ({ request }) => {
  const res = await request.get(`${STACK_API_URL}/api/v1/health`).catch(() => null);
  test.skip(!res || !res.ok(), `API ayakta değil (${STACK_API_URL}). Önce: make up`);
});

test("giriş → araştırma → canlı izleme → rapor → export (gerçek API)", async ({ page, request }) => {
  await test.step("giriş (S4-MU-1 hazırsa)", async () => {
    const probe = await request.post(`${STACK_API_URL}/api/v1/auth/login`, {
      data: { email: USER.email, password: USER.password },
    });
    if (probe.status() === 501) {
      test.info().annotations.push({ type: "fixme", description: "auth ucu 501 (S4-MU-1)" });
      return;
    }
    // Kullanıcı yoksa önce kayıt; varsa 409 normal.
    await request.post(`${STACK_API_URL}/api/v1/auth/register`, {
      data: { email: USER.email, password: USER.password },
    });
    await login(page);
    await expect(page).toHaveURL(/\/settings$/);
  });

  let reportUrl = "";
  await test.step("araştırma + canlı izleme", async () => {
    await startResearch(page, QUESTION, "Hızlı");
    await expect(page.getByText("tamamlandı", { exact: true })).toBeVisible({ timeout: 120_000 });
    await expect(page.getByRole("heading", { name: "Bulunan Kaynaklar" })).toBeVisible();
    await page.getByRole("button", { name: "Raporu Görüntüle" }).click();
    await expect(page).toHaveURL(/\/reports\/[0-9a-f-]{36}$/);
    reportUrl = page.url();
  });

  await test.step("rapor", async () => {
    await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
    await expect(page.getByRole("button", { name: /^\[\d+\]$/ }).first()).toBeVisible();
    await expect(page.getByRole("heading", { name: "Nasıl üretildi?" })).toBeVisible();
  });

  await test.step("export (S4-MU-2 hazırsa)", async () => {
    const reportId = reportUrl.split("/").pop()!;
    const probe = await request.get(`${STACK_API_URL}/api/v1/reports/${reportId}/export?format=md`);
    const button = page.getByRole("button", { name: "Markdown İndir" });
    if (probe.status() === 501 || (await button.count()) === 0) {
      test.info().annotations.push({ type: "fixme", description: "export ucu/butonu yok (S4-MU-2, S4-EZ-2)" });
      return;
    }
    const [download] = await Promise.all([page.waitForEvent("download"), button.click()]);
    expect(download.suggestedFilename()).toMatch(/\.md$/);
  });
});
