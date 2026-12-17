# syntax=docker/dockerfile:1.7-labs
FROM python:3.15-alpine AS deps

ARG DEBIAN_FRONTEND=noninteractive
COPY ./requirements.txt ./

RUN --mount=type=cache,target=/tmp/pip \
    pip install -r requirements.txt --cache-dir /tmp/pip --root-user-action ignore

# syntax=docker/dockerfile:1.7-labs
FROM python:3.15-alpine AS prod

CMD ["granian", "--host", "0.0.0.0", "--port", "80", "--interface", "rsgi", "--access-log", "--access-log-fmt", "[%(time)s] %(header{X-Forwarded-For})s - \"%(method)s %(path)s %(protocol)s\" %(status)d %(dt_ms).3f", "exsclaim_ftp:app"]
HEALTHCHECK --interval=20s --timeout=4s --start-period=12s --retries=3 CMD wget -q http://127.0.0.1/healthcheck && exit 0 || exit 1

COPY --from=deps /usr/local/lib/python3.15/site-packages /usr/local/lib/python3.15/site-packages
COPY --from=deps /usr/local/bin/granian /usr/local/bin/

COPY ./__init__.py ./__main__.py /usr/local/lib/python3.15/site-packages/exsclaim_ftp/
