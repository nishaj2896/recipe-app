# ADR-0022: Media is copied every night to a locked bucket at a second provider

- Status: Proposed
- Date: 2026-12-05
- Deciders: product owner
- Related: stovekin-mobile ADR-0010 (signed app updates in `stovekin-updates`), ADR-0005 (the database is rebuilt from `data/*.toml`), ADR-0021 (photos on Cloudflare R2, names never reused), ADR-0024 rule 12 (the database is not backed up separately), stovekin-mobile ADR-0008 (recorded voice in `stovekin-audio`)

## Context

Everything a user sees outside the recipe text lives in one Cloudflare account: dish photos in `stovekin-photos`, their originals in `stovekin-photo-originals`, and the recorded voice in `stovekin-audio`. The same account holds the DNS for `stovekin.app`. Before this decision there was no second copy of the voice clips at all, and the first 709 photos have no originals anywhere, so losing a bucket would lose them for good. Re-recording the voice costs about a month of ElevenLabs credits today and about five months once both voices are complete.

Recipes and code are in Git, with full history in every clone. The database is derived data and is rebuilt from the recipes (ADR-0005, ADR-0024 rule 12). Users' saved recipes stay on their phones in v1.

Three protections are already in place outside this repository:

- R2 bucket lock rules (`keep-all`, no prefix, indefinite retention) on the three media buckets (and, once set, on the immutable prefixes of `stovekin-updates`, rule 10), so no key or dashboard click can delete or replace an object. Anyone who can edit bucket settings in the Cloudflare account can still remove a rule, so the locks guard against mistakes and leaked object keys, not against losing the account.
- Two-step sign-in and saved recovery codes on the Cloudflare, GitHub and email accounts.
- A copy on the owner's computer, refreshed by hand (not in this repository).

What is missing is a copy that survives losing the Cloudflare account itself, and that nobody can delete, including whoever controls that account.

Options compared, at about 3 GB:

