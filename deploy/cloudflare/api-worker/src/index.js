// The api.stovekin.app Worker (ADR-0024 rules 2, 2a and 10).
//
// It is the only way into the API. For each request it:
// 1. limits each client IP to RATE_LIMIT requests per 10 s (rule 10),
// 2. drops headers a client must never set: X-Origin-Auth, and the
//    forwarding headers, which it rewrites from Cloudflare's own view,
// 3. adds the origin key, which the API checks in constant time (rule 2a),
// 4. forwards to the Cloud Run service and returns its answer unchanged.
//
// The key is a Worker secret (ORIGIN_AUTH_KEY); it never appears here, in
// wrangler.jsonc, in logs, or in any response.

const PROBLEM = "application/problem+json";

// Request headers the client may not set: the Worker writes them itself.
const DROPPED = [
  "x-origin-auth",
  "x-forwarded-for",
  "x-forwarded-host",
  "x-forwarded-proto",
  "x-real-ip",
  "forwarded",
];

function problem(status, type, title, detail, extra = {}) {
  return new Response(
    JSON.stringify({ type, title, status, detail }),
    { status, headers: { "content-type": PROBLEM, "cache-control": "no-store", ...extra } },
  );
}

export default {
  async fetch(request, env) {
    const clientIp = request.headers.get("cf-connecting-ip") ?? "unknown";

    if (env.RATE_LIMITER) {
      const { success } = await env.RATE_LIMITER.limit({ key: clientIp });
      if (!success) {
        return problem(
          429,
          "/problems/too-many-requests",
          "Too Many Requests",
          "Slow down and try again in a few seconds.",
          { "retry-after": "10" },
        );
      }
    }

    const key = env.ORIGIN_AUTH_KEY;
    const origin = env.ORIGIN_URL;
    if (!key || !origin) {
      // Fail closed: never forward without the key.
      console.error("api-worker: ORIGIN_AUTH_KEY or ORIGIN_URL is not set");
      return problem(503, "/problems/service-unavailable", "Service Unavailable", "Try again later.");
    }

    const incoming = new URL(request.url);
    // Set path and query on the origin URL, never resolve the path against
    // it: "//evil.example/x" would resolve to another host.
    const target = new URL(origin);
    target.pathname = incoming.pathname;
    target.search = incoming.search;

    const headers = new Headers(request.headers);
    for (const name of DROPPED) headers.delete(name);
    headers.set("x-forwarded-for", clientIp);
    headers.set("x-forwarded-proto", "https");
    headers.set("x-origin-auth", key);

    let response;
    try {
      response = await fetch(target, {
        method: request.method,
        headers,
        body: request.body,
        redirect: "manual",
      });
    } catch (error) {
      console.error("api-worker: origin fetch failed", String(error));
      return problem(502, "/problems/bad-gateway", "Bad Gateway", "Try again later.");
    }
    return response;
  },
};
