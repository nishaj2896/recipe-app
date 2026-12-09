# ADR-0028: Recipes move from Git to Postgres as the source of truth, with drafts, review and publish

- Status: Proposed
- Date: 2026-12-09
- Deciders: product owner
- Supersedes, once phase 3 ships: ADR-0005 rule 2 for recipes (the TOML files are the source of truth), ADR-0024 rule 12 (the database is not backed up), ADR-0022 rule 6 (the database is rebuilt by `db sync`)
- Related: ADR-0001 (ids are never reused), ADR-0005 (Postgres schema and `db sync`), ADR-0007 (ranking in Postgres), ADR-0008 (recipe content), ADR-0021 (photos on R2, `scripts/photos.py`), ADR-0022 (backups and restore drill), ADR-0024 (Cloud Run, Neon, the api Worker), ADR-0026 (food-safety diff and content rules)

## Context

Every recipe is a block of TOML in `data/recipes/*.toml` in this public repository: 1,952 recipes in 49 files, about 4 MB. A change is a pull request; CI, the food-safety diff (ADR-0026 rule 1) and the content rules (ADR-0026 rule 5) check it; a person merges it; the deploy workflow runs `db sync`, which rebuilds the Postgres tables the API reads (ADR-0005). The database is derived data, so it isn't backed up (ADR-0024 rule 12).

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
| Build effort | None | About 3 to 4 weeks of PRs (phases below) | About 2 to 3 weeks, plus keeping two schemas in step for ever | About 2 weeks, plus a sync that can drift |
| Running cost now | $0 | About $5 to $25 a month (Neon paid plan, below) | Same, plus a Node service | $0 to $99 a month, then per seat |
| At millions of users | Read path is fine; authoring doesn't scale past one Git-fluent editor | Read path unchanged; authoring scales with roles | Read path unchanged; authoring scales, gate is duplicated | Read path unchanged; content and its history sit outside our backups |

Why B: the reason this app has a review step at all is food safety, and the safety rules live in the Python domain (diet order, allergens, Jain, halal, the safety snapshot). Options C and D would either duplicate those rules in another language, which is the drift ADR-0005 rule 5 already refused for ranking, or check after publishing, which is too late. A CMS saves building forms and a list page; it does not save the part that matters. Option A stays acceptable only while one engineer edits and the content can be public; both stop being true at launch.

