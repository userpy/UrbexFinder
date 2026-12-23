import { expect, test } from "@playwright/test";

const events = [
  {
    id: "built", date: "1958", date_start: "1958-01-01", date_end: "1958-12-31",
    precision: "year", approximate: false, kind: "construction", title: "Строительство",
    excerpt: "Лагерь построен в 1958 году.",
    sources: [{ url: "https://example.org/history", title: "История лагеря" }],
  },
  {
    id: "closed", date: "В начале 1990-х", date_start: "1990-01-01", date_end: "1999-12-31",
    precision: "decade", approximate: true, kind: "closure", title: "Закрытие",
    excerpt: "В начале 1990-х лагерь закрыли.",
    sources: [{ url: "https://example.org/closure", title: "Воспоминания о лагере" }],
  },
];

test.beforeEach(async ({ page }) => {
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) => route.fulfill({ body: "" }));
  await page.route("**/e2e-map-style.json", (route) => route.fulfill({ json: { version: 8, sources: {}, layers: [] } }));
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me") return route.fulfill({ json: { user: null, csrf: null } });
    if (/^\/api\/places\/\d+$/.test(path)) return route.fulfill({ json: {
      id: Number(path.split("/").pop()), name: "Лагерь Гайдаровец", latitude: 56.15, longitude: 37.08,
      description: "История места", category_id: 1, status: "published",
    } });
    if (path === "/api/map") return route.fulfill({ json: { type: "FeatureCollection", features: [] } });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
});

test("saved history appears on the card without running a report and stays readable on mobile", async ({ page }) => {
  let reportRequests = 0;
  await page.route("**/osint-report*", (route) => {
    reportRequests++;
    return route.fulfill({ json: {
      items: [], total: 0, timeline: events, cached: true,
      history_observations: [{
        id: "visitor-comment",
        title: "Сообщение посетителя",
        excerpt: "Закрыто по данным посетителя.",
        author: "Посетитель",
        source_url: "https://example.org/comment",
        source_title: "Комментарий",
        evidence_type: "comment",
      }],
    } });
  });
  await page.route("**/places/42/timeline", (route) => route.fulfill({ json: {
    items: events, total: events.length, has_report: true,
  } }));
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/?place=42");
  const history = page.getByRole("region", { name: "История места" });
  await expect(history.locator("time")).toHaveText(["1958", "В начале 1990-х"]);
  await expect(history.getByRole("link", { name: "Источник: История лагеря" })).toHaveAttribute("href", "https://example.org/history");
  expect(reportRequests).toBe(0);
  await history.scrollIntoViewIfNeeded();
  expect(await history.evaluate((node) => node.scrollWidth <= node.clientWidth)).toBe(true);
  await page.getByRole("button", { name: "Подробный отчёт", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Подробный отчёт" });
  await dialog.getByRole("tab", { name: /История/ }).click();
  await expect(dialog.getByRole("tab", { name: /История/ })).toHaveAttribute("aria-selected", "true");
  await expect(dialog.locator("time")).toHaveText(["1958", "В начале 1990-х"]);
  await expect(dialog.getByText("Сообщения посетителей")).toHaveCount(0);
  await expect(dialog.getByText("Сообщение посетителя")).toHaveCount(0);
  await page.screenshot({ path: "/tmp/urbex-timeline-mobile.png", fullPage: true });
});

test("building a report adds history to the card and another place does not inherit it", async ({ page }) => {
  let saved = false;
  await page.route("**/places/42/timeline", (route) => route.fulfill({ json: {
    items: saved ? events : [], total: saved ? events.length : 0, has_report: saved,
  } }));
  await page.route("**/places/42/osint-report*", (route) => {
    saved = true;
    return route.fulfill({ json: { items: [], total: 0, timeline: events, cached: false } });
  });
  await page.goto("/?place=42");
  const history = page.getByRole("region", { name: "История места" });
  await expect(history.getByText("Загрузите подробный отчёт, чтобы собрать события из истории места.")).toBeVisible();
  await page.getByRole("button", { name: "Подробный отчёт", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Подробный отчёт" });
  await dialog.getByRole("tab", { name: /История/ }).click();
  await expect(dialog.getByText("Лагерь построен в 1958 году.")).toBeVisible();
  await dialog.getByRole("button", { name: "Закрыть отчёт" }).click();
  await expect(history.locator("time")).toHaveCount(2);
  await page.goto("/?place=43");
  await expect(history.locator("time")).toHaveCount(0);
  await expect(history.getByText("Загрузите подробный отчёт, чтобы собрать события из истории места.")).toBeVisible();
});

test("empty history and unavailable history are distinguished and can be retried", async ({ page }) => {
  let failed = true;
  await page.route("**/places/42/timeline", (route) => route.fulfill(failed
    ? { status: 502, json: { detail: "Временная ошибка" } }
    : { json: { items: [], has_report: true, partial: true } }));
  await page.goto("/?place=42");
  const history = page.getByRole("region", { name: "История места" });
  await expect(history.getByRole("alert")).toContainText("Временная ошибка");
  failed = false;
  await history.getByRole("button", { name: "Повторить загрузку истории" }).click();
  await expect(history.getByRole("alert")).toHaveCount(0);
  await expect(history.getByText("В отчёте пока нет событий с указанными датами.")).toBeVisible();
  await expect(history.getByText(/Отчёт собран частично/)).toBeVisible();
});
