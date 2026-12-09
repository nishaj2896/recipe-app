# admin.stovekin.app Worker

The way into the recipe admin (ADR-0028 rule 5). Cloudflare Access runs in
front of it: only a signed-in person allowed by the Access application gets
through, with Access's signed `Cf-Access-Jwt-Assertion` header. The Worker
refuses any request without that header (403) and anything but `GET`/`HEAD`
while the admin is read only (405), rewrites the forwarding headers, and
forwards to the `recipe-admin` Cloud Run service. The admin checks the token
itself on every request, so the Worker holds no secret.

- `src/index.js`: the Worker. `test/`: `npm test` (Node's built-in runner, no dependencies; runs in CI).
- `wrangler.jsonc`: custom domain `admin.stovekin.app` and the origin URL.
- `wrangler` is an exact devDependency with a committed lockfile.

## Deploy

Deploy only after the Access application for `admin.stovekin.app` exists, so
the address is never open. From a clean checkout of `main`, with a short-lived
Cloudflare API token limited to this account and zone (Workers Scripts: Edit,
Workers Routes: Edit, DNS: Edit, Zone: Read) in `CLOUDFLARE_API_TOKEN`:

```sh
cd deploy/cloudflare/admin-worker
npm ci --ignore-scripts
npx wrangler deploy
```

Never change the Worker in the dashboard: the repository is the source of truth.
