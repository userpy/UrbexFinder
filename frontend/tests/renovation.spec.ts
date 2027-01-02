import { test, expect, type Page, type Route } from "@playwright/test";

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

const statusEvent = {
  id: 2,
  building_id: building.id,
  address: building.address,
  previous_status: "in_progress",
  status: "completed",
  status_is_inferred: true,
  previous_demolished: false,
  demolished: false,
  detected_at: building.last_checked_at,
  source_verified_at: building.source_verified_at,
  source_url: building.source_url,
};

async function setup(page: Page, empty = false, sourceError = false) {
  const requests: URL[] = [];
  const mapStyles: string[] = [];
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("request", (request) => {
    if (new URL(request.url()).hostname.endsWith("cartocdn.com"))
      errors.push("Map bypassed the configured style and requested CARTO");
  });
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ body: "" }),
  );
  await page.route("**/e2e-map-style.json", (route) => {
    mapStyles.push(route.request().url());
    return route.fulfill({ json: { version: 8, sources: {}, layers: [] } });
  });
  await page.route("https://marker.mosmap.ru/**", () => {
    throw new Error("Map must load saved data from our API");
  });
  await page.route("**/api/**", async (route) => {
    const url = new URL(route.request().url()),
      path = url.pathname;
    if (url.hostname === "marker.mosmap.ru") return route.fallback();
    if (path === "/api/auth/me")
      return route.fulfill({ json: { user: null, csrf: null } });
    if (path === "/api/features")
      return route.fulfill({ json: { renovation: true } });
    if (!path.startsWith("/api/renovation/"))
      return route.fulfill({ json: {} });
    requests.push(url);
    const included = !empty;
    if (path.endsWith("/events"))
      return route.fulfill({
        json: { items: included ? [statusEvent] : [], total: included ? 1 : 0 },
      });
    if (path.endsWith("/statistics"))
      return route.fulfill({
        json: {
          total: included ? 1 : 0,
          statuses: { planned: 0, in_progress: 0, completed: included ? 1 : 0 },
          districts: empty ? [] : ["ВАО"],
          areas: empty ? [] : [{ district: "ВАО", area: "Северное Измайлово" }],
          sources: sourceError
            ? [
                {
                  source: "renradar",
                  error: "source unavailable",
                  last_success_at: building.last_checked_at,
                },
              ]
            : [],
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
  return { requests, errors, mapStyles };
}

test("renovation map, source dates and history", async ({ page }) => {
  const { errors, mapStyles } = await setup(page);
  await page.goto("/renovation");
  await expect(
    page.getByRole("link", { name: "Выселенки", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Карта выселенок" }),
  ).toBeVisible();
  await expect(page.locator(".renovation-statuses")).toHaveCount(0);
  const statusControls = page.getByRole("region", {
    name: "Статусы расселения",
  });
  await expect(statusControls.getByRole("checkbox")).toHaveCount(4);
  await expect(statusControls).toContainText("Полностью расселён");
  await expect(statusControls).toContainText("Идёт расселение");
  await expect(statusControls).toContainText("Запланировано расселение");
  await expect(statusControls).toContainText("Не определён");
  for (const checkbox of await statusControls.getByRole("checkbox").all()) {
    await expect(checkbox).toBeChecked();
  }
  await expect(page.getByLabel("Округ")).toHaveCount(0);
  await expect(page.getByLabel("Район")).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: "Сбросить фильтры" }),
  ).toHaveCount(0);
  await expect(page.locator(".map-label")).toContainText("КАРТА ВЫСЕЛЕНОК");
  await expect(
    page.getByRole("button", { name: "Группировка мест" }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  await expect.poll(() => mapStyles.length).toBeGreaterThan(0);
  await expect(
    page.getByRole("complementary", { name: "Карточка не выбрана" }),
  ).toBeVisible();
  await expect(page.locator(".renovation-result")).toHaveCount(0);
  await expect(
    page.getByRole("textbox", { name: "Поиск по адресу" }),
  ).toHaveCount(0);
  await page.screenshot({ path: "/tmp/urbex-renovation-desktop.png" });
  expect(errors).toEqual([]);
});

test("mobile map and empty data are explicit", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 760 });
  const { errors } = await setup(page, true);
  await page.goto("/renovation");
  await expect(page.locator(".renovation-map-caption")).toContainText(
    "Домов: 0",
  );
  await expect(page.locator(".maplibregl-canvas")).toBeVisible();
  await expect(page.locator(".renovation-summary")).toHaveCount(0);
  await expect(page.getByText(/Внешняя карта содержит/)).toHaveCount(0);
  await page.screenshot({ path: "/tmp/urbex-renovation-mobile.png" });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  expect(errors).toEqual([]);
});

test("source error remains visible without the removed sidebar notices", async ({
  page,
}) => {
  await setup(page, false, true);
  await page.goto("/renovation");
  await expect(
    page.getByRole("alert").filter({ hasText: "Источник временно недоступен" }),
  ).toBeVisible();
  await expect(page.locator(".renovation-summary")).toHaveCount(0);
  await expect(page.getByText(/Внешняя карта содержит/)).toHaveCount(0);
});

test("failed refresh retains last displayed objects and allows retry", async ({
  page,
}) => {
  await setup(page);
  await page.goto("/renovation");
  await expect(page.locator(".renovation-result")).toHaveCount(0);
  const failedGeoJson = (route: Route) =>
    route.fulfill({ status: 503, json: { detail: "Источник недоступен" } });
  await page.route("**/api/renovation/geojson?**", failedGeoJson);
  await page.reload();
  await expect(page.locator("div.renovation-notice[role=alert]")).toContainText(
    "Показаны последние загруженные данные",
  );
  await expect(page.locator(".renovation-result")).toHaveCount(0);
  await page.unroute("**/api/renovation/geojson?**", failedGeoJson);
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
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
  expect(errors).toEqual([]);
});

test("saved MosMap houses use catalogue filters and persistent history", async ({
  page,
}) => {
  await setup(page);
  const saved = {
    ...building,
    latitude: 55.75,
    longitude: 37.62,
    source: "mosmap",
    status_is_inferred: true,
  };
  await page.route("**/api/renovation/geojson?**", (route) =>
    route.fulfill({
      json: {
        type: "FeatureCollection",
        total: 1,
        features: [
          {
            type: "Feature",
            id: saved.id,
            geometry: { type: "Point", coordinates: [37.62, 55.75] },
            properties: saved,
          },
        ],
      },
    }),
  );
  await page.route("**/api/renovation/buildings/1", (route) =>
    route.fulfill({ json: saved }),
  );
  await page.route("**/api/renovation/buildings/1/history?**", (route) =>
    route.fulfill({
      json: {
        total: 1,
        items: [
          {
            id: 1,
            previous_status: "in_progress",
            status: "completed",
            status_is_inferred: true,
            demolished: false,
            previous_demolished: false,
            detected_at: saved.last_checked_at,
            source_verified_at: saved.source_verified_at,
            source_url: saved.source_url,
          },
        ],
      },
    }),
  );
  await page.goto("/renovation");
  const caption = page.locator(".renovation-map-caption");
  await expect(caption).toContainText("Домов: 1");
  const completed = page.getByRole("checkbox", { name: "Полностью расселён" });
  await completed.uncheck();
  await expect(caption).toContainText("Домов: 0");
  await completed.check();
  await expect(caption).toContainText("Домов: 1");
  const canvas = page.locator(".maplibregl-canvas");
  await expect(canvas).toBeVisible();
  await expect(async () => {
    const box = await canvas.boundingBox();
    await canvas.click({ position: { x: box!.width / 2, y: box!.height / 2 } });
    await expect(
      page.getByRole("region", { name: "Карточка здания" }),
    ).toBeVisible({ timeout: 1000 });
  }).toPass({ timeout: 10000 });
  await expect(page.locator(".renovation-card-status")).toContainText(
    "Предположительно",
  );
  await expect(page.locator(".renovation-history")).toContainText(
    "Идёт расселение → Полностью расселён",
  );
});

test("events show status transitions and open the building card", async ({
  page,
}) => {
  const { errors } = await setup(page);
  await page.goto("/renovation");
  const events = page.getByRole("region", { name: "События", exact: true });
  await expect(events).toContainText("вся Москва");
  await expect(events).toContainText("Идёт расселение →");
  await expect(events).toContainText("Полностью расселён");
  await expect(events).toContainText("Предположительно");
  await expect(events.locator("time")).toHaveAttribute(
    "datetime",
    statusEvent.detected_at,
  );
  await page.getByRole("checkbox", { name: "Полностью расселён" }).uncheck();
  await expect(events).toContainText(building.address);
  await events
    .getByRole("button", { name: new RegExp(building.address) })
    .click();
  await expect(
    page.getByRole("region", { name: "Карточка здания" }),
  ).toContainText(building.address);
  await expect(events.locator(".renovation-event")).toHaveAttribute(
    "aria-pressed",
    "true",
  );
  expect(errors).toEqual([]);
});

test("events refresh automatically and retain the last data after errors", async ({
  page,
}) => {
  await setup(page);
  await page.clock.install();
  await page.goto("/renovation");
  const events = page.getByRole("region", { name: "События", exact: true });
  await expect(events).toContainText(building.address);
  await page.route("**/api/renovation/events?**", (route) =>
    route.fulfill({ status: 503, json: { detail: "Unavailable" } }),
  );
  await page.clock.fastForward(60_000);
  await expect(events.getByRole("alert")).toContainText(
    "Не удалось обновить события",
  );
  await expect(events).toContainText(building.address);
  await page.route("**/api/renovation/events?**", (route) =>
    route.fulfill({
      json: {
        items: [
          {
            ...statusEvent,
            id: 3,
            previous_status: "completed",
            demolished: true,
            status_is_inferred: false,
          },
          statusEvent,
        ],
        total: 2,
      },
    }),
  );
  await events.getByRole("button", { name: "Повторить", exact: true }).click();
  await expect(events.getByRole("alert")).toHaveCount(0);
  await expect(events.locator(".renovation-event")).toHaveCount(2);
  await expect(events.locator(".renovation-event").first()).toContainText(
    "Снесён",
  );
  await expect(events.locator(".renovation-event").first()).not.toContainText(
    "→",
  );
});

test("empty events and mobile panel stay accessible", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 760 });
  await setup(page, true);
  await page.goto("/renovation");
  const toggle = page.getByRole("button", {
    name: "Фильтры и события",
    exact: true,
  });
  await toggle.click();
  const events = page.getByRole("region", { name: "События", exact: true });
  await expect(events).toContainText("Изменений статусов пока нет");
  await expect(
    page.getByRole("button", { name: "Вернуться к карте" }),
  ).toHaveAttribute("aria-expanded", "true");
  await page.route("**/api/renovation/events?**", (route) =>
    route.fulfill({ json: { items: [statusEvent], total: 1 } }),
  );
  await events.getByRole("button", { name: "Обновить события" }).click();
  await events
    .getByRole("button", { name: new RegExp(building.address) })
    .click();
  await expect(
    page.getByRole("region", { name: "Карточка здания" }),
  ).toBeVisible();
  await expect(toggle).toHaveAttribute("aria-expanded", "false");
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBeTruthy();
});
