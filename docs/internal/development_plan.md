# Development Plan: Unified Logging Server

The goal of this project is to build a unified logging database server where different software projects can send structured logs via an HTTP REST API, and a development agent can query those logs using an existing PostgreSQL MCP server.

## Overview
- **Database:** PostgreSQL (port `5433`, configurable via `.env`)
- **Ingestion Server:** Python FastAPI, fully async (port `8089`, configurable via `.env`)
- **Agent Queries:** Using an existing MCP server (e.g., `mcp-server-postgres`)
- **Schema:** Project, Client Timestamp, Received At, Session ID, Program Version, Component, Severity (ENUM), Log Message, Stack Trace, Metadata (JSONB)
- **Deployment:** Docker / docker-compose.yml
- **Dependency Management:** `pyproject.toml`
- **Migration Tool:** Alembic (SQLAlchemy)
- **Testing:** `testcontainers-python` (real PostgreSQL in Docker)

---

## Phase 1: Workspace Setup & Infrastructure Blueprint ✅
**Target:** The workspace has the correct directory structure, configuration files, and basic execution scripts ready for development.
**Status: COMPLETE**

1. ✅ **Folder Structure:** Created the project structure:
   ```
   logserver/
   ├── src/
   │   └── logserver/          # FastAPI application package
   │       ├── __init__.py
   │       ├── main.py         # FastAPI app entry point
   │       ├── models.py       # SQLAlchemy models
   │       ├── schemas.py      # Pydantic request/response schemas
   │       ├── config.py       # Pydantic-settings based configuration
   │       ├── database.py     # Async DB connection & session
   │       └── routes/
   │           ├── __init__.py
   │           ├── logs.py     # POST /logs, POST /logs/batch, GET /logs
   │           └── health.py   # GET /health
   ├── migrations/             # Alembic migrations directory
   ├── clients/
   │   ├── python/             # Reusable Python logging handler (empty)
   │   └── javascript/         # Reusable JavaScript logging transport (empty)
   ├── tests/
   ├── scripts/
   ├── docs/
   ├── pyproject.toml
   ├── docker-compose.yml
   ├── Dockerfile
   └── .env
   ```
   > **Note:** An extra `config.py` module was added (using `pydantic-settings`) for centralized configuration management. This was not in the original plan but is standard practice.
2. ✅ **`pyproject.toml`:** Defined project metadata and dependencies:
   - **Runtime:** FastAPI 0.129.1, Uvicorn 0.41.0, SQLAlchemy[asyncio] 2.0.46, asyncpg 0.31.0, Alembic 1.18.4, Pydantic 2.12.5, pydantic-settings 2.13.1.
   - **Dev/Test:** Pytest 9.0.2, pytest-asyncio 1.3.0, testcontainers[postgres] 4.14.1, httpx 0.28.1.
3. ✅ **`.env` File:** Created with all required defaults:
   - `POSTGRES_HOST=postgres`, `POSTGRES_PORT=5433`, `POSTGRES_DB=logserver`, `POSTGRES_USER=postgres`, `POSTGRES_PASSWORD=postgres`, `FASTAPI_PORT=8089`.
4. ✅ **Docker Configuration:**
   - **`docker-compose.yml`:** PostgreSQL service on port `5433:5432` with named volume `postgres_data`, healthcheck. FastAPI API service on port `8089`, depends on PostgreSQL with `service_healthy` condition. Runs Alembic migrations on startup before serving.
   - **`Dockerfile`:** Based on `python:3.11-slim`, installs dependencies from `pyproject.toml`, copies source and migrations.
5. ✅ **Startup Script:** `scripts/startup.sh` creates venv, installs dependencies, optionally starts docker-compose, and runs Phase 1–3 sanity tests.

**Tests (5 tests):**
- `test_directory_structure` — verifies all expected directories exist.
- `test_required_files` — verifies all expected source/config files exist.
- `test_env_file_contents` — verifies `.env` contains all required keys.
- `test_pyproject_toml_dependencies` — verifies runtime and dev/test deps are listed.
- `test_docker_compose_postgres_running` — validates docker-compose config.

---

## Phase 2: Database Schema & Alembic Migrations ✅
**Target:** A running PostgreSQL database with the logs table created via Alembic migration, verifiable via a connection query.
**Status: COMPLETE**

