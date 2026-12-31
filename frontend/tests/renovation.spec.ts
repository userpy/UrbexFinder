import { test, expect, type Page } from "@playwright/test";

// UI scenario only; these simulated states never reach a database.
// Real address and coordinates: https://renradar.ru/dom/31885.
const building = {
  id: 1,
  address: "11-я Парковая улица, дом 53",
  latitude: 55.80835,
  longitude: 37.80434,
  district: "ВАО",
  area: "Северное Измайлово",
  status: "completed",
  demolished: false,
  planned_period: "2020–2024",
  completed_at: null,
  source: "renradar",
  source_url: "https://renradar.ru/dom/31885",
  original_url: "https://fr.mos.ru/districts/severnoe-izmajlovo/",
  coordinates_source_url: "https://renradar.ru/dom/31885",
  evidence: "Сценарий интерфейсного теста",
  source_verified_at: "2026-12-30T00:00:00Z",
  last_checked_at: "2026-12-31T08:00:00Z",
};

async function setup(page: Page, empty = false) {
  const requests: URL[] = [];
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ body: "" }),
  );
  await page.route("**/e2e-map-style.json", (route) =>
    route.fulfill({ json: { version: 8, sources: {}, layers: [] } }),
  );
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname;
    if (path === "/api/auth/me")
      return route.fulfill({ json: { user: null, csrf: null } });
    if (!path.startsWith("/api/renovation/"))
      return route.fulfill({ json: {} });
    requests.push(url);
    const included =
      !empty &&
      (!url.searchParams.has("status") ||
        url.searchParams.getAll("status").includes("completed"));
    if (path.endsWith("/statistics"))
      return route.fulfill({
        json: {
          total: included ? 1 : 0,
          statuses: { planned: 0, in_progress: 0, completed: included ? 1 : 0 },
          districts: empty ? [] : ["ВАО"],
          areas: empty ? [] : [{ district: "ВАО", area: "Северное Измайлово" }],
          oldest_checked_at: empty ? null : building.last_checked_at,
          last_checked_at: empty ? null : building.last_checked_at,
          sources: [],
        },
      });
    if (path.endsWith("/geojson"))
      return route.fulfill({
        json: {
          type: "FeatureCollection",
          total: included ? 1 : 0,
          features: included
            ? [
                {
                  type: "Feature",
                  id: 1,
                  geometry: {
                    type: "Point",
                    coordinates: [building.longitude, building.latitude],
                  },
                  properties: building,
                },
              ]
            : [],
        },
      });
    if (path.endsWith("/history"))
      return route.fulfill({
        json: {
          items: [
            {
              id: 1,
              previous_status: null,
              status: "completed",
              demolished: false,
              previous_demolished: null,
              detected_at: building.last_checked_at,
              source_verified_at: building.source_verified_at,
              source_url: building.source_url,
            },
          ],
          total: 1,
        },
      });
    if (path.endsWith("/buildings/1")) return route.fulfill({ json: building });
    if (path.endsWith("/buildings"))
      return route.fulfill({
        json: { items: included ? [building] : [], total: included ? 1 : 0 },
      });
    return route.fulfill({ status: 404, json: { detail: "Дом не найден" } });
  });
  return { requests, errors };
}

