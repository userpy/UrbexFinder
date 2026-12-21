import { expect, test, type Page } from "@playwright/test";

async function mockPlace(page: Page, ratingsCount = 10) {
  const state = {
    count: 9,
    user_reported: false,
    can_report: ratingsCount >= 10,
    ratings_count: ratingsCount,
    min_ratings: 10,
    hidden: false,
  };
  const failures = { read: false, write: false };
  const place = {
    id: 42,
    name: "Исчезнувшая фабрика",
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
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ body: "" }),
  );
  await page.route("**/e2e-map-style.json", (route) =>
    route.fulfill({ json: { version: 8, sources: {}, layers: [] } }),
  );
  await page.route("**/api/**", (route) => {
    const request = route.request();
    const path = new URL(request.url()).pathname;
    if (path === "/api/auth/me")
      return route.fulfill({
        json: {
          user: { id: 1, name: "Исследователь", role: "user", blocked: false },
          csrf: "test",
        },
      });
    if (path === "/api/places/42") return route.fulfill({ json: place });
    if (path === "/api/places")
      return route.fulfill({
        json: {
          items: state.hidden ? [] : [place],
          total: state.hidden ? 0 : 1,
          page: 1,
        },
      });
    if (path === "/api/map")
      return route.fulfill({
        json: { type: "FeatureCollection", features: [], total: 0 },
      });
    if (path === "/api/places/42/nonexistent-report") {
      if (request.method() === "GET" && failures.read)
        return route.fulfill({
          status: 503,
          json: { detail: "Не удалось загрузить отметку" },
        });
      if (request.method() !== "GET") {
        expect(request.headers()["x-csrf-token"]).toBe("test");
        if (failures.write)
          return route.fulfill({
            status: 503,
            json: { detail: "Не удалось сохранить отметку" },
          });
        const enabled = request.method() === "PUT";
        if (enabled !== state.user_reported) state.count += enabled ? 1 : -1;
        state.user_reported = enabled;
        state.hidden = state.count >= 10;
      }
      return route.fulfill({ json: state });
    }
    if (path === "/api/places/42/rating") {
      if (request.method() === "PUT") {
        state.ratings_count = 10;
        state.can_report = true;
        return route.fulfill({
          json: { rating_avg: 5, rating_count: 1, user_rating: 5 },
        });
      }
      return route.fulfill({
        json: { rating_avg: 0, rating_count: 0, user_rating: null },
      });
    }
    return route.fulfill({ json: { items: [], total: 0, page: 1 } });
  });
  return { state, failures };
}

test("mark persists, hides the place from results and can be removed after reload", async ({
  page,
}) => {
  await mockPlace(page);
  await page.goto("/?place=42");
  const report = page.getByRole("region", { name: "Существование места" });
  await expect(page.locator(".place-row")).toHaveCount(1);
  await report
    .getByRole("button", { name: "Места не существует", exact: true })
    .click();
  await expect(
    report.getByRole("button", { name: "Снять отметку" }),
  ).toHaveAttribute("aria-pressed", "true");
  await expect(
    report.getByText(
      "Место скрыто из общего каталога по отметкам пользователей.",
    ),
  ).toBeVisible();
  await expect(page.locator(".place-row")).toHaveCount(0);
  await page.reload();
  await expect(
    report.getByText("Вы отметили: места не существует."),
  ).toBeVisible();
  await report.getByRole("button", { name: "Снять отметку" }).click();
  await expect(report.getByRole("status")).toHaveText("Отметка снята");
  await expect(
    report.getByRole("button", { name: "Места не существует", exact: true }),
  ).toBeEnabled();
  await expect(page.locator(".place-row")).toHaveCount(1);
});

test("rating the tenth place enables the mark without reloading", async ({
  page,
}) => {
  await mockPlace(page, 9);
  await page.goto("/?place=42");
  const report = page.getByRole("region", { name: "Существование места" });
  const button = report.getByRole("button", {
    name: "Места не существует",
    exact: true,
  });
  await expect(button).toBeDisabled();
  await expect(report.getByText(/Вы оценили: 9/)).toBeVisible();
  await page.getByRole("button", { name: "Поставить оценку 5 из 5" }).click();
  await expect(button).toBeEnabled();
});

test("guests see sign-in link without mark controls", async ({ page }) => {
  await mockPlace(page);
  await page.route("**/api/auth/me", (route) =>
    route.fulfill({ json: { user: null, csrf: null } }),
  );
  await page.goto("/?place=42");
  const report = page.getByRole("region", { name: "Существование места" });
  await expect(report.getByRole("link", { name: "Войдите" })).toBeVisible();
  await expect(report.getByRole("button")).toHaveCount(0);
});

test("failed save or removal preserves the mark and allows retry", async ({
  page,
}) => {
  const { failures } = await mockPlace(page);
  await page.goto("/?place=42");
  const report = page.getByRole("region", { name: "Существование места" });
  failures.write = true;
  await report
    .getByRole("button", { name: "Места не существует", exact: true })
    .click();
  await expect(report.getByRole("alert")).toHaveText(
    "Не удалось сохранить отметку",
  );
  await expect(
    report.getByRole("button", { name: "Снять отметку" }),
  ).toHaveCount(0);
  failures.write = false;
  await report
    .getByRole("button", { name: "Места не существует", exact: true })
    .click();
  await expect(
    report.getByRole("button", { name: "Снять отметку" }),
  ).toBeEnabled();
  failures.write = true;
  await report.getByRole("button", { name: "Снять отметку" }).click();
  await expect(report.getByRole("alert")).toHaveText(
    "Не удалось сохранить отметку",
  );
  await expect(
    report.getByText("Вы отметили: места не существует."),
  ).toBeVisible();
  failures.write = false;
  await report.getByRole("button", { name: "Снять отметку" }).click();
  await expect(report.getByRole("status")).toHaveText("Отметка снята");
});

test("failed load can be retried and an ineligible reporter can still remove a mark", async ({
  page,
}) => {
  const { state, failures } = await mockPlace(page, 0);
  state.user_reported = true;
  failures.read = true;
  await page.goto("/?place=42");
  const report = page.getByRole("region", { name: "Существование места" });
  await expect(report.getByRole("alert")).toContainText(
    "Не удалось загрузить отметку",
  );
  failures.read = false;
  await report.getByRole("button", { name: "Повторить" }).click();
  await report.getByRole("button", { name: "Снять отметку" }).click();
  await expect(report.getByRole("status")).toHaveText("Отметка снята");
  await expect(
    report.getByRole("button", { name: "Места не существует", exact: true }),
  ).toBeDisabled();
});