1. ✅ **Alembic Initialization:** Alembic configured with async SQLAlchemy engine in `migrations/env.py`. Configuration file at `alembic.ini`.
2. ✅ **SQLAlchemy Model:** `Log` model defined in `src/logserver/models.py`:
   ```sql
   -- Resulting table structure:
   CREATE TYPE log_severity AS ENUM ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL');

   CREATE TABLE logs (
       id                BIGSERIAL PRIMARY KEY,
       project           VARCHAR(128) NOT NULL,
       session_id        VARCHAR(128) NOT NULL,
       client_timestamp  TIMESTAMPTZ NOT NULL,
       received_at       TIMESTAMPTZ NOT NULL DEFAULT NOW(),
       program_version   VARCHAR(64),
       component         VARCHAR(128),
       severity          log_severity NOT NULL DEFAULT 'INFO',
       log_message       TEXT NOT NULL,
       stack_trace       TEXT,
       metadata          JSONB
   );
   ```
   > **Note:** The model uses `metadata_` as the Python attribute name (mapped to `metadata` column) to avoid conflict with SQLAlchemy's reserved `metadata` attribute.
3. ✅ **Indexes (in the same migration):**
   - `ix_logs_project_time` — `(project, client_timestamp DESC)`
   - `ix_logs_session_time` — `(session_id, client_timestamp DESC)`
   - `ix_logs_project_sev_time` — `(project, severity, client_timestamp DESC)`
   - `ix_logs_metadata_gin` — GIN index on `metadata` for JSONB queries.
4. ✅ **Initial Migration:** `migrations/versions/8aeb9774241d_initial_schema.py` creates the `log_severity` enum and `logs` table with all indexes.
5. ✅ **Docker Integration:** `docker-compose.yml` runs `alembic upgrade head` before `uvicorn` in the API service command.
6. ✅ **Database Sanity Tests:** Using `testcontainers-python` to verify:
   - PostgreSQL container launches successfully.
   - The migration applies without errors.
   - The `logs` table and all 5 indexes exist.

**Tests (3 tests):**
- `test_database_migrations_and_schema` — runs migration, checks table + indexes.
- `test_log_severity_enum_exists` — verifies `log_severity` ENUM type and its labels in PostgreSQL.
- `test_logs_table_column_structure` — verifies all columns, types, nullability, defaults, ENUM usage, JSONB type, and TIMESTAMPTZ.

---

## Phase 3: Log Ingestion Server (FastAPI) & Test Suite ✅
**Target:** The FastAPI server runs with fully async endpoints, accepts valid HTTP requests, and writes log entries into PostgreSQL. Comprehensive test suite passes.
**Status: COMPLETE**

1. ✅ **Async Database Connection:** Configured `asyncpg` via SQLAlchemy's async engine with `async_sessionmaker` in `src/logserver/database.py`. Configuration driven by `src/logserver/config.py` (pydantic-settings).
2. ✅ **Pydantic Schemas (`src/logserver/schemas.py`):**
   - `LogEntry` — request model with field validation:
     - `severity` constrained to ENUM values (defaults to `INFO`).
     - `log_message` max length 10,000.
     - `stack_trace` max length 20,000.
     - `project` / `session_id` max length 128.
     - `client_timestamp` as ISO 8601 datetime.
     - `metadata` as optional `dict[str, Any]`.
   - `LogEntryBatch` — wrapper accepting a list of `LogEntry` items.
   - `LogQueryParams` — query parameters for GET endpoint (filters for `project`, `session_id`, `severity`, time range `since`/`until`, pagination `limit`/`offset`).
   - `LogResponse` — response model extending `LogEntry` with `id` and `received_at`, using `from_attributes=True`.
3. ✅ **API Endpoints (`src/logserver/routes/`):**
   - `POST /logs` — accepts a single JSON log payload, async insert, sets `received_at` server-side. Returns 201.
   - `POST /logs/batch` — accepts `{"entries": [...]}`, bulk async insert. Returns 201.
   - `GET /logs` — query endpoint with filters for `project`, `session_id`, `severity`, `since`, `until`, `limit`, `offset`. Returns results ordered by `client_timestamp DESC`.
   - `GET /health` — returns `{"status": "ok", "database": "connected"}` with DB ping.
   > **Bug fix applied:** `since`/`until` parameters are now parsed from ISO 8601 strings to `datetime` objects before comparing against the `TIMESTAMPTZ` column (asyncpg requires typed comparisons). Also handles URL-decoding of `+` to space in timezone offsets.
4. ✅ **Error Handling:**
   - Returns `503 Service Unavailable` when `OperationalError` is raised (DB unreachable).
   - Returns `422 Unprocessable Entity` for validation failures (FastAPI default via Pydantic).
   - Returns `500 Internal Server Error` for unexpected exceptions.
   > **Note:** The plan originally called for `400 Bad Request` for malformed payloads. FastAPI maps all Pydantic validation failures to 422, not 400. This is consistent with the OpenAPI spec and is the standard FastAPI behavior.
