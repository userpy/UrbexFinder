let csrf: string | null = null;
export function setCsrf(value: string | null) {
  csrf = value;
}
async function request(path: string, init: RequestInit = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.body && !(init.body instanceof FormData))
    headers.set("Content-Type", "application/json");
  if (csrf) headers.set("X-CSRF-Token", csrf);
  const response = await fetch(`/api${path}`, {
    ...init,
    headers,
    credentials: "same-origin",
    cache: "no-store",
  });
  if (!response.ok) {
    const raw = await response.text().catch(() => "");
    let detail = `Сервис недоступен (${response.status})`;
    try {
      const data = JSON.parse(raw) as { detail?: unknown };
      if (typeof data.detail === "string" && data.detail.trim()) {
        detail = data.detail;
      }
    } catch {
      /* non-JSON gateway/proxy error */
    }
    throw new Error(detail);
  }
  return response;
}
export async function api<T>(path: string, init: RequestInit = {}): Promise<T> {
  return (await request(path, init)).json();
}

export type StreamEvent<T> =
  | { type: "progress"; phase: string }
  | { type: "report"; phase: string; report: T }
  | { type: "complete"; report: T };

export async function apiStream<T>(
  path: string,
  onEvent: (event: StreamEvent<T>) => void,
  init: RequestInit = {},
): Promise<void> {
  const headers = new Headers(init.headers);
  headers.set("Accept", "application/x-ndjson");
  const response = await request(path, { ...init, headers });
  // Keep compatibility with cached JSON responses and older API deployments.
  if (!response.headers.get("content-type")?.includes("application/x-ndjson")) {
    onEvent({ type: "complete", report: await response.json() as T });
    return;
  }
  const reader = response.body?.getReader();
  if (!reader) throw new Error("Не удалось прочитать отчёт");
  const decoder = new TextDecoder();
  let buffer = "";
  let complete = false;
  function consume(line: string) {
    if (!line.trim() || complete) return;
    const event = JSON.parse(line) as StreamEvent<T> | { type: "error"; detail: string };
    if (event.type === "error") throw new Error(event.detail);
    if (event.type === "complete") complete = true;
    onEvent(event);
  }
  try {
    while (!complete) {
      const { value, done } = await reader.read();
      buffer += decoder.decode(value, { stream: !done });
      const lines = buffer.split("\n");
      buffer = lines.pop() ?? "";
      for (const line of lines) consume(line);
      if (done) {
        consume(buffer);
        break;
      }
    }
    if (!complete) throw new Error("Загрузка отчёта прервалась. Полученные данные сохранены на экране.");
  } finally {
    await reader.cancel().catch(() => undefined);
    reader.releaseLock();
  }
}
export const body = (value: unknown) => JSON.stringify(value);
export type Page<T> = { items: T[]; total: number; page: number };
