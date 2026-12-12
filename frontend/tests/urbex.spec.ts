import { test, expect, Page } from "@playwright/test";

// Map tiles, Telegram SDK and geocoding use fixtures; place, moderation and route APIs
// use the real test database and storage. MapLibre still exercises real WebGL.
test.beforeEach(async ({ page }) => {
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ contentType: "application/javascript", body: "" }),
  );
  await page.route("**/e2e-map-style.json", (route) =>
    route.fulfill({
      json: {
        version: 8,
        sources: {},
        layers: [
          {
            id: "background",
            type: "background",
            paint: { "background-color": "#172128" },
          },
        ],
      },
    }),
  );
});
async function dragPlaceMarker(page: Page) {
  const marker = page.getByLabel("Переместить точку места");
  await expect(marker).toBeVisible();
  const box = (await marker.boundingBox())!;
  await page.mouse.move(box.x + box.width / 2, box.y + box.height / 2);
  await page.mouse.down();
  await page.mouse.move(box.x + box.width / 2 + 40, box.y + box.height / 2 + 20, {steps:10});
  await page.mouse.up();
}
async function login(page: Page, role = "moderator") {
  await page.goto("/login");
  await page.getByRole("button", { name: "Логин и пароль", exact: true }).click();
  await page
    .getByLabel("Email", { exact: true })
    .fill(`${role}@e2e.example.com`);
  await page
    .getByLabel("Пароль", { exact: true })
    .fill("e2e-only-password-12345");
  await page.getByRole("button", { name: "Войти", exact: true }).click();
  await expect(page).toHaveURL(/\/account$/);
}