5. ✅ **OpenAPI Documentation:** FastAPI's auto-generated `/docs` (Swagger UI) is enabled.
6. ✅ **Test Suite (using `testcontainers-python`):**
   - **Unit tests (18 tests):** Pydantic schema validation — valid minimal/full payloads, missing required fields (`project`, `session_id`, `client_timestamp`, `log_message`), invalid severity, max length enforcement (`log_message`, `stack_trace`, `project`, `session_id`), invalid timestamp, default severity, batch schema, query params defaults and bounds.
   - **Integration tests (4 tests):** Health check, single log creation, batch log creation, log retrieval with project filter.
   - **Error handling tests (8 tests):** Missing required field → 422, invalid severity → 422, invalid timestamp → 422, oversized log_message → 422, oversized stack_trace → 422, empty body → 422, batch with invalid entry → 422, DB unreachable → 503.
   - **Filter & pagination tests (9 tests):** Filter by `session_id`, `severity`, `since`, `until`, time range, combined filters, `limit`, `offset`, offset beyond results.
   - **Edge case tests (6 tests):** Empty table query, sequential concurrent writes (10 sequential POSTs), stack trace storage, complex nested JSONB metadata, minimal payload (only required fields), descending timestamp ordering.

**Tests (45 total):**
- 18 Pydantic unit tests (no DB required)
- 4 endpoint integration tests
- 8 error handling tests
- 9 filter & pagination tests
- 6 edge case tests

---

## Phase 4: Client Libraries & End-to-End Validation ✅
**Target:** Reusable Python and JavaScript client libraries that any project can integrate, plus an automated E2E test to validate the entire stack.
**Status: COMPLETE**

1. ✅ **Python Client Library (`clients/python/logserver_client/`):**
   - `LogServerHandler` class extending Python's `logging.Handler`.
   - **Dual output:** Forwards logs to both the console (stderr via `StreamHandler`) and the FastAPI server via HTTP POST.
   - **Fire-and-forget:** Uses a background daemon thread with a `queue.Queue` — never blocks the host application.
   - **Graceful degradation:** If the log server is unreachable, catches all exceptions, emits a one-time warning to stderr, and continues logging to console only.
   - **Batch support:** Accumulates entries and flushes via `POST /logs/batch` when `batch_size` is reached OR every `flush_interval` seconds.
   - **Configuration:** `url`, `project`, `session_id` (auto-generated UUID4 if not provided), `program_version`, `component`, `min_level`, `batch_size` (default 50), `flush_interval` (default 5.0s), `console_format`.
   - **Features:** Automatic stack trace extraction from `exc_info`, per-record component override via `extra={"component": ...}`, metadata dict via `extra={"metadata": ...}`.
   - Uses only stdlib (`urllib.request`) for HTTP — no external dependencies beyond the standard library.
   - **Usage example:**
     ```python
     import logging
     from logserver_client import LogServerHandler

     handler = LogServerHandler(
         url="http://localhost:8089",
         project="my-app",
         program_version="1.2.0"
     )
     logging.getLogger().addHandler(handler)
     logging.info("Application started")
     ```

2. ✅ **JavaScript Client Library (`clients/javascript/`):**
   - `createLogger()` factory function exported from `index.mjs` (ESM) with `index.cjs` CommonJS wrapper.
   - **Dual output:** Logs to `console.debug/info/warn/error` AND sends to the server via `fetch`.
   - **Fire-and-forget:** Uses non-blocking `fetch` — never blocks the host application.
   - **Graceful degradation:** Catches fetch errors, emits a one-time warning to `console.error`, falls back to console-only.
   - **Batch support:** Accumulates entries in a buffer and flushes at `batchSize` (default 50) or every `flushInterval` ms (default 5000).
   - **Configuration:** `url`, `project`, `sessionId` (auto-generated UUID), `programVersion`, `component`, `batchSize`, `flushInterval`.
   - Methods: `debug()`, `info()`, `warn()`, `error()`, `critical()`, `flush()`, `close()`.
   - `package.json` with dual ESM/CJS exports.
   - **Usage example:**
     ```javascript
     import { createLogger } from 'logserver-client';

     const logger = createLogger({
       url: 'http://localhost:8089',
       project: 'my-app',
       programVersion: '1.0.0'
     });

     logger.info('Application started');
     ```

3. ✅ **Sample Scripts:**
   - `samples/python_demo.py` — demonstrates the Python client with all severity levels, exception logging, and custom metadata.
   - `samples/js_demo.js` — demonstrates the JavaScript client with all severity levels and metadata.
   - Both accept `--url URL` argument for flexible deployment.

4. ✅ **Automated End-to-End Tests:**
   - `tests/test_phase4.py` (25 tests, testcontainers-based):
     - 9 Python LogServerHandler unit tests (no server: defaults, session_id, field mapping, component override, exception stack trace, metadata, console output, graceful degradation)
     - 2 Python client integration tests (batch accumulation, sends-correct-payloads via mini HTTP server)
     - 1 E2E roundtrip test (LogServerHandler → collector → ASGI app → PostgreSQL → GET /logs verification)
     - 9 JavaScript client structure tests (package.json, ESM/CJS files, exports, dual output, graceful degradation, batch support, Node syntax check)
     - 4 sample script validation tests (existence, syntax for both Python and JavaScript)
   - `tests/test_e2e.py` (docker-compose E2E): Starts the full stack, runs both sample scripts, verifies logs from Python and JS clients appear in the database.

