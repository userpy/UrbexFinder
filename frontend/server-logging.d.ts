export function sanitizeRequestPath(rawPath: string): string;

export function createHttpRequestLog(input: {
  method: string;
  url: string;
  statusCode: number;
  durationMs: number;
}): {
  event: "http_request";
  method: string;
  path: string;
  status: number;
  duration_ms: number;
};

export function createApplicationErrorLog(input: {
  error: unknown;
  method: string;
  url: string;
  route: string;
  routeType: string;
}): {
  event: "application_error";
  method: string;
  path: string;
  route: string;
  route_type: string;
  error: { name?: string; message: string; stack?: string };
};

export function publishToLoki(line: string, level: string): Promise<void>;
export function reportLokiFailure(error: unknown): void;
