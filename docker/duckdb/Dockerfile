# DuckDB CLI with the lakehouse extensions pre-installed.
#
# DuckDB is an embedded database (a library, not a server), so this image is a
# tool you run on demand, not a long-running service:
#     docker compose run --rm duckdb
# It opens data/warehouse/chowdeck.duckdb and can query MinIO (s3://...) and
# Iceberg tables directly.
#
# Keep DUCKDB_VERSION equal to the duckdb Python package in uv.lock: the
# database file format must match what dbt-duckdb writes.

FROM debian:bookworm-slim

ARG DUCKDB_VERSION=2.0.1
ARG TARGETARCH

# Optional extra root CAs (antivirus / proxy HTTPS interception): docker/certs/*.crt
COPY certs/ /usr/local/share/ca-certificates/extra/

RUN apt-get update \
    && apt-get install -y --no-install-recommends ca-certificates curl \
    && update-ca-certificates \
    && curl -fsSL -o /tmp/duckdb.tar.gz \
        "https://github.com/duckdb/duckdb/releases/download/v${DUCKDB_VERSION}/duckdb-cli-linux-${TARGETARCH:-amd64}.tar.gz" \
    && tar -xzf /tmp/duckdb.tar.gz -C /usr/local/bin duckdb \
    && chmod +x /usr/local/bin/duckdb \
    && rm /tmp/duckdb.tar.gz \
    && apt-get purge -y curl && apt-get autoremove -y && rm -rf /var/lib/apt/lists/*

RUN useradd --create-home --uid 1000 duck
USER duck
WORKDIR /home/duck

# Download extensions at build time so the container works offline.
RUN duckdb -c "INSTALL httpfs; INSTALL aws; INSTALL iceberg; INSTALL postgres;"

COPY --chown=duck:duck duckdb/init.sql /home/duck/init.sql

ENTRYPOINT ["duckdb", "-init", "/home/duck/init.sql"]
CMD ["/data/warehouse/chowdeck.duckdb"]
