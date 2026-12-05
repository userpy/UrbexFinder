import { test, expect } from "@playwright/test";

test("geolocation accepts coarse positions and allows retry after errors and stalled requests", async ({
  page,
}) => {
  await page.addInitScript(() => {
    let attempt = 0;
    const timers = new Map<number, ReturnType<typeof setTimeout>>();
    navigator.geolocation.clearWatch = (id) => {
      clearTimeout(timers.get(id));
      timers.delete(id);
    };
    navigator.geolocation.watchPosition = (success, error, options) => {
      if (!options?.enableHighAccuracy) {
        const id = 100 + attempt;
        if (options?.maximumAge !== 60000)
          throw new Error("Expected bounded cache age");
        if (attempt === 3 || attempt === 6)
          timers.set(
            id,
            setTimeout(
              () =>
                success({
                  coords: { latitude: 55.97, longitude: 37.41, accuracy: 500 },
                } as GeolocationPosition),
              0,
            ),
          );
        return id;
      }
      const id = ++attempt;
      if (options?.maximumAge !== 0)
        throw new Error("Expected a fresh high-accuracy request");
      timers.set(
        id,
        setTimeout(() => {
          if (id === 1) error?.({ code: 1 } as GeolocationPositionError);
          else if (id === 3) error?.({ code: 2 } as GeolocationPositionError);
          else if (id === 2 || id === 5) {
            success({
              coords: {
                latitude: 55.97,
                longitude: 37.41,
                accuracy: id === 2 ? 120000 : 25,
              },
            } as GeolocationPosition);
          }
          // Fourth request deliberately never resolves.
        }, 0),
      );
      return id;
    };
  });
  await page.route("https://telegram.org/js/telegram-web-app.js", (route) =>
    route.fulfill({ body: "" }),
  );
  await page.route("**/e2e-map-style.json", (route) =>
    route.fulfill({ json: { version: 8, sources: {}, layers: [] } }),
  );
  await page.route("**/api/**", (route) => {
    const path = new URL(route.request().url()).pathname;
    if (path === "/api/auth/me")
      return route.fulfill({ json: { user: null, csrf: null } });
    if (path === "/api/map")
      return route.fulfill({
        json: { type: "FeatureCollection", features: [], total: 0 },
      });
    return route.fulfill({ json: { items: [], total: 0 } });
  });
  await page.goto("/");
  const button = page.getByRole("button", {
    name: "Моё местоположение",
    exact: true,
  });
  const status = page.getByTestId("map-location-status");
  await button.click();
  await expect(status).toContainText("Доступ к местоположению запрещён");
  await expect(button).toBeEnabled();
  await button.click();
  await expect(status).toContainText("Местоположение определено");
  await expect(status).toContainText("±120.0 км");
  await expect(button).toBeEnabled();
  await expect(page.locator(".maplibregl-user-location-dot")).toBeVisible();
  await button.click();
  await expect(status).toContainText("±500 м");
  await button.click();
  await expect(status).toContainText("Определяем местоположение");
  await expect(button).toBeDisabled();
  // Native :disabled uses MapLibre's red denied-location icon.
  await expect(button).toHaveJSProperty("disabled", false);
  await expect(button).toHaveAttribute("aria-busy", "true");
  const background = await button
    .locator(".maplibregl-ctrl-icon")
    .evaluate((element) => getComputedStyle(element).backgroundImage);
  expect(background).not.toContain("%23f00");
  await expect(button).toBeEnabled({ timeout: 35000 });
  await expect(status).toContainText("Браузер не сообщил местоположение");
  await expect(status).toBeVisible();
  await expect(page.locator(".maplibregl-user-location-dot")).toBeVisible();
  await button.click();
  await expect(status).toContainText("Местоположение определено");
  await expect(status).toContainText("±25 м");
  await expect(page.locator(".maplibregl-user-location-dot")).toBeVisible();
  await expect(
    page.locator(".maplibregl-user-location-accuracy-circle"),
  ).toHaveCount(0);
  // A silent high-accuracy provider must also trigger the fallback.
  await button.click();
  await expect(status).toContainText("±500 м", { timeout: 12000 });
  await expect(button).toBeEnabled();
});
