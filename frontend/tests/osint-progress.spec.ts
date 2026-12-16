import { expect, test, type Page } from "@playwright/test";

declare global {
  interface Window {
    reportStream: {
      emit: (event: unknown) => void;
      close: () => void;
      aborted: boolean;
      requests: number;
    };
  }
}

const photo = (name: string) => ({
  image_url: `/api/source-images/${name.repeat(64)}`,
  thumbnail_url: `/api/source-images/${name.repeat(64)}`,
  title: `Фото ${name}`, source_url: "https://example.org/object", query: "",
});
const report = (title = "Старый источник", photos = [photo("a")]) => ({
  place_id: 42, place_name: "Лагерь", source: "searxng", queries: [],
  items: [{ title, url: "https://example.org/object", snippet: "Описание", query: "" }],
  total: 1, photos, photos_total: photos.length, cached: true,
});
const emit = (page: Page, event: unknown) => page.evaluate((event) => window.reportStream.emit(event), event);

test.beforeEach(async ({ page }) => {
  await page.addInitScript(() => {
    const fetch = window.fetch.bind(window);
    let requests = 0;
    window.fetch = async (input, init) => {
      const url = input instanceof Request ? input.url : String(input);
      if (!url.includes("/osint-report")) return fetch(input, init);
      let controller: ReadableStreamDefaultController<Uint8Array>;
      const control = {
        aborted: false, requests: ++requests,
        emit(event: unknown) {
          const bytes = new TextEncoder().encode(JSON.stringify(event) + "\n");
          // Split inside a UTF-8 character to exercise incremental decoding.
          const split = Math.max(1, bytes.findIndex((byte) => byte > 127) + 1);
          controller.enqueue(bytes.slice(0, split));
          controller.enqueue(bytes.slice(split));
        },
        close() { controller.close(); },
      };
      window.reportStream = control;
      const body = new ReadableStream<Uint8Array>({
        start(value) { controller = value; },
        cancel() { control.aborted = true; },
      });
      init?.signal?.addEventListener("abort", () => {
        if (!control.aborted) {
          control.aborted = true;
          controller.error(new DOMException("Aborted", "AbortError"));
        }
      });
      return new Response(body, { headers: { "Content-Type": "application/x-ndjson" } });
    };
  });
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) => route.fulfill({ body: "" }));
  await page.route("**/e2e-map-style.json", (route) => route.fulfill({ json: { version: 8, sources: {}, layers: [] } }));
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path.startsWith("/api/source-images/")) return route.fulfill({
      contentType: "image/png",
      body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64"),
    });
    if (path === "/api/places/42") return route.fulfill({ json: {
      id: 42, name: "Лагерь", latitude: 55.8, longitude: 37,
      description: "", category_id: 1, status: "published",
    } });
    if (path === "/api/auth/me") return route.fulfill({ json: { user: null, csrf: null } });
    if (path === "/api/map") return route.fulfill({ json: { type: "FeatureCollection", features: [] } });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
  await page.goto("/?place=42");
  await page.getByRole("button", { name: "Подробный отчёт", exact: true }).click();
  await expect.poll(() => page.evaluate(() => window.reportStream?.requests)).toBe(1);
});

test("sources appear before photos arrive", async ({ page }) => {
  await emit(page, { type: "report", phase: "sources", report: report("Найденный источник", []) });
  await expect(page.getByRole("link", { name: "Найденный источник", exact: true })).toBeVisible();
  await expect(page.getByText("Источники готовы. Загружаем фотографии…")).toBeVisible();
  await page.getByRole("tab", { name: /Фото и Видео/ }).click();
  await expect(page.locator(".osint-photo-grid img")).toHaveCount(0);
  await emit(page, { type: "complete", report: report("Найденный источник") });
  await expect(page.locator(".osint-photo-grid img")).toBeVisible();
  await expect(page.getByRole("button", { name: "Обновить отчёт" })).toBeVisible();
});

test("history arrives with sources and remains visible if report refresh fails", async ({ page }) => {
  const timeline = [{
    id: "opened", date: "1960", date_start: "1960-01-01", date_end: "1960-12-31",
    precision: "year", approximate: false, kind: "opening", title: "Открытие",
    excerpt: "В 1960 году лагерь открыли.", sources: [{ url: "https://example.org/history", title: "История лагеря" }],
  }];
  await emit(page, { type: "report", phase: "sources", report: { ...report(), timeline } });
  const dialog = page.getByRole("dialog", { name: "Подробный отчёт" });
  await dialog.getByRole("tab", { name: /История/ }).click();
  await expect(dialog.getByText("В 1960 году лагерь открыли.")).toBeVisible();
  await emit(page, { type: "complete", report: { ...report(), timeline } });
  await dialog.getByRole("button", { name: "Обновить отчёт" }).click();
  await expect.poll(() => page.evaluate(() => window.reportStream.requests)).toBe(2);
  await emit(page, { type: "error", detail: "Поиск временно недоступен" });
  await expect(dialog.getByRole("alert")).toContainText("Поиск временно недоступен");
  await expect(dialog.getByText("В 1960 году лагерь открыли.")).toBeVisible();
});

