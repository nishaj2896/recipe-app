# admin.stovekin.app Worker

The way into the recipe admin (ADR-0028 rule 5). Cloudflare Access runs in
front of it: only a signed-in person allowed by the Access application gets
through, with Access's signed `Cf-Access-Jwt-Assertion` header. The Worker
refuses any request without that header (403), lets writes through only from
the admin's own pages (`Origin`) or from a script signed in with an Access
service token (no `Origin`, no cookie, token naming a service token, such as
`scripts/photos.py apply --admin`), drops any `X-Origin-Auth` and forwarding
headers a client sent, adds the origin key, and forwards to the `recipe-admin`
Cloud Run service. The service refuses any request without that key (403), so
its `run.app` address is useless on its own; it also checks the Access token
itself on every request.

- `src/index.js`: the Worker. `test/`: `npm test` (Node's built-in runner, no dependencies; runs in CI).
- `wrangler.jsonc`: custom domain `admin.stovekin.app` and the origin URL.
- Secret `ORIGIN_AUTH_KEY`: the newest key in Secret Manager's `admin-origin-auth-keys`.
- `wrangler` is an exact devDependency with a committed lockfile.
- Without the origin URL or the key, the Worker answers 503.

## Deploy

Deploy only after the Access application for `admin.stovekin.app` exists, so
the address is never open. From a clean checkout of `main`, with a short-lived
Cloudflare API token limited to this account and zone (Workers Scripts: Edit,
Workers Routes: Edit, DNS: Edit, Zone: Read) in `CLOUDFLARE_API_TOKEN`:

```sh
cd deploy/cloudflare/admin-worker
npm ci --ignore-scripts
npx wrangler deploy
# The newest key of the version deploy-admin.yml pins (ADMIN_ORIGIN_AUTH_KEYS_VERSION, here 1).
gcloud secrets versions access 1 --secret=admin-origin-auth-keys --project=stovekin-prod-516811 \
  | tr ',' '\n' | tail -n1 | tr -d '\n' | npx wrangler secret put ORIGIN_AUTH_KEY
```

Never change the Worker in the dashboard: the repository is the source of truth.

## Rotating the origin key

1. Add the new key to `admin-origin-auth-keys` (as `old,new`), bump `ADMIN_ORIGIN_AUTH_KEYS_VERSION` in `deploy-admin.yml`, and deploy the admin.
2. Set `ORIGIN_AUTH_KEY` with the command above at the new version.
3. Store only the new key as the next version, bump the pinned version again, and deploy the admin.