Pricing checked on 9 Dec 2026: [Neon](https://neon.com/pricing), [Cloudflare Zero Trust](https://www.cloudflare.com/en-gb/sase/products/access/), [Payload, Strapi, Directus licences](https://focusreactive.com/blog/payload-vs-strapi-vs-directus/).

## Decision

### 1. What moves, and what stays

- **Recipes move**: everything in `data/recipes/*.toml` (name, serves, times, waits, ingredients with amounts, steps, image reference, cuisine, courses, moods, tags, pairings, aliases).
- **The ingredient catalog stays in Git for now** (`ingredients.v1.toml`, `nutrients.v1.toml`, `unit-weights.v1.toml`). It is small (about 800 ingredients), changes a few times a week, and its flags drive every food-rule answer together with code-side lists (the halal and Jain rules, keyword exceptions). A flag change there is closer to a code change than to content, and pull request review with the food-safety diff suits it. A draft that needs a new ingredient waits for that ingredient to reach production first; the admin says so. Moving the catalog is a later ADR, triggered when non-engineers need to add ingredients or it passes about 5,000 entries.

### 2. Schema: an authoring side and a read side

Postgres keeps the tables the API reads today (`recipes`, `recipe_ingredients`, search names, tags, nutrition, photo sizes) exactly as they are. They become the **read model**: written only by the publish step, read only by the API. Ranking, cursors and every endpoint stay unchanged (ADR-0005, ADR-0007).

New authoring tables, added by Alembic migrations:

| Table | Holds | Rules |
|---|---|---|
| `recipe_heads` | one row per recipe id: the published version number, status (live or retired), `updated_at` | The recipe id is the same UUID as today and is never reused (ADR-0001). Retiring hides a recipe; nothing is deleted. |
| `recipe_versions` | (recipe id, version number), the whole recipe as a JSONB document, `schema_version`, a SHA-256 of the canonical document, `status` (draft, in review, published, superseded, rejected), `based_on` (the published version it was edited from), author, created, reviewer, reviewed, publisher, published | A version is immutable once it leaves draft. The document is validated by the same domain loader that reads TOML today, so one schema decides what a valid recipe is. |
| `changesets` | a named group of versions reviewed and published together, its status, its food-safety report, its digest of looser lines | The database form of a pull request: "Fix batch 15 of the audit" publishes 40 recipes at once, or none. |
| `audit_log` | every action: who, when, what, from where, before and after hashes | Append-only. The admin's database role has `INSERT` only, and a trigger refuses `UPDATE` and `DELETE` for every role. |
| `publish_state` | one row: a counter that rises on every publish, and the time | Lets API instances notice a publish cheaply (rule 6). |

Why a full JSONB copy per version, rather than versioned rows per ingredient and step: a recipe is always read, reviewed, diffed and published whole. Whole-document versions make history, diffs and rollback a single-row read, and they are tiny (about 2 KB each; 10 versions of 50,000 recipes is about 1 GB). The relational read model keeps everything the search needs to filter and rank.

### 3. The workflow: draft, review, publish

1. **Draft.** A writer creates a version based on the current published one (or a new recipe). Drafts are invisible to users and to the public API.
2. **Submit.** The writer puts one or more drafts in a changeset and submits it. Validation runs at once: the domain loader, the ADR-0026 rule 5 content rules (quantities per serving, every ingredient used in the steps, defining ingredients present, waits and times) and the food-safety snapshot of the changeset against production. The report is stored on the changeset.
3. **Review.** A reviewer sees a per-recipe diff (fields, ingredient table, steps word by word, photo before and after) and the food-safety table with looser and stricter lines exactly as the pull request table shows them today.
4. **Publish.** A publisher publishes the changeset. In one transaction it: takes an advisory lock; checks every version's `based_on` is still the published version (if someone published in between, the draft must be refreshed first, like a rebase); re-runs validation and the food-safety diff against what is live now; refuses if any looser line is unconfirmed; writes the read-model rows; marks the versions published and the old ones superseded; bumps `publish_state`; and writes the audit rows. If any step fails, nothing changes.
5. **Rollback** is a new version whose document is an older published one, through the same steps. History is never rewritten.

A looser change (ADR-0026 rule 2) needs a reviewer to tick each looser line, and the publish step checks the digest of those lines, so a later edit to the changeset clears the ticks. This is the `safety-reviewed` label, moved into the database.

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
- **Separate service, separate database role.** The admin is its own Cloud Run service (`recipe-admin`, scale to zero, no public `run.app` traffic accepted without the Access header) with its own Postgres role, `recipe_admin`. The public API's role `recipe_api` stays read-only on the read model and gets no access to drafts, versions, changesets or the audit log, so a bug in the public API can't read unpublished drafts. The read model is written only by a `SECURITY DEFINER` function `publish_changeset()`, so even the admin role can't write a read-model row any other way.

### 5. The admin

Its own small web app, built in the same stack as `web/` (React, TypeScript) against an admin API in this repository's Python code, so validation and the food-safety diff are the same functions CI runs today. Screens: recipe list and search; editor (structured form, ingredient picker from the catalog, live validation); changeset with diff and food-safety table; history per recipe with "restore this version"; audit log. Built in phase 2 and 3 PRs, one screen at a time, each with mockups for approval first.

### 6. Publishing reaches users within a minute

- API instances keep their in-memory data (the catalog, cached bodies) as today, and poll `publish_state` every 15 seconds, one indexed single-row read. When the counter moves, they reload what changed. Polling is chosen over Postgres `LISTEN/NOTIFY` because Cloud Run instances scale to zero and reconnect often, and a missed notification would leave an instance stale with nothing to correct it; a poll always catches up.
- Recipe responses carry an `ETag` from the published version hash. Today the api Worker does not cache at the edge. When traffic needs it (trigger below), the Worker caches recipe-detail responses keyed by URL, and the publish step purges those URLs through the Cloudflare API. No user ever sees a draft, because drafts never reach the read model.
- The phone app needs no change: it reads the same endpoints.

### 7. Backups, now that the database is the only copy

1. **Neon's paid Launch plan**, with point-in-time restore over the last 7 days: any second in the last week can be restored to a new branch in minutes. The free plan's 6-hour window is not enough for a source of truth. The plan also stops scale-to-zero, which ADR-0024 rule 9 already planned for launch.
2. **Nightly logical export to B2.** The backup workflow (ADR-0022) runs `pg_dump` of the authoring and read tables plus a JSON export of every published recipe, into `b2:stovekin-backup/db/`, under the same Object Lock (compliance, 365 days). About 5 MB a night compressed, well inside the free 10 GB.
3. **A private Git mirror, `stovekin-recipes`**, written on every publish: the published recipes in today's TOML format, one commit per changeset with the changeset's title and its publisher's role. It keeps a readable history outside the database, keeps every downstream tool working (rule 9), and is included in the monthly Git bundles.
4. **The quarterly restore drill** (ADR-0022 rule 9) also restores the newest dump into a scratch Neon branch, checks the recipe count and the published-version hashes against production, and deletes the branch.
5. **Targets.** Recipes: nothing lost older than a few seconds (PITR); back within one hour. If Neon itself is lost: back within four hours from the nightly dump, with at most one day of edits to redo from the audit log in the mirror.

### 8. The photo pipeline during and after the move

- **Phases 1 and 2 (Git is still the source):** nothing changes. `photos.py build`, `upload` and `apply` work exactly as today, and `apply` edits the TOML image lines in a PR.
- **Phase 3 onwards:** `photos.py apply <dir>` sends the image lines to the admin API instead, as one changeset titled after the folder, with its own service token that can only change `image`. The changeset shows each before-and-after photo, and the owner publishes it from the admin. A photo-only change is still reviewed (a wrong photo is a correctness bug) but never changes a food-rule answer, so it has no looser lines to tick. `photos.py check` and the nightly Photos workflow read the published list from the API's database export instead of `data/`.
- Photos stay on R2 under immutable keys (ADR-0021). Nothing about storage, sizes or the R2 lock changes.

### 9. Everything else that reads `data/` today

| Reader | Today | After phase 4 |
|---|---|---|
| `db sync` (deploy) | rebuilds recipes from TOML | syncs the catalog only; recipes come from publish |
| Food-safety diff, content rules (ADR-0026) | on data PRs | on every changeset at submit and publish; on catalog PRs, against the published recipes from the mirror |
| `scripts/safety_queries.py` (deploy canary) | snapshot from the PR | snapshot from the published recipes |
| Tests | full `data/` | a small checked-in fixture set for unit tests; one CI job reads the private mirror with a read-only token for whole-catalog tests |
| stovekin-mobile `record-voice` and CI | check out public recipe-app | check out `stovekin-recipes` with a fine-grained read-only token |
| stovekin-mobile `photo-tints.py`, CSV exports, Mac backup (Plan Z) | read a recipe-app checkout | read a `stovekin-recipes` checkout |
| Restore drill | loads the recipe book from the bundle | also loads the mirror and the dump |

Because the mirror keeps the same TOML layout, most of these change one path or one checkout step.

### 10. Migration in phases, each reversible until the flip

Each phase is its own set of small PRs, reviewed and merged one at a time.

| Phase | What ships | How it is proven | Roll back |
|---|---|---|---|
| **1. Expand** | Migrations for the new tables and roles. `db sync` also writes each recipe as a published version (author "git import"). Neon on the Launch plan. Nightly dump to B2. | A CI test exports every published version back to TOML and requires it to be byte-identical to `data/`. Counts and the food-safety snapshot from the database must equal the snapshot from the files. | Drop the new tables; nothing reads them. |
| **2. Parallel run** (at least 2 weeks) | Admin read-only (browse, history, diff), then drafts and changesets that can be submitted and validated but not published. Git is still the only writer. | A nightly job compares the database's published recipes with `main`'s `data/` and opens an issue on any difference. Safety reports from changesets are compared with the PR table for the same edits. | Turn the admin off. |
| **3. Flip** | Publish turned on. A CI rule refuses PRs that change `data/recipes/`. `db sync` stops writing recipes. The mirror starts. `photos.py apply` switches to the API. | The first real changesets go through end to end; the mirror's TOML matches the read model; the restore drill passes on the dump. | Import the mirror back to `data/`, turn publish off, re-enable sync. Possible for as long as the mirror and `data/` match in format. |
| **4. Contract** | `data/recipes/` deleted from the public repository's `main`. Downstream readers point at the mirror. Old sync code for recipes removed. Superseded ADR rules marked. | Two weeks of clean nightly comparisons after the flip; one quarterly drill green. | Only forward from here. |

Deleting `data/recipes/` from `main` does not remove it from the repository's public history, and that history is not rewritten (the decision of 29 Oct stands). New recipes and every edit after the flip are private. The content licence covers the published history.

### 11. How this behaves at millions of users, and what to change first

- **Reads** do not touch the authoring tables at all. They hit the same read model and indexes as today, behind the Worker. The first limits are Neon compute and the cold start of API instances, which ADR-0024 already owns. **Trigger:** p95 latency above 200 ms or Neon CPU above 70 % for a week. **Path:** a Neon read replica for the API role, then edge caching of recipe detail with purge on publish (rule 6), then more API instances.
- **Writes** are human-paced: dozens to hundreds of versions a day. One Postgres handles that with room to spare. Publishing takes one advisory lock, so two publishers queue rather than conflict.
- **Search** stays on Postgres `pg_trgm` (ADR-0012). **Trigger:** more than about 100,000 recipes or search p95 above 150 ms. **Path:** a dedicated search index (OpenSearch or Typesense) fed by the publish step's events, with Postgres kept as the source.
- **The publish-time safety diff** compares a changeset with what is live. Its cost grows with the changeset, not the catalog, except when the catalog changes, which stays a pull request.

## Costs

| Item | Now (testers) | At launch | Notes |
|---|---|---|---|
| Neon Launch plan | about $5 to $10 a month | about $20 to $25 a month | $0.106 per compute-hour, $0.35 per GB-month storage, restore history $0.20 per GB-month. The database is under 1 GB. Always-on at 0.25 compute is about $19 a month. |
| Cloud Run `recipe-admin` | about $0 | about $0 | Scales to zero; used by a few people. |
| Cloudflare Access | $0 | $0 | Free up to 50 users; $7 a user a month after. |
| B2 nightly dump | $0 | $0 | About 2 GB a year under the 365-day lock; inside the free 10 GB. |
| Private mirror repository | $0 | $0 | GitHub free private repository. |
| **Total new spend** | **about $5 to $10 a month** | **about $20 to $25 a month** | Replaces the Neon spend already planned for launch in ADR-0024. |
| Build | about 3 to 4 weeks of PRs | | Phase 1 about 1 week, phase 2 about 1 to 2 weeks (admin screens), phases 3 and 4 about 1 week. |

## Decisions for the product owner

| | Question | Recommended |
|---|---|---|
| D1 | Which approach? | B: Postgres with our own admin |
| D2 | Move the ingredient catalog too? | Not now; recipes only (rule 1) |
| D3 | Admin sign-in | Cloudflare Access with Google sign-in and two-step verification, plus a JWT check in the admin (rule 4) |
| D4 | Self-publish while the team is one person | Owner may publish own edits with a typed reason, logged and flagged; strict "author can't publish" turns on as soon as a second reviewer exists |
| D5 | Claude threads as writers | Yes, writer-only service token; they can never review or publish |
| D6 | Neon Launch plan and nightly dump to B2 | Yes, from phase 1 |
| D7 | Private mirror repository `stovekin-recipes` in today's TOML format | Yes |
| D8 | Remove `data/recipes/` from the public repository's `main` in phase 4, without rewriting history | Yes |

## Consequences

- **Easier:** recipe fixes go live in a minute, without a deploy; writers and reviewers who don't use Git can work; every recipe has a complete, attributable history; the content is no longer public; a bad recipe change is undone by publishing the previous version.
- **Harder:** the database is now precious. It needs the paid plan, the nightly dump and a rehearsed restore, and those become standing upkeep items on the hosting page. The team owns an admin app, its sign-in and its role rules. Tests need a fixture set and a token to read the private mirror.
- **Risks, and their guards:** the read model drifting from the versions (guard: the nightly comparison in phase 2, then a nightly check that every head's published hash matches its read-model rows); a publish skipping the safety check (guard: the check runs inside the same transaction as the write, in a database function the admin can't bypass); a lost admin token (guard: Cloudflare Access with two-step verification, writer tokens can't publish, every action in an append-only audit log); a failed migration in phase 3 (guard: phases 1 and 2 prove the round trip byte for byte before anything depends on it).
- **Deferred:** scheduled publish, the catalog move, edge caching, a dedicated search index, and AI-assisted review of drafts. Each has a named trigger above.
