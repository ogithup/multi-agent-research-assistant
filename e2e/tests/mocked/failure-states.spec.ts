/** Hata ve iptal durumları: kullanıcı yarım kalan bir işte ne görüyor? */
import { IDS, QUESTION } from "../../fixtures/mock-api";
import { startResearch } from "../../fixtures/flows";
import { expect, test } from "../../fixtures/test";

test.describe("iş kuyruğa eklenemezse", () => {
  test.use({ scenario: { createStatus: 500 } });

  test("ana sayfada hata gösterilir, sayfa değişmez", async ({ page }) => {
    await page.goto("/");
    await page.getByLabel("Araştırma Sorusu").fill(QUESTION);
    await page.getByRole("button", { name: /Araştırmayı Başlat/ }).click();
    await expect(page.getByText(/Hata: API error \(500\)/)).toBeVisible();
    await expect(page).toHaveURL(/\/$/);
  });
});

test.describe("iş sürerken iptal (FR-16)", () => {
  test.use({ scenario: { outcome: "hang" } });

  test("iptal isteği gider, durum iptal edildi olur", async ({ page, mockApi }) => {
    await startResearch(page, QUESTION, "Hızlı");
    // Planner bitti, iş sürüyor.
    await expect(page.getByText("EdgeFace ve GhostFaceNet'in doğrulukları nedir?")).toBeVisible();

    await page.getByRole("button", { name: "İptal Et" }).click();
    await expect(page.getByRole("button", { name: "İptal Edildi" })).toBeDisabled();
    await expect(page.getByText("iptal edildi", { exact: true })).toBeVisible();
    expect(mockApi.calls(`POST /api/v1/research/${IDS.job}/cancel`)).toHaveLength(1);
    expect(mockApi.calls("POST /api/v1/research")[0].body).toMatchObject({ depth: "quick" });
  });
});

test.describe("iş hata verirse", () => {
  test.use({ scenario: { outcome: "failed" } });

  test("rapor bağlantısı çıkmaz, iş tamamlandı görünmez", async ({ page }) => {
    await startResearch(page, QUESTION);
    await expect(page.getByText("bağlantı kapandı", { exact: true })).toBeVisible();
    await expect(page.getByText("tamamlandı", { exact: true })).toHaveCount(0);
    await expect(page.getByRole("button", { name: "Raporu Görüntüle" })).toHaveCount(0);
  });
});

test.describe("takip sorusu yanıtlanamazsa", () => {
  test.use({ scenario: { askStatus: 500 } });

  test("kullanıcıya uyarı gösterilir", async ({ page }) => {
    await page.goto(`/reports/${IDS.report}`);
    await page.getByLabel("Takip sorusu").fill("Hangisi daha hızlı?");
    await page.getByRole("button", { name: "Soruyu Gönder" }).click();
    // Next.js'in rota duyurucusu da role=alert taşır; metinle seçiyoruz.
    await expect(
      page.getByRole("alert").filter({ hasText: "Takip sorusu şu an yanıtlanamadı" }),
    ).toBeVisible();
  });
});