- **Backblaze B2 in a separate account, Object Lock in compliance mode (chosen).** First 10 GB free, then $6.95 per TB a month; Object Lock costs nothing extra. A different company, sign-in and bill. Compliance-mode retention cannot be removed by any user ([B2 Object Lock](https://www.backblaze.com/docs/en/cloud-storage-object-lock)).
- **A second Cloudflare account with R2.** Free and simplest, but one provider problem can hit both, and its bucket locks can be lifted by that account.
- **Amazon S3 Glacier Deep Archive.** Cheapest per GB, but IAM policies and slow, charged retrieval are too much machinery for 3 GB.

Sources (5 Dec 2026): [R2 bucket locks](https://developers.cloudflare.com/r2/buckets/bucket-locks/), [R2 pricing](https://developers.cloudflare.com/r2/pricing), [B2 pricing](https://www.backblaze.com/cloud-storage/pricing), [B2 application key capabilities](https://www.backblaze.com/docs/cloud-storage-application-key-capabilities).

## Decision

**1. One backup bucket at a second provider.** A private B2 bucket, `stovekin-backup`, in a Backblaze account of its own, with default encryption, Object Lock on, and default retention in compliance mode for 365 days. Every file copied there stays for at least a year whatever happens to either account. B2 keeps every version of a file.

**2. The same names as R2, under one prefix per bucket.** `stovekin-audio` → `audio/`, `stovekin-photos` → `photos/`, `stovekin-photo-originals` → `originals/`, Git bundles → `git/`. A restore is a straight copy back to the same names.

**3. A nightly workflow copies, never syncs.** `.github/workflows/backup.yml` runs every night and on demand. For each bucket it runs `rclone copy --immutable --size-only`: it uploads objects the backup does not have and fails if an object it already copied has a different size. It never deletes anything at B2, so a deletion at R2 never spreads to the copy. It then runs `rclone check --one-way --size-only`, which fails if any object in R2 is missing from B2. A failed run emails the owner through GitHub's normal workflow notifications.

**4. Git bundles once a month.** On the first of each month (or when asked), the workflow writes `git/recipe-app-<UTC date and time>.bundle`, a bundle of every branch and tag. The recipe-app bundle is about 76 MB because photos used to be in its history, so a nightly or weekly bundle locked for a year would outgrow the free 10 GB. When the secret `MOBILE_READ_TOKEN` is set (a fine-grained token with read-only Contents on `stovekin-mobile` alone, 12 months), the private `stovekin-mobile` repository is bundled too.

**5. Each key does one thing, and only `main` sees them.** Both keys are secrets of the GitHub environment `backup`, whose deployment-branch rule allows `main` only, so pull requests, forks and other branches never receive them:

- `R2_BACKUP_ACCESS_KEY_ID` / `R2_BACKUP_SECRET_ACCESS_KEY`: an R2 token with Object Read only on the four buckets (rule 10), expiring after 12 months. The variable `R2_ACCOUNT_ID` names the account (not secret).
- `B2_KEY_ID` / `B2_APPLICATION_KEY`: a B2 application key restricted to `stovekin-backup`, made in the web console as Read and Write, expiring after 12 months. That preset includes `deleteFiles`, which the job does not need. It is kept because it adds no reachable harm here: compliance-mode retention means no version of a copied file can be deleted by anyone until its retention ends. What the key can do is hide files (`b2_hide_file`), but that comes with `writeFiles`, which the job does need, so a narrower key made with the B2 CLI would not remove it, and making one needs the account's master key on a computer. A hidden file keeps its locked versions: the next nightly run sees it missing and copies it again, and a restore can read the bucket as it was at any moment with rclone's `--b2-version-at`. The key reaches no other bucket.

Keys are given only to the steps that run rclone, as step-level environment variables; no step that installs packages, runs `actions/checkout` or `setup-uv`, or runs application code receives one. rclone comes from the Ubuntu archive, verified by apt.

If GitHub were compromised, an attacker could read the photos and clips (public anyway) and the originals, and add files to B2. They could not delete or change anything in either place.

**6. Targets.** Media: at most one day of new files lost (RPO), back within four hours (RTO). Recipes: nothing lost; back within an hour from any clone or bundle. Database: rebuilt by `db sync` within 30 minutes.

**7. Restores use a key made for the incident.** No standing key can both read the backup and write production. A restore creates an R2 token with Object Read & Write on the one bucket being restored, expiring in a day, copies missing files back with `rclone copy --ignore-existing` (which the R2 locks allow, since it only adds files) and `--s3-no-head` (R2 rejects the versioned read-back rclone does after an upload), sets `Content-Type` and the one-year immutable `Cache-Control` (ADR-0021 rule 2), and deletes the token afterwards.

**8. A silent stop is caught.** GitHub disables scheduled workflows in a public repository after 60 days without a commit, and sends no email when it does. The quarterly drill (rule 9) fails if the last successful Backup run is more than two days old. A scheduled drill would be disabled by the same rule, so the drill result is also part of the owner's quarterly five-minute review, which opens the Backup run history directly; re-enabling is one click on the workflow page. While the repository gets commits most weeks, this does not trigger.

**9. Restores are rehearsed every quarter.** `.github/workflows/restore-drill.yml` runs on the first day of January, April, July and October, and on demand. It checks the last successful Backup run is under two days old (rule 8); picks a random sample of 50 files from B2 (30 voice clips, 15 photos, 5 originals) and fails if it finds fewer; checks each is byte-for-byte identical to the live file in R2; restores the sample, with the same headers the restore procedure sets, into a scratch bucket, `stovekin-restore-drill`, compares it again, and fails if any restored object lacks the `Cache-Control` or `Content-Type` the site serves it with; and clones the newest recipe-app bundle and loads its recipe book. The scratch bucket has no lock and is emptied at the end. Its token, `DRILL_R2_ACCESS_KEY_ID` / `DRILL_R2_SECRET_ACCESS_KEY` in the `backup` environment, has Object Read & Write on that one bucket only, so the drill can never write to a live bucket. It reads B2 with its own Read Only key, `B2_DRILL_KEY_ID` / `B2_DRILL_APPLICATION_KEY`, so it never holds a key that can write the backup. The bundle is downloaded in one step and loaded in another that holds no key, using the bundle's own code and lock file. A full rehearsal, restoring everything and serving it from a test hostname, stays a yearly manual exercise.

**10. App updates are backed up too (added 6 Dec 2026).** The bucket `stovekin-updates` (stovekin-mobile ADR-0010) is copied to `updates/` in the same run. Its signed artifacts, assets and `log/` entries are never rewritten, so they are copied with `--immutable` like the media. `control/` and `builds/` are rewritten on every publish, rollout and rollback, so they are copied without `--immutable`; B2 keeps each version, and `log/` holds every control file ever written. Each artifact keeps its signature inside the object, not in R2 custom metadata (stovekin-mobile #84), so the plain copy is complete and a restored artifact is still signed. The R2 lock on this bucket is to cover only the `assets/`, `artifacts/` and `log/` prefixes (an owner step in the Cloudflare dashboard, not yet done when this rule was written), because a lock on the whole bucket would refuse the control-file rewrites that a rollback needs. A publish that runs during the nightly copy can make that night's check fail once; the next run copies the rest. The quarterly drill samples media only until the first update is published; adding one artifact to its sample is a follow-up. Losing this bucket would not harm installed apps, which keep the update they run, but restoring it means rollbacks keep working without a new store release. `R2_BACKUP_ACCESS_KEY_ID` gains Object Read on this bucket; nothing else about the keys changes.

## Consequences

- **Easier:** losing a bucket, a key or the whole Cloudflare account no longer loses media; a mistaken delete in R2 is refused, and even if it were not, B2 still holds the file.
- **Harder:** files in B2 cannot be removed for a year, even ones uploaded by mistake. At our size that costs nothing; above 10 GB it costs $6.95 per TB a month.
- **Cost:** $0 a month today. R2 reads (only new objects) and list calls stay inside R2's free tier; Actions minutes are free for this public repository.
- **Follow-ups:** a monthly step that extends the lock on files with less than 60 days left, before the first copies reach a year (December 2027); a nightly check that every recorded voice clip the app asks for exists; rotating both keys before they expire.
