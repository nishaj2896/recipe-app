// The admin.stovekin.app Worker (ADR-0028 rule 5).
//
// Cloudflare Access runs first: only a signed-in person with access to the
// admin application reaches this Worker, and Access adds its signed
// Cf-Access-Jwt-Assertion header. The Worker then:
// 1. refuses a request with no Access token (403), so a missing or broken
//    Access application fails closed here as well as in the admin;
// 2. allows only GET and HEAD while the admin is read only (phase 2);
// 3. drops X-Origin-Auth and forwarding headers a client sent, and writes
//    them itself: the origin key (a Worker secret) is what lets a request
//    into the Cloud Run service at all;
// 4. forwards to the Cloud Run service and returns its answer unchanged.
//
// The admin also checks the Access token itself on every request. Without
// the origin key or URL the Worker fails closed (503). The key never
// appears here, in wrangler.jsonc, in logs or in any response.

const PROBLEM = "application/problem+json";
const ACCESS_HEADER = "cf-access-jwt-assertion";
const ALLOWED_METHODS = ["GET", "HEAD"];

// Request headers the client may not set: the Worker writes them itself.
const DROPPED = ["x-origin-auth", "x-forwarded-for", "x-forwarded-host", "x-forwarded-proto", "x-real-ip", "forwarded"];

function problem(status, type, title, detail, extra = {}) {
  return new Response(JSON.stringify({ type, title, status, detail }), {
    status,
    headers: { "content-type": PROBLEM, "cache-control": "no-store", ...extra },
  });
}

export default {
  async fetch(request, env) {
    const origin = env.ORIGIN_URL;
    const key = env.ORIGIN_AUTH_KEY;
    if (!origin || !key) {
      console.error("admin-worker: ORIGIN_URL or ORIGIN_AUTH_KEY is missing");
      return problem(503, "/problems/service-unavailable", "Service Unavailable", "Try again later.");
    }
    if (!request.headers.get(ACCESS_HEADER)) {
      // Access should never let this through; if it does, it is misconfigured.
      console.error("admin-worker: request without an Access token");
      return problem(403, "/problems/forbidden", "Forbidden", "Sign in through Cloudflare Access.");
    }
    if (!ALLOWED_METHODS.includes(request.method)) {
      return problem(405, "/problems/method-not-allowed", "Method Not Allowed", "The admin is read only.", {
        allow: ALLOWED_METHODS.join(", "),
      });
    }

    const incoming = new URL(request.url);
    // Set path and query on the origin URL, never resolve the path against
    // it: "//evil.example/x" would resolve to another host.
    const target = new URL(origin);
    target.pathname = incoming.pathname;
    target.search = incoming.search;

    const headers = new Headers(request.headers);
    for (const name of DROPPED) headers.delete(name);
    headers.delete("host"); // set from the target URL, not the client
    headers.set("x-forwarded-for", request.headers.get("cf-connecting-ip") ?? "unknown");
    headers.set("x-forwarded-proto", "https");
    headers.set("x-origin-auth", key);

    try {
      return await fetch(target, { method: request.method, headers, redirect: "manual" });
    } catch (error) {
      console.error("admin-worker: origin fetch failed", String(error));
      return problem(502, "/problems/bad-gateway", "Bad Gateway", "Try again later.");
    }
  },
};
