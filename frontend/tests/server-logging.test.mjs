import { test } from "node:test";
import assert from "node:assert/strict";
import {
  createApplicationErrorLog,
  createHttpRequestLog,
  publishToLoki,
  sanitizeRequestPath,
} from "../server-logging.mjs";

test("request logs omit query strings and redact export tokens", () => {
  assert.equal(sanitizeRequestPath("/places?token=secret"), "/places");
  assert.equal(
    sanitizeRequestPath("/api/exports/private-token/private-file.csv?download=1"),
    "/api/exports/[redacted]",
  );
  assert.deepEqual(
    createHttpRequestLog({
      method: "GET",
      url: "/places?token=secret",
      statusCode: 503,
      durationMs: 8.6,
    }),
    {
      event: "http_request",
      method: "GET",
      path: "/places",
      status: 503,
      duration_ms: 9,
    },
  );
});

test("application error logs include the matched route and error details", () => {
  const log = createApplicationErrorLog({
    error: new Error("request failed"),
    method: "GET",
    url: "/api/places?token=secret",
    route: "/api/places",
    routeType: "route",
  });

  assert.equal(log.event, "application_error");
  assert.equal(log.path, "/api/places");
  assert.equal(log.route, "/api/places");
  assert.equal(log.error.message, "request failed");
  assert.ok(log.error.stack);
});

test("website logs are sent to Loki with stable labels", async (t) => {
  const previous = process.env.LOKI_URL;
  t.after(() => {
    if (previous === undefined) delete process.env.LOKI_URL;
    else process.env.LOKI_URL = previous;
  });
  process.env.LOKI_URL = "http://loki:3100/loki/api/v1/push";

  const fetch = t.mock.method(globalThis, "fetch", async () => new Response(null, { status: 204 }));
  await publishToLoki('{"event":"http_request"}', "INFO");

  const [url, options] = fetch.mock.calls[0].arguments;
  assert.equal(url, process.env.LOKI_URL);
  assert.equal(options.method, "POST");
  assert.deepEqual(JSON.parse(options.body).streams[0].stream, {
    job: "urbex_web",
    level: "INFO",
  });
  assert.equal(JSON.parse(options.body).streams[0].values[0][1], '{"event":"http_request"}');
});

test("website logging reports unsuccessful Loki responses", async (t) => {
  const previous = process.env.LOKI_URL;
  t.after(() => {
    if (previous === undefined) delete process.env.LOKI_URL;
    else process.env.LOKI_URL = previous;
  });
  process.env.LOKI_URL = "http://loki:3100/loki/api/v1/push";
  t.mock.method(globalThis, "fetch", async () => new Response(null, { status: 503 }));

  await assert.rejects(publishToLoki("log", "ERROR"), /Loki returned HTTP 503/);
});
