# syntax=docker/dockerfile:1
# The API image (ADR-0015). It holds the app, the migrations and the data
# files, so the same image serves the API (`serve`, the default), applies
# migrations (`db migrate`) and loads the data (`db sync`).
#
# A second target, `admin`, is the recipe admin's own image (ADR-0028 rule
# 4): the same runtime plus the `admin` dependency group (the Cloudflare
# Access token check), which the API image never carries. The API is the
# last stage, so a plain `docker build` still builds it.
#
# The runtime is distroless: no shell, no package manager, only glibc,
# OpenSSL and CA certificates, plus the Python 3.12 copied in below. Every
# base is pinned by the digest of its multi-platform index, so the same lines
# build on amd64 (CI) and arm64 (Apple Silicon); Dependabot proposes new
# digests (rule 8).
#
# The Python stages MUST use the same Debian suite as the runtime: the
# interpreter and its libraries are copied across, and only run on the glibc
# and library ABI they were built against. trixie = cc-debian13. Moving to
# Debian 14 changes all three FROM lines in one pull request (rule 2).

# The same uv version CI pins.
FROM ghcr.io/astral-sh/uv:0.13.14@sha256:c27ad011934a5ce853963fef628d402706dac38f6621bf9ccdae416e8fb225e8 AS uv

# Builds the virtualenv against exactly the Python the runtime gets.
FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS build
COPY --from=uv /uv /bin/uv
ENV UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never
WORKDIR /app
# Dependencies first, so a code change doesn't reinstall them.
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-install-project
COPY README.md LICENSE ./
COPY src ./src
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --no-editable

# The admin's virtualenv: the API's plus the `admin` group.
FROM build AS build-admin
RUN --mount=type=cache,target=/root/.cache/uv \
    uv sync --locked --no-dev --group admin --no-editable

# The admin's screens (web/admin), built with the Node version CI pins
# (web/.nvmrc). Only the built files reach the admin image; Node does not.
# --ignore-scripts: no package's install script runs in the build.
FROM node:26.14.0-trixie-slim@sha256:0266f6c9d930c7e62881a56f737231ea23fc02b0e96703da0784a09032f71389 AS screens
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN --mount=type=cache,target=/root/.npm \
    npm ci --ignore-scripts --no-audit --no-fund
COPY web ./
RUN npx vite build --config vite.admin.config.ts

# Collects, under /out, the interpreter, the standard library a server needs,
# and the shared libraries its C modules load that the runtime base lacks,
# with their dpkg records so Trivy still scans them (rule 2).
FROM python:3.12-slim-trixie@sha256:5b5fe805d367f8f5a359ded6ab2652b7f9a206453ee6ee789c0045ba6ec15016 AS python
RUN set -eux; \
    lib="/usr/lib/$(uname -m)-linux-gnu"; \
    mkdir -p /out/usr/local/bin /out/usr/local/lib "/out$lib" /out/var/lib/dpkg/status.d; \
    cp -a /usr/local/bin/python3.12 /usr/local/bin/python3 /usr/local/bin/python /out/usr/local/bin/; \
    cp -a /usr/local/lib/libpython3.12.so* /usr/local/lib/python3.12 /out/usr/local/lib/; \
    stdlib=/out/usr/local/lib/python3.12; \
    # What a server never imports: the installer, the GUI and terminal UIs,
    # the dbm stores, 2to3, the docs data and CPython's own tests.
    rm -rf "$stdlib"/ensurepip "$stdlib"/idlelib "$stdlib"/tkinter "$stdlib"/turtledemo \
        "$stdlib"/turtle.py "$stdlib"/lib2to3 "$stdlib"/pydoc_data "$stdlib"/test \
        "$stdlib"/site-packages/pip "$stdlib"/site-packages/pip-*.dist-info \
        "$stdlib"/lib-dynload/_tkinter.* "$stdlib"/lib-dynload/_curses* \
        "$stdlib"/lib-dynload/readline.* "$stdlib"/lib-dynload/_dbm.* \
        "$stdlib"/lib-dynload/_gdbm.* \
        # The app's database is Postgres: no SQLite, and no libsqlite3 for
        # scanners to flag. uuid works without its C helper (and libuuid):
        # uuid4 reads os.urandom either way.
        "$stdlib"/sqlite3 "$stdlib"/lib-dynload/_sqlite3.* "$stdlib"/lib-dynload/_uuid.*; \
    # The official image ships no bytecode. Compiled here, so a read-only
    # container doesn't recompile the stdlib from source on every start.
    # unchecked-hash: valid whatever the files' timestamps after COPY.
    python -m compileall -q -j0 --invalidation-mode unchecked-hash "$stdlib"; \
    # libz, libzstd, libssl and libcrypto come with the runtime base.
    for name in libbz2.so.1.0 libcrypt.so.1 libffi.so.8 liblzma.so.5; do \
        cp -aL "$lib/$name" "/out$lib/"; \
        package="$(dpkg-query -S "$lib/$name" | cut -d: -f1)"; \
        dpkg-query -s "$package" > "/out/var/lib/dpkg/status.d/$package"; \
    done

