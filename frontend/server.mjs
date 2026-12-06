import { createServer } from "node:http";
import next from "next";
import {
  createApplicationErrorLog,
  createHttpRequestLog,
  publishToLoki,
  reportLokiFailure,
} from "./server-logging.mjs";

const hostname = process.env.HOSTNAME || "0.0.0.0";
const port = Number.parseInt(process.env.PORT || "3100", 10);
const app = next({ dev: false, dir: process.cwd(), hostname, port });

await app.prepare();
const handle = app.getRequestHandler();

function emitLog(entry, level) {
  const line = JSON.stringify(entry);
  (level === "ERROR" ? console.error : console.log)(line);
  void publishToLoki(line, level).catch(reportLokiFailure);
}

function handleRequestError(error, req, res) {
  emitLog(
    createApplicationErrorLog({
      error,
      method: req.method || "GET",
      url: req.url || "/",
      route: "unknown",
      routeType: "server",
    }),
    "ERROR",
  );

  if (res.headersSent) {
    res.destroy(error instanceof Error ? error : new Error(String(error)));
    return;
  }

  res.statusCode = 500;
  res.end("Internal Server Error");
}

const server = createServer((req, res) => {
  const startedAt = performance.now();

  res.once("finish", () => {
    const level = res.statusCode >= 500 ? "ERROR" : res.statusCode >= 400 ? "WARN" : "INFO";
    emitLog(
      createHttpRequestLog({
        method: req.method || "GET",
        url: req.url || "/",
        statusCode: res.statusCode,
        durationMs: performance.now() - startedAt,
      }),
      level,
    );
  });

  try {
    Promise.resolve(handle(req, res)).catch((error) => handleRequestError(error, req, res));
  } catch (error) {
    handleRequestError(error, req, res);
  }
});

server.listen(port, hostname, () => {
  console.log(`Website server listening on ${hostname}:${port}`);
});
