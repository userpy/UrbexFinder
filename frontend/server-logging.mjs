export function sanitizeRequestPath(rawPath) {
  const pathname = new URL(rawPath, "http://localhost").pathname;
  const segments = pathname.split("/");

  if (segments[1] === "api" && segments[2] === "exports" && segments.length > 3) {
    return [...segments.slice(0, 3), "[redacted]"].join("/");
  }

  return pathname;
}

export function createHttpRequestLog({ method, url, statusCode, durationMs }) {
  return {
    event: "http_request",
    method,
    path: sanitizeRequestPath(url),
    status: statusCode,
    duration_ms: Math.round(durationMs),
  };
}

export function createApplicationErrorLog({ error, method, url, route, routeType }) {
  const details =
    error instanceof Error
      ? { name: error.name, message: error.message, stack: error.stack }
      : { message: String(error) };

  return {
    event: "application_error",
    method,
    path: sanitizeRequestPath(url),
    route,
    route_type: routeType,
    error: details,
  };
}

export async function publishToLoki(line, level) {
  const endpoint = process.env.LOKI_URL;
  if (!endpoint) return;

  const response = await fetch(endpoint, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({
      streams: [
        {
          stream: { job: "urbex_web", level },
          values: [[String(BigInt(Date.now()) * 1_000_000n), line]],
        },
      ],
    }),
    signal: AbortSignal.timeout(2000),
  });

  if (!response.ok) {
    throw new Error(`Loki returned HTTP ${response.status}`);
  }
}

export function reportLokiFailure(error) {
  const message = error instanceof Error ? error.message : String(error);
  console.error(`Failed to send website log to Loki: ${message}`);
}
