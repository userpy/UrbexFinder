import { expect, test } from "@playwright/test";

const place = {
  id: 42,
  name: "Карьер",
  latitude: 55.3,
  longitude: 37.7,
  region: "Москва",
  description: "Описание места",
  category_id: 1,
  condition: "unknown",
  access: "unknown",
  status: "published",
  rating_avg: 0,
  rating_count: 0,
};

test.beforeEach(async ({ page }) => {
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ body: "" }),
  );
  await page.route("**/e2e-map-style.json", (route) =>
    route.fulfill({ json: { version: 8, sources: {}, layers: [] } }),
  );
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me")
      return route.fulfill({
        json: {
          user: { id: 1, name: "Исследователь", role: "user", blocked: false },
          csrf: "test",
        },
      });
    if (path === "/api/places/42") return route.fulfill({ json: place });
    if (path === "/api/places")
      return route.fulfill({ json: { items: [place], total: 1, page: 1 } });
    if (path === "/api/map")
      return route.fulfill({
        json: { type: "FeatureCollection", features: [], total: 1 },
      });
    return route.fulfill({ json: { items: [], total: 0, page: 1 } });
  });
});

test("user can rate, replace, reload and remove their rating", async ({
  page,
}) => {
  let score: number | null = null;
  await page.route("**/api/places?*", (route) =>
    route.fulfill({
      json: {
        items: [
          { ...place, rating_avg: score ?? 0, rating_count: score ? 1 : 0 },
        ],
        total: 1,
        page: 1,
      },
    }),
  );
  await page.route("**/api/places/42/rating", (route) => {
    const request = route.request();
    if (request.method() !== "GET")
      expect(request.headers()["x-csrf-token"]).toBe("test");
    if (request.method() === "PUT") score = request.postDataJSON().score;
    if (request.method() === "DELETE") score = null;
    return route.fulfill({
      json: {
        rating_avg: score ?? 0,
        rating_count: score ? 1 : 0,
        user_rating: score,
      },
    });
  });
  await page.goto("/?place=42");
  const rating = page.getByRole("region", { name: "Оценка места" });
  await expect(page.locator(".place-row")).toHaveCount(1);
  await expect(rating.getByText("Нет оценок", { exact: true })).toBeVisible();
  await rating.getByRole("button", { name: "Поставить оценку 5 из 5" }).click();
  await expect(rating.getByText("Ваша оценка: 5/5")).toBeVisible();
  await expect(rating.getByText("Оценок: 1", { exact: true })).toBeVisible();
  await expect(page.locator(".place-row .place-rating")).toContainText(
    "5.0 · 1",
  );
  await rating.getByRole("button", { name: "Поставить оценку 2 из 5" }).click();
  await expect(rating.getByText("Ваша оценка: 2/5")).toBeVisible();
  await expect(rating.getByText("Оценок: 1", { exact: true })).toBeVisible();
  await page.reload();
  await expect(
    rating.getByRole("button", { name: "Поставить оценку 2 из 5" }),
  ).toHaveAttribute("aria-pressed", "true");
  await rating.getByRole("button", { name: "Снять оценку" }).click();
  await expect(rating.getByText("Оценка снята", { exact: true })).toBeVisible();
  await expect(rating.getByText("Нет оценок", { exact: true })).toBeVisible();
  await expect(
    rating.getByRole("button", { name: "Снять оценку" }),
  ).toHaveCount(0);
});

test("guest sees a sign-in link and cannot rate", async ({ page }) => {
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({ json: { user: null, csrf: null } }),
  );
  await page.route("**/api/places/42/rating", (route) =>
    route.fulfill({
      json: { rating_avg: 4, rating_count: 1, user_rating: null },
    }),
  );
  await page.goto("/?place=42");
  const rating = page.getByRole("region", { name: "Оценка места" });
  await expect(rating.getByRole("link", { name: "Войдите" })).toBeVisible();
  await expect(
    rating.getByRole("button", { name: /Поставить оценку/ }),
  ).toHaveCount(0);
});

test("failed save preserves the rating and allows retry", async ({ page }) => {
  let fail = true;
  await page.route("**/api/places/42/rating", (route) => {
    if (route.request().method() === "PUT" && fail) {
      fail = false;
      return route.fulfill({
        status: 503,
        json: { detail: "Не удалось сохранить оценку" },
      });
    }
    const score = route.request().method() === "PUT" ? 5 : 3;
    return route.fulfill({
      json: { rating_avg: score, rating_count: 1, user_rating: score },
    });
  });
  await page.goto("/?place=42");
  const rating = page.getByRole("region", { name: "Оценка места" });
  await rating.getByRole("button", { name: "Поставить оценку 5 из 5" }).click();
  await expect(rating.getByRole("alert")).toHaveText(
    "Не удалось сохранить оценку",
  );
  await expect(rating.getByText("Ваша оценка: 3/5")).toBeVisible();
  await rating.getByRole("button", { name: "Поставить оценку 5 из 5" }).click();
  await expect(rating.getByText("Ваша оценка: 5/5")).toBeVisible();
});
