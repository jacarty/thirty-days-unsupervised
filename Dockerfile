# arena-round and league-site images (setup §4.1, §5.3; ADR 0001 D10). Base images are pinned by
# digest, each published at least 14 days before it was pinned; dependencies come from uv.lock,
# which uv resolved with exclude-newer = 14 days.
# python:3.14.9-slim-trixie: image built 2026-10-21, tag last published 2026-10-24
ARG PYTHON_IMAGE=python:3.14.9-slim-trixie@sha256:35caba83af2fe6da9a5d922f9b0156f21d1246a48278c58a08bd253303ba42e8
# uv 0.13.5, published 2026-10-22
ARG UV_IMAGE=ghcr.io/astral-sh/uv:0.13.5@sha256:32a7bb39b496babbd997b0a39a4d66c126bdaf5661b302bf6f06abda8deca6ff

FROM ${UV_IMAGE} AS uv

# Two targets from one lockfile (deploy.yml builds both): `site` (league-site) and `arena`
# (arena-round, the default because it's last). Each installs only its own dependency group, so
# the site image carries no model SDKs and the arena image no web server.
FROM ${PYTHON_IMAGE} AS build-base
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock ./

FROM build-base AS build-site
RUN uv sync --locked --no-default-groups --group site --no-install-project
COPY site/league_site ./league_site

FROM build-base AS build-arena
RUN uv sync --locked --no-default-groups --group arena --no-install-project
COPY arena ./arena

FROM ${PYTHON_IMAGE} AS runtime-base
RUN useradd --uid 10001 --no-create-home --shell /usr/sbin/nologin app
WORKDIR /app
# PYTHONPATH: the packages import from any working directory, not only /app.
ENV PATH=/app/.venv/bin:$PATH PYTHONPATH=/app PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1

FROM runtime-base AS site
COPY --from=build-site /app /app
USER 10001
# gunicorn binds 0.0.0.0:$PORT when PORT is set (Cloud Run sets it). --timeout 0 leaves request
# timeouts to Cloud Run. No access log: Cloud Run's request logs already cover it.
CMD ["gunicorn", "--workers", "1", "--threads", "8", "--timeout", "0", "league_site.wsgi:app"]

FROM runtime-base AS arena
COPY --from=build-arena /app /app
USER 10001
ENTRYPOINT ["python", "-m", "arena"]
CMD ["round"]
