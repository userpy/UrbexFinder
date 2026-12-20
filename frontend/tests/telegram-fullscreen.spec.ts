import { test, expect, type Page } from "@playwright/test";
import type {
  TelegramWindow,
  TelegramEventHandler,
} from "../src/entities/session/telegram";

type TestWindow = TelegramWindow & {
  installTelegram: () => void;
  telegramCalls: string[];
  emitTelegram: (event: string, data?: { error: string }) => void;
};

async function setup(
  page: Page,
  config: {
    version?: string;
    platform?: string;
    delay?: number;
    missingMethod?: boolean;
  } = {},
) {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  page.on("console", (message) => {
    if (message.type() === "error") errors.push(message.text());
  });
  await page.addInitScript((config) => {
    const win = window as unknown as TestWindow;
    const events = new Map<string, Set<TelegramEventHandler>>();
    win.telegramCalls = [];
    win.emitTelegram = (event, data) =>
      events.get(event)?.forEach((fn) => fn(data));
    if (config.delay) win.TelegramWebviewProxy = { postEvent: () => {} };
    win.installTelegram = () => {
      win.Telegram = {
        WebApp: {
          version: config.version ?? "8.0",
          platform: config.platform ?? "android",
          initData: config.platform === "unknown" ? "" : "signed-mini-app-data",
          viewportHeight: 780,
          safeAreaInset: { top: 24, bottom: 20, left: 0, right: 0 },
          contentSafeAreaInset: { top: 56, bottom: 0, left: 0, right: 0 },
          isFullscreen: false,
          ready: () => {
            win.telegramCalls.push("ready");
          },
          expand: () => {
            win.telegramCalls.push("expand");
          },
          requestFullscreen: config.missingMethod
            ? undefined
            : () => {
                win.telegramCalls.push("fullscreen");
              },
          onEvent: (event, handler) => {
            if (!events.has(event)) events.set(event, new Set());
            events.get(event)!.add(handler);
          },
          offEvent: (event, handler) => {
            events.get(event)?.delete(handler);
          },
        },
      };
    };
  }, config);
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({
      contentType: "application/javascript",
      body: config.delay
        ? `setTimeout(window.installTelegram, ${config.delay})`
        : "window.installTelegram()",
    }),
  );
  // Exercise real MapLibre/WebGL with a local, empty style and no tile requests.
  await page.route(
    (url) =>
      url.pathname.endsWith(".json") ||
      (url.hostname !== "localhost" && url.hostname !== "telegram.org"),
    (route) => route.fulfill({ json: { version: 8, sources: {}, layers: [] } }),
  );
  let authorized = false;
  let receivedInitData = "";
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/telegram/mini-app") {
      receivedInitData = route.request().postDataJSON().init_data;
      authorized = true;
      return route.fulfill({ json: { csrf: "test-csrf" } });
    }
    if (path === "/api/auth/me")
      return route.fulfill({
        json: {
          user: authorized
            ? {
                id: 1,
                name: "Исследователь",
                role: "user",
                blocked: false,
                email: null,
              }
            : null,
          csrf: authorized ? "test-csrf" : null,
        },
      });
    if (path === "/api/map")
      return route.fulfill({
        json: { type: "FeatureCollection", features: [], total: 0 },
      });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
  return { errors, initData: () => receivedInitData };
}

