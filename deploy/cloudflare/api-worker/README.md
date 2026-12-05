# api.stovekin.app Worker

The only public way into the API (ADR-0024 rules 2, 2a and 10). It rate-limits
each client IP, drops `X-Origin-Auth` and forwarding headers a client sent,
adds the origin key, and forwards to the Cloud Run service.

- `src/index.js`: the Worker. `test/`: `npm test` (Node's built-in runner, no dependencies; runs in CI).
- `wrangler.jsonc`: custom domain `api.stovekin.app`, origin URL, rate limit (300 per 10 s per IP).
- Secret `ORIGIN_AUTH_KEY`: the newest key in Secret Manager's `origin-auth-keys` (see below).
- `wrangler` is an exact devDependency with a committed lockfile, so its version changes only
  through a reviewed PR. Without the key, the origin URL or the rate limiter the Worker answers 503.
- Rate-limited requests are logged (no IP) to Workers Logs, where rule 10's review happens.

## Deploy

From a clean checkout of `main`, with a short-lived Cloudflare API token limited to
this account and zone (Workers Scripts: Edit, Workers Routes: Edit, DNS: Edit, Zone: Read)
in `CLOUDFLARE_API_TOKEN`:

```sh
cd deploy/cloudflare/api-worker
npm ci --ignore-scripts
npx wrangler deploy
# The newest key of the version deploy.yml pins (ORIGIN_AUTH_KEYS_VERSION, here 1).
# The list is "old,new" during a rotation; the Worker always holds the newest.
gcloud secrets versions access 1 --secret=origin-auth-keys \
  | tr ',' '\n' | tail -n1 | tr -d '\n' | npx wrangler secret put ORIGIN_AUTH_KEY
```

Never change the Worker in the dashboard: the repository is the source of truth.

## Rotating the origin key

1. Add the new key to `origin-auth-keys` (as `old,new`) and deploy the API.
2. Set `ORIGIN_AUTH_KEY` with the command above at the new version (the newest key).
3. Remove the old key from `origin-auth-keys` and deploy the API.
