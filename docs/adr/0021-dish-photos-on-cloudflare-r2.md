# ADR-0021: Dish photos move to Cloudflare R2, served from images.stovekin.app

- Status: Proposed
- Date: 2026-12-04
- Deciders: Nisha
- Supersedes: ADR-0011 (dish photos stay in Git)
- Amends: ADR-0008 rule 4 (the photo file check) and rule 6 (where photos live and the `img-src` policy), ADR-0010 "Deferred: a card-sized thumbnail, and preloading the next card's photo"
- Related: ADR-0013 (settings), ADR-0015 (the image stays small), issue #41 (web content security policy), stovekin-mobile ADR-0008 (recorded step audio already on R2 at `audio.stovekin.app`, bucket `stovekin-audio`)

## Context

ADR-0011 kept dish photos in this repository and asked for a new ADR before moving them to a bucket behind a CDN. That time has come for three reasons:

- **Size and growth.** 630 photos are in `web/public/dishes/` today: 800 × 800 WebP, median 119 KB, 70 MB in total. About 1,000 recipes are planned, each regenerated photo leaves an old copy in history, and every clone and image build carries them.
- **No production host yet.** Serving `/dishes/` in production was going to be part of Task 7. A CDN removes that job and puts the photos close to users.
- **One size for every screen.** A small tile downloads the same 800 px file as a full recipe screen, and nothing backs up the original pictures, which exist only on one laptop.

The app should launch with fewer than 10,000 users and be ready for about a million downloads. Four options were compared:

- **Cloudflare R2 behind Cloudflare's cache (chosen).** No charge for downloads, 10 GB of storage and 10 million reads a month included. Both stovekin.app and stovekin.com are already Cloudflare zones, which an R2 custom domain needs.
- **Amazon S3 with CloudFront.** The usual choice, but downloads are charged, roughly $100 to $170 a month at 1.5 to 2 TB.
- **An image service (Cloudinary, imgix).** Resizes on the fly, but a paid plan at this traffic and harder to leave.
- **Keep the files in Git behind a CDN.** Cheapest change, but the repository keeps growing.

