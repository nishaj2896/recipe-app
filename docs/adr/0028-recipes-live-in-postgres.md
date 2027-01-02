# ADR-0028: Recipes and the ingredient catalog move from Git to Postgres as the source of truth, with drafts, review and publish

- Status: Accepted (9 Dec 2026)
- Date: 2026-12-09
- Deciders: product owner
- Supersedes, once phase 3 ships: ADR-0005 rule 2 (the TOML files are the source of truth; `db sync` is the only writer), ADR-0002 rule 7 (the catalog as data files) for where the catalog lives, ADR-0024 rule 12 (the database is not backed up), ADR-0022 rule 6 (targets: "Recipes: nothing lost; back within an hour from any clone or bundle" and "Database: rebuilt by `db sync` within 30 minutes"; replaced by rule 7 below)
- Related: ADR-0001 (ids are never reused), ADR-0005 (Postgres schema and `db sync`), ADR-0007 (ranking in Postgres), ADR-0008 (recipe content), ADR-0021 (photos on R2, `scripts/photos.py`), ADR-0022 (backups and restore drill), ADR-0024 (Cloud Run, Neon, the api Worker), ADR-0026 (food-safety diff and content rules)

## Context

Every recipe is a block of TOML in `data/recipes/*.toml` in this public repository: 1,952 recipes in 49 files, about 4 MB. The ingredient catalog (about 800 ingredients with their diet, allergen, Jain and other flags, nutrient values and unit weights) is in `data/ingredients.v1.toml`, `data/nutrients.v1.toml` and `data/unit-weights.v1.toml`. A change is a pull request; CI, the food-safety diff (ADR-0026 rule 1) and the content rules (ADR-0026 rule 5) check it; a person merges it; the deploy workflow runs `db sync`, which rebuilds the Postgres tables the API reads (ADR-0005). The database is derived data, so it isn't backed up (ADR-0024 rule 12).

That has worked for one editor and a few thousand recipes. It stops working as the product grows, for reasons that already show:

- **Every recipe change is a code deploy.** A one-word fix to a step waits for CI, a merge, an image build, a migrate job, a sync job and a canary. Data and code ship together, so a bad code change blocks a recipe fix and the other way round.
- **Only people who can drive Git can edit.** Recipe writers, reviewers and nutritionists will not open pull requests against TOML. There are no roles: anyone who can merge can change anything.
- **History is per file, not per recipe.** "What did Dal Makhani say on 1 December, and who approved the change?" means reading `git log -p` across a 1,500-line file. There is no record of who reviewed a recipe, only who merged a pull request that touched it.
- **The content is public.** Anyone can clone every recipe, every step and every photo address from this repository. Protecting the content (a private source, a content licence, limits on scraping) was agreed as the next step after hosting.
- **Big files fight concurrent edits.** In the last month, 31 merged pull requests changed `data/`, many in parallel, and several needed rebases because they touched the same file.
- **Scale.** At tens of thousands of recipes, parsing every file on every sync, diffing whole files in review and rebuilding every row on every deploy become the slowest part of shipping.

Four things must not get worse:

1. **Food safety.** Nothing reaches a user with a food rule (vegetarian, Jain, halal, allergens, no onion or garlic, gluten-free) unless the ADR-0026 checks ran on it, and any change that shows a recipe to more people with a food rule needs a person's confirmation.
2. **The read path.** The API, ranking in SQL (ADR-0007), cursors and the phone app keep working with no change visible to users.
3. **Recoverability.** Once the database is the only copy, losing it must cost minutes of work at most, and restores must be rehearsed.
4. **The photo pipeline.** `scripts/photos.py apply` keeps writing image references during and after the move, and photos can keep being replaced at any time.

## Options

| | A. Keep Git as source (today) | **B. Postgres + own admin (recommended)** | C. Postgres + open-source CMS (Payload, Directus, Strapi) | D. Hosted CMS (Sanity, Contentful) |
|---|---|---|---|---|
| Source of truth | TOML in Git | Our Postgres tables | The CMS's tables, synced into ours | The vendor's store, synced into ours by webhook |
| Food-safety gate | PR checks (works) | The same Python code, run at publish | Rewritten as CMS hooks in TypeScript or JavaScript: a second implementation of the food rules | Webhook after the fact, or the vendor's custom-workflow tier |
| Roles, review, audit | Merge rights only | Built to our rules | Review workflows and audit logs are paid tiers in Strapi and Payload; Directus is free below $5M revenue and 50 staff, then $499 a month | Included, per seat |
| Content stays private | No | Yes | Yes | Lives with a vendor |
| Build effort | None | About 4 to 5 weeks of PRs (phases below) | About 2 to 3 weeks, plus keeping two schemas in step for ever | About 2 weeks, plus a sync that can drift |
| Running cost now | $0 | $0 while testing; about $20 to $25 a month from launch (Neon paid plan, below) | Same, plus a Node service | $0 to $99 a month, then per seat |
| At millions of users | Read path is fine; authoring doesn't scale past one Git-fluent editor | Read path unchanged; authoring scales with roles | Read path unchanged; authoring scales, gate is duplicated | Read path unchanged; content and its history sit outside our backups |

Why B: the reason this app has a review step at all is food safety, and the safety rules live in the Python domain (diet order, allergens, Jain, halal, the safety snapshot). Options C and D would either duplicate those rules in another language, which is the drift ADR-0005 rule 5 already refused for ranking, or check after publishing, which is too late. A CMS saves building forms and a list page; it does not save the part that matters. Option A stays acceptable only while one engineer edits and the content can be public; both stop being true at launch.

