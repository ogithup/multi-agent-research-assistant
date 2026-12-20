/**
 * Ana kullanıcı yolculuğu (Doküman 1 §12, E2E satırı):
 * giriş → araştırma → canlı izleme → rapor → takip sorusu → export.
 */
import { IDS, QUESTION, REPORT_MARKDOWN, SOURCES, TOKENS } from "../../fixtures/mock-api";
import { login, startResearch } from "../../fixtures/flows";
import { expect, test } from "../../fixtures/test";

test("giriş → araştırma → canlı izleme → rapor → takip sorusu", async ({ page, mockApi }) => {
  await test.step("giriş", async () => {
    await login(page);
    await expect(page).toHaveURL(/\/settings$/);
  });

  await test.step("araştırmayı başlat", async () => {
    await startResearch(page, QUESTION, "Standart");
    await expect(page).toHaveURL(new RegExp(`/research/${IDS.job}$`));
    const [create] = mockApi.calls("POST /api/v1/research");
    expect(create.body).toEqual({ question: QUESTION, depth: "standard", lang: "tr" });
  });

  await test.step("canlı izleme: plan, ajanlar, kaynaklar, akan rapor, maliyet", async () => {
    await expect(page.getByText("tamamlandı", { exact: true })).toBeVisible();

    // Planner'ın alt soruları plan kartında.
    await expect(page.getByText("EdgeFace ve GhostFaceNet'in doğrulukları nedir?")).toBeVisible();

    // source_found olayları kaynak listesinde (tekilleştirilmiş).
    const sourcesPanel = page.locator("section").filter({
      has: page.getByRole("heading", { name: "Bulunan Kaynaklar" }),
    });
    await expect(sourcesPanel.getByText(`${SOURCES.length} kaynak`)).toBeVisible();
    for (const src of SOURCES) {
      await expect(sourcesPanel.getByText(src.title)).toBeVisible();
    }

    // report_delta parçaları birleşip taslakta akar.
    await expect(page.getByText(`${REPORT_MARKDOWN.length} karakter`)).toBeVisible();
    await expect(page.locator("pre")).toContainText("EdgeFace yaklaşık 1,8 milyon parametreyle");

    // Maliyet sayacı: ajan maliyetlerinin toplamı (0,004 + 0,006 + 0,012).
    await expect(page.getByText("$0.022 / $1.00")).toBeVisible();

    // İş bitince iptal edilemez.
    await expect(page.getByRole("button", { name: "İptal Et" })).toBeDisabled();

    // SSE isteği gerçekten bu işe açıldı.
    expect(mockApi.calls(`GET /api/v1/research/${IDS.job}/events`).length).toBeGreaterThan(0);
  });

  await test.step("rapora geç", async () => {
    // Base UI Button, Link'i role=button ile sarar.
    await page.getByRole("button", { name: "Raporu Görüntüle" }).click();
    await expect(page).toHaveURL(new RegExp(`/reports/${IDS.report}$`));
    await expect(
      page.getByRole("heading", { level: 1, name: "EdgeFace ve GhostFaceNet karşılaştırması" }),
    ).toBeVisible();
    await expect(page.getByRole("heading", { name: "Sınırlılıklar" })).toBeVisible();
    await expect(page.getByRole("cell", { name: /1,77 M/ })).toBeVisible();
  });

  await test.step("atıfa tıklayınca kaynak paneli açılır (FR-12)", async () => {
    await page.getByRole("button", { name: "[2]" }).first().click();
    const aside = page.locator("aside");
    await expect(aside.getByText(SOURCES[1].title)).toBeVisible();
    await expect(aside.getByRole("link", { name: SOURCES[1].url })).toHaveAttribute("href", SOURCES[1].url);
  });

  await test.step("nasıl üretildi paneli (FR-20)", async () => {
    await expect(page.getByRole("heading", { name: "Nasıl üretildi?" })).toBeVisible();
    await expect(page.getByText("1. planner")).toBeVisible();
    await expect(page.getByText("3. writer")).toBeVisible();
  });

  await test.step("takip sorusu (FR-14)", async () => {
    await page.getByLabel("Takip sorusu").fill("Hangisi daha hızlı?");
    await page.getByRole("button", { name: "Soruyu Gönder" }).click();
    await expect(page.getByText("Soru: Hangisi daha hızlı?")).toBeVisible();
    await expect(page.getByText(/daha düşük gecikme sunar/)).toBeVisible();
    expect(mockApi.calls(`POST /api/v1/reports/${IDS.report}/ask`)[0].body).toEqual({
      question: "Hangisi daha hızlı?",
    });
  });

  await test.step("geçmişte görünür (FR-17)", async () => {
    await page.goto("/history");
    await expect(page.getByText("1 kayıt")).toBeVisible();
    await expect(page.getByText("EdgeFace daha küçük, GhostFaceNet benzer doğrulukta.")).toBeVisible();
    await page.getByRole("button", { name: "Raporu Aç" }).click();
    await expect(page).toHaveURL(new RegExp(`/reports/${IDS.report}$`));
  });

  // Giriş yapılmış oturumun token'ı export isteğinde kullanılır (export.spec.ts).
  expect(await page.evaluate(() => localStorage.getItem("mara_access_token"))).toBe(TOKENS.access);
});
