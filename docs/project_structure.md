# Project Structure

This document describes the project's directory layout, the purpose of each file, and naming/placement conventions for future development.

## Directory Tree

```
logserver/
├── .env.example              # Template for environment variables (copy to .env)
├── .gitignore                # Git ignore rules
├── Dockerfile                # Container image for the FastAPI application
├── README.md                 # Project overview & quick start guide
├── alembic.ini               # Alembic migration tool configuration
├── docker-compose.yml        # Multi-service Docker deployment (PostgreSQL + API)
├── pyproject.toml            # Python project metadata & dependencies (server)
│
├── src/                      # ── Server Application ──
│   └── logserver/
│       ├── __init__.py
│       ├── main.py           # FastAPI app entry point & router registration
│       ├── config.py         # Pydantic-settings based configuration
│       ├── database.py       # Async SQLAlchemy engine & session factory
│       ├── models.py         # SQLAlchemy ORM models (Log, LogSeverity enum)
│       ├── schemas.py        # Pydantic request/response schemas
│       └── routes/
│           ├── __init__.py   # Router registration
│           ├── health.py     # GET /health endpoint
│           └── logs.py       # POST /logs, POST /logs/batch, GET /logs, DELETE /logs
│
├── migrations/               # ── Alembic Database Migrations ──
│   ├── README
│   ├── env.py                # Alembic environment (async SQLAlchemy setup)
│   ├── script.py.mako        # Migration file template
│   └── versions/
│       └── 8aeb9774241d_initial_schema.py   # Initial table + indexes + enum
│
├── clients/                  # ── Reusable Client Libraries ──
│   ├── python/
│   │   ├── pyproject.toml    # Client package metadata (installable via pip)
│   │   └── logserver_client/
│   │       ├── __init__.py   # Package root, re-exports LogServerHandler
│   │       └── handler.py    # logging.Handler subclass with background batching
│   └── javascript/
│       ├── package.json      # NPM package metadata (ESM + CJS dual exports)
│       ├── index.mjs         # ESM implementation — createLogger() factory
│       └── index.cjs         # CommonJS wrapper for Node < 22 compatibility
│
├── tests/                    # ── Test Suite ──
│   ├── test_structure.py     # Workspace & file structure validation
│   ├── test_database.py      # Schema, migrations, indexes, column types
│   ├── test_api.py           # FastAPI endpoint integration, filtering, errors
│   ├── test_clients.py       # Python & JS client libraries, sample scripts
│   ├── test_deployment.py    # Docker config, cleanup tools, documentation
│   └── test_e2e.py           # Full-stack docker-compose end-to-end tests
│
├── samples/                  # ── Demo Scripts ──
│   ├── python_demo.py        # Python client usage demonstration
│   └── js_demo.js            # JavaScript client usage demonstration
│
├── scripts/                  # ── Utility Scripts ──
│   ├── startup.sh            # Dev environment setup (venv, deps, sanity tests)
│   ├── cleanup_logs.py       # CLI tool for direct DB log purging
│   ├── seed_logs.py          # Populates the DB with 100K sample logs
│   ├── update_version.py     # Writes PROGRAM_VERSION=<git hash> to .env
│   └── fix_structure.sh      # One-time project reorganisation (already applied)
│
└── docs/                     # ── Documentation ──
    ├── project_structure.md  # This file — structure & conventions guide
    ├── agent_instructions.md # MCP configuration, SQL queries, schema reference
    ├── python_client.md      # Python client installation & usage guide
    ├── javascript_client.md  # JavaScript client installation & usage guide
    └── internal/             # Internal planning docs (not user-facing)
        ├── idea.md           # Original project concept & requirements
        ├── critique.md       # Design review & decision log
        └── development_plan.md  # Phased implementation checklist
```

---

## Folder Conventions

### `src/logserver/`
The **server application**. All FastAPI code lives here.

- **Add new endpoints** by creating a file in `src/logserver/routes/` and registering the router in `main.py`.
- **Add new ORM models** in `models.py` (or split into a `models/` package if the file grows large).
- **Add new Pydantic schemas** in `schemas.py` (or split into a `schemas/` package).
- **Configuration** is centralised in `config.py` via `pydantic-settings`. Add new settings there, with corresponding entries in `.env.example`.

### `migrations/`
**Alembic migrations** managed by SQLAlchemy. Never edit the database schema by hand.