test("place aliases and organization claims link to their evidence", async ({ page }) => {
  const data = {
    ...report(),
    place_facts: {
      alternate_names: [{
        name: "ДОЛ Орлёнок", source: "report", source_title: "История лагеря",
        source_url: "https://example.org/history", excerpt: "Ранее назывался «Орлёнок».",
      }],
      organizations: [{
        relationship: "former", source_title: "История лагеря",
        source_url: "https://example.org/history", excerpt: "Ранее принадлежал заводу «Салют».",
      }, {
        relationship: "current", kind: "ownership", source_title: "Публикация 2010 года",
        source_url: "https://example.org/owner", source_date: "2010-03-15",
        excerpt: "Сейчас собственник территории — ООО «Лес».",
      }],
    },
  };
  await emit(page, { type: "complete", report: data });
  await page.getByText("Названия/организации", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "Другие названия" })).toBeVisible();
  await expect(page.getByText("ДОЛ Орлёнок", { exact: true })).toBeVisible();
  await expect(page.getByRole("heading", { name: "Организации и принадлежность" })).toBeVisible();
  await expect(page.getByText("Ранее принадлежал заводу «Салют».")).toBeVisible();
  await expect(page.getByText("Собственность · На момент публикации", { exact: true })).toBeVisible();
  await expect(page.getByText("Дата источника: 2010-03-15", { exact: true })).toBeVisible();
  await expect(page.getByText("Дата источника не указана", { exact: true })).toBeVisible();
  await expect(page.getByRole("link", { name: "История лагеря" }).first()).toHaveAttribute("href", "https://example.org/history");
});

test("place fact sections show empty states when no claims are confirmed", async ({ page }) => {
  await emit(page, {
    type: "complete",
    report: { ...report(), place_facts: { alternate_names: [], organizations: [] } },
  });
  await page.getByText("Названия/организации", { exact: true }).click();
  await expect(page.getByRole("heading", { name: "Другие названия" })).toBeVisible();
  await expect(page.getByText("Подтверждённых альтернативных названий не найдено.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Организации и принадлежность" })).toBeVisible();
  await expect(page.getByText("Подтверждённых сведений об организациях не найдено.")).toBeVisible();
});

test("Instagram badges identify sources and photos and link to the original post", async ({ page }) => {
  const url = "https://www.instagram.com/p/AbC123/";
  const data = report("Публикация Instagram", [{ ...photo("c"), source_url: url, title: "Фото · Instagram" }]);
  data.items[0].url = url;
  await emit(page, { type: "complete", report: data });
  await expect(page.locator(".osint-source-badge.is-instagram .lucide-instagram")).toBeVisible();
  await expect(page.getByRole("link", { name: "Публикация Instagram", exact: true })).toHaveAttribute("href", url);
  await page.getByRole("tab", { name: /Фото и Видео/ }).click();
  await expect(page.locator(".osint-source-badge.is-instagram")).toHaveText("Instagram");
  await expect(page.locator(".osint-source-badge.is-instagram .lucide-instagram")).toBeVisible();
  await expect(page.locator(".osint-photo-source")).toHaveAttribute("href", url);
});

test("failed refresh retains previous sources and photos", async ({ page }) => {
  await emit(page, { type: "complete", report: report() });
  await page.getByRole("tab", { name: /Фото и Видео/ }).click();
  await expect(page.locator(".osint-photo-grid img")).toBeVisible();
  await page.getByRole("button", { name: "Обновить отчёт" }).click();
  await expect.poll(() => page.evaluate(() => window.reportStream.requests)).toBe(2);
  await expect(page.locator(".osint-photo-grid img")).toBeVisible();
  await emit(page, { type: "error", detail: "Поиск временно недоступен" });
  await expect(page.getByRole("dialog", { name: "Подробный отчёт" }).getByRole("alert")).toHaveText("Поиск временно недоступен");
  await expect(page.locator(".osint-photo-grid img")).toBeVisible();
  await page.getByRole("tab", { name: /Источники/ }).click();
  await expect(page.getByRole("link", { name: "Старый источник", exact: true })).toBeVisible();
});

test("refresh keeps old photos until the new gallery arrives", async ({ page }) => {
  await emit(page, { type: "complete", report: report() });
  await page.getByRole("tab", { name: /Фото и Видео/ }).click();
  await page.getByRole("button", { name: "Обновить отчёт" }).click();
  await expect.poll(() => page.evaluate(() => window.reportStream.requests)).toBe(2);
  await emit(page, { type: "report", phase: "sources", report: report("Новый источник", []) });
  await expect(page.getByRole("img", { name: "Фото a", exact: true })).toBeVisible();
  await emit(page, { type: "complete", report: report("Новый источник", [photo("b")]) });
  await expect(page.getByRole("img", { name: "Фото b", exact: true })).toBeVisible();
  await expect(page.getByRole("img", { name: "Фото a", exact: true })).toHaveCount(0);
});

test("truncated stream retains received sources and shows an error", async ({ page }) => {
  await emit(page, { type: "report", phase: "sources", report: report("Найденный источник", []) });
  await page.evaluate(() => window.reportStream.close());
  await expect(page.getByRole("dialog", { name: "Подробный отчёт" }).getByRole("alert")).toContainText("Загрузка отчёта прервалась");
  await expect(page.getByRole("link", { name: "Найденный источник", exact: true })).toBeVisible();
});

test("partial completion keeps available photos and explains the result", async ({ page }) => {
  await emit(page, { type: "report", phase: "cached", report: report() });
  await emit(page, { type: "complete", report: { ...report("Новый источник", []), partial: true } });
  await expect(page.getByText(/Отчёт загружен частично/)).toBeVisible();
  await page.getByRole("tab", { name: /Фото и Видео/ }).click();
  await expect(page.getByRole("img", { name: "Фото a", exact: true })).toBeVisible();
});

test("closing the dialog aborts the stream", async ({ page }) => {
  await page.getByRole("button", { name: "Закрыть отчёт" }).click();
  await expect.poll(() => page.evaluate(() => window.reportStream.aborted)).toBe(true);
  await expect(page.getByRole("dialog", { name: "Подробный отчёт" })).toHaveCount(0);
});
