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

## Phase 1: Workspace Setup & Infrastructure Blueprint
**Target:** The workspace has the correct directory structure, configuration files, and basic execution scripts ready for development.

1. **Folder Structure:** Create the project structure:
   ```
   logserver/
   ├── src/
   │   └── logserver/          # FastAPI application package
   │       ├── __init__.py
   │       ├── main.py         # FastAPI app entry point
   │       ├── models.py       # SQLAlchemy models
   │       ├── schemas.py      # Pydantic request/response schemas
   │       ├── database.py     # Async DB connection & session
   │       └── routes/
   │           ├── logs.py     # POST /logs, POST /logs/batch, GET /logs
   │           └── health.py   # GET /health
   ├── migrations/             # Alembic migrations directory
   ├── clients/
   │   ├── python/             # Reusable Python logging handler
   │   └── javascript/         # Reusable JavaScript logging transport
   ├── tests/
   ├── scripts/
   ├── docs/
   ├── pyproject.toml
   ├── docker-compose.yml
   ├── Dockerfile
   └── .env
   ```
2. **`pyproject.toml`:** Define project metadata and dependencies:
   - **Runtime:** FastAPI, Uvicorn, SQLAlchemy (async), asyncpg, Alembic.
   - **Dev/Test:** Pytest, pytest-asyncio, testcontainers, httpx (for async test client).
3. **`.env` File:** Create environment configuration with sensible defaults:
   - `POSTGRES_HOST`, `POSTGRES_PORT=5433`, `POSTGRES_DB`, `POSTGRES_USER`, `POSTGRES_PASSWORD`.
   - `FASTAPI_PORT=8089`.
4. **Basic Docker Configuration:** Draft the initial `docker-compose.yml`:
   - **PostgreSQL service:** Using port `5433:5432`, with a **named volume** for data persistence.
   - **FastAPI service:** Using port `8089:8089`, depends on PostgreSQL.
   - Both services should read configuration from `.env`.
5. **Startup Script:** Create `scripts/startup.sh` that creates the venv, installs dependencies from `pyproject.toml`, and optionally starts docker-compose.

---

## Phase 2: Database Schema & Alembic Migrations
**Target:** A running PostgreSQL database with the logs table created via Alembic migration, verifiable via a connection query.

1. **Alembic Initialization:** Initialize Alembic within the project, configured to use the async SQLAlchemy engine.
2. **SQLAlchemy Model:** Define the `Log` model in `src/logserver/models.py`:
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
3. **Indexes (in the same migration):**
   - `(project, client_timestamp DESC)` — primary agent query pattern.
   - `(session_id, client_timestamp DESC)` — session-based retrieval.
   - `(project, severity, client_timestamp DESC)` — filtered by severity.
   - `GIN (metadata)` — for JSONB queries.
4. **Initial Migration:** Generate and apply the first Alembic migration that creates the `log_severity` enum and the `logs` table with indexes.
5. **Docker Integration:** Update `docker-compose.yml` so the FastAPI service runs Alembic migrations on startup (before serving requests).
6. **Database Sanity Test:** Implement a test using `testcontainers-python` to verify:
   - PostgreSQL container launches successfully.
   - The migration applies without errors.
   - The `logs` table and indexes exist.

---

## Phase 3: Log Ingestion Server (FastAPI) & Test Suite
**Target:** The FastAPI server runs with fully async endpoints, accepts valid HTTP requests, and writes log entries into PostgreSQL. Comprehensive test suite passes.

1. **Async Database Connection:** Configure `asyncpg` via SQLAlchemy's async engine with a connection pool in `src/logserver/database.py`.
2. **Pydantic Schemas (`src/logserver/schemas.py`):**
   - `LogEntry` — request model for a single log with field validation:
     - `severity` constrained to the ENUM values.
     - `log_message` max length enforced.
     - `stack_trace` max length enforced.
     - `client_timestamp` as ISO 8601 datetime.
     - `metadata` as optional `dict[str, Any]`.
   - `LogEntryBatch` — wrapper accepting a list of `LogEntry` items.
   - `LogQueryParams` — query parameters for the GET endpoint (filters for `project`, `session_id`, `severity`, time range, pagination).
   - `LogResponse` — response model for returning log entries.
3. **API Endpoints (`src/logserver/routes/`):**
   - `POST /logs` — accepts a single JSON log payload, performs async database insert, sets `received_at` server-side.
   - `POST /logs/batch` — accepts an array of log entries in a single request, performs bulk async insert.
   - `GET /logs` — query endpoint with filters for `project`, `session_id`, `severity`, time range, with pagination (limit/offset). Returns log entries as JSON.
   - `GET /health` — returns server status and database connectivity check. Used by Docker health checks and client libraries.
4. **Error Handling:**
   - Return `503 Service Unavailable` when the database is unreachable.
   - Return `422 Unprocessable Entity` for validation failures (FastAPI default).
   - Return `400 Bad Request` for malformed payloads.