test("renovation map, address search, filters, source dates and history", async ({
  page,
}) => {
  const { requests, errors } = await setup(page);
  await page.goto("/renovation");
  await expect(
    page.getByRole("link", { name: "Выселенки", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Карта выселенок" }),
  ).toBeVisible();
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  await expect(page.locator(".renovation-result")).toHaveCount(1);
  await page.locator(".renovation-result").click();
  const card = page.getByRole("region", { name: "Карточка здания" });
  await expect(
    card.getByRole("heading", { name: building.address }),
  ).toBeVisible();
  await expect(
    card.getByText("31.12.2026", { exact: true }).first(),
  ).toBeVisible();
  await expect(card.getByText("30.12.2026", { exact: true })).toBeVisible();
  await expect(
    card.getByRole("link", { name: "Первоисточник", exact: true }),
  ).toHaveAttribute("href", building.original_url);
  await expect(
    card.getByRole("heading", { name: "История статусов" }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Закрыть карточку" }).press("Escape");
  await expect(card).toHaveCount(0);
  await page.getByLabel("Округ", { exact: true }).selectOption("ВАО");
  await page
    .getByLabel("Район", { exact: true })
    .selectOption("Северное Измайлово");
  await page.getByRole("checkbox", { name: /Полностью расселён/ }).uncheck();
  await expect(page.locator(".renovation-result")).toHaveCount(0);
  await page.getByRole("button", { name: "Сбросить фильтры" }).click();
  await page.getByRole("textbox", { name: "Поиск по адресу" }).fill("Парковая");
  await expect(page.locator(".search-suggestions button")).toHaveCount(1);
  await page.locator(".search-suggestions button").click();
  await expect(
    card.getByRole("heading", { name: building.address }),
  ).toBeVisible();
  expect(
    requests.some(
      (u) => u.pathname.endsWith("/geojson") && u.searchParams.has("bbox"),
    ),
  ).toBeTruthy();
  expect(
    requests.some(
      (u) =>
        u.pathname.endsWith("/buildings") &&
        u.searchParams.get("q") === "Парковая" &&
        !u.searchParams.has("bbox"),
    ),
  ).toBeTruthy();
  expect(
    requests.some((u) => u.searchParams.get("district") === "ВАО"),
  ).toBeTruthy();
  await page.screenshot({ path: "/tmp/urbex-renovation-desktop.png" });
  expect(errors).toEqual([]);
});

test("mobile filters fit the viewport and empty data is explicit", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 760 });
  const { errors } = await setup(page, true);
  await page.goto("/renovation");
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  await page.getByRole("button", { name: "Поиск и фильтры" }).click();
  await expect(
    page.getByRole("heading", { name: "Карта выселенок" }),
  ).toBeVisible();
  await expect(
    page.getByText(/Данные ещё не загружены из источников/),
  ).toBeVisible();
  await page.screenshot({ path: "/tmp/urbex-renovation-mobile.png" });
  await page.getByRole("button", { name: "К карте", exact: true }).click();
  await expect(page.locator(".renovation-sidebar")).toBeHidden();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  expect(errors).toEqual([]);
});

test("failed refresh retains last displayed objects and allows retry", async ({
  page,
}) => {
  await setup(page);
  await page.goto("/renovation");
  await expect(page.locator(".renovation-result")).toHaveCount(1);
  await page.route("**/api/renovation/geojson?**", (route) =>
    route.fulfill({ status: 503, json: { detail: "Источник недоступен" } }),
  );
  await page.getByRole("textbox", { name: "Поиск по адресу" }).fill("Парковая");
  await expect(page.locator(".renovation-notice[role=alert]")).toContainText(
    "Показаны последние загруженные данные",
  );
  await expect(page.locator(".renovation-result")).toHaveCount(1);
  await page.unroute("**/api/renovation/geojson?**");
  await page.getByRole("button", { name: "Повторить", exact: true }).click();
  await expect(page.locator(".renovation-notice[role=alert]")).toHaveCount(0);
});

test("renovation fits Telegram safe areas and viewport", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const { errors } = await setup(page, true);
  await page.addInitScript(() => {
    Object.assign(window, {
      Telegram: {
        WebApp: {
          version: "8.0",
          platform: "android",
          initData: "signed-mini-app-data",
          viewportHeight: 780,
          isFullscreen: false,
          safeAreaInset: { top: 24, bottom: 20, left: 0, right: 0 },
          contentSafeAreaInset: { top: 56, bottom: 0, left: 0, right: 0 },
          ready() {},
          expand() {},
          requestFullscreen() {},
          onEvent() {},
          offEvent() {},
        },
      },
    });
  });
  await page.goto("/renovation#tgWebAppPlatform=android&tgWebAppVersion=8.0");
  await expect(page.locator(".header")).toHaveJSProperty("offsetTop", 80);
  await expect(page.locator(".renovation-map .map-canvas")).toHaveCSS(
    "height",
    "624px",
  );
  await expect(page.locator(".maplibregl-canvas")).toHaveCSS("height", "624px");
  await page.getByRole("button", { name: "Поиск и фильтры" }).click();
  await expect(
    page.getByRole("heading", { name: "Карта выселенок" }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  expect(errors).toEqual([]);
});
