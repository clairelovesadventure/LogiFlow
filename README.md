# LogiFlow

LogiFlow is an independent learning and portfolio project for traceable business data processing. Its first use case links automotive inbound transport messages into a Digital Transport File.

**Current state** — A standalone synthetic [T1 processor](backend/t1.py) and manual tests are available. Persistence, REST, transport matching and the frontend remain planned.

Run the suite with Python 3.12 and uv from the repository root.

```sh
cd backend
uv run --locked pytest -q
```

See the [input contract](docs/DATA_MODEL.md) and [manual cases](data/fixtures/t1/expected.json).

## Start here

- [Project specification](docs/PROJECT_SPEC.md) and [requirements](docs/REQUIREMENTS.md)
- [Domain research](docs/DOMAIN_RESEARCH.md) and [data model](docs/DATA_MODEL.md)
- [Architecture and decision index](docs/ARCHITECTURE.md)
- [Synthetic data](docs/SYNTHETIC_DATA_SPEC.md) and [test strategy](docs/TEST_STRATEGY.md)
- [Vertical slices](docs/ROADMAP.md) and [engineering guidelines](AGENTS.md)

Only synthetic business data is in scope. No manufacturer affiliation, production readiness or standards compliance is claimed.