test("Menu Button launch: fullscreen, safe areas, map resize, navigation and Telegram auth", async ({
  page,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  const result = await setup(page, { delay: 600 });
  await page.goto("/#tgWebAppPlatform=android&tgWebAppVersion=8.0");
  await expect(page.getByRole("link", { name: "Исследователь" })).toBeVisible();
  expect(result.initData()).toBe("signed-mini-app-data");
  expect(
    await page.evaluate(() => (window as unknown as TestWindow).telegramCalls),
  ).toEqual(["ready", "expand", "fullscreen"]);
  await page
    .locator(".mobile-switch")
    .getByRole("button", { name: "Карта", exact: true })
    .click();
  const map = page.locator(".map-canvas");
  await expect(map.locator("canvas")).toBeVisible();
  // 780 viewport - 80 top - 20 bottom - 56 header - 56 mobile controls.
  await expect(map).toHaveCSS("height", "568px");
  await expect(page.locator(".header")).toHaveJSProperty("offsetTop", 80);
  await page.evaluate(() => {
    const win = window as unknown as TestWindow;
    const app = win.Telegram!.WebApp!;
    app.isFullscreen = true;
    app.viewportHeight = 600;
    app.safeAreaInset = { top: 0, bottom: 10, left: 20, right: 20 };
    app.contentSafeAreaInset = { top: 40 };
    for (const event of [
      "fullscreenChanged",
      "viewportChanged",
      "safeAreaChanged",
      "contentSafeAreaChanged",
    ])
      win.emitTelegram(event);
  });
  await expect(page.locator("html")).toHaveAttribute(
    "data-telegram-fullscreen",
    "true",
  );
  await expect(map).toHaveCSS("height", "438px");
  await expect(map).toHaveCSS("width", "350px");
  await expect(map.locator("canvas")).toHaveCSS("height", "438px");
  await page.getByRole("link", { name: "Исследователь" }).click();
  await expect(page).toHaveURL(/\/account$/);
  await page.locator(".brand").click();
  await expect(page.locator(".explorer")).toBeVisible();
  expect(
    await page.evaluate(() => (window as unknown as TestWindow).telegramCalls),
  ).toEqual(["ready", "expand", "fullscreen"]);
  expect(result.errors).toEqual([]);
});

for (const config of [{ version: "7.10" }, { missingMethod: true }]) {
  test(`expand fallback: ${JSON.stringify(config)}`, async ({ page }) => {
    const result = await setup(page, config);
    await page.goto("/");
    await expect(page.locator("html")).toHaveAttribute(
      "data-telegram-mini-app",
      "true",
    );
    expect(
      await page.evaluate(() => (window as unknown as TestWindow).telegramCalls),
    ).toEqual(["ready", "expand"]);
    expect(result.errors).toEqual([]);
  });
}

test("Desktop refusal falls back; fullscreen exit never triggers a new request", async ({
  page,
}) => {
  const result = await setup(page, { platform: "tdesktop" });
  await page.goto("/");
  await expect(page.locator("html")).toHaveAttribute(
    "data-telegram-mini-app",
    "true",
  );
  await page.evaluate(() =>
    (window as unknown as TestWindow).emitTelegram("fullscreenFailed", {
      error: "UNSUPPORTED",
    }),
  );
  expect(
    await page.evaluate(() => (window as unknown as TestWindow).telegramCalls),
  ).toEqual(["ready", "expand", "fullscreen", "expand"]);
  await page.evaluate(() => {
    const win = window as unknown as TestWindow;
    win.Telegram!.WebApp!.isFullscreen = false;
    win.emitTelegram("fullscreenChanged");
    win.emitTelegram("fullscreenFailed", { error: "ALREADY_FULLSCREEN" });
  });
  expect(
    await page.evaluate(() => (window as unknown as TestWindow).telegramCalls),
  ).toHaveLength(4);
  // No desktop min-height of 540px overflowing a short Telegram window.
  await page.evaluate(() => {
    const win = window as unknown as TestWindow;
    win.Telegram!.WebApp!.viewportHeight = 400;
    win.emitTelegram("viewportChanged");
  });
  await expect(page.locator(".explorer")).toHaveCSS("height", "252px");
  expect(result.errors).toEqual([]);
});

test("ordinary browser retains the original layout and never requests fullscreen", async ({
  page,
}) => {
  const result = await setup(page, { platform: "unknown" });
  await page.goto("/");
  await expect(
    page.getByRole("link", { name: "Войти", exact: true }),
  ).toBeVisible();
  await expect(page.locator("html")).not.toHaveAttribute(
    "data-telegram-mini-app",
  );
  expect(
    await page.evaluate(() => (window as unknown as TestWindow).telegramCalls),
  ).toEqual([]);
  await expect(page.locator(".map-canvas")).toBeVisible();
  expect(result.errors).toEqual([]);
});
