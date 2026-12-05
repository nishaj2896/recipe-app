// node --test deploy/cloudflare/api-worker/test
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.js";

const KEY = "k".repeat(43);
let seen;
beforeEach(() => {
  seen = undefined;
  globalThis.fetch = async (url, init) => {
    seen = { url: String(url), init };
    return new Response("ok", { status: 200, headers: { "x-from": "origin" } });
  };
});

const env = (extra = {}) => ({
  ORIGIN_AUTH_KEY: KEY,
  ORIGIN_URL: "https://recipe-api-1.asia-southeast1.run.app",
  RATE_LIMITER: { limit: async () => ({ success: true }) },
  ...extra,
});

const req = (path = "/api/v1/recipes?q=dal", headers = {}, init = {}) =>
  new Request(`https://api.stovekin.app${path}`, {
    headers: { "cf-connecting-ip": "203.0.113.7", ...headers },
    ...init,
  });

test("forwards path and query to the origin with the key", async () => {
  const res = await worker.fetch(req(), env());
  assert.equal(res.status, 200);
  assert.equal(res.headers.get("x-from"), "origin");
  assert.equal(seen.url, "https://recipe-api-1.asia-southeast1.run.app/api/v1/recipes?q=dal");
  assert.equal(seen.init.headers.get("x-origin-auth"), KEY);
  assert.equal(seen.init.redirect, "manual");
});

test("a client's own X-Origin-Auth is replaced, never passed on", async () => {
  await worker.fetch(req("/x", { "x-origin-auth": "guess" }), env());
  assert.equal(seen.init.headers.get("x-origin-auth"), KEY);
});

test("forwarding headers are overwritten from Cloudflare's view", async () => {
  await worker.fetch(
    req("/x", { "x-forwarded-for": "1.2.3.4", forwarded: "for=1.2.3.4", "x-real-ip": "1.2.3.4" }),
    env(),
  );
  const h = seen.init.headers;
  assert.equal(h.get("x-forwarded-for"), "203.0.113.7");
  assert.equal(h.get("x-forwarded-proto"), "https");
  assert.equal(h.get("forwarded"), null);
  assert.equal(h.get("x-real-ip"), null);
});

test("a host in the path cannot redirect the request elsewhere", async () => {
  await worker.fetch(req("//evil.example/x"), env());
  assert.ok(seen.url.startsWith("https://recipe-api-1.asia-southeast1.run.app/"));
});

test("POST bodies and methods pass through", async () => {
  await worker.fetch(
    req("/api/v1/plans/week", { "content-type": "application/json" }, { method: "POST", body: "{}" }),
    env(),
  );
  assert.equal(seen.init.method, "POST");
});

test("rate limited clients get 429 and the origin is not called", async () => {
  let key;
  const res = await worker.fetch(req(), env({ RATE_LIMITER: { limit: async (o) => ((key = o.key), { success: false }) } }));
  assert.equal(res.status, 429);
  assert.equal(res.headers.get("retry-after"), "10");
  assert.equal(key, "203.0.113.7");
  assert.equal(seen, undefined);
});

test("fails closed without the key", async () => {
  const res = await worker.fetch(req(), env({ ORIGIN_AUTH_KEY: undefined }));
  assert.equal(res.status, 503);
  assert.equal(seen, undefined);
});

test("fails closed without the rate limiter", async () => {
  const res = await worker.fetch(req(), env({ RATE_LIMITER: undefined }));
  assert.equal(res.status, 503);
  assert.equal(seen, undefined);
});

test("an unreachable origin gives 502 without leaking the error", async () => {
  globalThis.fetch = async () => { throw new Error("connect ECONNREFUSED secret-host"); };
  const res = await worker.fetch(req(), env());
  assert.equal(res.status, 502);
  assert.ok(!(await res.text()).includes("secret-host"));
});
