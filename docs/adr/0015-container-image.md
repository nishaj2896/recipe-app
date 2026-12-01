# ADR-0015: The container image

- Status: Accepted
- Date: 2026-12-01
- Deciders: Nisha
- Related: ADR-0005 (migrations as a separate step), ADR-0013 (rule 7), ADR-0014 (rules 3 and 4)

## Context

Task 6 of the roadmap asks for a production image: multi-stage, a slim or distroless base, a non-root user, pinned dependencies, a `.dockerignore`, and image scanning. Its gate: the image is under about 150 MB, runs as non-root, Trivy reports zero critical CVEs, and it works with a read-only root filesystem.

Measured on `main` as of 7b314b5 (after #146), built for linux/amd64 and scanned with Trivy 0.69.1:

| Check | Today: `python:3.12-slim` | Prototype: distroless `cc` + Python 3.12 |
| --- | --- | --- |
| Size, unpacked (`docker export \| wc -c`) | about 200 MB | 145 MB, about 130 MB once trimmed (rule 2) |
| Size, compressed | 66 MB | 46 MB |
| User | uid 10001 | uid 65532 |
| Trivy CRITICAL / HIGH | 0 / 54, all in Debian packages, 1 with a fix | 0 / 2 (`libssl3t64`) |
| Read-only root FS, all capabilities dropped | serve, migrate and sync all work; SIGTERM exits 0 | serve, migrate and sync all work |
| Shell | yes | no |

Where the 200 MB goes today: the `python:3.12-slim` base is 125 MB, of which pip is 7 MB and most of the rest is a Debian userland the app never runs. The virtualenv is 81 MB (SQLAlchemy 28 MB, asyncpg 15 MB, and 24 MB of bytecode compiled at build time so a read-only container never needs to write it).

So three of the four gates already pass, and size is the real work. The prototype's lower HIGH count is partly an illusion: Trivy finds packages through the dpkg database, and the Python copied into the prototype has none, so Trivy could not see it. Rule 2 closes that gap.

`.dockerignore` is already an allowlist (`*`, then only the files the build needs), so nothing about the build context changes.

## Decision

**1. Size is measured unpacked, and CI enforces it.** The gate is under 150 MB for the image's unpacked filesystem, measured as `docker export` of a container made from it. That is what lands on every node's disk and what `docker images` roughly shows. The compressed size, what a registry stores and a node pulls, is reported beside it but is not the gate: today's image would already pass on it at 66 MB, which would pass Task 6 on a technicality.

**2. The runtime base is `gcr.io/distroless/cc-debian13:nonroot`, with Python 3.12 copied from the official slim image.**

- The build stage stays on the official slim image, so uv builds the virtualenv against exactly the Python the runtime gets. It names its Debian release, `python:3.12-slim-trixie`, never the bare `3.12-slim` tag. The copied Python and libraries only run on the runtime base while both are built on the same Debian suite (the same glibc and library ABI), so the build stage's suite must always match the distroless suite: trixie with `cc-debian13`. Moving to Debian 14 is a change to both lines in the same pull request.
- The runtime stage copies the interpreter (`/usr/local/bin/python3.12` and its `python3` and `python` links, which the virtualenv's `python` points to), `libpython3.12.so.1.0`, the standard library under `/usr/local/lib/python3.12`, and the shared libraries its C modules load that the `cc` base lacks: zlib, libffi, bzip2, xz, libuuid, SQLite, zstd and libcrypt.
- The standard library is trimmed of what a server never imports: `pip`, `ensurepip`, `idlelib`, `tkinter`, `turtledemo`, `lib2to3`, `pydoc_data` and the `test` packages.
- For every Debian package a library came from, its entry in the dpkg status file is copied to `/var/lib/dpkg/status.d/<package>`, the place distroless images keep it. Trivy then scans those libraries like any other package. The Python built by the official image is not a Debian package; it is kept on the latest 3.12 patch release by the digest updates of rule 8, which are its only CVE cover (see Consequences).
- `ENTRYPOINT` is `/app/.venv/bin/recipe-app` and `CMD` is `serve`, so `docker run <image> db migrate` works without naming the program.

The alternatives:

- `gcr.io/distroless/python3-debian13` is the ready-made distroless Python, and its Dockerfile would be simpler, but it ships Python 3.13. That is an interpreter upgrade (wheels, tests, the CI matrix, `requires-python`) inside a packaging task. It is worth doing on its own, where a failure clearly points at Python and not at the image.
- Staying on `python:3.12-slim` and trimming the virtualenv is the lowest risk, but the base alone is 125 MB, so it cannot get under 150 MB.

**3. Trivy fails the build on any CRITICAL, and on any HIGH that has a fix.** A HIGH with no fixed version is something we cannot act on; failing on it would teach everyone to ignore the job. Trivy's `--ignore-unfixed` applies to every severity at once, so this takes three passes, not one: `--severity CRITICAL --exit-code 1` (fixed or not), then `--severity HIGH --ignore-unfixed --exit-code 1`, then a report of every finding at every severity that never fails the job and is printed in the job log. A finding can be accepted in `.trivyignore.yaml`, and each entry needs a statement of why and an `expired_at` date, so an exception comes back for review instead of living forever. The scan covers OS packages and the Python packages in the virtualenv.

**4. CI builds and checks the image on every pull request, and pushes nothing yet.** A new `image` job builds it, fails over 150 MB unpacked, runs Trivy (rule 3), and runs a read-only smoke test against a Postgres service: `db migrate`, `db sync`, then `serve`, a 200 from `/readyz`, one search, the metrics port answering, and exit code 0 on SIGTERM. The test runs the app as PID 1, as Kubernetes and plain `docker run` do. That is what makes 0 the right answer: uvicorn re-raises the SIGTERM it caught, and the kernel drops a signal that PID 1 has no handler for. Under an init process (`docker run --init`, compose's `init: true`) the same image exits 143, so the test must not add one. Publishing to a registry, and the credentials it needs, belong to Task 7.

**5. The image knows its commit.** The build takes a `GIT_SHA` argument (default `unknown`). It goes into the standard OCI labels and into an environment variable that the app reads, so `recipe_app_build_info` gains a `revision` label next to `version` (ADR-0014 rule 4). A dashboard then shows exactly which commit each pod runs. `scripts/dev.sh`, compose and CI pass the current commit.

- `org.opencontainers.image.revision` is the full commit sha; `.version` is the package version from `pyproject.toml`, the same value as the metric's `version` label; `.source` is the repository URL.
- `.created` is the commit's time, passed as `SOURCE_DATE_EPOCH`, not the time of the build, so two builds of the same commit carry identical labels.
- `ARG GIT_SHA` and the `ENV` and `LABEL` that use it are the last instructions of the runtime stage, so a new commit invalidates only those layers, not the cached ones before them.

**6. The image has no shell, so nothing may need one.**

- A new `recipe-app db migrate` command runs `alembic upgrade head` through Alembic's Python API, from the `alembic.ini` and `migrations/` already in the image. Migrations stay a separate step from serving (ADR-0005).
- Compose's single `migrate` service, today `sh -c "alembic upgrade head && recipe-app db sync"`, becomes two one-shot services, `migrate` then `sync`, each a plain command, and `api` waits for `sync` to complete. The README and the run guide describe the one `migrate` service today, and change in the same pull request. The `api` healthcheck already runs Python, not a shell, and stays.
- To look inside a running container we attach a debug container to it rather than baking tools into the image: `docker run --rm -it --user 65532:65532 --pid container:<name> --network container:<name> busybox` locally. The debug container runs as the app's own uid: reading the app's files through `/proc/1/root` is a ptrace access check, which a root container with Docker's default capabilities fails against a uid-65532 process. The alternative is `--cap-add SYS_PTRACE`, `kubectl debug` from Task 8.

**7. Read-only is enforced, not just possible.** Compose runs `migrate`, `sync` and `api` with `read_only: true`, `cap_drop: [ALL]` and `security_opt: [no-new-privileges:true]`, and the CI smoke test (rule 4) runs the image the same way. A change that starts writing to the filesystem therefore fails its own pull request. Nothing needs a writable path today; if something does, it gets a named `tmpfs`, not a writable root. Task 8 carries the same settings into the pod's `securityContext` (`readOnlyRootFilesystem`, `allowPrivilegeEscalation: false`, `capabilities.drop: [ALL]`).

**8. Base images are pinned by digest, and the user by number.**

- Every `FROM` names a tag and its digest (`python:3.12-slim-trixie@sha256:…`). A tag can be moved to different content; a digest cannot. The digest is the multi-platform index, so the same pin builds on amd64 in CI and on arm64 on an Apple Silicon Mac.
- A new `.github/dependabot.yml` (the repository has none today; its current Dependabot pull requests are security updates, which need no config) holds one entry, `package-ecosystem: docker` for the root `Dockerfile`, weekly. It opens a pull request when a new digest ships for a pinned tag, so pinning doesn't mean falling behind on fixes. It deliberately starts no version updates for pip or npm: those stay as today, pinned by `uv.lock` and `package-lock.json` and raised by Dependabot only for security fixes. uv stays pinned by its version.
- The runtime runs as `USER 65532:65532`, the distroless `nonroot` user, written as numbers, so Kubernetes can check `runAsNonRoot` without reading `/etc/passwd`.

## Consequences

- **Easier:** about 70 MB less on every node and in every pull; no shell, no package manager and most of the Debian userland gone, so less for scanners to flag and for an attacker to use; Trivy results that block only on what can be fixed; every image traceable to its commit.
- **Harder:** the Dockerfile copies an interpreter and its libraries by hand, and a new C extension that needs a library we did not copy fails at import. The smoke test of rule 4 is what catches that, so it must keep exercising serve, migrate and sync. Debugging a live container takes one extra command (rule 6).
- **Cost:** the CI `image` job adds a few minutes to every pull request: a cached build, a Trivy scan with its database cached, and the smoke test.
- **Blind spot:** the Python interpreter copied from the official image is not a Debian package, so the Trivy gate never reports a CVE in CPython itself, including its `ssl` and `zlib` glue. Dependabot's digest pull requests for `python:3.12-slim-trixie` are the only cover for those.
- **Watch:** image size in the CI log, Trivy findings without a fix as they gain one, and Dependabot's digest pull requests, which must be merged promptly for that reason.
- **Deferred:** pushing to a registry, signing images and attaching an SBOM (Task 7); the pod `securityContext` (Task 8); moving to Python 3.13 (its own change, then possibly the ready-made distroless Python image).
