// node --test deploy/cloudflare/admin-worker/test
import { test, beforeEach } from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.js";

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

test("only reads are allowed while the admin is read only", async () => {
  for (const method of ["POST", "PUT", "PATCH", "DELETE"]) {
    const res = await worker.fetch(req("/api/recipes", {}, { method, body: "{}" }), env());
    assert.equal(res.status, 405, method);
    assert.equal(res.headers.get("allow"), "GET, HEAD");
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
