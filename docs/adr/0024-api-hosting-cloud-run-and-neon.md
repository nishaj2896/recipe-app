# ADR-0024: The API runs on Google Cloud Run with a Neon Postgres database, both in Singapore, behind api.stovekin.app

- Status: Proposed
- Date: 2026-12-05
- Deciders: product owner
- Related: ADR-0022 (reserved: the backup job from the approved disaster-recovery plan, not yet written), ADR-0005 (persistence: the database is rebuilt from `data/*.toml`, migrations are a separate step), ADR-0013 (settings, limits, timeouts), ADR-0014 (probes, draining, tracing), ADR-0015 (the container image), ADR-0021 (photos on Cloudflare R2), stovekin-mobile ADR-0002 rule 2 (a release build must set `EXPO_PUBLIC_API_URL`)

## Context

The API runs only on a developer's machine today. The phone app finds it through the Expo dev server's address in development, and a release build has no address at all, so a tester's release build cannot load recipes, the pantry, search, or Cook Mode. `api.stovekin.app` has no DNS record yet. Photos (`images.stovekin.app`) and recorded voice (`audio.stovekin.app`) are already public on Cloudflare R2.

Two facts shape the choice:

- **The server holds no user data.** v1 is stateless: pantry, saved and hidden recipes, and Cook Mode history stay on the device. The database is derived data. `recipe-app db sync` rebuilds it from `data/*.toml` in this repository (ADR-0005), so losing it costs a re-sync, not data. The API only reads it, and `db sync` is the only writer.
- **Traffic starts small.** Testers first, then a store launch with fewer than 10,000 users. Most users are in India, and the rest are spread worldwide.

Options compared, at list prices on 5 Dec 2026:

| Option | Testers | Launch | Notes |
|---|---|---|---|
| **Cloud Run + Neon, Singapore (chosen)** | about $0 | about $15 to $35 a month | Both have free tiers. Keyless deploys from GitHub, budget alerts, and a container model close to the Kubernetes roadmap (Tasks 8 to 10). |
| Fly.io machine + Fly Managed Postgres | about $8 | $40 and up | The $4 database pauses after 15 minutes idle and can take up to a minute to wake. Always-on plans start at $38. |
| Fly.io machine + Neon | about $0 to $5 | about $25 to $40 | Workable. Deploys use a long-lived token. |
| Render web service + Postgres | about $13 | $13 and up | Simple, but costs more for the same size. |
| Cloud Run + Cloud SQL | no free tier | more than Neon at this size | Cloud SQL suits a database that holds user data. This one doesn't. |

Neon has no India region. Its nearest region is AWS Singapore (`aws-ap-southeast-1`). Cloud Run's Singapore region (`asia-southeast1`) is in the same city. Putting both there keeps each database round trip to about a millisecond, which matters more than the 30 to 60 ms between India and Singapore, since one request makes several queries.