- Generate a new migration: `alembic revision --autogenerate -m "description"`
- Apply migrations: `alembic upgrade head`
- Migration files live in `migrations/versions/` and are named with a random hash prefix + description.

### `clients/`
**Reusable client libraries** that other projects install. Each subdirectory is a standalone, installable package.

- `clients/python/` — installable via `pip install git+...#subdirectory=clients/python`
- `clients/javascript/` — installable via `npm install git+...#path:clients/javascript`
- **Zero external dependencies** is a design goal for clients. The Python client uses only `stdlib`; the JS client uses only `node:crypto` and `fetch`.
- When adding a new client language (e.g., Go, Ruby), create `clients/<language>/` with its own package manifest.

### `tests/`
**Automated test suite** using `pytest` and `testcontainers-python`.

- Test files are named by **what they test**, not when they were written.
- Integration tests spin up real PostgreSQL containers — Docker must be running.
- `test_e2e.py` starts the full `docker-compose` stack.

### `samples/`
**Runnable demo scripts** that showcase the client libraries. These are not tests — they're for humans to run and observe. Both accept `--url` for flexible deployment.

### `scripts/`
**Utility and operational scripts** for developers and CI.

- Scripts that are meant to be executed directly should have a shebang (`#!/usr/bin/env python3` or `#!/bin/bash`).
- One-time scripts (like `fix_structure.sh`) can remain for history but won't need re-running.

### `docs/`
**Documentation**, split into two tiers:

- **Root-level files** (`docs/*.md`) are **user-facing** — they are linked from `README.md` and intended for anyone integrating the log server into their project.
- **`docs/internal/`** contains **planning and design docs** — project history, critiques, and the build checklist. Useful for maintainers, not for end users.

---

## Naming Conventions

### Files

| Context | Convention | Example |
|---------|-----------|---------|
| Python modules | `snake_case.py` | `cleanup_logs.py`, `handler.py` |
| JavaScript modules | `camelCase` or `index.*` | `index.mjs`, `index.cjs` |
| Test files | `test_<subject>.py` | `test_api.py`, `test_database.py` |
| Documentation | `snake_case.md` | `python_client.md`, `agent_instructions.md` |
| Shell scripts | `snake_case.sh` | `startup.sh`, `fix_structure.sh` |
| Migration files | Auto-generated by Alembic | `8aeb9774241d_initial_schema.py` |

### Python Code

| Element | Convention | Example |
|---------|-----------|---------|
| Classes | `PascalCase` | `LogServerHandler`, `LogSeverity` |
| Functions / methods | `snake_case` | `create_log`, `get_db` |
| Constants | `UPPER_SNAKE_CASE` | `SEVERITY_MAP`, `TOTAL_LOGS` |
| Pydantic models | `PascalCase` | `LogEntry`, `LogResponse`, `LogQueryParams` |
| SQLAlchemy models | `PascalCase` (singular) | `Log` (not `Logs`) |
| API route files | `snake_case.py` matching the resource | `logs.py`, `health.py` |

### JavaScript Code

| Element | Convention | Example |
|---------|-----------|---------|
| Factory functions | `camelCase` | `createLogger` |
| Constants | `UPPER_SNAKE_CASE` | `SEVERITY_MAP` |
| Config properties | `camelCase` | `batchSize`, `flushInterval`, `sessionId` |

### API Payloads (JSON)

All JSON field names use **`snake_case`** to match the database schema:

```json
{
    "project": "my-app",
    "session_id": "abc-123",
    "client_timestamp": "2026-02-23T10:00:00Z",
    "log_message": "Something happened",
    "stack_trace": null,
    "program_version": "1.0.0"
}
```

---

## Adding New Features — Checklist

When adding a new feature, follow these steps:

1. **Schema change?** → Create an Alembic migration in `migrations/versions/`.
2. **New endpoint?** → Add a route file in `src/logserver/routes/`, register it in `main.py`, and add Pydantic schemas in `schemas.py`.
3. **New config setting?** → Add it to `config.py` and `.env.example`.
4. **Client library change?** → Update the relevant client in `clients/`, bump the version in its package manifest, and update the corresponding doc in `docs/`.
5. **Tests** → Add tests to the appropriate `tests/test_*.py` file based on what you're testing.
6. **Documentation** → Update the relevant `docs/*.md` file. If it's user-facing, check that `README.md` links are still correct.
