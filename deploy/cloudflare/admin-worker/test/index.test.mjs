// node --test deploy/cloudflare/admin-worker/test
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import worker, { isServiceToken, readCapped } from "../src/index.js";

const ORIGIN = "https://recipe-admin-1.asia-southeast1.run.app";
let seen;
beforeEach(() => {
  seen = undefined;
  globalThis.fetch = async (url, init) => {
    seen = { url: String(url), init };
    return new Response("ok", { status: 200, headers: { "x-from": "origin" } });
  };
});

const KEY = "k".repeat(43);
const env = (extra = {}) => ({ ORIGIN_URL: ORIGIN, ORIGIN_AUTH_KEY: KEY, ...extra });
const req = (path = "/recipes/abc?version=2", headers = {}, init = {}) =>
  new Request(`https://admin.stovekin.app${path}`, {
    headers: { "cf-access-jwt-assertion": "signed.by.access", "cf-connecting-ip": "203.0.113.7", ...headers },
    ...init,
  });

test("forwards path, query and the Access token to the origin", async () => {
  const res = await worker.fetch(req(), env());
  assert.equal(res.status, 200);
  assert.equal(res.headers.get("x-from"), "origin");
  assert.equal(seen.url, `${ORIGIN}/recipes/abc?version=2`);
  assert.equal(seen.init.headers.get("cf-access-jwt-assertion"), "signed.by.access");
  assert.equal(seen.init.redirect, "manual");
  assert.equal(seen.init.headers.get("x-origin-auth"), KEY);
});

test("a client's own X-Origin-Auth is replaced, never passed on", async () => {
  await worker.fetch(req("/", { "x-origin-auth": "guess" }), env());
  assert.equal(seen.init.headers.get("x-origin-auth"), KEY);
});

test("a request without an Access token never reaches the origin", async () => {
  const res = await worker.fetch(
    new Request("https://admin.stovekin.app/api/me"),
    env(),
  );
  assert.equal(res.status, 403);
  assert.equal(res.headers.get("cache-control"), "no-store");
  assert.equal(seen, undefined);
});

test("writes from the admin's own pages are forwarded with their body", async () => {
  for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
    seen = undefined;
    const res = await worker.fetch(
      req("/api/changesets", { origin: "https://admin.stovekin.app", "content-type": "application/json" }, { method, body: '{"title":"x"}' }),
      env(),
    );
    assert.equal(res.status, 200, method);
    assert.equal(seen.init.method, method);
    assert.equal(new TextDecoder().decode(seen.init.body), '{"title":"x"}');
    assert.equal(seen.init.headers.get("x-origin-auth"), KEY);
  }
});

test("a write from another site never reaches the origin", async () => {
  for (const origin of ["https://evil.example", "null", undefined]) {
    const headers = origin ? { origin } : {};
    const res = await worker.fetch(req("/api/changesets", headers, { method: "POST", body: "{}" }), env());
    assert.equal(res.status, 403, String(origin));
  }
  assert.equal(seen, undefined);
});

test("a body over 128 KB is refused", async () => {
  const res = await worker.fetch(
    req("/api/preview", { origin: "https://admin.stovekin.app" }, { method: "POST", body: "x".repeat(128 * 1024 + 1) }),
    env(),
  );
  assert.equal(res.status, 413);
  assert.equal(seen, undefined);
});

test("a chunked body is read only up to the cap", async () => {
  let pulled = 0;
  const endless = new ReadableStream({
    pull(controller) {
      pulled += 1;
      controller.enqueue(new Uint8Array(16 * 1024));
    },
  });
  assert.equal(await readCapped(endless, 128 * 1024), null);
  assert.ok(pulled <= 10, `read ${pulled} chunks`);
  const small = new Blob(["{\"a\":1}"]).stream();
  assert.equal(new TextDecoder().decode(await readCapped(small, 128 * 1024)), '{"a":1}');
});

test("other methods are refused", async () => {
  for (const method of ["OPTIONS"]) {
    const res = await worker.fetch(req("/api/recipes", {}, { method }), env());
    assert.equal(res.status, 405, method);
    assert.equal(res.headers.get("allow"), "GET, HEAD, POST, PUT, PATCH, DELETE");
  }
  assert.equal(seen, undefined);
  assert.equal((await worker.fetch(req("/", {}, { method: "HEAD" }), env())).status, 200);
});

test("forwarding headers are rewritten, not passed on", async () => {
  await worker.fetch(req("/", { "x-forwarded-for": "10.0.0.1", forwarded: "for=10.0.0.1", "x-real-ip": "1.2.3.4" }), env());
  assert.equal(seen.init.headers.get("x-forwarded-for"), "203.0.113.7");
  assert.equal(seen.init.headers.get("forwarded"), null);
  assert.equal(seen.init.headers.get("x-real-ip"), null);
  assert.equal(seen.init.headers.get("x-forwarded-proto"), "https");
});

test("a path cannot point the Worker at another host", async () => {
  await worker.fetch(req("//evil.example/x"), env());
  assert.equal(new URL(seen.url).host, new URL(ORIGIN).host);
});

test("fails closed without the origin URL, and on an origin error", async () => {
  assert.equal((await worker.fetch(req(), env({ ORIGIN_URL: "" }))).status, 503);
  assert.equal((await worker.fetch(req(), env({ ORIGIN_AUTH_KEY: "" }))).status, 503);
  assert.equal(seen, undefined);
  globalThis.fetch = async () => {
    throw new Error("down");
  };
  assert.equal((await worker.fetch(req(), env())).status, 502);
});

const b64url = (value) => btoa(JSON.stringify(value)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
const jwt = (claims) => `${b64url({ alg: "RS256" })}.${b64url(claims)}.sig`;
const SERVICE = jwt({ common_name: `${"a".repeat(32)}.access`, aud: ["x"] });
const PERSON = jwt({ email: "cook@example.com", aud: ["x"] });

test("a service token's write with no Origin is forwarded", async () => {
  const res = await worker.fetch(
    req("/api/changesets", { "cf-access-jwt-assertion": SERVICE, "content-type": "application/json" }, { method: "POST", body: "{}" }),
    env(),
  );
  assert.equal(res.status, 200);
  assert.equal(seen.init.method, "POST");
});

test("a person's token never writes without the admin's Origin", async () => {
  for (const [token, headers] of [
    [PERSON, {}],
    [SERVICE, { origin: "https://evil.example" }],
    [SERVICE, { cookie: "CF_Authorization=abc" }],
    [jwt({ common_name: `${"a".repeat(32)}.access`, email: "cook@example.com" }), {}],
    [jwt({ common_name: "not-a-client-id" }), {}],
  ]) {
    const res = await worker.fetch(
      req("/api/changesets", { "cf-access-jwt-assertion": token, ...headers }, { method: "POST", body: "{}" }),
      env(),
    );
    assert.equal(res.status, 403);
  }
  assert.equal(seen, undefined);
});

test("isServiceToken reads only well-formed tokens", () => {
  assert.equal(isServiceToken(SERVICE), true);
  assert.equal(isServiceToken(PERSON), false);
  assert.equal(isServiceToken("nodots"), false);
  assert.equal(isServiceToken("a.!!!.c"), false);
  assert.equal(isServiceToken(`a.${b64url("text")}.c`), false);
});
