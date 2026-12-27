# LogiFlow

LogiFlow is an independent learning and portfolio project for traceable business data processing. Its first use case links automotive inbound transport messages into a Digital Transport File.

**Current state** — Synthetic [T1 processing](backend/t1.py) and [PostgreSQL submission](backend/persistence.py) are available. REST, transport matching and the frontend remain planned.

## Local development

Use Python 3.12, uv and Docker Compose. From the repository root, copy .env.example to .env if absent and set distinct local passwords. Keep .env private. Compose reads it automatically. Pass it to uv for Python commands.

```sh
docker compose up -d --wait db
cd backend
uv run --locked --env-file ../.env alembic upgrade head
uv run --locked pytest tests/test_t1.py -q
```

For the complete suite start the separate, ephemeral PostgreSQL 16 test service from the repository root.

```sh
docker compose up -d --wait db-test
(cd backend && uv run --locked --env-file ../.env pytest -q)
docker compose stop db-test
```

Integration tests skip without TEST_DB_PASSWORD. Each test migrates a fresh schema in logiflow_test and drops only that schema. The test service loses its data on stop. Development uses a named volume. Both ports bind only to IPv4 loopback. Change the configured ports before starting if necessary.

See the [input contract](docs/DATA_MODEL.md) and [manual cases](data/fixtures/t1/expected.json).

## Start here

- [Project specification](docs/PROJECT_SPEC.md) and [requirements](docs/REQUIREMENTS.md)
- [Domain research](docs/DOMAIN_RESEARCH.md) and [data model](docs/DATA_MODEL.md)
- [Architecture and decision index](docs/ARCHITECTURE.md)
- [Synthetic data](docs/SYNTHETIC_DATA_SPEC.md) and [test strategy](docs/TEST_STRATEGY.md)
- [Vertical slices](docs/ROADMAP.md) and [engineering guidelines](AGENTS.md)

Only synthetic business data is in scope. No manufacturer affiliation, production readiness or standards compliance is claimed.
