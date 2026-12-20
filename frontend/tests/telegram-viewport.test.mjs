import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";

async function moduleUrl(file) {
  let source = await readFile(new URL(file, import.meta.url), "utf8");
  if (file.endsWith("telegram-viewport.ts"))
    source = source.replace(
      '"./telegram"',
      JSON.stringify(await moduleUrl("../src/entities/session/telegram.ts")),
    );
  const { outputText } = ts.transpileModule(source, {
    compilerOptions: {
      module: ts.ModuleKind.ESNext,
      target: ts.ScriptTarget.ES2022,
    },
  });
  return `data:text/javascript;base64,${Buffer.from(outputText).toString("base64")}`;
}
// Importing the module without window also checks the SSR boundary.
const { mountTelegramViewport } = await import(
  await moduleUrl("../src/entities/session/telegram-viewport.ts")
);

function fixture(overrides = {}) {
  const calls = [];
  const events = new Map();
  const styles = new Map();
  const app = {
    platform: "android",
    version: "8.0",
    viewportHeight: 700,
    ready: () => calls.push("ready"),
    expand: () => calls.push("expand"),
    requestFullscreen: () => calls.push("fullscreen"),
    onEvent: (event, handler) => events.set(event, handler),
    offEvent: (event, handler) => {
      assert.equal(events.get(event), handler);
      events.delete(event);
    },
    ...overrides,
  };
  const win = Object.assign(new EventTarget(), {
    Telegram: { WebApp: app },
    location: { href: "https://example.com/" },
    innerHeight: 800,
    setTimeout,
    clearTimeout,
    document: {
      documentElement: {
        dataset: {},
        style: {
          setProperty: (key, value) => styles.set(key, value),
          removeProperty: (key) => styles.delete(key),
        },
      },
    },
  });
  return { win, app, calls, events, styles };
}

test("ordered launch only once across effect cleanup/remount; subscriptions and CSS are cleaned up", () => {
  const { win, calls, events, styles } = fixture();
  const cleanup = mountTelegramViewport(win);
  assert.deepEqual(calls, ["ready", "expand", "fullscreen"]);
  assert.equal(events.size, 5);
  cleanup();
  assert.equal(events.size, 0);
  assert.equal(styles.size, 0);
  const cleanupAgain = mountTelegramViewport(win);
  assert.deepEqual(calls, ["ready", "expand", "fullscreen"]);
  assert.equal(events.size, 5);
  cleanupAgain();
});

test("unsupported versions, missing method and already fullscreen only expand", () => {
  for (const overrides of [
    { version: "7.10" },
    { version: undefined },
    { requestFullscreen: undefined },
    { isVersionAtLeast: () => false },
    { isFullscreen: true },
  ]) {
    const { win, calls } = fixture(overrides);
    const cleanup = mountTelegramViewport(win);
    assert.deepEqual(calls, ["ready", "expand"]);
    cleanup();
  }
});

test("failure falls back to expand; ALREADY_FULLSCREEN and user exit do not retry", () => {
  const { win, app, calls, events } = fixture();
  const cleanup = mountTelegramViewport(win);
  events.get("fullscreenFailed")({ error: "UNSUPPORTED" });
  assert.deepEqual(calls, ["ready", "expand", "fullscreen", "expand"]);
  events.get("fullscreenFailed")({ error: "ALREADY_FULLSCREEN" });
  app.isFullscreen = true;
  events.get("fullscreenChanged")();
  assert.equal(win.document.documentElement.dataset.telegramFullscreen, "true");
  app.isFullscreen = false;
  events.get("fullscreenChanged")();
  assert.equal(
    win.document.documentElement.dataset.telegramFullscreen,
    "false",
  );
  assert.equal(calls.length, 4);
  cleanup();
});

test("synchronous native failure does not escape into authentication", () => {
  const { win, calls } = fixture({
    requestFullscreen: () => {
      throw Error("unsupported");
    },
  });
  const cleanup = mountTelegramViewport(win);
  assert.deepEqual(calls, ["ready", "expand", "expand"]);
  cleanup();
});

test("SDK viewport and both safe areas update, including cleared and invalid values", () => {
  const { win, app, events, styles } = fixture();
  const cleanup = mountTelegramViewport(win);
  app.viewportHeight = 420;
  app.safeAreaInset = { top: 24, bottom: 20, left: 10 };
  app.contentSafeAreaInset = { top: 56, right: 12 };
  events.get("viewportChanged")();
  assert.equal(styles.get("--app-viewport-height"), "420px");
  assert.equal(styles.get("--app-tg-safe-top"), "24px");
  assert.equal(styles.get("--app-tg-content-safe-top"), "56px");
  app.safeAreaInset = { top: -1, bottom: NaN };
  app.contentSafeAreaInset = {};
  events.get("safeAreaChanged")();
  events.get("contentSafeAreaChanged")();
  assert.equal(styles.get("--app-tg-safe-top"), "0px");
  assert.equal(styles.get("--app-tg-safe-bottom"), "0px");
  assert.equal(styles.get("--app-tg-content-safe-top"), "0px");
  cleanup();
});

test("ordinary browser does not call SDK or change layout", () => {
  const { win, calls, styles } = fixture({ platform: "unknown" });
  const cleanup = mountTelegramViewport(win);
  assert.deepEqual(calls, []);
  assert.equal(styles.size, 0);
  cleanup();
});

test("SDK loaded after mount connects on load, but never after cleanup", () => {
  const { win, app, calls } = fixture();
  delete win.Telegram;
  const cleanup = mountTelegramViewport(win);
  assert.deepEqual(calls, []);
  win.Telegram = { WebApp: app };
  win.dispatchEvent(new Event("load"));
  assert.deepEqual(calls, ["ready", "expand", "fullscreen"]);
  cleanup();
  win.dispatchEvent(new Event("load"));
  assert.equal(calls.length, 3);
});
