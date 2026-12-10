# syntax=docker/dockerfile:1
FROM node:24-bookworm-slim AS assets
WORKDIR /app
COPY package.json package-lock.json ./
RUN --mount=type=cache,target=/root/.npm npm ci --no-fund --no-audit
COPY tsconfig.json vite.config.ts ./
COPY public ./public
COPY resources ./resources
RUN npm run build

FROM rust:1.99.0-slim-bookworm AS backend
RUN apt-get update \
    && apt-get install -y --no-install-recommends build-essential cmake pkg-config \
    && rm -rf /var/lib/apt/lists/*
WORKDIR /app
ARG CARGO_BUILD_JOBS=2
ARG CARGO_LOW_MEMORY=0
ARG TARGETARCH
ARG TARGETVARIANT
COPY Cargo.toml Cargo.lock build.rs ./
COPY database ./database
COPY src ./src
RUN --mount=type=cache,target=/usr/local/cargo/registry,sharing=locked \
    --mount=type=cache,id=simulhausen-admin-${TARGETARCH}${TARGETVARIANT},target=/app/target,sharing=locked \
    if [ "$CARGO_LOW_MEMORY" = 1 ]; then set -- --no-default-features; fi \
    && cargo build --locked --release --jobs "${CARGO_BUILD_JOBS}" "$@" \
    && install -Dm755 target/release/simulhausen-admin /out/simulhausen-admin

FROM debian:bookworm-slim
RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl git \
    && rm -rf /var/lib/apt/lists/*

# Keep the existing evidence mount and its owner across image upgrades.
WORKDIR /var/www/html
RUN install -d -o 33 -g 33 database storage storage/app storage/app/private storage/logs
COPY --from=assets /app/public ./public
COPY resources/views ./resources/views
COPY --from=backend /out/simulhausen-admin /usr/local/bin/simulhausen-admin
COPY --chmod=755 docker/entrypoint /usr/local/bin/simulhausen-entrypoint
ENV APP_NAME=Simulhausen APP_ENV=production APP_DEBUG=false LOG_CHANNEL=stderr \
    DB_CONNECTION=pgsql SESSION_DRIVER=database CACHE_STORE=database \
    SERVER_HOST=0.0.0.0 SERVER_PORT=8080
USER 33:33
EXPOSE 8080
HEALTHCHECK --interval=10s --timeout=4s --start-period=40s \
    CMD curl --fail --silent --show-error --noproxy '*' --max-time 3 http://127.0.0.1:8080/up || exit 1
ENTRYPOINT ["/usr/local/bin/simulhausen-entrypoint"]
CMD ["serve"]