Estimated cost, at the [R2 prices](https://developers.cloudflare.com/r2/pricing/) of 30 Oct 2026: $0 a month below 10,000 users; at about 200,000 monthly users, at most about $4 a month, even if no view were served from cache.

## Decision

**1. Two buckets.** `stovekin-photos` holds what the apps show and is public only through `https://images.stovekin.app`. `stovekin-photo-originals` holds the original pictures and has no public address. Both buckets have the `r2.dev` address turned off, so the custom domain, with its cache and rate limit, is the only way in. `.app` is chosen over `.com` because browsers only ever reach `.app` over HTTPS, and the phone app already uses `api.stovekin.app` and `audio.stovekin.app`.

**2. Object names never change and never get reused.** A dish photo is `dishes/<recipe id>/<version>/<width>.webp`, and its original is `dishes/<recipe id>/<version>/original.<ext>` in `stovekin-photo-originals`. `<version>` is 12 lowercase hex characters, fixed when the photo is first published and never recomputed:

- a photo already in this repository keeps today's `?v=` value (the first 12 hex of the SHA-256 of its 800 px file);
- a new photo gets the first 12 hex of the SHA-256 of its original picture;
- an original found later for an existing photo is stored under the existing version, and a 1200 px file made from it is added to that version folder beside the others. Neither replaces a file, so the version stays the same;
- only a regenerated photo, a different picture, gets a new version folder.

Every object is written with `Content-Type: image/webp` (or the original's type) and `Cache-Control: public, max-age=31536000, immutable`. An existing name is never overwritten: every upload is a conditional write (`If-None-Match: *`) that R2 refuses if the name exists. Old versions stay at least 90 days, so a phone holding an old recipe never shows a broken image; deleting them is a separate, manual clean-up.

**3. Up to three square sizes.** 400 px (small tiles: cookbook, pairings, search results) and 800 px (swipe card and recipe screen) for every photo, and 1200 px (full-width cards on 3× phone screens) only when the source is at least 1200 px on its shorter side. Today's 800 px files are not enlarged. Budgets: 400 px at most 60 KB, 800 px at most 150 KB (as in ADR-0008), 1200 px at most 300 KB. The generator's watermark corner is cropped before resizing. AVIF can be added later as another file under the same version without changing these names.

**4. The recipe data says which photo and which sizes.** A recipe's `image` becomes `{ version = "<12 hex>", sizes = [400, 800], alt = "…" }`. The file name is no longer stored: it follows from the recipe id and the version (rule 2). The sync stores the version and sizes with the recipe. CI checks that each `image` is well formed (12 lowercase hex characters, sizes in ascending order from 400, 800 and 1200 and including 400 and 800, alt text present). Until the clean-up in rule 11, CI also keeps checking that each photo still in `web/public/dishes/` matches its version.

**5. The API sends full URLs and the list of sizes.** A new setting, `RECIPE_APP_MEDIA_URL` (for example `https://images.stovekin.app`, no trailing slash), is the base of every photo URL, built in one place as before. `image` keeps `url` and `alt`, and gains `sizes`:

- `sizes` is a list of `{ "width": <int>, "url": <string> }`, one per width in the recipe's data, in ascending width;
- `url` is always the 800 px entry's URL;
- with the setting set, each URL is `<RECIPE_APP_MEDIA_URL>/dishes/<recipe id>/<version>/<width>.webp`;
- with the setting unset (before the switch, and in tests), `sizes` has only the 800 entry, and its URL is today's path `/dishes/<recipe id>.webp?v=<version>`, so nothing breaks before the switch.

The change only adds a field, so it stays in `/api/v1`, and older app versions keep working.

**6. The web app.** Photos use `srcset` from `sizes`, so the browser picks the file for the screen. The content security policy (issue #41) becomes `img-src 'self' https://images.stovekin.app`. Photos still come only from our own domain, and no third party other than our hosting provider sees which recipes a user opens.

**7. The Stovekin phone app.** A URL that starts with `https://` is used as given, and a bare path still gets the API address in front, so the app works before and after the switch. It chooses the smallest size at least as wide as the photo's layout width times the screen's pixel ratio, or the largest available. expo-image keeps the files in its memory and disk cache, and the next two cards' photos are fetched ahead with `Image.prefetch`.

**8. Uploads run on the owner's computer with a narrow key.** `scripts/photos.py publish <folder>` matches each picture to its recipe, crops, makes the sizes, uploads originals to `stovekin-photo-originals` and sizes to `stovekin-photos`, downloads each new public URL once to check it, and then updates the recipe's `image` for a normal pull request. `--dry-run` does everything except upload. The key is one R2 API token with **Object Read & Write** on **those two buckets only**, expiring after 12 months. It is kept in the macOS Keychain and read by the script; it is never stored in this repository, in CI, in a cloud environment or in chat. A leaked key could change or delete objects in those two buckets and nothing else; it can be revoked at once, and versioned names plus the originals bucket mean any lost file can be rebuilt.

**9. A nightly check needs no key.** Once the existing photos are uploaded (rule 11), a scheduled CI job asks `https://images.stovekin.app` for every size of every recipe's photo (a HEAD request, so nothing is downloaded; amended 4 Dec 2026, it first said the 400 px file only) and fails if any is missing, not WebP, or lacks the immutable `Cache-Control`. A network error gets one retry before it counts. The photos are public, so it needs no secret.

**10. The Cloudflare set-up is written down, not clicked from memory.** Custom domain `images.stovekin.app` on `stovekin-photos`; `r2.dev` off on both buckets; a cache rule for that host that caches everything and respects the object's `Cache-Control`; Smart Tiered Cache on. The account already has, for the recorded audio, a $1 billable-usage alert and the free plan's single rate-limiting rule, which can only match on URI path: that rule is extended to cover paths starting with `/dishes/` too, rather than replaced. The steps live in a guide beside the run guide, and none of them needs an account-wide or global API key.

**11. The switch, then the clean-up.** The 630 existing photos are uploaded first (400 px made from the 800 px file; originals uploaded where they can be found, best effort). Then `RECIPE_APP_MEDIA_URL` is set in one deploy and checked on a phone. After that, one pull request deletes `web/public/dishes/` and the old `/dishes/` code path. Git history is not rewritten: the about 72 MB already there stays, and CI already fetches only the latest commit. Local development also uses `https://images.stovekin.app`, so nobody needs photo copies on disk. CI never depends on the live host except for the nightly check: unit, contract and end-to-end tests leave the setting unset or point it at a local stand-in.

**12. Photos and voice stay apart.** The recorded step audio keeps its own bucket (`stovekin-audio`), address (`audio.stovekin.app`) and upload key, held as a GitHub environment secret for its recording workflow (stovekin-mobile ADR-0008). Photos get their own buckets and key, so each key can touch only one kind of file. Both follow the same naming and cache rules: never-reused names and a one-year immutable cache header.

**13. Ingredient photos follow the same rules (5 Dec 2026).** The Pantry's shelf tiles (stovekin-mobile ADR-0009 rule 15) show a photo of each ingredient once one exists, and a drawing until then. An ingredient photo is `ingredients/<ingredient id>/<version>/<width>.webp` (original in `stovekin-photo-originals` under the same name), with rules 2 and 3 unchanged: a never-reused version, 400 and 800 px, the one-year immutable cache. The catalog row in `data/ingredients.v1.toml` carries the same `image = { version, sizes, alt }` as a recipe, checked the same way; the sync stores it in `ingredients.image_*` (all set or all NULL), and `GET /api/v1/ingredients` returns it as `image` in the recipe image's shape (`null` without a photo). `photos.py build --ingredients` matches each picture by the ingredient id its prompt gives, takes a square picture or a wide one (at least 1.5 times as wide as tall, like the tool's 1408 × 768), and refuses any other shape. From a square picture it keeps the centred square from 18 % to 82 % of each side, which leaves out the image tool's corner sparkle (at 83.5 % to 93 %) with a margin and frames the ingredient tightly; from a wide picture, which frames the ingredient at its full height and puts the sparkle in the far bottom-right corner, it keeps the centred square as tall as the picture (7 December 2026); a 1024 px picture's crop is enlarged a little to make the 800 px file, so pictures are generated at 2K; `apply` writes the catalog line, and the nightly check covers these photos too. The Cloudflare rate-limiting rule from rule 10 is extended to paths starting with `/ingredients/`.

## Consequences

- **Easier:** the repository and the container image stop growing with each photo set; tiles download about a third of the bytes; photos reach users from a nearby Cloudflare site; originals have a backup; Task 7 no longer has to serve `/dishes/`.
- **Harder:** a photo set is no longer reviewed as image files in a pull request, only as version and size changes, so the dry run and the live check matter. The app now depends on a second host: if `images.stovekin.app` is down, cards fall back to the drawn bowl (ADR-0010 rule 3) and the plate on the phone. Working offline, a developer sees the fallbacks instead of photos.
- **Privacy:** Cloudflare serves the images and sees the requests, as any CDN would; the privacy policy names it as a hosting provider.
- **Risk:** a wrong cache rule could cache an error for a year. Error responses are not given the immutable header, and the nightly check reads the headers.
- **Limit:** today's image tool returns 1408 × 768 pictures, so a square crop has at most 768 px of real detail and the 800 px file is already slightly enlarged. A 1200 px size needs a source at least 1200 px tall, from a different tool setting or a regenerated photo.
- **Deferred:** AVIF files, removing unused old versions, and the 1200 px size for photos whose originals are not found until they are regenerated.
