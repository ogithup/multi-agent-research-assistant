/**
 * Ortak test nesnesi: her test kendi sahte API'siyle (mockApi) başlar.
 * Senaryo değiştirmek için: test.use({ scenario: { outcome: "failed" } })
 */
import { test as base, expect } from "@playwright/test";
import { MockApi, type MockScenario } from "./mock-api";

interface Fixtures {
  scenario: Partial<MockScenario>;
  mockApi: MockApi;
}

export const test = base.extend<Fixtures>({
  scenario: [{}, { option: true }],
  mockApi: async ({ context, scenario }, use, testInfo) => {
    const api = new MockApi(scenario);
    await api.install(context);
    await use(api);
    if (api.unhandled.length > 0) {
      // Sessizce 404 alan istekler raporda görünsün.
      await testInfo.attach("unhandled-api-calls", {
        body: [...new Set(api.unhandled)].join("\n"),
        contentType: "text/plain",
      });
    }
  },
  // mockApi'yi kullanmayan test bile gerçek bir adrese istek atamasın.
  page: async ({ page, mockApi }, use) => {
    void mockApi;
    await use(page);
  },
});

export { expect };