5. **OpenAPI Documentation:** Ensure FastAPI's auto-generated `/docs` (Swagger UI) is enabled and serves as the language-agnostic API contract.
6. **Test Suite (using `testcontainers-python`):**
   - **Unit tests:** Pydantic schema validation (valid & invalid payloads, edge cases like missing fields, wrong types, oversized messages).
   - **Integration tests:** Spin up a real PostgreSQL container, apply migrations, test all endpoints (`POST /logs`, `POST /logs/batch`, `GET /logs`, `GET /health`) against it.
   - **Edge case tests:** Concurrent writes, batch with mixed valid/invalid entries, querying empty tables, pagination boundaries.

---

## Phase 4: Client Libraries & End-to-End Validation
**Target:** Reusable Python and JavaScript client libraries that any project can integrate, plus an automated E2E test to validate the entire stack.

1. **Python Client Library (`clients/python/`):**
   - Implement a `LogServerHandler` class that extends Python's `logging.Handler`.
   - **Dual output:** Forwards logs to both the console (stderr/stdout) and the FastAPI server via HTTP POST.
   - **Fire-and-forget:** Uses a background thread with a queue to send logs asynchronously, never blocking the host application.
   - **Graceful degradation:** If the log server is unreachable, catch all exceptions, emit a one-time warning to stderr, and continue logging to console only.
   - **Batch support:** Accumulates log entries and sends them in batches via `POST /logs/batch` at configurable intervals or buffer sizes.
   - **Configuration:** `url`, `project`, `session_id` (auto-generated if not provided), `program_version`, `min_level`, `batch_size`, `flush_interval`.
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

2. **JavaScript Client Library (`clients/javascript/`):**
   - Implement a `LogServerTransport` module (ESM + CommonJS).
   - **Dual output:** Wraps `console.log/warn/error` and also sends logs to the server.
   - **Fire-and-forget:** Uses non-awaited `fetch` calls, never blocking the host application.
   - **Graceful degradation:** Same principles — catch errors, one-time warning, fall back to console-only.
   - **Batch support:** Accumulates entries and flushes at configurable intervals.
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

3. **Sample Scripts:** Create `samples/python_demo.py` and `samples/js_demo.js` that demonstrate the client libraries in action (simple programs that emit various log levels).

4. **Automated End-to-End Test (`tests/test_e2e.py`):**
   - Start the `docker-compose` stack.
   - Wait for readiness via `GET /health`.
   - Run the Python and JavaScript sample scripts.
   - Query the database (via `GET /logs`) to assert logs from both clients are present with correct fields.
   - Tear down the stack.

---

## Phase 5: Cleanup Tooling, Agent Documentation & Deployment
**Target:** The system is fully documented, has log cleanup tools, and is verified to deploy cleanly on Linux Mint.

1. **Cleanup Tooling:**
   - **REST endpoint:** `DELETE /logs` with query parameters `project`, `before` (ISO 8601 datetime), and `session_id` for targeted cleanup.
   - **CLI script:** `scripts/cleanup_logs.py` that connects directly to PostgreSQL and purges logs matching given criteria (project, age, session). Usable without the FastAPI server running.

2. **MCP Configuration Guide (`docs/agent_instructions.md`):**
   - Specify the exact MCP server to use (e.g., `@modelcontextprotocol/server-postgres`).
   - Provide the exact configuration JSON to add to the agent's MCP config, pre-filled with the correct port (`5433`) and database name.
   - Include ready-to-use example SQL queries:
     - "Show all ERROR logs from project X in the last session."
     - "Show all logs from session Y ordered by timestamp."
     - "Show the most recent sessions for project X."
     - "Count errors by component for project X."

3. **Implementation Guide (`docs/programming_instructions.md`):**
   - Document how to install and use the Python client library (`LogServerHandler`).
   - Document how to install and use the JavaScript client library (`LogServerTransport`).
   - Cover configuration options, minimum log level filtering, batch settings, and graceful degradation behavior.

4. **Deployment Verification Checklist:**
   - [ ] `docker-compose up -d` starts both services without errors.
   - [ ] PostgreSQL is accessible on port `5433`.
   - [ ] FastAPI is accessible on port `8089`.
   - [ ] `GET /health` returns `200 OK`.
   - [ ] `GET /docs` shows the Swagger API documentation.
   - [ ] Sample Python logger runs and logs appear in DB.
   - [ ] Sample JS logger runs and logs appear in DB.
   - [ ] MCP server connects and can query logs.
   - [ ] `DELETE /logs` cleanup endpoint works.
   - [ ] `scripts/cleanup_logs.py` CLI cleanup works.

5. **Deployment Finalization:** Verify the full `docker-compose.yml` stack works end-to-end on Linux Mint, including Docker resource limits (memory/CPU) for the PostgreSQL container to prevent excessive resource consumption.
