# AGENTS.md

Guidance for coding agents working in this repository.

## Stack

FastAPI (Python 3.11+), PostgreSQL + SQLAlchemy, Alembic migrations, Poetry, pytest. Runs locally in Docker Compose; no hosted deployment for now. The Dockerfile's default command serves with Hypercorn. Monitoring: Sentry + structlog.

## Commands

Everything runs inside the `web` container. Never run Python, Poetry or Alembic on the host.

```bash
docker compose up                                       # API + db with hot reload
docker compose exec web poetry run pytest               # all tests
docker compose exec web poetry run pytest tests/domains/accounts/   # one domain
docker compose exec web poetry run black . && docker compose exec web poetry run isort .
docker compose exec web poetry run mypy app
docker compose exec web poetry run flake8
docker compose exec web alembic upgrade head
docker compose exec web alembic revision --autogenerate -m "Description"
docker compose exec web python scripts/seed_db.py --profile demo   # one user's sample data; --list, --reset
```

Before committing: black, isort, mypy, flake8 and pytest must pass.

Dependencies are managed with Poetry only (`docker compose exec web poetry add <pkg>`, `--group dev` for dev deps). After changing dependencies, rebuild with `docker compose build`.

## Architecture

Domain-driven layout. Each folder in `app/domains/` has the same files:

- `models.py`: SQLAlchemy models (the source of truth for the database schema)
- `schemas.py`: Pydantic request/response models
- `repository.py`: database access
- `service.py`: business logic, returns models
- `router.py`: FastAPI routes, returns schemas

Data flows router → service → repository. Keep HTTP concerns in routers and queries in repositories.

Other key places: `app/core/` (config, auth, middleware, `error_handlers.py`, `logging_config.py`), `app/db/model_registration.py` (all models are registered here), `migrations/versions/`.

Errors: raise `AppException` subclasses; handlers in `app/core/error_handlers.py` map them to HTTP responses.

## Conventions

- Python files use snake_case.
- Pydantic schema names: `{Domain}Create` (POST), `{Domain}Update` (PATCH, all fields optional), `{Domain}Response`, `{Domain}ListResponse` (data + meta), `{Domain}Filters`, `{Domain}Base`. The legacy `{Domain}In` / `{Domain}UpdateIn` names are being phased out: rename them when you touch a domain, not all at once.
- Tests mirror the domain structure under `tests/` and use a separate test database.

## Migrations

1. Change the models in `app/domains/*/models.py`.
2. Generate a migration with `--autogenerate`, then review the file in `migrations/versions/` before applying it.
3. Apply locally with `alembic upgrade head`.

On pushes and pull requests to `main`, GitHub Actions (`.github/workflows/deploy.yml`) validates migrations and runs the tests. It does not deploy.

## Docs

- `docs/decisions/`: ADRs for key technology decisions
- `docs/domains/`, `docs/guides/`, `docs/plans/`: specs, guides, phase plans
- `docs/fixing-log/`: when the user says "LOG THE FIX", document the issue and its resolution here

## Environment

Required: `DATABASE_URL`, `SECRET_KEY`, `BACKEND_CORS_ORIGINS` (JSON array). Optional: `ENVIRONMENT`, `SENTRY_DSN`, `ENABLE_PERFORMANCE_LOGGING`, `PORT`. See `env.example`.

## Working with the user

This is also a learning project. Explain the "why" behind backend patterns when it isn't obvious. If the user asks for a teaching mode (beginner: step by step with exact code; intermediate: describe what to build and review their code; advanced: high-level guidance and hints only), switch to it until they say otherwise.
