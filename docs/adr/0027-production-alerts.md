# ADR-0027: Production alerts

- Status: Proposed
- Date: 2026-12-08
- Deciders: product owner
- Related: ADR-0021 rule 9 (nightly photo check), ADR-0022 (backup and restore drill), ADR-0024 (API hosting)

## Context

The API, the photo host and the backups run without anyone watching them. Today the only signals are GitHub's emails about a red scheduled run, sent among many others, and a tester noticing. The missing API address on 5 Dec was found by a tester. Nothing watches the API itself between deploys.

## Decision

**1. A failed scheduled check opens an issue.** The `Alerts` workflow runs when Photos, Backup or Restore drill finishes on main from a schedule or a manual start. A failure or timeout opens one issue per check, titled "Scheduled check failed: <check>" and labelled `alert`. A repeat failure comments on the open issue instead of opening another. The next green run comments and closes it. An issue reaches the owner's phone through the GitHub app, and an open `alert` issue stays visible until the cause is fixed. The workflow runs no repository code and holds only `issues: write`. It accepts only the three check names and GitHub's own run URL.

**2. Google Cloud Monitoring watches the API, defined in `deploy/monitoring/`.**

- An uptime check calls `https://api.stovekin.app/readyz` every 5 minutes from three regions, through Cloudflare as users do. The policy "Stovekin API is down" alerts when two or more regions fail for 10 minutes.
- The policy "Stovekin API errors above 5%" alerts when more than 5% of Cloud Run requests to `recipe-api` end in a 5xx for 10 minutes. At low traffic one 5xx among fewer than 20 requests is already above 5%; what keeps a single error from paging is the 10-minute duration across 5-minute windows. If quiet periods start paging, add a second condition (combiner AND) requiring a minimum count of 5xx responses. Revisit both at launch.
- Both go to an email channel. `deploy/monitoring/apply.sh` creates the channel, the check and the policies once, in Cloud Shell. It asks for the address, which never goes into the repository. The policy files are the source of truth: a change is a reviewed pull request, applied by deleting the policy and running the script again.

The uptime check costs nothing at this volume (Cloud Monitoring includes 1 million uptime check executions a month per project; this is about 26,000). Three probes every 5 minutes also keep one Cloud Run instance from scaling to zero (idle instances retire after about 15 minutes). With request-based billing that costs nothing and removes most cold starts; a move to CPU-always-allocated billing would turn it into a standing cost.

**3. Budget alerts stay in Billing.** The $10 and $25 budget alerts from ADR-0024 are set on the billing account, which the deploy and repository can't reach. Their state is tracked on the hosting page, not here.

## Consequences

- A broken photo, backup or drill shows up as an open issue the next morning instead of an email that can be missed.
- An outage of the Worker or Cloud Run reaches the owner within about 15 minutes, whether or not anyone is using the app.
- The database is watched only through user-facing 5xx. `/readyz` never queries it (ADR-0014 rule 1), so it stays 200 while Neon is down, and a database outage pages only when real requests fail. Making `/readyz` query the database would break ADR-0014's liveness and readiness split and keep Neon's compute awake every 5 minutes. The follow-up is a separate data-path check (a cheap catalog or labels read) once scale-to-zero is off at launch (ADR-0024 rule 9).