Pricing checked on 9 Dec 2026: [Neon](https://neon.com/pricing), [Cloudflare Zero Trust](https://www.cloudflare.com/en-gb/sase/products/access/), [Payload, Strapi, Directus licences](https://focusreactive.com/blog/payload-vs-strapi-vs-directus/).

## Decision

### 1. What moves, and what stays

- **Recipes move**: everything in `data/recipes/*.toml` (name, serves, times, waits, ingredients with amounts, steps, image reference, cuisine, courses, moods, tags, pairings, aliases).
- **The ingredient catalog moves too**, after the recipes (phase 3b): every ingredient with its category, diet, allergens, Jain, onion and garlic flags, search terms, photo, nutrient values and unit weights. It goes through the same draft, review and publish flow, with a stricter check (rule 3), because one flag on one ingredient changes the answer for every recipe that uses it. Ingredient ids are published and never reused (ADR-0001).
- **What stays in Git, as code:** the food-rule logic and its code-side lists (the halal rule ids, the Jain and keyword exceptions in `tests/infra/test_catalog_keywords.py`, `scripts/safety_diff.py`, the diet order). They decide how flags become answers, so they change only through pull requests, keep the food-safety diff on those pull requests, and reach production through a deploy (rule 4 pins the publisher to that deploy).

### 2. Schema: an authoring side and a read side

Postgres keeps the tables the API reads today (`categories`, `ingredients`, `ingredient_search_terms`, `catalog_state`, `recipes`, `recipe_ingredients`, search names, tags, nutrition, photo sizes) exactly as they are. They become the **read model**: written only by the publish step, read only by the API. Ranking, cursors and every endpoint stay unchanged (ADR-0005, ADR-0007).

New authoring tables, added by Alembic migrations:

| Table | Holds | Rules |
|---|---|---|
| `recipe_heads` | one row per recipe id: the published version number, status (live or retired), `updated_at` | The recipe id is the same UUID as today and is never reused (ADR-0001). Retiring hides a recipe; nothing is deleted. |
| `recipe_versions` | (recipe id, version number), the whole recipe as a JSONB document, `schema_version`, a SHA-256 of the canonical document, `status` (draft, in review, published, superseded, rejected), `based_on` (the published version it was edited from), author, created, reviewer, reviewed, publisher, published | A version is immutable once it leaves draft. The document is validated by the same domain loader that reads TOML today, so one schema decides what a valid recipe is. |
| `ingredient_heads`, `ingredient_versions` | the same pair for the catalog: one document per ingredient, holding its flags, search terms, photo, nutrient values and unit weights | Same rules as the recipe pair. A changeset may hold recipe and ingredient versions together, so a new ingredient and the recipes that need it publish at once. |
| `changesets` | a named group of versions reviewed and published together, its status, its food-safety report, its digest of looser lines | The database form of a pull request: "Fix batch 15 of the audit" publishes 40 recipes at once, or none. |
| `audit_log` | every action: who, when, what, from where, before and after hashes | Append-only. The admin and publisher roles can add rows, never change them: a trigger refuses `UPDATE` and `DELETE`. The admin login can also read it, for the Audit log screen, which the admin API shows to the owner only. The table owner (used only by the migrate job) or a Neon superuser could still disable the trigger, so the tamper-evident copy is the nightly dump in B2 under Object Lock (rule 7): a changed or missing row shows up against it. |
| `publish_log` | one row per publish: a counter that rises by one, the changeset, the recipe and ingredient ids it changed, the new catalog `content_hash`, the time | Lets API instances notice a publish with one indexed read and reload only the recipes that changed (rule 6). |
| `publish_requests` | changeset id, who asked, when, outcome | The only thing the admin can hand to the publisher (rule 4). |

Why a full JSONB copy per version, rather than versioned rows per ingredient and step: a recipe is always read, reviewed, diffed and published whole. Whole-document versions make history, diffs and rollback a single-row read, and they are tiny (about 2 KB each; 10 versions of 50,000 recipes is about 1 GB). The relational read model keeps everything the search needs to filter and rank.

### 2a. Derived columns are rewritten whenever their inputs change

The read model stores values the domain derives from a recipe *and* the catalog *and* the food-rule code: diet, allergens, Jain, halal, onion and garlic, gluten-free, nutrition per serving and its badges, iron-rich, all-staples and the ranking weights (ADR-0005 rule 3, ADR-0007, ADR-0020). Today `db sync` recomputes them for every recipe on every deploy, so they can't go stale. After the move, three things can change those inputs, and each one rewrites the affected rows:

- **A recipe publish** writes the published recipes' rows from their new versions.
- **An ingredient publish** (phase 3b) rewrites every live recipe that uses a changed ingredient. The publisher computes the new rows in Python with the changeset's catalog, passes them to `publish_changeset()`, and the function writes them, the catalog rows and the new `content_hash` in one transaction. `publish_log` lists the recipe ids as well as the ingredient ids, so API instances reload both.
- **A deploy that changes the domain code** (a food-rule list, the diet order, the nutrition rules, the scoring weights). The deploy runs a `db recompute` job after migrations and before the candidate revision takes traffic: it reads every published version and the catalog from the database, computes the rows with the new image's code, and rewrites the ones that differ through the same function, with a `publish_log` row of its own. It replaces `db sync` from phase 3a. Like `db sync` today, it briefly changes rows under the revision still serving, which only matters for the few seconds before traffic moves, and the food-safety queries then check the candidate against them (ADR-0026 rule 4). In phase 3a, while catalog PRs still exist, `db sync` loads the catalog from the files and then runs the same recompute over the published recipes.

A nightly check recomputes every row and opens an issue on any difference, so a missed path shows up within a day.

### 3. The workflow: draft, review, publish

1. **Draft.** A writer creates a version based on the current published one (or a new recipe). Drafts are invisible to users and to the public API.
2. **Submit.** The writer puts one or more drafts in a changeset and submits it. Validation runs at once: the domain loader, the ADR-0026 rule 5 content rules (quantities per serving, every ingredient used in the steps, defining ingredients present, waits and times) and the food-safety snapshot of the changeset against production. The report is stored on the changeset.
3. **Review.** A reviewer sees a per-recipe diff (fields, ingredient table, steps word by word, photo before and after) and the food-safety table with looser and stricter lines exactly as the pull request table shows them today.
4. **Publish.** A person with the publisher role presses Publish. The admin only records a publish request with the changeset id; it cannot publish. The separate publisher job (rule 4) then, in one transaction: takes an advisory lock; reads the changeset's versions from the database itself; checks every version's `based_on` is still the published version (if someone published in between, the draft must be refreshed first, like a rebase); re-runs validation, the content rules and the food-safety diff against what is live now, with the catalog production uses (rule 4); refuses if any looser line is unconfirmed; and calls `publish_changeset()` with the rows it computed, which writes the read-model rows (rule 2a), marks the versions published and the old ones superseded, appends to `publish_log`, and writes the audit rows. If any step fails, nothing changes and the request records why.
5. **Rollback** is a new version whose document is an older published one, through the same steps. History is never rewritten.

A looser change (ADR-0026 rule 2) needs a reviewer to tick each looser line, and the publish step checks the digest of those lines, so a later edit to the changeset clears the ticks. This is the `safety-reviewed` label, moved into the database.

**Ingredient changes get a stricter check.** For a changeset with any ingredient version, the publisher computes the food-safety snapshot of every live recipe twice, with the live catalog and with the changeset applied, and lists every recipe whose answer moves, grouped by the ingredient that moved it. Any looser line needs a tick, as above. Retiring an ingredient is refused while a live recipe uses it. On publish the catalog `content_hash` in `catalog_state` is recomputed, and every recipe that uses a changed ingredient has its derived columns rewritten in the same transaction (rule 2a). The rewrite covers every such recipe, not only those whose food-rule answers move, because a nutrient or unit-weight change moves calories and badges without moving any answer. `publish_changeset()` works out that set itself from `recipe_ingredients` and refuses rows for any other set, and the report lists each recipe whose answers, content rules or per-serving numbers change. A name or search term that a draft adds and another live ingredient already answers to fails the check, because a term finds one ingredient; only added words count, so the few pairs that already share a word (basil and dried basil) can still be edited. Ingredient publishing stays off until the catalog flip (`catalog_state.ingredients_source`, like `recipes_source`). Adding a new ingredient comes after editing existing ones.

Scheduled publish ("go live at 6 AM on Diwali") is a later addition: a scheduler calls the same publish step at the stored time.

### 4. Roles and sign-in

| Role | Can |
|---|---|
| writer | create and edit drafts, submit changesets |
| reviewer | everything a writer can, plus review, tick looser lines, reject |
| publisher | everything a reviewer can, plus publish, retire, roll back |
| owner | manage roles; read the audit log |

- **No one approves their own work.** The publish step refuses a changeset whose versions were authored by the publisher. Exception for a one-person team (decision D4): the owner may self-publish with a typed reason, recorded in the audit log and flagged in the weekly report.
- **Automated writers are writers only.** Claude threads that fix recipes today will create drafts through the admin API with a Cloudflare Access service token mapped to the writer role. They can never review or publish. `scripts/photos.py` gets its own service token that can only change the `image` field (rule 8).
- **Sign-in is Cloudflare Access** in front of the admin, on the existing Cloudflare account: Google sign-in with two-step verification, free up to 50 users. The admin checks the signed `Cf-Access-Jwt-Assertion` header on every request (issuer, audience, expiry, against Cloudflare's published keys), so a request that reaches Cloud Run without it is refused, in the same fail-closed way as ADR-0024 rule 2a. We write no password handling.
- **Three services, three database roles.**
  - `recipe-api` (the public API, role `recipe_api`): read-only on the read model. No access to drafts, versions, changesets or the audit log, so a bug in the public API can't read unpublished drafts.
  - `recipe-admin` (Cloud Run service, scale to zero, refuses any request without a valid Access JWT; role `recipe_admin`): writes drafts, changesets, reviews and publish requests. It has no `EXECUTE` on `publish_changeset()` and no write access to the read model. Its own checks while editing are previews for the writer, not the gate.
  - `recipe-publisher` (Cloud Run job, role `recipe_publisher`): the trust boundary for food safety. It alone has `EXECUTE` on the `SECURITY DEFINER` function `publish_changeset()`, which is the only way to write the read model. It accepts nothing from the admin except a changeset id in `publish_requests`, reads the versions itself, and runs the Python checks itself. The admin's service account may only start the job (`run.jobs.run`, no argument overrides); the job then works through every pending request.
- **What the database function guarantees, and what it doesn't.** A SQL function can't run the Python food-safety diff. So `publish_changeset()` does not claim to run it. It guarantees that the read model changes in one place, atomically, with audit rows, and it refuses unless the publisher passes a safety report whose hash matches the changeset's current version hashes and the live `based_on` hashes. A stale or mismatched report can't be published. The guarantee that the checks ran rests on `recipe-publisher` being the only caller, which the grants enforce.
- **The publisher checks against what production runs.** `recipe-publisher` is built from the same image as `recipe-api` and updated by the same deploy run once the new revision serves all traffic and has passed the public check (a rolled-back deploy leaves the job on the image that serves again). Its settings come from that run: the database login and the GitHub token from Secret Manager at pinned versions, like every other job secret, and `PUBLISHER_IMAGE` from the image it deploys. Without them it refuses to run; only an explicit local run (`PUBLISHER_LOCAL=1`, never in production) skips the guard and the backup start. It loads the catalog from the database (`catalog_state` and the ingredient tables), not from files in its image, and re-reads `catalog_state` under the publish lock. Before each publish it reads the API service from the Cloud Run Admin API with its own service account (`roles/run.viewer`, through the metadata server, no key) and refuses if the image digest of the revision serving 100 % of traffic differs from its own (`PUBLISHER_IMAGE`, set by the deploy), and while a deploy is rolling out (the newest revision is not the one serving, as while a `candidate` waits at 0 % or after a rollback, or traffic is split), so a publish is never checked against one code version and served by another. Requests it doesn't claim stay pending. Nothing leaves them stuck: the deploy run starts the job once after every successful rollout, which publishes what waited during it, and pressing Publish again on a pending request keeps that request and starts the job again (it shows as "Start again"; a request that is running can't be asked again); a request a dead run left `running` is refused after 10 minutes so the changeset can be asked again. The code-side food-rule lists (halal, Jain, keyword exceptions) live in that image, so this pins rules and data together. The admin has its own image, and nothing it computes is trusted at publish.
- **Service tokens expire.** Cloudflare Access service tokens for Claude writers and `photos.py` are created with a one-year lifetime, rotated on that schedule and at once on any suspicion, and listed in the hosting page's "Renewals and upkeep" table. Scope is enforced by the admin on content, not only by the token's role: a changeset from the photo token is refused unless every change is to the `image` field. A service token's request carries no email: Access names the token's client id (`<32 hex>.access`) in the JWT's `common_name`, and `ADMIN_ROLES` maps that id to `writer` or `photos`, the only two roles a service token can hold (the admin refuses a map that gives one more, and a person the `photos` role). The `photos` role may open, fill and submit changesets but not review or publish, and only drafts and changesets it started itself, so it can never overwrite, discard or move a person's work; every draft it saves, adds or submits must differ from its published version only in `image`, and that `image` must be a well-formed photo record (`version`, `sizes`, `alt`). Carrying drafts and confirming a carry's conflicts are for people: no `photos` role, and no service token confirms a carry.

### 5. The admin

Its own small web app, built in the same stack as `web/` (React, TypeScript) against an admin API in this repository's Python code, so validation and the food-safety diff are the same functions CI runs today. Screens: recipe list and search; editor (structured form, ingredient picker from the catalog, live validation); changeset with diff and food-safety table; history per recipe with "restore this version"; audit log. Built in phase 2 and 3 PRs, one screen at a time, each with mockups for approval first.

In phase 2 the admin is read only, served at `admin.stovekin.app` by `recipe-app admin` from its own image: the `admin` target of the same Dockerfile, which adds the `admin` dependency group (the token check's `cryptography`) to the API's runtime. The API image never carries that group. The admin image has the same CI gates (non-root, Trivy, a read-only smoke test) with its own size limit of 175 MB, because the API's 150 MB limit (ADR-0015 rule 1) can't fit `cryptography`. It runs as its own Cloud Run service with `ADMIN_HOST=0.0.0.0` (set in the image) on Cloud Run's `$PORT`.

- **Settings.** `ACCESS_TEAM_DOMAIN` and `ACCESS_AUDIENCE` say which Access tokens it accepts. `ADMIN_ROLES` is a JSON object of email to role (`owner`, `publisher`, `reviewer`, `writer`, `reader`). An email not listed gets 403 even with a valid token, so the Access policy and this list must both admit a person. The service refuses to start if any setting is missing or malformed, and its errors never echo an email.
- **Token check.** Only RS256 tokens signed with Cloudflare's published keys for the team are accepted (an HS256 token is refused). Issuer, audience, expiry and `email` are required, with 30 seconds of leeway. Keys are cached for an hour. `/healthz` is the only path without a token. Every response is `no-store` and carries the API's security headers.
- **Screens.** The image also carries the built `web/admin` app (a Node stage builds it with `npm ci --ignore-scripts`; Node itself never reaches the image). Every path that isn't `/api`, `/healthz` or a built asset gets `index.html`, behind the same token check. The page's CSP allows only its own origin plus photos from `images.stovekin.app`: no inline script or style, no framing, no forms. Hashed assets are cached privately for a year; everything else is `no-store`.
- **The path in.** `admin.stovekin.app` is a Worker custom domain (`deploy/cloudflare/admin-worker`) behind a Cloudflare Access application. Access stops a signed-out visitor before the Worker. The Worker refuses a request without an Access token (403), allows reads, and writes (`POST`, `PUT`, `PATCH`, `DELETE`, from phase 2 part 2) only when the browser's `Origin` is the admin's own address and the body is at most 128 KB, drops any `X-Origin-Auth` and forwarding headers the client sent, adds its origin key, and forwards to the `recipe-admin` service. As for the API (ADR-0024 rule 2a), the service accepts only requests that carry that key: the same `OriginLock`, outside the Access check, with keys from Secret Manager's `admin-origin-auth-keys` (one, or two during a rotation). Without it everything but `/healthz` gets 403 before any token is checked, so the `run.app` address serves nothing, can't be made to verify tokens, and puts no bug in the token check or slip in the Access policy within reach of anyone who skips Cloudflare.
- **Deploy.** `.github/workflows/deploy-admin.yml` follows Deploy API: the newest deployable commit on main after green CI, approval of the `production` environment, the image gate before any sign-in, keyless sign-in, a candidate revision that must answer `/healthz`, refuse every other path without the origin key (403) and refuse a keyed request without a token (401) before it takes traffic, then a check that the public address sends a signed-out visitor to Access, with a rollback if it doesn't. One instance at most, with a pool of two connections plus one under a burst, inside the login's limit of 5. `DATABASE_URL` (the `recipe_admin` login), `ADMIN_ROLES` and `ADMIN_ORIGIN_AUTH_KEYS` come from Secret Manager at pinned versions; the Access team and audience are `production` environment variables.
- **Database login.** It connects as `recipe_admin`, created once by the database owner. In phase 2 it can only read the tables it shows, by name. It gets no default privileges, so a table added later stays closed to it until a migration or an ADR grants it:

  ```sql
  CREATE ROLE recipe_admin LOGIN PASSWORD '…' CONNECTION LIMIT 5;
  ALTER ROLE recipe_admin SET default_transaction_read_only = on;
  ALTER ROLE recipe_admin SET statement_timeout = '5s';
  GRANT CONNECT ON DATABASE neondb TO recipe_admin;
  GRANT USAGE ON SCHEMA public TO recipe_admin;
  GRANT SELECT ON recipe_heads, recipe_versions, ingredient_heads, ingredient_versions,
                  audit_log, publish_log, categories TO recipe_admin;
  ```

  Write access to drafts and changesets is granted in the phase that adds them (migration `ed79387e0954`, phase 2 part 2), by the migration itself and only where the login exists:
  - `recipe_versions`: `INSERT` and `DELETE`, and `UPDATE` of `document`, `schema_version`, `sha256` and `status` only, so author, base, version number and publisher can't be rewritten.
  - `changesets` (`SELECT`, `INSERT`, `UPDATE` of the title, status, times and check results), `changeset_versions` (`SELECT`, `INSERT`, `DELETE`), `changeset_ticks` (`SELECT`, `INSERT`; append-only by trigger) and `audit_log` (`SELECT`, `INSERT`).
  - Nothing on the read model, `recipe_heads` or the catalog.
  - A trigger, keyed on the login's name so that a later grant that is too wide can't widen it, lets `recipe_admin` create only drafts, change only drafts and versions in review, move them only to `in_review` or `rejected`, and never set a publisher. For every role, a draft can now only move to `in_review`; `in_review` to `published` is the publisher's step in phase 3a.
  - A new draft must be the recipe's next version number and be based on its published version.
  - Changesets, for `recipe_admin`: it can only open one, then move it from `open` to `submitted` or `withdrawn`, or from `submitted` to `withdrawn`. It can never set `published`, and a withdrawn or published changeset is closed. A submitted changeset isn't reopened, because its versions are frozen in review: the writer withdraws it and starts a new one, as with a closed pull request. Only drafts can join a changeset, and membership changes only while it is open (discarding a draft still removes it).
  - A recipe has at most one version in `draft` or `in_review` (a partial unique index), so two changesets never race to replace the same published version. **Trigger:** several writers editing the same recipe. **Path:** per-writer drafts, merged at submit, with the publisher's `based_on` check already refusing a stale base.
  - Phase 3b (migration `a7c3e9f1b254`) gives ingredient drafts the same terms: `ingredient_versions` (`INSERT`, `DELETE`, `UPDATE` of the same four columns), `changeset_ingredient_versions` (`SELECT`, `INSERT`, `DELETE`) and `SELECT` of `catalog_state.ingredients_source`. The same triggers apply: next version, based on the published one, drafts only, one pending edit per ingredient.

  The read-only default stays: the admin opens a read-write transaction only in the handlers that write, so a bug in any read path still can't write.
- **Writes and cross-site requests.** Access signs a person in with a cookie, so another site could try to make a signed-in browser send a write. Every write must carry the admin's own `Origin` (checked by the Worker and again by the admin, `ADMIN_PUBLIC_ORIGIN`) and, except `DELETE`, a JSON body, which a page on another origin can only send after a CORS preflight the admin never answers. A script signed in with a service token (rule 4) sends no `Origin` and no cookie; both the Worker and the admin let such a write through only when the Access token names a service token, not a person, and there is no cookie, so a browser session can't use that path (a browser always sends `Origin` on a write). Roles: writers, reviewers, publishers and the owner can edit; readers can't. Ticking a looser line needs reviewer, publisher or owner, and no one ticks a change they wrote except the owner with a typed reason (decision D4).
- **Food-rule answers.** For any version, the answers are computed with the app's own parser against the published catalog and nutrition. They are the same answers and the same looser or stricter sorting as the CI food-safety diff, and a test fails if the two disagree.
- **Search.** Name search keeps recipes whose name or one of whose also-known-as names contains every word typed. It is an `ILIKE` over the published documents, fine at thousands of recipes. **Trigger:** a list page above 200 ms. **Path:** a trigram index on the published name, as the API's search already has (ADR-0012).

### 6. Publishing reaches users within a minute

- API instances keep their in-memory data (the catalog, cached bodies) as today, and poll `publish_log` every 15 seconds for rows past the last counter they saw, one indexed read. Each row names the recipe ids it changed, so an instance drops and reloads only those, not all 50,000. An instance that finds a gap in the counter, or is more than 1,000 rows behind, reloads everything. Polling is chosen over Postgres `LISTEN/NOTIFY` because Cloud Run instances scale to zero and reconnect often, and a missed notification would leave an instance stale with nothing to correct it; a poll always catches up.
- Recipe responses carry an `ETag` from the published version hash. Today the api Worker does not cache at the edge. When traffic needs it (trigger below), the Worker caches recipe-detail responses keyed by URL, and the publish step purges those URLs through the Cloudflare API. No user ever sees a draft, because drafts never reach the read model.
- **Search cursors across a publish.** Cursors bind the catalog `content_hash` and `SCORING_VERSION` (`services/search.py`), not recipe content, and that stays. A recipe-only publish leaves `content_hash` alone. The swipe deck is keyset-paginated on (score, id), so a publish in the middle of someone's deck can only affect the recipes in that changeset: one may appear twice or be missed in that open deck. Every other recipe keeps its place. Resetting every open deck on every publish, by adding the `publish_log` counter to the cursor, would send users back to the first card several times a day for changes that almost never touch their deck, so the bounded drift is accepted. If it shows up in practice (repeat views per deck, measured in the app's analytics), the fix is to add the counter to the cursor and resume from the last seen id. Name search pages by offset, not by cursor, so there a publish can shift the next page by as many recipes as the changeset added or removed; also accepted.
- **Ingredient publishes change `content_hash`**, which ends every open deck's cursor: the next page answers as an expired cursor does today and the deck starts again. Catalog changes are expected a few times a week, not hourly, so this is accepted. API instances reload the whole catalog (about 800 rows) when a `publish_log` row carries a new hash. From phase 3b, `content_hash` is the SHA-256 of the catalog in canonical form (the serializer of rule 10, phase 0), computed by the publisher and stored in `catalog_state`, so the same catalog always has the same hash whether it was loaded from files or from the database.
- The phone app needs no change: it reads the same endpoints.

### 7. Backups, now that the database is the only copy

1. **Neon plan.** While testing, the free plan: $0, 6 hours of point-in-time history, 100 compute-hours a month (past that the database pauses until the next month, as it would today). Changes are expected a few times a day at most, so the dumps below carry the recovery. **Trigger to move to the Launch plan** (7 days of point-in-time restore, no scale-to-zero, about $20 to $25 a month): the store launch, or the first writer other than the owner, whichever comes first.
2. **Logical export to B2, nightly and after every publish.** Each dump is a `pg_dump` of the authoring and read tables plus a JSON export of every published recipe and ingredient, about 5 MB compressed.
   - **Nightly**, by the backup workflow (ADR-0022), to `b2:stovekin-backup/db/nightly/`, under the bucket's default lock (compliance, 365 days). It also covers drafts saved since the last publish. About 2 GB a year. The dump is taken with the `recipe_backup` login, which can only read: `SELECT` on every table and sequence, its sessions forced read-only, at most 2 connections. It is created once, by the database owner:

   ```sql
   CREATE ROLE recipe_backup LOGIN PASSWORD '…' CONNECTION LIMIT 2;
   ALTER ROLE recipe_backup SET default_transaction_read_only = on;
   GRANT CONNECT ON DATABASE neondb TO recipe_backup;
   GRANT USAGE ON SCHEMA public TO recipe_backup;
   GRANT SELECT ON ALL TABLES IN SCHEMA public TO recipe_backup;
   GRANT SELECT ON ALL SEQUENCES IN SCHEMA public TO recipe_backup;
   ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public GRANT SELECT ON TABLES TO recipe_backup;
   ALTER DEFAULT PRIVILEGES FOR ROLE neondb_owner IN SCHEMA public GRANT SELECT ON SEQUENCES TO recipe_backup;
   ```

   The default privileges matter: without them a table added by a later migration would be unreadable to `pg_dump`, and the nightly dump would fail. Its connection URL is the `BACKUP_DATABASE_URL` secret of the `backup` environment, and nowhere else. The same job then restores the dump into a scratch Postgres of the same major version as Neon (18), checks out the commit the database was last synced from (`db sync` records it as `catalog_state.data_revision`, from the image's `RECIPE_APP_REVISION`), and runs that commit's `recipe-app db check` against its `data/`. So a dump that does not restore, or a database that has drifted from the files it was synced from, turns the run red, and a red scheduled run opens an issue (ADR-0027); a deploy that is behind `main` does not. The copy to B2 runs before those checks, so a failed check never costs a night's dump.
   - **After every publish**, started by the publisher job once the publish commits, to `b2:stovekin-backup/db/publish/`. The publisher holds no backup key: it starts the `publish-backup.yml` workflow with a fine-grained GitHub token that can only start workflows in this repository (Actions: write; renewed yearly, in the Renewals table), and that workflow dumps with the read-only `recipe_backup` login, uploads, restores the dump into a scratch database and writes the mirror (item 3) from the restored copy. If the start fails, the publish stands and the nightly dump covers it (decided 10 Dec 2026). Each file is uploaded with its own 30-day compliance retention (B2 documents that an upload can override the bucket default; that a shorter value is accepted is confirmed with a test upload in phase 1, and if B2 refuses it, publish dumps go to a separate bucket, `stovekin-backup-recent`, with the same 30-day lock as its default), and a lifecycle rule on that prefix hides files after 31 days and deletes them a day later, once their lock has ended. At a few publishes a day that holds well under 1 GB. The workflow uses the `backup` environment's B2 key, which can write and set retention but never delete.
   - A file under the 365-day lock can't be deleted by anyone, so nothing is thinned out of `db/nightly/`; the bucket stays inside B2's free 10 GB for about four years, and the Renewals and upkeep table gets a yearly check of its size.
3. **A private Git mirror, `stovekin-recipes`**, written on every publish: the published recipes and catalog in today's TOML file layout, one commit per publish ("Publish #N", the `publish_log` counter), pushed with a deploy key that can write only that repository. It keeps a readable history outside the database, keeps every downstream tool working (rule 9), and is included in the monthly Git bundles.
4. **The quarterly restore drill** (ADR-0022 rule 9) also restores the newest dump into a scratch Neon branch, checks the recipe count and the published-version hashes against production, and deletes the branch.
5. **Targets.** Published recipes and ingredients: nothing lost (a dump follows every publish); back within one hour from the newest dump. Unpublished drafts: at most one day lost if Neon itself is lost. Mistaken edits within the last 6 hours (free plan) or 7 days (Launch plan) can also be undone with Neon's point-in-time restore, and any older mistake by publishing an earlier version.

### 8. The photo pipeline during and after the move

- **Phases 1 and 2 (Git is still the source):** nothing changes. `photos.py build`, `upload` and `apply` work exactly as today, and `apply` edits the TOML image lines in a PR.
- **Phase 3 onwards:** `photos.py apply <dir>` sends the image lines to the admin API instead, as one changeset titled after the folder, with its own service token that can only change `image`. The changeset shows each before-and-after photo, and the owner publishes it from the admin. A photo-only change is still reviewed (a wrong photo is a correctness bug) but never changes a food-rule answer, so it has no looser lines to tick. `photos.py check` and the nightly Photos workflow read the published list from the API's database export instead of `data/`.
- Photos stay on R2 under immutable keys (ADR-0021). Nothing about storage, sizes or the R2 lock changes.

### 9. Everything else that reads `data/` today

| Reader | Today | After phase 4 |
|---|---|---|
| `db sync` (deploy) | rebuilds the catalog and recipes from TOML | replaced by `db recompute` (rule 2a): data comes from publish, and the deploy only recomputes derived columns with the new code |
| Food-safety diff, content rules (ADR-0026) | on data PRs | on every changeset at submit and publish; on PRs that change the food-rule code, against the published data from the mirror |
| `scripts/safety_queries.py` (deploy canary) | snapshot from the PR | snapshot from the published recipes |
| Tests | full `data/` | a small checked-in fixture set for unit tests; one CI job reads the private mirror with a read-only token for whole-catalog tests |
| stovekin-mobile `record-voice` and CI | check out public recipe-app | check out `stovekin-recipes` with a fine-grained read-only token |
| stovekin-mobile `photo-tints.py`, CSV exports, Mac backup (Plan Z) | read a recipe-app checkout | read a `stovekin-recipes` checkout |
| Restore drill | loads the recipe book from the bundle | also loads the mirror and the dump |

Because the mirror keeps the same TOML layout, most of these change one path or one checkout step.

### 10. Migration in phases, each reversible until the flip

After a one-PR phase 0, each phase is its own set of small PRs, reviewed and merged one at a time.

| Phase | What ships | How it is proven | Roll back |
|---|---|---|---|
| **0. Canonical files** | Two PRs. The first rewrites `data/recipes/*.toml` in the canonical serializer's output (`src/recipe_app/infra/canonical_toml.py`): fixed key order, one layout, no hand-written comments. The 320 whole-line comments (file headers citing ADR-0008, "ids are never reused" notes) move to `data/recipes/README.md`. The 1,651 comments after `pairs_with` stay, but are generated by the serializer from the names of the recipes they point at. A test then requires every recipe file to be in canonical form. The second does the same for the three catalog files, after the source details now held in comments in `nutrients.v1.toml` (USDA record names, why a proxy record stands in, where an iron value comes from) become fields, so nothing is lost. Because of the generated comments, a recipe's canonical text depends on the names of the recipes it pairs with: renaming one recipe changes the text of every recipe that pairs with it. So the canonical form of a recipe is defined only together with the published state it belongs to, and every writer (the check in phase 1, the mirror) formats with the full name map of that one state, never version by version. | The parsed recipe book and the food-safety snapshot before and after each rewrite are identical. | Revert the PR. |
| **1. Expand** | Migrations for the new tables and roles. `db sync` also writes each recipe and ingredient as a published version (author "git import"). Nightly dump to B2. | Two checks in CI and nightly: every file exported from the published state with the canonical serializer, using that state's full name map for the `pairs_with` comments, is byte-identical to the same file in `data/` (possible only after phase 0); and, as a second, independent proof, the parsed documents, counts and food-safety snapshot from the database equal those from the files. | Drop the new tables; nothing reads them. |
| **2. Parallel run** (at least 7 days; shortened from 2 weeks on 10 Dec 2026) | Admin read-only (browse, history, diff), then drafts and changesets that can be submitted and validated but not published. Git is still the only writer. | A nightly job compares the database's published recipes with `main`'s `data/` and opens an issue on any difference. Safety reports from changesets are compared with the PR table for the same edits. | Turn the admin off. |
| **3a. Flip recipes** | Publish turned on for recipes (a migration sets `catalog_state.recipes_source` to `database`). A test fails any PR that changes a file in `data/recipes/` (they stay frozen until phase 4). `db sync` stops reading recipe files: it loads the catalog from the files and the published recipes from the database under the publish lock, recomputes their derived columns (rule 2a) and writes no recipe version; `db check` compares only the catalog files. The mirror starts. `photos.py apply` sends recipe photos to the admin. The pull-request food-safety diff (both sides), the deploy's food-safety snapshot and canary (ADR-0026 rule 4) and the nightly photo check read the published recipes from the mirror with a read-only token (`MIRROR_READ_TOKEN`); if the mirror lags a publish, the canary stops the deploy before traffic moves. | The first real changesets go through end to end; the mirror's TOML matches the read model; the restore drill passes on the dump. | Import the mirror back to `data/`, turn publish off, re-enable sync. Possible because the mirror is written by the same canonical serializer that phase 0 put `data/` in. |
| **3b. Flip the catalog** (after at least 2 weeks of 3a) | Ingredient editing and publish turned on, with the stricter check (rule 3). A CI rule refuses PRs that change the catalog files. `db sync` is replaced by `db recompute`. | The first ingredient changesets show every affected recipe; their snapshot matches what the same change shows as a pull request. | As for 3a, for the catalog files. |
| **4. Contract** | `data/` deleted from the public repository's `main`. Downstream readers point at the mirror. The old sync code removed. Superseded ADR rules marked. | Two weeks of clean nightly comparisons after the flip; one quarterly drill green. | Only forward from here. |

Deleting `data/` from `main` does not remove it from the repository's public history, and that history is not rewritten (the decision of 29 Oct stands). New recipes and every edit after the flip are private. The content licence covers the published history.

### 11. How this behaves at millions of users, and what to change first

- **Reads** do not touch the authoring tables at all. They hit the same read model and indexes as today, behind the Worker. The first limits are Neon compute and the cold start of API instances, which ADR-0024 already owns. **Trigger:** p95 latency above 200 ms or Neon CPU above 70 % for a week. **Path:** a Neon read replica for the API role, then edge caching of recipe detail with purge on publish (rule 6), then more API instances.
- **Writes** are human-paced: dozens to hundreds of versions a day. One Postgres handles that with room to spare. Publishing takes one advisory lock, so two publishers queue rather than conflict.
- **Search** stays on Postgres `pg_trgm` (ADR-0012). **Trigger:** more than about 100,000 recipes or search p95 above 150 ms. **Path:** a dedicated search index (OpenSearch or Typesense) fed by the publish step's events, with Postgres kept as the source.
- **The publish-time safety diff** compares a changeset with what is live. For recipe changesets its cost grows with the changeset, not the catalog. An ingredient changeset re-checks every live recipe: about a second for 2,000 recipes and under a minute for 50,000 in the job, which is fine at a few catalog changes a week. **Trigger:** publish jobs over 5 minutes. **Path:** compute only the recipes that use the changed ingredients, through the `(ingredient, recipe)` index.

## Costs

| Item | Now (testers) | At launch | Notes |
|---|---|---|---|
| Neon | $0 (free plan) | about $20 to $25 a month | $0.106 per compute-hour, $0.35 per GB-month storage, restore history $0.20 per GB-month. The database is under 1 GB. Always-on at 0.25 compute is about $19 a month. |
| Cloud Run `recipe-admin` service and `recipe-publisher` job | about $0 | about $0 | Both scale to zero; a few people use the admin, and the job runs for seconds per publish. |
| Cloudflare Access | $0 | $0 | Free up to 50 users; $7 a user a month after. |
| B2 dumps (nightly and after each publish) | $0 | $0 | About 2 GB a year of nightly dumps under the 365-day lock, plus under 1 GB of 30-day publish dumps; inside the free 10 GB for about four years (rule 7). |
| Private mirror repository | $0 | $0 | GitHub free private repository. |
| **Total new spend** | **$0** | **about $20 to $25 a month** | Replaces the Neon spend already planned for launch in ADR-0024. |
| Build | about 4 to 5 weeks of PRs | | Phase 0 about 1 day, phase 1 about 1 week, phase 2 about 1 to 2 weeks (admin screens), phase 3a about 1 week, phase 3b and 4 about 1 week. |

## Decisions for the product owner

| | Question | Recommended |
|---|---|---|
| D1 | Which approach? | B: Postgres with our own admin |
| D2 | Move the ingredient catalog too? | Yes, after the recipes (phase 3b), with the stricter whole-catalog safety check; food-rule code stays in Git (rule 1). Decided by the product owner, 9 Dec 2026 |
| D3 | Admin sign-in | Cloudflare Access with Google sign-in and two-step verification, plus a JWT check in the admin (rule 4) |
| D4 | Self-publish while the team is one person | Owner may publish own edits with a typed reason, logged and flagged; strict "author can't publish" turns on as soon as a second reviewer exists |
| D5 | Claude threads as writers | Yes, writer-only service token; they can never review or publish |
| D6 | Backups and Neon plan | B2 dumps nightly and after every publish; Neon free plan while testing; Launch plan at the store launch or the first outside writer (rule 7). B2 and free plan decided by the product owner, 9 Dec 2026 |
| D7 | Private mirror repository `stovekin-recipes` in today's TOML format | Yes |
| D8 | Remove `data/` from the public repository's `main` in phase 4, without rewriting history | Yes |

## Consequences

- **Easier:** recipe and ingredient fixes go live in a minute, without a deploy; writers and reviewers who don't use Git can work; every recipe has a complete, attributable history; the content is no longer public; a bad recipe change is undone by publishing the previous version.
- **Harder:** the database is now precious. It needs the B2 dumps and a rehearsed restore now and the paid plan at launch, and those become standing upkeep items on the hosting page. The team owns an admin app, its sign-in and its role rules. Tests need a fixture set and a token to read the private mirror.
- **Risks, and their guards:** the read model drifting from the versions (guard: the nightly comparison in phase 2, then a nightly check that every head's published hash matches its read-model rows); a publish skipping the safety check (guard: only `recipe-publisher` can call `publish_changeset()`, it runs the Python checks itself on versions it reads from the database, with the catalog and code production runs, and the function refuses a report that doesn't match the current version hashes; the admin service can only ask); a lost admin token (guard: Cloudflare Access with two-step verification, writer tokens can't publish, every action in an append-only audit log); a failed migration in phase 3 (guard: phases 0 to 2 prove the round trip byte for byte and by parsed content before anything depends on it).
- **Deferred:** scheduled publish, edge caching, a dedicated search index, and AI-assisted review of drafts. Each has a named trigger above.
