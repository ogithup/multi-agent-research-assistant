/** Testlerde tekrar eden kullanıcı adımları. Seçiciler ekrandaki metin ve rollerle (a11y) yazıldı. */
import { expect, type Page } from "@playwright/test";

export const USER = { email: "e2e@mara.test", password: "e2e-sifre-123" } as const;

export async function login(page: Page, email: string = USER.email, password: string = USER.password) {
  await page.goto("/login");
  await page.getByLabel("E-posta").fill(email);
  await page.getByLabel("Şifre").fill(password);
  await page.getByRole("button", { name: "Giriş Yap" }).click();
}

export async function storedToken(page: Page): Promise<string | null> {
  return page.evaluate(() => window.localStorage.getItem("mara_access_token"));
}

/** Ana sayfadan bir araştırma başlatır ve canlı izleme sayfasına geçişi bekler. */
export async function startResearch(page: Page, question: string, depthLabel = "Standart") {
  await page.goto("/");
  await page.getByLabel("Araştırma Sorusu").fill(question);
  await page.getByRole("radio", { name: new RegExp(depthLabel) }).click();
  await page.getByRole("button", { name: /Araştırmayı Başlat/ }).click();
  await expect(page).toHaveURL(/\/research\/[^/]+$/);
  await expect(page.getByRole("heading", { name: "Canlı Araştırma" })).toBeVisible();
}