test("guest map covers all pages; search, empty state and selection", async ({
  page,
}) => {
  await page.goto("/");
  await expect(page.locator(".map-canvas")).toBeVisible();
  await expect(page.locator(".map-label")).toContainText("65 в области");
  await expect(page.locator(".place-row")).toHaveCount(30);
  await expect(
    page
      .locator(".place-row")
      .first()
      .locator('[data-category-icon="industry"]'),
  ).toBeVisible();
  await page.getByRole("button", { name: "Далее →" }).click();
  await expect(page.locator(".pager")).toContainText("2 / 3");
  await expect(page.locator(".map-label")).toContainText("65 в области");
  await page.locator(".place-row").first().click();
  await expect(page.locator(".detail h2")).toContainText("Тестовая башня");
  await expect(
    page.locator(".detail").getByRole("link", { name: "Войдите", exact: true }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Закрыть карточку" }).click();
  await page.getByLabel("Поиск мест").fill("ничегоненайдено");
  await expect(page.getByText("Здесь пока тихо")).toBeVisible();
  await page.getByLabel("Поиск мест").fill("башня");
  await expect(page.locator(".place-row")).toHaveCount(30);
});

for (const launchMode of ["sdk", "desktop-url", "desktop-reload", "desktop-delayed", "desktop-navigation"]) {
test(`Telegram Mini App signs in automatically: ${launchMode}`, async ({ page }) => {
  const telegramInitData = "signed-telegram-mini-app-data";
  const user = {
    id: 987,
    email: null,
    name: "Telegram исследователь",
    role: "user" as const,
    blocked: false,
  };
  let receivedInitData = "";
  if (launchMode === "sdk") await page.addInitScript((initData) => {
    Object.defineProperty(window, "Telegram", {
      configurable: true,
      value: { WebApp: { initData, ready: () => {} } },
    });
  }, telegramInitData);
  if (launchMode === "desktop-reload") await page.addInitScript((initData) => {
    sessionStorage.setItem("__telegram__initParams", JSON.stringify({ tgWebAppData: initData, tgWebAppPlatform: "tdesktop" }));
  }, telegramInitData);
  await page.route("**/api/auth/telegram/mini-app", async (route) => {
    receivedInitData = (
      route.request().postDataJSON() as { init_data: string }
    ).init_data;
    await route.fulfill({
      json: { user, csrf: "mini-app-csrf" },
    });
  });
  if (launchMode === "desktop-delayed") await page.addInitScript((initData) => {
    // The native bridge exists before Telegram's SDK delivers initData.
    Object.defineProperty(window, "TelegramWebviewProxy", {
      configurable: true,
      value: { postEvent: () => {} },
    });
    setTimeout(() => {
      Object.defineProperty(window, "Telegram", {
        configurable: true,
        value: { WebApp: { initData, platform: "tdesktop", ready: () => {} } },
      });
    }, 1200);
  }, telegramInitData);
  if (launchMode === "desktop-navigation") await page.addInitScript(() => {
    history.replaceState(null, "", location.pathname);
  });
  let sessionRequests = 0;
  await page.route("**/api/auth/me", (route) => {
    sessionRequests += 1;
    return route.fulfill({
      json:
        sessionRequests === 1
          ? { user: null, csrf: null }
          : { user, csrf: "mini-app-csrf" },
    });
  });

  await page.goto(["desktop-url", "desktop-navigation"].includes(launchMode) ? `/#tgWebAppData=${encodeURIComponent(telegramInitData)}&tgWebAppPlatform=tdesktop` : "/");

  await expect(
    page.getByRole("link", { name: "Telegram исследователь" }),
  ).toBeVisible();
  expect(receivedInitData).toBe(telegramInitData);
  await page.getByRole("link", { name: "Telegram исследователь" }).click();
  await expect(page.getByRole("heading", { name: user.name })).toBeVisible();
  await expect(page.getByRole("button", { name: "Выйти", exact: true })).toHaveCount(0);
});
}

test("place detail copies a link that opens the selected place", async ({
  page,
}) => {
  await page.addInitScript(() => {
    let copiedText = "";
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: async (text: string) => {
          copiedText = text;
        },
        readText: async () => copiedText,
      },
    });
  });
  await page.goto("/");
  await page.locator(".place-row").first().click();
  const placeName = (await page.locator(".detail h2").textContent())!.trim();
  await page.getByRole("button", { name: "Во весь экран" }).click();
  const shareButton = page.getByRole("button", { name: "Поделиться местом" });
  await expect(shareButton).toBeVisible();
  await shareButton.click();
  const copiedLinkNotice = page
    .getByRole("status")
    .filter({ hasText: "Ссылка скопирована" });
  await expect(copiedLinkNotice).toBeVisible();
  await expect(copiedLinkNotice).toHaveClass("coordinate-copy-toast");

  const copiedUrl = new URL(
    await page.evaluate(() => navigator.clipboard.readText()),
  );
  expect(copiedUrl.pathname).toBe("/");
  expect(copiedUrl.searchParams.get("place")).toMatch(/^\d+$/);
  await page.goto(`${copiedUrl.pathname}${copiedUrl.search}`);
  const sharedCard = page.locator("dialog.place-fullscreen");
  await expect(sharedCard).toBeVisible();
  await expect(sharedCard.locator(".detail h2")).toHaveText(placeName);
  const copyCoordinates = sharedCard.getByRole("button", {
    name: "Скопировать координаты",
  });
  await expect(copyCoordinates).toBeVisible();
  await expect(copyCoordinates).not.toContainText("Скопировать");
  await copyCoordinates.click();
  const copiedNotice = page
    .getByRole("status")
    .filter({ hasText: "Скопировано" });
  await expect(copiedNotice).toBeVisible();
  await expect(sharedCard.locator(".coords")).toHaveCSS("font-weight", "700");
  expect(await page.evaluate(() => navigator.clipboard.readText())).toMatch(
    /^-?\d+(?:\.\d+)?, -?\d+(?:\.\d+)?$/,
  );
  await expect(copiedNotice).toBeHidden({ timeout: 3000 });
  await expect(
    sharedCard.getByRole("button", { name: "Поделиться местом" }),
  ).toBeVisible();
  await sharedCard.getByRole("button", { name: "Закрыть" }).click();
  await expect(sharedCard).not.toBeVisible();
});

