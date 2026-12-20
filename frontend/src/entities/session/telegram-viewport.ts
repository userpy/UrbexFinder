import {
  telegramLaunch,
  type TelegramEventHandler,
  type TelegramWindow,
} from "./telegram";

// Keep the request across React Strict Mode effect replays and route remounts.
// A new document (a new Mini App launch) gets its own request.
const initialized = new WeakSet<TelegramWindow>();
const sides = ["top", "right", "bottom", "left"] as const;

function pixels(value: number | undefined): number {
  return typeof value === "number" && Number.isFinite(value)
    ? Math.max(0, value)
    : 0;
}

function safely(action: () => void) {
  try {
    action();
  } catch {
    // A native bridge failure must not interrupt authentication or rendering.
  }
}

// Called only from a client effect. The SDK is loaded by the root layout.
export function mountTelegramViewport(win: TelegramWindow): () => void {
  let detach: (() => void) | undefined;
  let timer: number | undefined;
  let attempts = 0;

  function connect() {
    if (detach) return;
    const app = win.Telegram?.WebApp;
    if (
      !app ||
      typeof app.ready !== "function" ||
      !telegramLaunch(win).isMiniApp
    )
      return;

    const root = win.document.documentElement;
    const properties: string[] = [];
    const set = (name: string, value: number) => {
      if (!properties.includes(name)) properties.push(name);
      root.style.setProperty(name, `${value}px`);
    };
    const update = () => {
      root.dataset.telegramMiniApp = "true";
      root.dataset.telegramFullscreen = String(Boolean(app.isFullscreen));
      set(
        "--app-viewport-height",
        pixels(app.viewportHeight) || win.innerHeight,
      );
      for (const side of sides) {
        set(`--app-tg-safe-${side}`, pixels(app.safeAreaInset?.[side]));
        set(
          `--app-tg-content-safe-${side}`,
          pixels(app.contentSafeAreaInset?.[side]),
        );
      }
    };
    const expand = () => safely(() => app.expand?.());
    const failed: TelegramEventHandler = (event) => {
      if (event?.error !== "ALREADY_FULLSCREEN" && !app.isFullscreen) expand();
      update();
    };
    const subscriptions: [string, TelegramEventHandler][] = [
      ["viewportChanged", update],
      ["safeAreaChanged", update],
      ["contentSafeAreaChanged", update],
      ["fullscreenChanged", update],
      ["fullscreenFailed", failed],
    ];
    // Subscribe before requesting: a native client may reply immediately.
    for (const [event, handler] of subscriptions)
      safely(() => app.onEvent?.(event, handler));
    win.addEventListener("resize", update);
    detach = () => {
      for (const [event, handler] of subscriptions)
        safely(() => app.offEvent?.(event, handler));
      win.removeEventListener("resize", update);
      for (const property of properties) root.style.removeProperty(property);
      delete root.dataset.telegramMiniApp;
      delete root.dataset.telegramFullscreen;
    };
    win.clearTimeout(timer);
    update();

    if (initialized.has(win)) return;
    initialized.add(win);
    safely(() => app.ready?.());
    expand();
    // Version alone is insufficient: Desktop or older SDKs may lack the method.
    safely(() => {
      const major = Number(app.version?.split(".")[0]);
      const supported =
        Number.isFinite(major) &&
        major >= 8 &&
        (!app.isVersionAtLeast || app.isVersionAtLeast("8.0"));
      if (
        !supported ||
        typeof app.requestFullscreen !== "function" ||
        app.isFullscreen
      )
        return;
      try {
        app.requestFullscreen();
      } catch {
        expand();
      }
    });
    update();
  }

  function poll() {
    connect();
    // Covers delayed native bridge initialization without leaving a permanent timer.
    if (!detach && ++attempts < 30) timer = win.setTimeout(poll, 100);
  }
  // Capture also covers SDK loading after the bounded bridge polling has ended.
  win.addEventListener("load", connect, true);
  poll();
  return () => {
    win.clearTimeout(timer);
    win.removeEventListener("load", connect, true);
    detach?.();
  };
}
