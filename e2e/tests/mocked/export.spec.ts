/**
 * Export (FR-13): rapor sayfasından Markdown ve PDF indirme.
 *
 * ExportButtons bileşeni main'de (S4-EZ-2) ama rapor sayfasına henüz bağlı değil ve backend
 * export ucu S4-MU-2 ile geliyor. Butonlar sayfada yoksa testler "fixme" olarak işaretlenir
 * (kırmızı değil, raporda görünür); bağlandıkları gün kendiliğinden koşmaya başlar.
 */
import { readFile } from "node:fs/promises";
import type { Page } from "@playwright/test";
import { IDS, TOKENS } from "../../fixtures/mock-api";
import { login } from "../../fixtures/flows";
import { expect, test } from "../../fixtures/test";

async function openReportWithExport(page: Page) {
  await login(page);
  await expect(page).toHaveURL(/\/settings$/);
  await page.goto(`/reports/${IDS.report}`);
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  const md = page.getByRole("button", { name: "Markdown İndir" });
  const pdf = page.getByRole("button", { name: "PDF Dışa Aktar" });
  test.fixme(
    (await md.count()) === 0,
    "Export butonları rapor sayfasına bağlı değil (S4-EZ-2) / export ucu yok (S4-MU-2)",
  );
  return { md, pdf };
}

test("Markdown ve PDF, oturum token'ıyla indirilir", async ({ page, mockApi }) => {
  const { md, pdf } = await openReportWithExport(page);

  const [mdDownload] = await Promise.all([page.waitForEvent("download"), md.click()]);
  expect(mdDownload.suggestedFilename()).toMatch(/\.md$/);
  const mdText = await readFile((await mdDownload.path())!, "utf-8");
  expect(mdText).toContain("## Sınırlılıklar");

  const [pdfDownload] = await Promise.all([page.waitForEvent("download"), pdf.click()]);
  expect(pdfDownload.suggestedFilename()).toMatch(/\.pdf$/);
  const pdfBytes = await readFile((await pdfDownload.path())!);
  expect(pdfBytes.subarray(0, 5).toString()).toBe("%PDF-");

  const calls = mockApi.calls(`GET /api/v1/reports/${IDS.report}/export`);
  expect(calls.map((c) => c.query.format)).toEqual(["md", "pdf"]);
  for (const c of calls) expect(c.authorization).toBe(`Bearer ${TOKENS.access}`);
});

test.describe("export ucu yanıt vermezse", () => {
  test.use({ scenario: { exportStatus: 503 } });

  test("Markdown yerel kopyadan indirilir, kullanıcıya söylenir", async ({ page }) => {
    const { md } = await openReportWithExport(page);
    const [download] = await Promise.all([page.waitForEvent("download"), md.click()]);
    expect(download.suggestedFilename()).toMatch(/\.md$/);
    await expect(page.getByRole("status")).toContainText("Markdown yerel olarak indirildi");
  });
});