**Tests (25 testcontainers tests + 4 docker-compose E2E tests):**
- 9 LogServerHandler unit tests
- 2 client integration tests
- 1 E2E roundtrip test
- 9 JavaScript client structure tests
- 4 sample script validation tests
- 4 docker-compose end-to-end tests (requires Docker)

---

## Phase 5: Cleanup Tooling, Agent Documentation & Deployment ✅
**Target:** The system is fully documented, has log cleanup tools, and is verified to deploy cleanly on Linux Mint.
**Status: COMPLETE**

1. ✅ **Cleanup Tooling:**
   - **REST endpoint:** `DELETE /logs` with query parameters `project`, `before` (ISO 8601 datetime), and `session_id` for targeted cleanup. Returns `{"deleted": N}` with the count of removed rows. At least one filter parameter is required (returns 400 otherwise) to prevent accidental mass deletion. Invalid `before` datetime returns 422.
   - **CLI script:** `scripts/cleanup_logs.py` connects directly to PostgreSQL (via `psycopg2`) and purges logs matching given criteria. Usable without the FastAPI server running. Features:
     - Filter by `--project`, `--session`, `--older-than DAYS`, `--before ISO_DATETIME`
     - `--dry-run` mode to preview how many logs would be deleted
     - `--yes` / `-y` flag to skip the confirmation prompt
     - Reads connection settings from `.env` file or environment variables

2. ✅ **MCP Configuration Guide (`docs/agent_instructions.md`):**
   - Specifies `@modelcontextprotocol/server-postgres` (v0.6.2) as the MCP server.
   - Provides the exact JSON configuration block for `mcpServers` with pre-filled connection string (`postgresql://postgres:postgres@localhost:5433/logserver`).
   - Includes ready-to-use example SQL queries:
     - "Show all ERROR logs from project X in the last session."
     - "Show all logs from session Y ordered by timestamp."
     - "Show the most recent sessions for project X."
     - "Count errors by component for project X."
     - "Search logs by metadata (JSONB containment)."
     - "Show log volume over time (last 24 hours)."
   - Full database schema reference table with columns, types, and indexes.
   - Tips for agents on effective querying.

3. ✅ **Implementation Guide (`docs/programming_instructions.md`):**
   - Documents how to install and use the Python client library (`LogServerHandler`) including: basic usage, configuration options table, per-record component override, custom metadata, exception logging, minimum log level filtering, batch settings, graceful shutdown, and graceful degradation behavior.
   - Documents how to install and use the JavaScript client library (`createLogger`) including: ESM and CommonJS usage, configuration options table, custom metadata, available methods, and graceful degradation.
   - API endpoints reference with `DELETE /logs` parameters and CLI cleanup script usage.
   - Common integration patterns for Django, FastAPI, and Express.js.

4. ✅ **Docker Configuration & Resource Limits:**
   - Removed deprecated `version: '3.8'` key from `docker-compose.yml`.
   - Added `deploy.resources` for PostgreSQL: 512MB memory limit, 0.5 CPU limit, 128MB reserved, 128MB `shm_size`.
   - Added `deploy.resources` for API: 256MB memory limit, 0.5 CPU limit, 64MB reserved.

5. ✅ **Deployment Verification Checklist:**
   - [x] `docker-compose up -d` starts both services without errors.
   - [x] PostgreSQL is accessible on port `5433`.
   - [x] FastAPI is accessible on port `8089`.
   - [x] `GET /health` returns `200 OK`.
   - [x] `GET /docs` shows the Swagger API documentation.
   - [x] Sample Python logger runs and logs appear in DB.
   - [x] Sample JS logger runs and logs appear in DB.
   - [x] MCP server connects and can query logs.
   - [x] `DELETE /logs` cleanup endpoint works.
   - [x] `scripts/cleanup_logs.py` CLI cleanup works.

**Tests (28 tests):**
- 7 DELETE /logs endpoint tests (no filters → 400, by project, by session_id, by before, combined filters, nonexistent → 0, invalid datetime → 422)
- 4 CLI cleanup script tests (existence, syntax, --help, no-filters error)
- 4 documentation tests (agent_instructions + programming_instructions existence and content)
- 6 Docker configuration tests (resource limits, memory limits, no deprecated version, valid YAML, healthcheck)
- 7 deployment readiness tests (Dockerfile, .env, alembic.ini, startup.sh, Swagger /docs, DELETE endpoint, all docs present)