test("registration → submission → moderator approval → map → persistent itinerary", async ({
  page,
  browser,
}) => {
  const unique = Date.now();
  const name = `Фабрика E2E ${unique}`;
  await page.goto("/login");
  await page.getByRole("button", { name: "Логин и пароль", exact: true }).click();
  await page.getByRole("link", { name: "Регистрация", exact: true }).click();
  await expect(page).toHaveURL(/\/register$/);
  await page.getByRole("button", { name: "Логин и пароль", exact: true }).click();
  await page.getByLabel("Имя", { exact: true }).fill("Исследователь E2E");
  await page
    .getByLabel("Email", { exact: true })
    .fill(`reader${unique}@example.com`);
  await page
    .getByLabel("Пароль", { exact: true })
    .fill("e2e-reader-password-12345");
  await page.getByRole("button", { name: "Создать аккаунт" }).click();
  await expect(page).toHaveURL(/\/account$/);
  await page.goto("/submit");
  await page.getByLabel("Название", { exact: true }).fill(name);
  await page
    .getByLabel("Описание", { exact: true })
    .fill(
      "Историческая фабрика для проверки полного пользовательского сценария.",
    );
  await dragPlaceMarker(page);
  await page.getByRole("button", { name: "Категория Выберите категорию", exact: true }).click();
  await page.getByRole("option", { name: "Промышленность", exact: true }).click();
  await page.route("**/api/geocode/reverse?*", (route) =>
    route.fulfill({ json: { region: "Москва", address: "Москва, Тестовая улица, 1" } }),
  );
  await page.getByRole("button", { name: "Определить адрес по координатам" }).click();
  await expect(page.getByText("Москва, Тестовая улица, 1", { exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Отправить на проверку" }).click();
  await expect(
    page.getByRole("heading", { name: "Заявка отправлена" }),
  ).toBeVisible();
  const userPlaces = await (await page.request.get("/api/me/places")).json();
  const id = userPlaces.items.find((p: { name: string }) => p.name === name).id;
  const moderatorContext = await browser.newContext({
    baseURL: "http://localhost:3101",
  });
  const moderator = await moderatorContext.newPage();
  await moderator.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ contentType: "application/javascript", body: "" }),
  );
  await moderator.route("**/e2e-map-style.json", (route) =>
    route.fulfill({ json: { version: 8, sources: {}, layers: [] } }),
  );
  await login(moderator);
  await moderator.goto("/admin");
  await moderator
    .getByRole("button", { name: "Очередь мест", exact: true })
    .click();
  await moderator.getByRole("button").filter({ hasText: name }).click();
  await expect(
    moderator.getByRole("button", { name: "Отклонить", exact: true }),
  ).toBeDisabled();
  await moderator
    .getByRole("button", { name: "Опубликовать", exact: true })
    .click();
  await expect(moderator.locator(".admin-inspector")).toHaveCount(0);
  await page.goto("/");
  await page.getByLabel("Поиск мест").fill(String(unique));
  await page.getByLabel("Поиск мест").press("Escape");
  await expect(page.locator(".map-label")).toContainText("1 в области");
  await page.locator(".place-row").filter({ hasText: name }).click();
  await expect(page.getByRole("button", {name:"Сохранить отзыв"})).toHaveCount(0);
  await expect(page.locator('.detail input[type="file"]')).toHaveCount(0);
  await page.getByRole("button", {name:"Добавить в маршрутный лист", exact:true}).click();
  await expect(page.getByRole("status").filter({ hasText: "Добавлено в маршрут" })).toBeVisible();
  await expect(page).toHaveURL(/\/$/);
  await page.reload();
  await page.goto("/routes");
  await expect(page.locator(".route-stop h3")).toHaveText(name);
  await page.goto("/account");
  await expect(page.getByRole("button", { name: "Избранное", exact: true })).toHaveCount(0);
  await page.getByText("Мои места", { exact: true }).click();
  await expect(page.getByRole("table", { name: "Мои места", exact: true }).getByRole("cell", { name, exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await expect(
    page.getByRole("link", { name: "Войти в аккаунт" }),
  ).toBeVisible();
  expect((await page.request.get(`/api/places/${id}/itinerary`)).status()).toBe(
    401,
  );
  await moderatorContext.close();
});

test("mobile list, map and bottom detail panel", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/");
  await expect(page.locator(".place-row").first()).toBeVisible();
  await page.getByRole("button", { name: "Карта", exact: true }).click();
  await expect(page.locator(".map-canvas canvas")).toBeVisible();
  await expect(page.locator(".catalog")).not.toBeVisible();
  await page.getByRole("button", { name: "Список", exact: true }).click();
  await page.locator(".place-row").first().click();
  await expect(page.locator(".detail h2")).toBeVisible();
  const bounds = await page.locator(".detail").boundingBox();
  expect(bounds?.width).toBe(390);
  await page.screenshot({ path: "test-results/mobile-detail.png" });
});

test("map provider failure keeps public list usable", async ({ page }) => {
  await page.route("**/e2e-map-style.json", (route) => route.abort());
  await page.goto("/");
  await expect(
    page.getByText("Карта недоступна", { exact: true }),
  ).toBeVisible();
  await expect(page.locator(".place-row")).toHaveCount(30);
  await page.locator(".place-row").first().click();
  await expect(page.locator(".detail h2")).toBeVisible();
});

test("guest admin access is blocked in UI and API", async ({ page }) => {
  await page.goto("/admin");
  await expect(
    page.getByRole("heading", { name: "Доступ ограничен" }),
  ).toBeVisible();
  expect((await page.request.get("/api/admin/users")).status()).toBe(401);
});

test("moderator cannot manage users; administrator sees categories and can read audit", async ({
  page,
}) => {
  await login(page);
  await page.goto("/admin");
  await expect(
    page.getByRole("button", { name: "Пользователи", exact: true }),
  ).toHaveCount(0);
  expect((await page.request.get("/api/admin/users")).status()).toBe(403);
  await page.goto("/account");
  await page.getByRole("button", { name: "Выйти", exact: true }).click();
  await login(page, "admin");
  await page.goto("/admin");
  await page.getByRole("button", { name: "Категории", exact: true }).click();
  await expect(
    page.getByRole("button").filter({ hasText: "Промышленность" }),
  ).toBeVisible();
  const audit = await page.request.get("/api/admin/audit");
  expect(audit.status()).toBe(200);
  expect(Array.isArray((await audit.json()).items)).toBe(true);
});

test("description matches outside viewport appear in suggestions and open on map", async ({ page }) => {
  await page.goto("/");
  await expect(page.locator(".map-label")).toContainText(/6[56] в области/);
  await page.getByLabel("Поиск мест").fill("Кувин");
  const suggestion = page.locator("#search-suggestions button").filter({ hasText: "Войсковая часть за пределами карты" });
  await expect(suggestion.locator("mark")).toHaveText("Кувин");
  await expect(page.locator(".place-row")).toHaveCount(1);
  await suggestion.click();
  await expect(page.locator(".detail h2")).toContainText("Войсковая часть за пределами карты");
  await expect(page.locator(".map-label")).toContainText("1 в области");
});

test("staff opens place dialog and saves description without republishing", async ({ page }) => {
  await login(page, "admin");
  await page.goto("/admin");
  await page.getByRole("button", { name: "Все места", exact: true }).click();
  await page.locator(".table-row").first().click();
  const dialog = page.getByRole("dialog");
  await expect(dialog).toBeVisible();
  const description = "Новое описание места для проверки редактирования.";
  await dialog.getByLabel("Описание места").fill(description);
  await dragPlaceMarker(page);
  const savedLatitude = await dialog.getByLabel("Широта", {exact:true}).inputValue();
  await page.route("**/api/admin/geocode/reverse?*", route => route.fulfill({json:{address:"Новый адрес, Александров"}}));
  await dialog.getByRole("button", {name:"Обновить адрес по координатам"}).click();
  await expect(dialog.getByRole("textbox", { name: "Адрес", exact: true })).toHaveValue("Новый адрес, Александров");
  await dialog.getByRole("button", { name: "Сохранить изменения", exact: true }).click();
  await expect(dialog.getByRole("status").filter({ hasText: "Изменения сохранены" })).toBeVisible();
  await dialog.getByRole("button", { name: "Закрыть ×" }).click();
  await page.locator(".table-row").first().click();
  await expect(page.getByLabel("Описание места")).toHaveValue(description);
  await expect(page.getByLabel("Широта", {exact:true})).toHaveValue(savedLatitude);
  await expect(page.getByRole("textbox", { name: "Адрес", exact: true })).toHaveValue("Новый адрес, Александров");
  await page.keyboard.press("Escape");
  await expect(page.getByRole("dialog")).toHaveCount(0);
});

test("personal itinerary adds a place and persists visited status", async ({page}) => {
  await login(page,"admin");
  await page.goto("/");
  await page.locator(".place-row").first().click();
  await page.getByRole("button",{name:"Добавить в маршрутный лист",exact:true}).click();
  await expect(page.getByRole("status").filter({ hasText: "Добавлено в маршрут" })).toBeVisible();
  await expect(page.getByRole("button",{name:"Удалить из маршрутного листа",exact:true})).toBeVisible();
  await page.goto("/routes");
  await expect(page.locator(".route-editor")).toBeVisible();
  await expect(page.locator(".route-stop")).toHaveCount(1);
  await page.locator(".route-settings-toggle").click();
  await page.getByLabel("Название маршрута", {exact:true}).fill("Поездка E2E");
  await expect(page.getByLabel("Заметка к месту")).toHaveCount(0);
  await page.getByRole("button", { name: "Статус точки: Планирую", exact: true }).click();
  await page.getByRole("option", { name: "Посетил", exact: true }).click();
  await page.getByRole("button",{name:"Сохранить маршрут",exact:true}).click();
  await expect(page.getByRole("status")).toHaveText("Сохранено");
  await page.reload();
  await expect(page.getByRole("heading", { name: "Поездка E2E", exact: true })).toBeVisible();
  await expect(page.getByLabel("Заметка к месту")).toHaveCount(0);
  await expect(page.getByRole("button", { name: "Статус точки: Посетил", exact: true })).toBeVisible();
  await page.locator(".route-stop h3 button").click();
  await expect(page.locator(".detail")).toBeVisible();
});

test("itinerary share copies a public read-only link", async ({page}) => {
  await page.addInitScript(() => {
    let copiedText = "";
    Object.defineProperty(navigator, "clipboard", {
      configurable: true,
      value: {
        writeText: async (text: string) => {
          copiedText = text;
        },
        readText: async () => copiedText,
      },
    });
  });
  await login(page, "admin");
  await page.goto("/routes");
  await expect(page.locator(".route-editor")).toBeVisible();
  await page.getByRole("button", { name: "Поделиться маршрутом" }).click();
  await expect(page.getByRole("status")).toContainText("Ссылка скопирована");

  const copiedUrl = new URL(
    await page.evaluate(() => navigator.clipboard.readText()),
  );
  expect(copiedUrl.pathname).toBe("/routes/share");
  expect(copiedUrl.searchParams.get("token")).toBeTruthy();
  await page.goto(`${copiedUrl.pathname}${copiedUrl.search}`);
  await expect(page.getByText("Маршрут для просмотра")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Поделиться маршрутом" }),
  ).toHaveCount(0);
});
