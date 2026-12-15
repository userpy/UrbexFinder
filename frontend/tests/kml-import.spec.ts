import { expect, test, type Page } from "@playwright/test";

async function setup(page: Page, role: string) {
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) => route.fulfill({ body: "" }));
  await page.route("**/api/**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/auth/me") return route.fulfill({ json: {
      user: { id: 1, name: "Исследователь", role }, csrf: "test-csrf",
    } });
    if (url.pathname === "/api/categories") return route.fulfill({ json: {
      items: [{ id: url.searchParams.get("page") === "2" ? 2 : 1,
        name: url.searchParams.get("page") === "2" ? "Архитектура" : "Промышленность", icon: "industry" }],
      total: 2,
    } });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
  await page.goto("/admin");
}

for (const role of ["admin", "moderator"]) {
  test(`${role} can import KML into a category from a later page`, async ({ page }) => {
    await setup(page, role);
    await page.getByRole("button", { name: "Импорт KML", exact: true }).click();
    const submit = page.getByRole("button", { name: "Загрузить и опубликовать" });
    await expect(submit).toBeDisabled();
    await page.getByRole("button", { name: /Категория для загружаемых мест/ }).click();
    await page.getByRole("option", { name: "Архитектура" }).click();
    await page.getByLabel("Файл KML").setInputFiles({
      name: "places.kml", mimeType: "application/vnd.google-earth.kml+xml",
      buffer: Buffer.from('<kml><Placemark><name>Башня</name><Point><coordinates>37,55</coordinates></Point></Placemark></kml>'),
    });
    await page.route("**/api/admin/places/import-kml", async (route) => {
      const request = route.request();
      expect(request.method()).toBe("POST");
      expect(request.headers()["x-csrf-token"]).toBe("test-csrf");
      expect(request.headers()["content-type"]).toContain("multipart/form-data; boundary=");
      expect(request.postData()).toContain('name="category_id"\r\n\r\n2');
      expect(request.postData()).toContain('filename="places.kml"');
      await route.fulfill({ json: { imported: 1, total: 2, duplicates: 1, invalid: 0, unsupported: 0 } });
    });
    await submit.click();
    await expect(page.getByRole("status")).toContainText("Добавлено мест: 1 из 2 меток");
    await expect(submit).toBeDisabled();
  });
}

test("ordinary users cannot access the import form", async ({ page }) => {
  await setup(page, "user");
  await expect(page.getByRole("heading", { name: "Доступ ограничен" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Импорт KML", exact: true })).toHaveCount(0);
});

test("failed upload keeps file and category available for retry", async ({ page }) => {
  await setup(page, "moderator");
  await page.getByRole("button", { name: "Импорт KML", exact: true }).click();
  await page.getByRole("button", { name: /Категория для загружаемых мест/ }).click();
  await page.getByRole("option", { name: "Архитектура" }).click();
  await page.getByLabel("Файл KML").setInputFiles({ name: "broken.kml", mimeType: "text/xml", buffer: Buffer.from("<kml>") });
  await page.route("**/api/admin/places/import-kml", (route) => route.fulfill({
    status: 400, json: { detail: "Не удалось прочитать KML: некорректный XML" },
  }));
  const submit = page.getByRole("button", { name: "Загрузить и опубликовать" });
  await submit.click();
  await expect(page.getByRole("alert")).toHaveText("Не удалось прочитать KML: некорректный XML");
  await expect(submit).toBeEnabled();
  await expect(page.getByRole("button", { name: "Все места", exact: true })).toBeEnabled();
});
