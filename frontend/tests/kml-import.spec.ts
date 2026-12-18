import { expect, test, type Page } from "@playwright/test";

async function selectFormat(page: Page, format: string) {
  await page.getByRole("button", { name: /Формат файла/ }).click();
  await page.getByRole("option", { name: new RegExp(`^${format.toUpperCase()} —`) }).click();
}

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
    await page.getByRole("button", { name: "Импорт мест", exact: true }).click();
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
    await expect(page.getByRole("status")).toContainText("Добавлено мест: 1 из 2.");
    await expect(submit).toBeDisabled();
  });
}

test("ordinary users cannot access the import form", async ({ page }) => {
  await setup(page, "user");
  await expect(page.getByRole("heading", { name: "Доступ ограничен" })).toBeVisible();
  await expect(page.getByRole("button", { name: "Импорт мест", exact: true })).toHaveCount(0);
});

test("failed upload keeps file and category available for retry", async ({ page }) => {
  await setup(page, "moderator");
  await page.getByRole("button", { name: "Импорт мест", exact: true }).click();
  await page.getByRole("button", { name: /Категория для загружаемых мест/ }).click();
  await page.getByRole("option", { name: "Архитектура" }).click();
  await page.getByLabel("Файл KML").setInputFiles({ name: "broken.kml", mimeType: "text/xml", buffer: Buffer.from("<kml>") });
  await page.route("**/api/admin/places/import-kml", (route) => route.fulfill({
    status: 400, json: { detail: "Не удалось прочитать KML: некорректный XML" },
  }));
  const submit = page.getByRole("button", { name: "Загрузить и опубликовать" });
  await submit.click();
  await expect(page.locator("form").getByRole("alert")).toHaveText("Не удалось прочитать KML: некорректный XML");
  await expect(submit).toBeEnabled();
  await expect(page.getByRole("button", { name: "Все места", exact: true })).toBeEnabled();
});

for (const format of ["csv", "kmz"]) {
  test(`${format} imports embedded categories without choosing one manually`, async ({ page }) => {
    await setup(page, "moderator");
    await page.getByRole("button", { name: "Импорт мест", exact: true }).click();
    await selectFormat(page, format);
    await expect(page.getByRole("button", { name: /Категория для загружаемых мест/ })).toHaveCount(0);
    const fileInput = page.getByLabel(`Файл ${format.toUpperCase()}`, { exact: true });
    await expect(fileInput).toHaveAttribute("accept", new RegExp(`\\.${format}`));
    const chooserPromise = page.waitForEvent("filechooser");
    await page.getByRole("button", { name: "Выбрать файл", exact: true }).click();
    const chooser = await chooserPromise;
    await chooser.setFiles({ name: `places.${format}`, mimeType: "application/octet-stream", buffer: Buffer.from("fixture") });
    await expect(page.getByText(`places.${format}`, { exact: true })).toBeVisible();
    let releaseUpload!: () => void;
    const pending = new Promise<void>((resolve) => { releaseUpload = resolve; });
    await page.route("**/api/categories*", (route) => route.fulfill({ json: {
      items: [{ id: 3, name: "Категория из файла", icon: "industry" }], total: 1,
    } }));
    await page.route(`**/api/admin/places/import-${format}`, async (route) => {
      expect(route.request().postData()).not.toContain('name="category_id"');
      expect(route.request().postData()).toContain(`filename="places.${format}"`);
      await pending;
      await route.fulfill({ json: { imported: 2, total: 3, duplicates: 1, invalid: 0, unsupported: 0, categories: 2 } });
    });
    await page.getByRole("button", { name: "Загрузить и опубликовать" }).click();
    try {
      await expect(page.getByLabel("Формат файла")).toBeDisabled();
      await expect(page.getByRole("button", { name: "Выбрать файл" })).toBeDisabled();
      await expect(page.getByRole("button", { name: "Все места", exact: true })).toBeDisabled();
    } finally {
      releaseUpload();
    }
    await expect(page.getByRole("status")).toContainText("Добавлено мест: 2 из 3.");
    await expect(page.getByRole("status")).toContainText("Категорий в файле: 2.");
    await expect(page.getByText("Файл не выбран", { exact: true })).toBeVisible();
    await expect(page.getByRole("button", { name: "Загрузить и опубликовать" })).toBeDisabled();
    await selectFormat(page, "kml");
    await page.getByRole("button", { name: /Категория для загружаемых мест/ }).click();
    await expect(page.getByRole("option", { name: "Категория из файла" })).toBeVisible();
  });
}

test("switching formats clears the file and restores KML category selection", async ({ page }) => {
  await setup(page, "admin");
  await page.getByRole("button", { name: "Импорт мест", exact: true }).click();
  await selectFormat(page, "csv");
  await page.getByLabel("Файл CSV", { exact: true }).setInputFiles({
    name: "places.csv", mimeType: "text/csv", buffer: Buffer.from("name,lat,lon\nБашня,55,37"),
  });
  await expect(page.getByRole("button", { name: "Загрузить и опубликовать" })).toBeEnabled();
  await selectFormat(page, "kml");
  await expect(page.getByRole("button", { name: /Категория для загружаемых мест/ })).toBeVisible();
  await expect(page.getByText("Файл не выбран", { exact: true })).toBeVisible();
  await expect(page.getByRole("button", { name: "Загрузить и опубликовать" })).toBeDisabled();
});
