/** Giriş / kayıt / çıkış (FR-18). Backend auth'u S4-MU-1'de geliyor; burada sözleşmeye göre sahte API. */
import { TOKENS } from "../../fixtures/mock-api";
import { USER, login, storedToken } from "../../fixtures/flows";
import { expect, test } from "../../fixtures/test";

test("giriş yapan kullanıcı ayarlara geçer, oturum açılır ve çıkışta kapanır", async ({ page, mockApi }) => {
  await login(page);

  await expect(page).toHaveURL(/\/settings$/);
  await expect(page.getByRole("heading", { name: "Ayarlar" })).toBeVisible();
  await expect(page.getByText(`Aktif kullanıcı: ${USER.email}`)).toBeVisible();
  expect(await storedToken(page)).toBe(TOKENS.access);

  const [call] = mockApi.calls("POST /api/v1/auth/login");
  expect(call.body).toEqual({ email: USER.email, password: USER.password });

  await page.getByRole("button", { name: "Token Yenile" }).click();
  await expect(page.getByText("Oturum token'ı başarıyla yenilendi.")).toBeVisible();
  expect(mockApi.calls("POST /api/v1/auth/refresh")[0].body).toEqual({ refresh_token: TOKENS.refresh });

  await page.getByRole("button", { name: "Çıkış Yap" }).click();
  await expect(page).toHaveURL(/\/login$/);
  expect(await storedToken(page)).toBeNull();
});

test.describe("yanlış şifre", () => {
  test.use({ scenario: { authStatus: 401 } });

  test("hata gösterilir ve oturum açılmaz", async ({ page }) => {
    await login(page, USER.email, "yanlis");
    await expect(page.getByText("Giriş başarısız (401)")).toBeVisible();
    await expect(page).toHaveURL(/\/login$/);
    expect(await storedToken(page)).toBeNull();
  });
});

test("kayıt olan kullanıcı oturum açmış olarak ayarlara geçer", async ({ page, mockApi }) => {
  await page.goto("/register");
  await page.getByPlaceholder("Ad Soyad").fill("E2E Kullanıcı");
  await page.getByPlaceholder("ornek@alanadi.com").fill("yeni@mara.test");
  await page.getByPlaceholder("En az 12 karakter").fill(USER.password);
  await page.getByRole("button", { name: "Hesap Oluştur" }).click();

  await expect(page).toHaveURL(/\/settings$/);
  expect(await storedToken(page)).toBe(TOKENS.access);
  expect(mockApi.calls("POST /api/v1/auth/register")[0].body).toMatchObject({
    email: "yeni@mara.test",
    password: USER.password,
  });
});
