import { test, expect, type Page } from "@playwright/test";

async function setup(page: Page, role = "admin", initialEnabled = true) {
  let enabled = initialEnabled;
  const updates: boolean[] = [];
  const renovationRequests: string[] = [];
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ body: "" }),
  );
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me")
      return route.fulfill({
        json: {
          user: { id: 1, name: "Администратор", role },
          csrf: "test-csrf",
        },
      });
    if (path === "/api/admin/features/renovation") {
      enabled = route.request().postDataJSON().enabled;
      updates.push(enabled);
      return route.fulfill({ json: { renovation: enabled } });
    }
    if (path === "/api/features" || path === "/api/admin/features")
      return route.fulfill({ json: { renovation: enabled } });
    if (path.startsWith("/api/renovation/")) renovationRequests.push(path);
    return route.fulfill({ json: { items: [], total: 0 } });
  });
  return { updates, renovationRequests };
}

test("administrator can disable and re-enable renovation across page reloads", async ({
  page,
}) => {
  const { updates } = await setup(page);
  await page.goto("/admin");
  await page
    .getByRole("button", { name: "Дополнительный функционал", exact: true })
    .click();
  const toggle = page.getByRole("switch", { name: "Выселенки", exact: true });
  await expect(toggle).toBeChecked();
  await toggle.click();
  await expect(toggle).not.toBeChecked();
  await expect(page.getByRole("status")).toContainText("выключен");
  await expect(
    page.getByRole("link", { name: "Выселенки", exact: true }),
  ).toHaveCount(0);
  await page.reload();
  await page
    .getByRole("button", { name: "Дополнительный функционал", exact: true })
    .click();
  await expect(toggle).not.toBeChecked();
  await toggle.click();
  await expect(toggle).toBeChecked();
  await expect(
    page.getByRole("link", { name: "Выселенки", exact: true }),
  ).toBeVisible();
  expect(updates).toEqual([false, true]);
});

test("disabled renovation cannot be opened directly", async ({ page }) => {
  const { renovationRequests } = await setup(page, "user", false);
  await page.goto("/renovation");
  await expect(
    page.getByRole("heading", { name: "Раздел «Выселенки» отключён" }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Выселенки", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("link", { name: "Вернуться на карту" }),
  ).toBeVisible();
  expect(renovationRequests).toEqual([]);
});

test("moderator cannot see additional feature controls", async ({ page }) => {
  await setup(page, "moderator");
  await page.goto("/admin");
  await expect(
    page.getByRole("heading", { name: "Обзор", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", {
      name: "Дополнительный функционал",
      exact: true,
    }),
  ).toHaveCount(0);
});

test("failed setting update keeps the current state and can be retried", async ({
  page,
}) => {
  await setup(page);
  await page.goto("/admin");
  await page
    .getByRole("button", { name: "Дополнительный функционал", exact: true })
    .click();
  await page.route("**/api/admin/features/renovation", (route) =>
    route.fulfill({
      status: 503,
      json: { detail: "Не удалось сохранить настройку" },
    }),
  );
  const toggle = page.getByRole("switch", { name: "Выселенки", exact: true });
  await toggle.click();
  await expect(
    page
      .getByRole("region", { name: "Настройки дополнительного функционала" })
      .getByRole("alert"),
  ).toContainText("Не удалось сохранить настройку");
  await expect(toggle).toBeChecked();
  await expect(
    page.getByRole("link", { name: "Выселенки", exact: true }),
  ).toBeVisible();
  await page.unroute("**/api/admin/features/renovation");
  await toggle.click();
  await expect(toggle).not.toBeChecked();
});
