# Instructions

- Following Playwright test failed.
- Explain why, be concise, respect Playwright best practices.
- Provide a snippet of code with the fix, if possible.

# Test info

- Name: frontend/tests/osint-progress.spec.ts >> place fact sections show empty states when no claims are confirmed
- Location: frontend/tests/osint-progress.spec.ts:114:5

# Error details

```
Error: page.goto: Protocol error (Page.navigate): Cannot navigate to invalid URL
Call log:
  - navigating to "/?place=42", waiting until "load"

```

# Test source

```ts
  1   | import { expect, test, type Page } from "@playwright/test";
  2   | 
  3   | declare global {
  4   |   interface Window {
  5   |     reportStream: {
  6   |       emit: (event: unknown) => void;
  7   |       close: () => void;
  8   |       aborted: boolean;
  9   |       requests: number;
  10  |     };
  11  |   }
  12  | }
  13  | 
  14  | const photo = (name: string) => ({
  15  |   image_url: `/api/source-images/${name.repeat(64)}`,
  16  |   thumbnail_url: `/api/source-images/${name.repeat(64)}`,
  17  |   title: `Фото ${name}`, source_url: "https://example.org/object", query: "",
  18  | });
  19  | const report = (title = "Старый источник", photos = [photo("a")]) => ({
  20  |   place_id: 42, place_name: "Лагерь", source: "searxng", queries: [],
  21  |   items: [{ title, url: "https://example.org/object", snippet: "Описание", query: "" }],
  22  |   total: 1, photos, photos_total: photos.length, cached: true,
  23  | });
  24  | const emit = (page: Page, event: unknown) => page.evaluate((event) => window.reportStream.emit(event), event);
  25  | 
  26  | test.beforeEach(async ({ page }) => {
  27  |   await page.addInitScript(() => {
  28  |     const fetch = window.fetch.bind(window);
  29  |     let requests = 0;
  30  |     window.fetch = async (input, init) => {
  31  |       const url = input instanceof Request ? input.url : String(input);
  32  |       if (!url.includes("/osint-report")) return fetch(input, init);
  33  |       let controller: ReadableStreamDefaultController<Uint8Array>;
  34  |       const control = {
  35  |         aborted: false, requests: ++requests,
  36  |         emit(event: unknown) {
  37  |           const bytes = new TextEncoder().encode(JSON.stringify(event) + "\n");
  38  |           // Split inside a UTF-8 character to exercise incremental decoding.
  39  |           const split = Math.max(1, bytes.findIndex((byte) => byte > 127) + 1);
  40  |           controller.enqueue(bytes.slice(0, split));
  41  |           controller.enqueue(bytes.slice(split));
  42  |         },
  43  |         close() { controller.close(); },
  44  |       };
  45  |       window.reportStream = control;
  46  |       const body = new ReadableStream<Uint8Array>({
  47  |         start(value) { controller = value; },
  48  |         cancel() { control.aborted = true; },
  49  |       });
  50  |       init?.signal?.addEventListener("abort", () => {
  51  |         if (!control.aborted) {
  52  |           control.aborted = true;
  53  |           controller.error(new DOMException("Aborted", "AbortError"));
  54  |         }
  55  |       });
  56  |       return new Response(body, { headers: { "Content-Type": "application/x-ndjson" } });
  57  |     };
  58  |   });
  59  |   await page.route("https://telegram.org/js/telegram-web-app.js", (route) => route.fulfill({ body: "" }));
  60  |   await page.route("**/e2e-map-style.json", (route) => route.fulfill({ json: { version: 8, sources: {}, layers: [] } }));
  61  |   await page.route("**/api/**", (route) => {
  62  |     const path = new URL(route.request().url()).pathname;
  63  |     if (path.startsWith("/api/source-images/")) return route.fulfill({
  64  |       contentType: "image/png",
  65  |       body: Buffer.from("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=", "base64"),
  66  |     });
  67  |     if (path === "/api/places/42") return route.fulfill({ json: {
  68  |       id: 42, name: "Лагерь", latitude: 55.8, longitude: 37,
  69  |       description: "", category_id: 1, status: "published",
  70  |     } });
  71  |     if (path === "/api/auth/me") return route.fulfill({ json: { user: null, csrf: null } });
  72  |     if (path === "/api/map") return route.fulfill({ json: { type: "FeatureCollection", features: [] } });
  73  |     return route.fulfill({ json: { items: [], total: 0 } });
  74  |   });
> 75  |   await page.goto("/?place=42");
      |              ^ Error: page.goto: Protocol error (Page.navigate): Cannot navigate to invalid URL
  76  |   await page.getByRole("button", { name: "Подробный отчёт", exact: true }).click();
  77  |   await expect.poll(() => page.evaluate(() => window.reportStream?.requests)).toBe(1);
  78  | });
  79  | 
  80  | test("sources appear before photos arrive", async ({ page }) => {
  81  |   await emit(page, { type: "report", phase: "sources", report: report("Найденный источник", []) });
  82  |   await expect(page.getByRole("link", { name: "Найденный источник", exact: true })).toBeVisible();
  83  |   await expect(page.getByText("Источники готовы. Загружаем фотографии…")).toBeVisible();
  84  |   await page.getByRole("tab", { name: /Фото и Видео/ }).click();
  85  |   await expect(page.locator(".osint-photo-grid img")).toHaveCount(0);
  86  |   await emit(page, { type: "complete", report: report("Найденный источник") });
  87  |   await expect(page.locator(".osint-photo-grid img")).toBeVisible();
  88  |   await expect(page.getByRole("button", { name: "Обновить отчёт" })).toBeVisible();
  89  | });
  90  | 
  91  | test("place aliases and organization claims link to their evidence", async ({ page }) => {
  92  |   const data = {
  93  |     ...report(),
  94  |     place_facts: {
  95  |       alternate_names: [{
  96  |         name: "ДОЛ Орлёнок", source: "report", source_title: "История лагеря",
  97  |         source_url: "https://example.org/history", excerpt: "Ранее назывался «Орлёнок».",
  98  |       }],
  99  |       organizations: [{
  100 |         relationship: "former", source_title: "История лагеря",
  101 |         source_url: "https://example.org/history", excerpt: "Ранее принадлежал заводу «Салют».",
  102 |       }],
  103 |     },
  104 |   };
  105 |   await emit(page, { type: "complete", report: data });
  106 |   await page.getByText("Названия/организации", { exact: true }).click();
  107 |   await expect(page.getByRole("heading", { name: "Другие названия" })).toBeVisible();
  108 |   await expect(page.getByText("ДОЛ Орлёнок", { exact: true })).toBeVisible();
  109 |   await expect(page.getByRole("heading", { name: "Организации и принадлежность" })).toBeVisible();
  110 |   await expect(page.getByText("Ранее принадлежал заводу «Салют».")).toBeVisible();
  111 |   await expect(page.getByRole("link", { name: "История лагеря" }).first()).toHaveAttribute("href", "https://example.org/history");
  112 | });
  113 | 
  114 | test("place fact sections show empty states when no claims are confirmed", async ({ page }) => {
  115 |   await emit(page, {
  116 |     type: "complete",
  117 |     report: { ...report(), place_facts: { alternate_names: [], organizations: [] } },
  118 |   });
  119 |   await page.getByText("Названия/организации", { exact: true }).click();
  120 |   await expect(page.getByRole("heading", { name: "Другие названия" })).toBeVisible();
  121 |   await expect(page.getByText("Подтверждённых альтернативных названий не найдено.")).toBeVisible();
  122 |   await expect(page.getByRole("heading", { name: "Организации и принадлежность" })).toBeVisible();
  123 |   await expect(page.getByText("Подтверждённых сведений об организациях не найдено.")).toBeVisible();
  124 | });
  125 | 
  126 | test("Instagram badges identify sources and photos and link to the original post", async ({ page }) => {
  127 |   const url = "https://www.instagram.com/p/AbC123/";
  128 |   const data = report("Публикация Instagram", [{ ...photo("c"), source_url: url, title: "Фото · Instagram" }]);
  129 |   data.items[0].url = url;
  130 |   await emit(page, { type: "complete", report: data });
  131 |   await expect(page.locator(".osint-source-badge.is-instagram .lucide-instagram")).toBeVisible();
  132 |   await expect(page.getByRole("link", { name: "Публикация Instagram", exact: true })).toHaveAttribute("href", url);
  133 |   await page.getByRole("tab", { name: /Фото и Видео/ }).click();
  134 |   await expect(page.locator(".osint-source-badge.is-instagram")).toHaveText("Instagram");
  135 |   await expect(page.locator(".osint-source-badge.is-instagram .lucide-instagram")).toBeVisible();
  136 |   await expect(page.locator(".osint-photo-source")).toHaveAttribute("href", url);
  137 | });
  138 | 
  139 | test("failed refresh retains previous sources and photos", async ({ page }) => {
  140 |   await emit(page, { type: "complete", report: report() });
  141 |   await page.getByRole("tab", { name: /Фото и Видео/ }).click();
  142 |   await expect(page.locator(".osint-photo-grid img")).toBeVisible();
  143 |   await page.getByRole("button", { name: "Обновить отчёт" }).click();
  144 |   await expect.poll(() => page.evaluate(() => window.reportStream.requests)).toBe(2);
  145 |   await expect(page.locator(".osint-photo-grid img")).toBeVisible();
  146 |   await emit(page, { type: "error", detail: "Поиск временно недоступен" });
  147 |   await expect(page.getByRole("dialog", { name: "Подробный отчёт" }).getByRole("alert")).toHaveText("Поиск временно недоступен");
  148 |   await expect(page.locator(".osint-photo-grid img")).toBeVisible();
  149 |   await page.getByRole("tab", { name: /Источники/ }).click();
  150 |   await expect(page.getByRole("link", { name: "Старый источник", exact: true })).toBeVisible();
  151 | });
  152 | 
  153 | test("refresh keeps old photos until the new gallery arrives", async ({ page }) => {
  154 |   await emit(page, { type: "complete", report: report() });
  155 |   await page.getByRole("tab", { name: /Фото и Видео/ }).click();
  156 |   await page.getByRole("button", { name: "Обновить отчёт" }).click();
  157 |   await expect.poll(() => page.evaluate(() => window.reportStream.requests)).toBe(2);
  158 |   await emit(page, { type: "report", phase: "sources", report: report("Новый источник", []) });
  159 |   await expect(page.getByRole("img", { name: "Фото a", exact: true })).toBeVisible();
  160 |   await emit(page, { type: "complete", report: report("Новый источник", [photo("b")]) });
  161 |   await expect(page.getByRole("img", { name: "Фото b", exact: true })).toBeVisible();
  162 |   await expect(page.getByRole("img", { name: "Фото a", exact: true })).toHaveCount(0);
  163 | });
  164 | 
  165 | test("truncated stream retains received sources and shows an error", async ({ page }) => {
  166 |   await emit(page, { type: "report", phase: "sources", report: report("Найденный источник", []) });
  167 |   await page.evaluate(() => window.reportStream.close());
  168 |   await expect(page.getByRole("dialog", { name: "Подробный отчёт" }).getByRole("alert")).toContainText("Загрузка отчёта прервалась");
  169 |   await expect(page.getByRole("link", { name: "Найденный источник", exact: true })).toBeVisible();
  170 | });
  171 | 
  172 | test("partial completion keeps available photos and explains the result", async ({ page }) => {
  173 |   await emit(page, { type: "report", phase: "cached", report: report() });
  174 |   await emit(page, { type: "complete", report: { ...report("Новый источник", []), partial: true } });
  175 |   await expect(page.getByText(/Отчёт загружен частично/)).toBeVisible();
```