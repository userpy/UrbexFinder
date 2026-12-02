import { test } from "node:test";
import assert from "node:assert/strict";
import { readFile } from "node:fs/promises";
import ts from "typescript";
const source = await readFile(new URL("../app/api/exports/route.ts", import.meta.url), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.ESNext, target: ts.ScriptTarget.ES2022 } }).outputText;
const { POST } = await import(`data:text/javascript;base64,${Buffer.from(compiled).toString("base64")}`);
function request(origin) {
  return new Request("http://web:3100/api/exports", {
    method: "POST",
    headers: { ...(origin === undefined ? {} : { origin }), cookie: "urbex_session=test", "x-forwarded-host": "evil.example" },
    body: JSON.stringify({ filename: "invalid.txt", content: "test", mime: "text/plain" }),
  });
}
test("export normalizes public origin behind proxy without bypassing authentication", async (t) => {
  const previous = process.env.EXPORT_PUBLIC_ORIGIN;
  t.after(() => {
    if (previous === undefined) delete process.env.EXPORT_PUBLIC_ORIGIN;
    else process.env.EXPORT_PUBLIC_ORIGIN = previous;
  });
  process.env.EXPORT_PUBLIC_ORIGIN = "https://site.example:443/";
  const fetch = t.mock.method(globalThis, "fetch", async () => Response.json({ user: { id: 1 } }));
  assert.equal((await POST(request("https://site.example"))).status, 400);
  assert.equal(fetch.mock.callCount(), 1);
  for (const origin of [undefined, "null", "https://evil.example", "http://web:3100"]) {
    assert.equal((await POST(request(origin))).status, 403);
  }
  assert.equal(fetch.mock.callCount(), 1);
  fetch.mock.mockImplementation(async () => Response.json({ user: null }));
  assert.equal((await POST(request("https://site.example"))).status, 401);
  process.env.EXPORT_PUBLIC_ORIGIN = "invalid";
  assert.equal((await POST(request("https://site.example"))).status, 503);
  delete process.env.EXPORT_PUBLIC_ORIGIN;
  assert.equal((await POST(request("https://evil.example"))).status, 403);
});
