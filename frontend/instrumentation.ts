import type { Instrumentation } from "next";
import {
  createApplicationErrorLog,
  publishToLoki,
  reportLokiFailure,
} from "./server-logging.mjs";

export const onRequestError: Instrumentation.onRequestError = (error, request, context) => {
  const entry = createApplicationErrorLog({
    error,
    method: request.method,
    url: request.path,
    route: context.routePath,
    routeType: context.routeType,
  });
  const line = JSON.stringify(entry);

  console.error(line);
  void publishToLoki(line, "ERROR").catch(reportLokiFailure);
};
