import { test, expect } from "@playwright/test";

const tower = {
  id: 501,
  name: "Водонапорная башня",
  region: "Тула",
  description: "Историческая башня",
  latitude: 54.2,
  longitude: 37.6,
  category_id: 1,
  status: "published",
  condition: "standing",
  access: "По согласованию",
};

test.beforeEach(async ({ page }) => {
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ body: "" }),
  );
  await page.route("**/e2e-map-style.json", (route) =>
    route.fulfill({
      json: { version: 8, sources: {}, layers: [] },
    }),
  );
  await page.route("**/api/**", (route) => {
    const url = new URL(route.request().url());
    if (url.pathname === "/api/auth/me")
      return route.fulfill({ json: { user: null, csrf: null } });
    if (url.pathname === "/api/map")
      return route.fulfill({
        json: { type: "FeatureCollection", features: [], total: 0 },
      });
    if (url.pathname === "/api/places/501")
      return route.fulfill({ json: tower });
    if (url.pathname === "/api/search/suggestions")
      return route.fulfill({
        json: { items: url.searchParams.get("q") === "водонап" ? [tower] : [] },
      });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
});

test("prefix suggestions open a place even with no full-text results and clear cleanly", async ({
  page,
}) => {
  await page.goto("/");
  const search = page.getByLabel("Поиск мест", { exact: true });
  await search.fill("водонап");
  const suggestion = page
    .locator("#search-suggestions button")
    .filter({ hasText: tower.name });
  await expect(suggestion).toBeVisible();
  await expect(page.locator(".place-row")).toHaveCount(0);
  await suggestion.focus();
  await page.keyboard.press("Enter");
  await expect(page.locator(".detail h2")).toHaveText(tower.name);
  await page.getByRole("button", { name: "Закрыть карточку" }).click();
  await search.fill("несуществующий");
  await expect(page.locator("#search-suggestions")).toHaveText(
    "Ничего не найдено",
  );
  await page.getByRole("button", { name: "Очистить поиск" }).click();
  await expect(search).toHaveValue("");
  await expect(page.locator("#search-suggestions")).toHaveCount(0);
});

test("suggestion failure preserves description matches and does not block catalog search", async ({
  page,
}) => {
  await page.route("**/api/search/suggestions?**", (route) =>
    route.fulfill({
      status: 503,
      json: { detail: "Поиск временно недоступен" },
    }),
  );
  await page.route("**/api/places?**", (route) =>
    route.fulfill({
      json: {
        items: [{ ...tower, description: "Здесь служил Кувин" }],
        total: 1,
      },
    }),
  );
  await page.goto("/");
  await page.getByLabel("Поиск мест", { exact: true }).fill("Кувин");
  await expect(page.locator(".place-row")).toHaveCount(1);
  const suggestion = page
    .locator("#search-suggestions button")
    .filter({ hasText: tower.name });
  await expect(suggestion).toBeVisible();
  await expect(suggestion.locator("mark")).toHaveText("Кувин");
});

test("a slow previous suggestion response cannot replace the current query", async ({
  page,
}) => {
  let release: () => void = () => {};
  const pending = new Promise<void>((resolve) => {
    release = resolve;
  });
  await page.route(
    (url) =>
      url.pathname === "/api/search/suggestions" &&
      url.searchParams.get("q") === "водонап",
    async (route) => {
      await pending;
      await route.fulfill({ json: { items: [tower] } }).catch(() => {});
    },
  );
  await page.goto("/");
  const search = page.getByLabel("Поиск мест", { exact: true });
  const request = page.waitForRequest((request) => {
    const url = new URL(request.url());
    return (
      url.pathname === "/api/search/suggestions" &&
      url.searchParams.get("q") === "водонап"
    );
  });
  await search.fill("водонап");
  await request;
  await search.fill("несуществующий");
  await expect(page.locator("#search-suggestions")).toHaveText(
    "Ничего не найдено",
  );
  release();
  await expect(page.locator("#search-suggestions button")).toHaveCount(0);
});
