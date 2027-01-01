FROM ghcr.io/astral-sh/uv:0.12.22@sha256:f513a91fc62fe7c17567eee97230dd198e43edb8a9fbecca843714a4358fe1bc AS uv
FROM alpine:3.24@sha256:f59abe656b692d901e184be3445e084786602108599d2a51d229c0f5a48c71bf AS base
RUN apk add --no-cache --upgrade python3=3.14.11-r0 musl=1.2.6-r5 libcrypto3=3.5.10-r0 libssl3=3.5.10-r0 zlib=1.4-r0
WORKDIR /opt/dmz

FROM base AS build
COPY --from=uv /uv /usr/local/bin/uv
COPY pyproject.toml uv.lock ./
RUN uv sync --python /usr/bin/python3 --frozen --no-default-groups --no-install-project --no-cache --no-build

FROM base
ENV PATH=/opt/dmz/.venv/bin:/usr/local/bin:/usr/bin:/bin PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
COPY --from=build /opt/dmz/.venv .venv
COPY dmz/__init__.py dmz/contract.py dmz/policy.py dmz/gateway.py dmz/service.py dmz/http.py dmz/fixture.py dmz/parser.py dmz/extract.py dmz/runtime.py dmz/uplink.py dmz/
RUN mkdir /api /gateway /parser /origin /trust && chown 65532:65532 /api /gateway /parser /origin /trust
USER 65532:65532
ENTRYPOINT ["/opt/dmz/.venv/bin/python", "-B", "-m", "dmz.runtime"]
