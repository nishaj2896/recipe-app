# api.stovekin.app Worker

The only public way into the API (ADR-0024 rules 2, 2a and 10). It rate-limits
each client IP, drops `X-Origin-Auth` and forwarding headers a client sent,
adds the origin key, and forwards to the Cloud Run service.

- `src/index.js`: the Worker. `test/`: `npm test` (Node's built-in runner, no dependencies; runs in CI).
- `wrangler.jsonc`: custom domain `api.stovekin.app`, origin URL, rate limit (300 per 10 s per IP).
- Secret `ORIGIN_AUTH_KEY`: one of the keys in Secret Manager's `origin-auth-keys`. Set with
  `wrangler secret put ORIGIN_AUTH_KEY`, piped from Secret Manager, never typed or shown.

## Deploy

From a clean checkout of `main`, with a short-lived Cloudflare API token limited to
this account and zone (Workers Scripts: Edit, Workers Routes: Edit, DNS: Edit, Zone: Read)
in `CLOUDFLARE_API_TOKEN`:

```sh
cd deploy/cloudflare/api-worker
npx --yes wrangler@4 deploy
```

Never change the Worker in the dashboard: the repository is the source of truth.

## Rotating the origin key

1. Add the new key to `origin-auth-keys` (as `old,new`) and deploy the API.
2. `wrangler secret put ORIGIN_AUTH_KEY` with the new key.
3. Remove the old key from `origin-auth-keys` and deploy the API.