Sources: [Cloudflare Origin Rules](https://developers.cloudflare.com/rules/origin-rules/), [Workers pricing](https://developers.cloudflare.com/workers/platform/pricing/), [Cloud Run pricing](https://cloud.google.com/run/pricing), [Cloud Run locations](https://cloud.google.com/run/docs/locations), [Neon pricing](https://neon.com/pricing), [Neon regions](https://neon.com/docs/conceptual-guides/regions), [Fly.io pricing](https://fly.io/pricing), [Fly $4 Postgres](https://fly.io/changelog/highly-available-managed-postgres-for-4-a-month), [Render pricing](https://render.com/pricing).

## Decision

**1. Where it runs.** A Cloud Run service `recipe-api` in `asia-southeast1` runs the ADR-0015 image with its default `serve` command. A Neon project `stovekin` in `aws-ap-southeast-1` holds the database. One Google Cloud project, `stovekin-prod`, holds only production resources.

**2. One public address, `https://api.stovekin.app`, through a Cloudflare Worker.** The name is a proxied record in the existing Cloudflare zone. A small Worker on that route forwards each request to the service's `*.run.app` address. It overwrites `X-Forwarded-For` with `CF-Connecting-IP`, rather than appending to a value the client sent, and removes any `X-Origin-Auth` header the client sent before adding its own (below). Cloudflare serves its own edge certificate for `api.stovekin.app`. The Worker reaches Cloud Run over HTTPS with Google's `run.app` certificate. Neither certificate needs renewing by us. The Worker's source lives in `deploy/cloudflare/api-worker/`, is tested in CI, and is deployed with `wrangler deploy` from that folder on `main` as a Workers custom domain, which creates the proxied DNS record and certificate. The dashboard is never edited by hand, so what runs is what is in the repository. It changes rarely.

Three alternatives were rejected:

- **Cloud Run domain mapping.** It is documented as Preview and not recommended for production. Its Google-managed certificate is validated and renewed only while the name resolves to Google, so putting Cloudflare's proxy in front would let renewal fail silently after about 90 days and take the API down. Without the proxy, rule 10's edge rate limit is lost.
- **A Cloudflare Origin Rule that rewrites the Host header to `*.run.app`.** Host and SNI overrides are Enterprise-only.
- **A Google load balancer with a managed certificate.** It costs about $18 a month before any traffic. It is the upgrade path, and it can also close the `run.app` bypass below.

The Workers free plan allows 100,000 requests a day and answers error 1027 past that until midnight UTC. A usage alert at 70,000 a day is set from the first deploy, and Workers Paid ($5 a month, 10 million requests) is turned on before the store launch.

**2a. Only the Worker can reach the API (origin lock).** This is required before `api.stovekin.app` is published, not a follow-up. The Worker adds `X-Origin-Auth: <key>` from a Worker secret. The API refuses with 403, and without touching the database, any request whose header does not match one of the keys in `ORIGIN_AUTH_KEYS`. It compares in constant time. `/healthz` and `/readyz` are exempt, because Cloud Run's probes call the container directly and those answers reveal nothing. Two keys may be active at once, so a rotation adds the new key to the API, then switches the Worker, then removes the old key, with no failed request. The keys are random 32-byte values, are rotated every 90 days and at once on any suspicion, and live only in Secret Manager and the Worker's secret store. The check fails closed. The service sets `RECIPE_APP_ENVIRONMENT=production`, and with that marker the API refuses to start unless `ORIGIN_AUTH_KEYS` holds at least one valid key. So a deploy by any route, the workflow or a manual `gcloud` command, cannot serve without the lock: the new revision fails its startup probe and never gets traffic. Only without the marker, as in local development and tests, is the check off. The `*.run.app` address still accepts connections, but every request without the key gets a cheap 403, so Cloudflare's rate limit and WAF cannot be bypassed. On a service scaled to zero, such a request still starts an instance before it is refused. The 3-instance cap bounds that cost. A load balancer with `internal-and-cloud-load-balancing` ingress would close it at the network level too, and remains the upgrade path.

**3. Only images built from `main` are deployed.** A workflow that runs on every push to `main` builds the image with `scripts/image-build.sh`. It passes `scripts/image-check.sh` (size, Trivy, read-only smoke test) and pushes to Artifact Registry `asia-southeast1-docker.pkg.dev/<project id>/recipe-app/api` (project `stovekin-prod`; its id carries a numeric suffix), tagged with the commit SHA. Deploys reference the image by digest, never by a moving tag. Pull requests never push images: their merge-commit SHA does not last.

**4. Deploys need no stored key.** GitHub Actions signs in to Google Cloud through Workload Identity Federation. The provider's attribute condition matches GitHub's immutable numeric ids, not names, so a renamed or re-created repository with the same name is not trusted:

```
assertion.repository_id == '1420266825' &&
assertion.repository_owner_id == '311627732' &&
assertion.ref == 'refs/heads/main' &&
assertion.environment == 'production'
```

When a job names an environment, GitHub's `sub` claim is `repo:<owner>/<repo>:environment:production` and does not contain the branch. So "only `main`" is enforced in two places: the condition on `assertion.ref` above, and the `production` environment's deployment-branch rule, set to `main` only. The environment also requires a manual approval before each deploy.

No service-account key file is ever created. Without a Google Cloud organization, no policy can forbid the project owner from creating one. So the guarantee is narrower: no account apart from the owner holds `roles/iam.serviceAccountKeyAdmin`, and key creation shows in the Admin Activity audit log, which a log-based alert watches. Creating a free Cloud Identity organization later would add the `iam.disableServiceAccountKeyCreation` policy.

**5. Each identity gets the least it needs.** Three service accounts, each reading only the secrets it uses:

- `recipe-api-run` runs the service. It can read `api-database-url`, `cursor-signing-keys` and `origin-auth-keys` (`roles/secretmanager.secretAccessor` on each secret, not on the project), and nothing else.
- `recipe-api-jobs` runs the migrate and sync jobs. It can read `owner-database-url` only. Keeping it apart means code running in the API container cannot fetch the owner credentials from the metadata server.
- `recipe-api-deploy` is what GitHub Actions becomes. It holds `roles/run.developer`, `roles/artifactregistry.writer` on the one repository, and `roles/iam.serviceAccountUser` on `recipe-api-run` and `recipe-api-jobs` only.

The service allows unauthenticated calls (`allUsers` has `roles/run.invoker` on `recipe-api` only), because the phone app has no sign-in. `roles/run.developer` cannot set that, so the project owner sets it once by hand. If the project ever moves under an organization with Domain Restricted Sharing, that policy needs an exception for this service.

In Postgres, the Neon owner role (`neondb_owner`) runs `db migrate` and `db sync`. The API connects as `recipe_api`, set up once as follows:

```sql
GRANT CONNECT ON DATABASE neondb TO recipe_api;
GRANT USAGE ON SCHEMA public TO recipe_api;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO recipe_api;
ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public
  GRANT SELECT ON TABLES TO recipe_api;
```

The last line covers tables that later migrations create. Default privileges apply only to objects created by the role named in `FOR ROLE`, so migrations must keep running as `neondb_owner`. A bug or injection in the API can read the catalog, which is public anyway, but cannot change it.

**6. Secrets live in Secret Manager, nowhere else.** `api-database-url` (the `recipe_api` connection URL), `owner-database-url` (used only by the migrate and sync jobs), `cursor-signing-keys` (ADR-0013) and `origin-auth-keys` (rule 2a). Each is exposed to Cloud Run as an environment variable pinned to a numbered version, not `latest`, so a rotation is a deliberate deploy. `CURSOR_ACTIVE_KID` is required too. It is not secret, so it is a plain environment variable set alongside them. Nothing secret is in the repository, the workflow file, the image or the phone app. The settings code already redacts URLs and keys in errors and logs.

**7. Rollout order: migrate, sync, then serve.** Two Cloud Run jobs, running as `recipe-api-jobs`, use the same image digest as the service: `recipe-api-migrate` (`db migrate`) and `recipe-api-sync` (`db sync`). The deploy workflow runs them in that order, waits for each to succeed, then deploys the service. Cloud Run sends traffic to a new revision only after its startup probe (`/readyz`) passes. The previous revision keeps serving during the migration, so migrations stay backward compatible with the running revision (expand first, remove later). Rollback is to send traffic back to the previous revision. A broken database is fixed by running the sync job again.

**8. Service settings.**

- 1 vCPU and 512 MiB per instance. Concurrency is 64, the same as `MAX_IN_FLIGHT_REQUESTS`, so Cloud Run starts a new instance before the app sheds load. Request timeout is 10 s, above `REQUEST_TIMEOUT_SECONDS` (8 s), so the app answers first.
- Minimum instances: 0 while testing, 1 from store launch, so users don't wait on a cold start. Maximum instances: 3, which caps both the bill and database connections.
- `API_PORT` is 8080, the container port Cloud Run expects. The metrics port is not exposed: Cloud Run serves one port, and Prometheus scraping is deferred.
- Startup probe `/readyz`, liveness probe `/healthz` (ADR-0014). Cloud Run stops sending an instance new requests as soon as it sends SIGTERM, and it runs no readiness probe during shutdown. So ADR-0014's readiness drain, which exists for Kubernetes-style load balancers, would only take time away from in-flight requests. On Cloud Run, `READINESS_DRAIN_SECONDS=0` and `SHUTDOWN_GRACE_SECONDS=9`. That fits inside the 10-second window before SIGKILL, and it is above `REQUEST_TIMEOUT_SECONDS` (8 s), so a slow request that is still in time, such as one during a cold database wake, finishes rather than being cut off on every deploy and scale-in.
- Logs stay JSON on stdout, which Cloud Logging indexes. Tracing stays off (`OTEL_EXPORTER_OTLP_ENDPOINT` unset) until an exporter is chosen.
- `API_DOCS` stays off (ADR-0013).

**9. Database connections.** The API uses Neon's direct endpoint, not the pooled one. At most 3 instances × (5 + 5) pooled connections = 30, which fits well under Neon's direct connection limit, so another pooler adds a hop and nothing else. Neon's console gives `postgresql://…?sslmode=require&channel_binding=require`. asyncpg rejects both of those parameters, so the stored URL is rewritten to `postgresql+asyncpg://…?ssl=require`. On the free plan, Neon suspends after 5 idle minutes. Waking it, together with a Cloud Run cold start, took more than the default 3-second connect timeout on 5 Dec 2026: the new instance failed its startup catalog read, exited, and the first request got 503. So the service sets `DATABASE_CONNECT_TIMEOUT_SECONDS=6`, still inside the 8-second request deadline. The migrate and sync jobs don't read that setting and use asyncpg's 60-second default. On the paid plan at launch, scale-to-zero is turned off and the timeout can return to 3.

**10. Edge settings and cost guardrails.** On the `stovekin.app` zone: Always Use HTTPS, minimum TLS 1.2, HSTS with a one-year max-age and `includeSubDomains`, and Cloudflare's free managed WAF rules. `includeSubDomains` binds every current and future `*.stovekin.app` name to HTTPS, which is hard to undo. That is acceptable because every name in use (`api`, `images`, `audio`) is already HTTPS only, and the whole `.app` top-level domain is on browsers' HSTS preload list anyway. The zone is not submitted for preload itself. Bot Fight Mode stays off: on the free plan it covers the whole zone, and it would challenge the phone app, which cannot solve a browser challenge. A Google Cloud budget on `stovekin-prod` emails at $10 and $25 a month. Budgets alert but don't stop spending, so the real caps are the 3-instance limit and Neon's plan limits. Neon spending notifications are on once it is on a paid plan. The free plan's single rate-limiting rule is already used by the photo and audio hosts and can only match on path, so the API's limit lives in the Worker, using the Workers rate-limiting binding: 300 requests in 10 seconds per client IP, counted per Cloudflare location, answered with 429 and `Retry-After: 10`. The origin is not called for a limited request. Large mobile carriers, Indian ones included, put many phones behind one carrier-grade NAT address, so the limit is set well above what one phone sends. The Worker logs each limited request, without the IP, to Workers Logs, and those hits are reviewed there after launch and the limit raised if real users trip it. A missing binding makes the Worker answer 503 rather than forward unlimited.

**11. One environment for now.** Only production exists. A staging service on a Neon branch is added before the store launch, when outside testers are on release builds and a bad deploy would reach them.

**12. Backups.** The database is not backed up separately. It is rebuilt from this repository, which the backup plan already copies. Neon's history window covers a bad sync between runs.

## Consequences

- Release builds of the phone app set `EXPO_PUBLIC_API_URL=https://api.stovekin.app` (stovekin-mobile change), and testers get a working app.
- While minimum instances is 0, the first request after a quiet spell takes about 1 to 3 seconds (container start plus database wake). This is acceptable for testers. Launch sets the minimum to 1.
- The whole setup is a container plus a Postgres URL, so moving to another host or to Kubernetes (Tasks 8 to 10) changes the deploy step, not the app.
- The API gains an origin-lock check (`ORIGIN_AUTH_KEYS`, rule 2a), built and tested before the first public deploy. Direct `run.app` requests get 403.
- From the store launch, the Worker needs Workers Paid at $5 a month.
- Google Cloud needs a billing account with a card, even inside the free tier.

## Not in this decision

- Hosting the web app. It is a static site and gets its own decision.
- A load balancer, Cloud Armor, or a second region.
- Exporting metrics and traces from production.
