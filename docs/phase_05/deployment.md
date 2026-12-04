# Deployment and CI notes

## Local Compose

Copy `.env.example` to `.env` for local development, review every value, then run `docker compose up --build`. The Compose password fallback `gaia-local-only` is for local use only. Before any shared deployment, set unique secrets for `POSTGRES_PASSWORD`, `GAIA_API_KEYS`, `GAIA_GOVERNANCE_TOKEN`, and model credentials through the deployment secret manager. Do not commit `.env`.

The API and worker images run as an unprivileged user. The API health probe uses `/` so it works when API keys protect API routes. When `GAIA_API_KEYS` is enabled, configure a separate `GAIA_METRICS_TOKEN` and scrape `/metrics` with `Authorization: Bearer <GAIA_METRICS_TOKEN>` plus the `X-GAIA-Tenant` header. Keep all secrets in the deployment secret manager.

`Store`, memory, simulation, evolution, and the distributed control plane use PostgreSQL when `GAIA_DATABASE_URL` is set. With `GAIA_API_KEYS`, each tenant receives a hashed PostgreSQL schema or SQLite database file. The PostgreSQL application role must be allowed to create schemas on first tenant use. They fall back to SQLite for local development; the Compose `memory-data` volume preserves those fallback databases. Back up the PostgreSQL database (including every tenant schema) in deployed configurations, or the volume when operating in SQLite fallback mode. Compose does not provide point-in-time recovery.

## CI

GitHub Actions runs the repository suite with an isolated SQLite file, checks the dependency set, validates the Compose model, then starts PostgreSQL and initializes all five durable services under two separate tenant schemas. These checks require an external GitHub runner with Docker Compose and the PostgreSQL service container available. The local environment can parse YAML and validate Compose when Docker is installed, but cannot establish that GitHub-hosted service networking behaves identically.
