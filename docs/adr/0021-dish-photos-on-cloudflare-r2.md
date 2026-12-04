# ADR-0021: Dish photos move to Cloudflare R2, served from media.stovekin.app

- Status: Proposed
- Date: 2026-12-04
- Deciders: Nisha
- Supersedes: ADR-0011 (dish photos stay in Git)
- Amends: ADR-0008 rule 4 (the photo file check) and rule 6 (where photos live and the `img-src` policy), ADR-0010 "Deferred: a card-sized thumbnail, and preloading the next card's photo"
- Related: ADR-0013 (settings), ADR-0015 (the image stays small), issue #41 (web content security policy), the ElevenLabs voice plan (step recordings in the same bucket)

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

**1. Two buckets.** `stovekin-media` holds what the apps show and is public only through `https://media.stovekin.app`. `stovekin-originals` holds the original pictures and has no public address. Both buckets have the `r2.dev` address turned off, so the custom domain, with its cache and rate limit, is the only way in. `.app` is chosen over `.com` because browsers only ever reach `.app` over HTTPS, and the phone app already expects `api.stovekin.app`.

**2. Object names never change and never get reused.** A dish photo is `dishes/<recipe id>/<version>/<width>.webp`. `<version>` is the first 12 hex characters of the SHA-256 of the source picture: the original when there is one, otherwise the 800 px file already in this repository, so today's `?v=` values carry over unchanged. A regenerated photo is a new version folder. Every object is written with `Content-Type: image/webp` and `Cache-Control: public, max-age=31536000, immutable`, and an existing name is never overwritten. Old versions stay at least 90 days, so a phone holding an old recipe never shows a broken image; deleting them is a separate, manual clean-up.

**3. Up to three square sizes.** 400 px (small tiles: cookbook, pairings, search results) and 800 px (swipe card and recipe screen) for every photo, and 1200 px (full-width cards on 3× phone screens) only when the source is at least 1200 px wide. Today's 800 px files are not enlarged. Budgets: 400 px at most 60 KB, 800 px at most 150 KB (as in ADR-0008), 1200 px at most 300 KB. The generator's watermark corner is cropped before resizing. AVIF can be added later as another file under the same version without changing these names.

**4. The recipe data says which photo and which sizes.** A recipe's `image` becomes `{ sha256 = "<source hash>", sizes = [400, 800], alt = "…" }`. The file name is no longer stored: it follows from the recipe id and the hash. The sync stores the sizes with the recipe. CI checks that each `image` is well formed (a 64-hex hash, sizes from the allowed list including 400 and 800, alt text present) and no longer looks for files in the repository.

**5. The API sends full URLs and the list of sizes.** A new setting, `RECIPE_APP_MEDIA_URL` (for example `https://media.stovekin.app`), is the base of every photo URL, built in one place as before. `image` keeps `url` (the 800 px file) and `alt`, and gains `sizes`: a list of `{ "width", "url" }`, smallest first. The change only adds a field, so it stays in `/api/v1`, and older app versions keep working. While the setting is unset, the API keeps returning today's `/dishes/<file>?v=<version>` path, so nothing breaks before the switch.

**6. The web app.** Photos use `srcset` from `sizes`, so the browser picks the file for the screen. The content security policy (issue #41) becomes `img-src 'self' https://media.stovekin.app`. Photos still come only from our own domain, and no third party other than our hosting provider sees which recipes a user opens.

**7. The Stovekin phone app.** A URL that starts with `https://` is used as given, and a bare path still gets the API address in front, so the app works before and after the switch. It chooses the smallest size at least as wide as the photo's layout width times the screen's pixel ratio, or the largest available. expo-image keeps the files in its memory and disk cache, and the next two cards' photos are fetched ahead with `Image.prefetch`.

**8. Uploads run on the owner's computer with a narrow key.** `scripts/photos.py publish <folder>` matches each picture to its recipe, crops, makes the sizes, uploads originals to `stovekin-originals` and sizes to `stovekin-media`, downloads each new public URL once to check it, and then updates the recipe's `image` for a normal pull request. `--dry-run` does everything except upload. The key is one R2 API token with **Object Read & Write** on **those two buckets only**, expiring after 12 months. It is kept in the macOS Keychain and read by the script; it is never stored in this repository, in CI, in a cloud environment or in chat. A leaked key could change or delete objects in those two buckets and nothing else; it can be revoked at once, and versioned names plus the originals bucket mean any lost file can be rebuilt.

**9. A nightly check needs no key.** A scheduled CI job downloads the 400 px file of every recipe from `https://media.stovekin.app` and fails if any is missing, not an image, or lacks the immutable `Cache-Control`. The photos are public, so it needs no secret.

**10. The Cloudflare set-up is written down, not clicked from memory.** Custom domain `media.stovekin.app` on `stovekin-media`; `r2.dev` off on both buckets; a cache rule for that host that caches everything and respects the object's `Cache-Control`; Smart Tiered Cache on; one rate-limiting rule for that host (generous at first, for example 600 requests a minute per IP); a billing notification at $5. The steps live in a guide beside the run guide, and none of them needs an account-wide or global API key.

**11. The switch, then the clean-up.** The 630 existing photos are uploaded first (400 px made from the 800 px file; originals uploaded where they can be found, best effort). Then `RECIPE_APP_MEDIA_URL` is set in one deploy and checked on a phone. After that, one pull request deletes `web/public/dishes/` and the old `/dishes/` code path. Git history is not rewritten: the about 72 MB already there stays, and CI already fetches only the latest commit. Local development also uses `https://media.stovekin.app`, so nobody needs photo copies on disk.

**12. Voice recordings follow the same rules.** The ElevenLabs step recordings, if built, go in `stovekin-media` under `voice/`, with a version in the name, the same cache header and the same upload key. Their own ADR decides the rest.

## Consequences

- **Easier:** the repository and the container image stop growing with each photo set; tiles download about a third of the bytes; photos reach users from a nearby Cloudflare site; originals have a backup; Task 7 no longer has to serve `/dishes/`.
- **Harder:** a photo set is no longer reviewed as image files in a pull request, only as hash and size changes, so the dry run and the live check matter. The app now depends on a second host: if `media.stovekin.app` is down, cards fall back to the drawn bowl (ADR-0010 rule 3) and the plate on the phone. Working offline, a developer sees the fallbacks instead of photos.
- **Privacy:** Cloudflare serves the images and sees the requests, as any CDN would; the privacy policy names it as a hosting provider.
- **Risk:** a wrong cache rule could cache an error for a year. Error responses are not given the immutable header, and the nightly check reads the headers.
- **Deferred:** AVIF files, removing unused old versions, and the 1200 px size for photos whose originals are not found until they are regenerated.