FROM gcr.io/distroless/cc-debian13:nonroot@sha256:147226966a55b5d45e282d5c504872f2b0abcc2ef2a3a7eba44f8e175f872bdd AS runtime
COPY --from=python /out/usr /usr
COPY --from=python /out/var /var
WORKDIR /app
COPY alembic.ini ./
COPY migrations ./migrations
COPY data ./data
ENV PATH=/app/.venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin \
    PYTHONUNBUFFERED=1 \
    API_HOST=0.0.0.0
# The distroless nonroot user, by number, so Kubernetes can check
# runAsNonRoot without reading /etc/passwd (rule 8).
USER 65532:65532
ENTRYPOINT ["/app/.venv/bin/recipe-app"]

# The recipe admin (ADR-0028 rule 4). Cloud Run sends traffic to $PORT
# (8080); ADMIN_HOST is 0.0.0.0 for the same reason API_HOST is.
FROM runtime AS admin
COPY --from=build-admin /app/.venv ./.venv
COPY --from=screens /web/dist-admin ./admin-screens
ENV ADMIN_HOST=0.0.0.0 \
    ADMIN_SCREENS_DIR=/app/admin-screens
RUN ["python", "-B", "-c", "import pathlib, recipe_app.admin.app, recipe_app.cli, jwt.algorithms; jwt.algorithms.RSAAlgorithm; assert pathlib.Path('/app/admin-screens/index.html').is_file()"]
EXPOSE 8080
CMD ["admin"]
ARG GIT_SHA=unknown
ARG APP_VERSION=unknown
ARG CREATED=1970-01-01T00:00:00Z
LABEL org.opencontainers.image.title="recipe-app-admin" \
      org.opencontainers.image.source="https://github.com/nishaj2896/recipe-app" \
      org.opencontainers.image.revision="$GIT_SHA" \
      org.opencontainers.image.version="$APP_VERSION" \
      org.opencontainers.image.created="$CREATED"
ENV RECIPE_APP_REVISION="$GIT_SHA"

# The API: the last stage, so the default target.
FROM runtime AS api
COPY --from=build /app/.venv ./.venv
# Fails the build if a copied C module can't find a library it links, or the
# app or the migration path can't import, rather than at the first request. No shell here, so Python runs it.
RUN ["python", "-B", "-c", "import importlib, pathlib, sys; [importlib.import_module(p.name.split('.')[0]) for p in pathlib.Path(sys.base_prefix, 'lib', 'python3.12', 'lib-dynload').glob('*.so')]; import recipe_app.api.app, recipe_app.cli, alembic.command, alembic.config"]
# 8000 is the API; 9000 is /metrics, for Prometheus only (ADR-0014 rule 3).
EXPOSE 8000 9000
# Every limit (deadline, shutdown grace, keep-alive) comes from the settings
# (ADR-0013 rule 7). API_HOST is 0.0.0.0 here: the default, 127.0.0.1, is
# unreachable from outside the container.
CMD ["serve"]

# Which commit this is (ADR-0015 rule 5). Last, so a new commit rebuilds only
# these layers. scripts/image-build.sh passes all three; a plain
# `docker build` leaves them unknown. CREATED is the commit's time, not the
# build's, so two builds of one commit carry the same labels.
ARG GIT_SHA=unknown
ARG APP_VERSION=unknown
ARG CREATED=1970-01-01T00:00:00Z
LABEL org.opencontainers.image.title="recipe-app-api" \
      org.opencontainers.image.source="https://github.com/nishaj2896/recipe-app" \
      org.opencontainers.image.revision="$GIT_SHA" \
      org.opencontainers.image.version="$APP_VERSION" \
      org.opencontainers.image.created="$CREATED"
# Read by recipe_app_build_info's revision label.
ENV RECIPE_APP_REVISION="$GIT_SHA"
