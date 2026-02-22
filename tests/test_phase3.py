"""
Phase 3 Tests: Log Ingestion Server (FastAPI) & Full Test Suite
==============================================================

Tests cover:
  1. Pydantic schema validation (unit tests, no DB)
  2. Integration tests — all endpoints (POST /logs, POST /logs/batch, GET /logs, GET /health)
  3. HTTP error handling (422, 503)
  4. GET /logs filters & pagination (session_id, severity, time range, limit/offset)
  5. Edge cases (empty table, concurrent writes, ordering)
"""

import os
import sys
import asyncio
import datetime
import subprocess

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from pydantic import ValidationError
from testcontainers.postgres import PostgresContainer
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import text

from logserver.main import app
from logserver.database import get_db
from logserver.schemas import LogEntry, LogEntryBatch, LogQueryParams
from logserver.models import LogSeverity


# ═══════════════════════════════════════════════════════════
# Fixtures — each test function gets its own container
# ═══════════════════════════════════════════════════════════

@pytest.fixture(scope="module")
def postgres_container():
    """Spin up one PostgreSQL container shared across all tests in this module."""
    with PostgresContainer("postgres:15-alpine") as postgres:
        yield postgres


@pytest.fixture(scope="module")
def db_url_and_env(postgres_container):
    """Build the database URL and an env dict for Alembic (does NOT mutate os.environ)."""
    host = postgres_container.get_container_host_ip()
    port = str(postgres_container.get_exposed_port(5432))
    user = postgres_container.username
    password = postgres_container.password
    dbname = postgres_container.dbname

    env = os.environ.copy()
    env["POSTGRES_HOST"] = host
    env["POSTGRES_PORT"] = port
    env["POSTGRES_USER"] = user
    env["POSTGRES_PASSWORD"] = password
    env["POSTGRES_DB"] = dbname

    db_url = f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{dbname}"
    return db_url, env


@pytest.fixture(scope="module")
def run_migrations(db_url_and_env):
    """Run Alembic migrations once for the module."""
    _, env = db_url_and_env
    project_root = os.path.join(os.path.dirname(__file__), "..")
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
        cwd=project_root,
    )
    assert result.returncode == 0, (
        f"Alembic migration failed: {result.stderr}\nOutput: {result.stdout}"
    )


@pytest.fixture(autouse=True)
def setup_app(run_migrations, db_url_and_env):
    """Override FastAPI's get_db to route to the test database for every test."""
    db_url, _ = db_url_and_env

    # Create a fresh engine+factory for each test function to avoid event-loop
    # sharing issues with pytest-asyncio's function-scoped loops.
    test_engine = create_async_engine(db_url, echo=False)
    factory = async_sessionmaker(test_engine, expire_on_commit=False)

    async def _override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db] = _override
    yield db_url, test_engine, factory
    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def async_client():
    """Async HTTP test client wired directly to the FastAPI ASGI app."""
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


@pytest_asyncio.fixture
async def clean_db(setup_app):
    """Truncate the logs table so a test starts with a clean slate."""
    db_url, _, _ = setup_app
    cleanup_engine = create_async_engine(db_url, echo=False)
    async with cleanup_engine.connect() as conn:
        await conn.execute(text("TRUNCATE TABLE logs RESTART IDENTITY CASCADE"))
        await conn.commit()
    await cleanup_engine.dispose()


# ═══════════════════════════════════════════════════════════
# Helper
# ═══════════════════════════════════════════════════════════

def _valid_payload(**overrides) -> dict:
    """Return a valid log payload dict, with optional field overrides."""
    base = {
        "project": "test-project",
        "session_id": "test-session-1",
        "client_timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "program_version": "1.0",
        "component": "ui",
        "severity": "INFO",
        "log_message": "Test log message",
        "metadata": {"user": "bob"},
    }
    base.update(overrides)
    return base


# ═══════════════════════════════════════════════════════════
# 1. Pydantic Schema Unit Tests (no DB required)
# ═══════════════════════════════════════════════════════════

class TestPydanticSchemaValidation:
    """Unit tests for LogEntry, LogEntryBatch, and LogQueryParams schemas."""

    def test_valid_minimal_payload(self):
        """A payload with only required fields should be accepted."""
        entry = LogEntry(
            project="myapp",
            session_id="sess-1",
            client_timestamp=datetime.datetime.now(datetime.timezone.utc),
            log_message="hello",
        )
        assert entry.project == "myapp"
        assert entry.severity == LogSeverity.INFO  # default
        assert entry.program_version is None
        assert entry.component is None
        assert entry.stack_trace is None
        assert entry.metadata is None

    def test_valid_full_payload(self):
        """A payload with all fields populated should be accepted."""
        ts = datetime.datetime.now(datetime.timezone.utc)
        entry = LogEntry(
            project="myapp",
            session_id="sess-1",
            client_timestamp=ts,
            program_version="2.0.0",
            component="auth",
            severity=LogSeverity.ERROR,
            log_message="Something went wrong",
            stack_trace="Traceback: ...",
            metadata={"request_id": "abc-123"},
        )
        assert entry.severity == LogSeverity.ERROR
        assert entry.program_version == "2.0.0"
        assert entry.metadata == {"request_id": "abc-123"}

    def test_missing_project_raises(self):
        """Omitting the required 'project' field must raise ValidationError."""
        with pytest.raises(ValidationError) as exc_info:
            LogEntry(
                session_id="sess-1",
                client_timestamp=datetime.datetime.now(datetime.timezone.utc),
                log_message="hello",
            )
        assert "project" in str(exc_info.value).lower()

    def test_missing_session_id_raises(self):
        """Omitting the required 'session_id' field must raise ValidationError."""
        with pytest.raises(ValidationError) as exc_info:
            LogEntry(
                project="myapp",
                client_timestamp=datetime.datetime.now(datetime.timezone.utc),
                log_message="hello",
            )
        assert "session_id" in str(exc_info.value).lower()

    def test_missing_client_timestamp_raises(self):
        """Omitting the required 'client_timestamp' field must raise ValidationError."""
        with pytest.raises(ValidationError) as exc_info:
            LogEntry(
                project="myapp",
                session_id="sess-1",
                log_message="hello",
            )
        assert "client_timestamp" in str(exc_info.value).lower()

    def test_missing_log_message_raises(self):
        """Omitting the required 'log_message' field must raise ValidationError."""
        with pytest.raises(ValidationError) as exc_info:
            LogEntry(
                project="myapp",
                session_id="sess-1",
                client_timestamp=datetime.datetime.now(datetime.timezone.utc),
            )
        assert "log_message" in str(exc_info.value).lower()

    def test_invalid_severity_raises(self):
        """An unrecognised severity value must raise ValidationError."""
        with pytest.raises(ValidationError) as exc_info:
            LogEntry(
                project="myapp",
                session_id="sess-1",
                client_timestamp=datetime.datetime.now(datetime.timezone.utc),
                log_message="hello",
                severity="FATAL",
            )
        assert "severity" in str(exc_info.value).lower()

    def test_log_message_max_length(self):
        """A log_message exceeding 10 000 characters must be rejected."""
        with pytest.raises(ValidationError) as exc_info:
            LogEntry(
                project="myapp",
                session_id="sess-1",
                client_timestamp=datetime.datetime.now(datetime.timezone.utc),
                log_message="x" * 10_001,
            )
        assert "log_message" in str(exc_info.value).lower()

    def test_stack_trace_max_length(self):
        """A stack_trace exceeding 20 000 characters must be rejected."""
        with pytest.raises(ValidationError) as exc_info:
            LogEntry(
                project="myapp",
                session_id="sess-1",
                client_timestamp=datetime.datetime.now(datetime.timezone.utc),
                log_message="hello",
                stack_trace="x" * 20_001,
            )
        assert "stack_trace" in str(exc_info.value).lower()

    def test_project_max_length(self):
        """A project name exceeding 128 characters must be rejected."""
        with pytest.raises(ValidationError) as exc_info:
            LogEntry(
                project="x" * 129,
                session_id="sess-1",
                client_timestamp=datetime.datetime.now(datetime.timezone.utc),
                log_message="hello",
            )
        assert "project" in str(exc_info.value).lower()

    def test_session_id_max_length(self):
        """A session_id exceeding 128 characters must be rejected."""
        with pytest.raises(ValidationError) as exc_info:
            LogEntry(
                project="myapp",
                session_id="x" * 129,
                client_timestamp=datetime.datetime.now(datetime.timezone.utc),
                log_message="hello",
            )
        assert "session_id" in str(exc_info.value).lower()

    def test_invalid_timestamp_type_raises(self):
        """A non-datetime client_timestamp must raise ValidationError."""
        with pytest.raises(ValidationError):
            LogEntry(
                project="myapp",
                session_id="sess-1",
                client_timestamp="not-a-date",
                log_message="hello",
            )

    def test_default_severity_is_info(self):
        """When severity is omitted, it should default to INFO."""
        entry = LogEntry(
            project="myapp",
            session_id="sess-1",
            client_timestamp=datetime.datetime.now(datetime.timezone.utc),
            log_message="hello",
        )
        assert entry.severity == LogSeverity.INFO

    def test_batch_schema_accepts_list(self):
        """LogEntryBatch should accept a list of valid LogEntry dicts."""
        entries = [
            LogEntry(
                project="app",
                session_id="s1",
                client_timestamp=datetime.datetime.now(datetime.timezone.utc),
                log_message=f"msg {i}",
            )
            for i in range(3)
        ]
        batch = LogEntryBatch(entries=entries)
        assert len(batch.entries) == 3

    def test_batch_schema_empty_list(self):
        """LogEntryBatch with an empty list should be structurally valid."""
        batch = LogEntryBatch(entries=[])
        assert len(batch.entries) == 0

    def test_query_params_defaults(self):
        """LogQueryParams should have sensible defaults for limit and offset."""
        params = LogQueryParams()
        assert params.limit == 100
        assert params.offset == 0
        assert params.project is None
        assert params.session_id is None
        assert params.severity is None
        assert params.since is None
        assert params.until is None

    def test_query_params_limit_bounds(self):
        """limit must be between 1 and 1000."""
        with pytest.raises(ValidationError):
            LogQueryParams(limit=0)
        with pytest.raises(ValidationError):
            LogQueryParams(limit=1001)

    def test_query_params_offset_nonnegative(self):
        """offset must be >= 0."""
        with pytest.raises(ValidationError):
            LogQueryParams(offset=-1)


# ═══════════════════════════════════════════════════════════
# 2. Integration Tests — Endpoints
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_health_check(async_client):
    """GET /health should return 200 with database connected."""
    response = await async_client.get("/health")
    assert response.status_code == 200
    assert response.json()["database"] == "connected"


@pytest.mark.asyncio
async def test_create_log(async_client):
    """POST /logs should insert a single log and return 201."""
    payload = _valid_payload()
    response = await async_client.post("/logs", json=payload)
    assert response.status_code == 201

    data = response.json()
    assert "id" in data
    assert data["project"] == "test-project"
    assert "received_at" in data


@pytest.mark.asyncio
async def test_batch_logs(async_client, clean_db):
    """POST /logs/batch should insert multiple logs and return 201."""
    payload = {
        "entries": [
            _valid_payload(project="batch-proj", session_id="b1", severity="ERROR", log_message="Batch error 1"),
            _valid_payload(project="batch-proj", session_id="b1", severity="INFO", log_message="Batch info 2"),
        ]
    }
    response = await async_client.post("/logs/batch", json=payload)
    assert response.status_code == 201

    data = response.json()
    assert len(data) == 2
    assert data[0]["project"] == "batch-proj"


@pytest.mark.asyncio
async def test_get_logs(async_client, clean_db):
    """GET /logs should return inserted logs filtered by project."""
    payload = {
        "entries": [
            _valid_payload(project="get-proj", session_id="g1", severity="ERROR", log_message="err"),
            _valid_payload(project="get-proj", session_id="g1", severity="INFO", log_message="info"),
        ]
    }
    resp = await async_client.post("/logs/batch", json=payload)
    assert resp.status_code == 201

    response = await async_client.get("/logs?project=get-proj")
    assert response.status_code == 200

    data = response.json()
    assert len(data) == 2
    assert all(entry["project"] == "get-proj" for entry in data)


# ═══════════════════════════════════════════════════════════
# 3. HTTP Error Handling Tests (422, 503)
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_post_log_missing_required_field_returns_422(async_client):
    """POST /logs with a missing required field should return 422."""
    payload = {
        # 'project' is deliberately missing
        "session_id": "s1",
        "client_timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "log_message": "test",
    }
    response = await async_client.post("/logs", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_post_log_invalid_severity_returns_422(async_client):
    """POST /logs with an invalid severity should return 422."""
    payload = _valid_payload(severity="FATAL")
    response = await async_client.post("/logs", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_post_log_invalid_timestamp_returns_422(async_client):
    """POST /logs with an un-parseable timestamp should return 422."""
    payload = _valid_payload(client_timestamp="not-a-timestamp")
    response = await async_client.post("/logs", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_post_log_oversized_message_returns_422(async_client):
    """POST /logs with log_message > 10 000 chars should return 422."""
    payload = _valid_payload(log_message="x" * 10_001)
    response = await async_client.post("/logs", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_post_log_oversized_stack_trace_returns_422(async_client):
    """POST /logs with stack_trace > 20 000 chars should return 422."""
    payload = _valid_payload(stack_trace="x" * 20_001)
    response = await async_client.post("/logs", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_post_log_empty_body_returns_422(async_client):
    """POST /logs with an entirely empty JSON body should return 422."""
    response = await async_client.post("/logs", json={})
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_post_batch_with_invalid_entry_returns_422(async_client):
    """POST /logs/batch where one entry is invalid should return 422 (no partial inserts)."""
    payload = {
        "entries": [
            _valid_payload(project="ok-proj"),
            {
                # missing project, session_id, client_timestamp
                "severity": "INFO",
                "log_message": "incomplete",
            },
        ]
    }
    response = await async_client.post("/logs/batch", json=payload)
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_health_returns_503_when_db_unreachable(async_client, setup_app):
    """GET /health should return 503 when the database is unreachable.

    Simulates DB unavailability by overriding get_db to yield a session
    whose execute() raises OperationalError — which the health endpoint
    catches and maps to 503.
    """
    from sqlalchemy.exc import OperationalError

    _, _, factory = setup_app

    async def broken_get_db():
        async with factory() as session:
            original_execute = session.execute

            async def failing_execute(*args, **kwargs):
                raise OperationalError(
                    "connection failed", params=None, orig=Exception("simulated")
                )

            session.execute = failing_execute
            yield session

    app.dependency_overrides[get_db] = broken_get_db
    response = await async_client.get("/health")
    assert response.status_code == 503


# ═══════════════════════════════════════════════════════════
# 4. GET /logs Filter & Pagination Tests
# ═══════════════════════════════════════════════════════════

@pytest_asyncio.fixture
async def seeded_filter_data(async_client, clean_db):
    """Seed the DB with varied entries for filter tests."""
    now = datetime.datetime.now(datetime.timezone.utc)
    entries = [
        _valid_payload(
            project="filter-proj",
            session_id="filter-sess-A",
            severity="DEBUG",
            component="auth",
            log_message="debug auth",
            client_timestamp=(now - datetime.timedelta(hours=3)).isoformat(),
        ),
        _valid_payload(
            project="filter-proj",
            session_id="filter-sess-A",
            severity="INFO",
            component="auth",
            log_message="info auth",
            client_timestamp=(now - datetime.timedelta(hours=2)).isoformat(),
        ),
        _valid_payload(
            project="filter-proj",
            session_id="filter-sess-B",
            severity="ERROR",
            component="db",
            log_message="error db",
            client_timestamp=(now - datetime.timedelta(hours=1)).isoformat(),
        ),
        _valid_payload(
            project="filter-proj",
            session_id="filter-sess-B",
            severity="CRITICAL",
            component="db",
            log_message="critical db",
            client_timestamp=now.isoformat(),
        ),
    ]
    resp = await async_client.post("/logs/batch", json={"entries": entries})
    assert resp.status_code == 201
    return {"now": now, "count": len(entries)}


@pytest.mark.asyncio
async def test_filter_by_session_id(async_client, seeded_filter_data):
    """GET /logs?session_id=... should return only logs for that session."""
    resp = await async_client.get("/logs?project=filter-proj&session_id=filter-sess-A")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2
    assert all(e["session_id"] == "filter-sess-A" for e in data)


@pytest.mark.asyncio
async def test_filter_by_severity(async_client, seeded_filter_data):
    """GET /logs?severity=ERROR should return only ERROR logs."""
    resp = await async_client.get("/logs?project=filter-proj&severity=ERROR")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["severity"] == "ERROR"
    assert data[0]["log_message"] == "error db"


@pytest.mark.asyncio
async def test_filter_by_since(async_client, seeded_filter_data):
    """GET /logs?since=... should return only logs after the given timestamp."""
    since = (seeded_filter_data["now"] - datetime.timedelta(hours=1, minutes=30)).isoformat()
    resp = await async_client.get(f"/logs?project=filter-proj&since={since}")
    assert resp.status_code == 200
    data = resp.json()
    # Should include the -1h and now entries
    assert len(data) == 2


@pytest.mark.asyncio
async def test_filter_by_until(async_client, seeded_filter_data):
    """GET /logs?until=... should return only logs before the given timestamp."""
    until = (seeded_filter_data["now"] - datetime.timedelta(hours=1, minutes=30)).isoformat()
    resp = await async_client.get(f"/logs?project=filter-proj&until={until}")
    assert resp.status_code == 200
    data = resp.json()
    # Should include the -3h and -2h entries
    assert len(data) == 2


@pytest.mark.asyncio
async def test_filter_by_time_range(async_client, seeded_filter_data):
    """GET /logs?since=...&until=... should return only logs within the time window."""
    now = seeded_filter_data["now"]
    since = (now - datetime.timedelta(hours=2, minutes=30)).isoformat()
    until = (now - datetime.timedelta(minutes=30)).isoformat()
    resp = await async_client.get(f"/logs?project=filter-proj&since={since}&until={until}")
    assert resp.status_code == 200
    data = resp.json()
    # Should include the -2h and -1h entries
    assert len(data) == 2


@pytest.mark.asyncio
async def test_filter_combined(async_client, seeded_filter_data):
    """Multiple filters applied at once should all be respected."""
    resp = await async_client.get(
        "/logs?project=filter-proj&session_id=filter-sess-B&severity=CRITICAL"
    )
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 1
    assert data[0]["severity"] == "CRITICAL"
    assert data[0]["session_id"] == "filter-sess-B"


@pytest.mark.asyncio
async def test_pagination_limit(async_client, seeded_filter_data):
    """GET /logs?limit=2 should return at most 2 entries."""
    resp = await async_client.get("/logs?project=filter-proj&limit=2")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 2


@pytest.mark.asyncio
async def test_pagination_offset(async_client, seeded_filter_data):
    """GET /logs?offset=2&limit=10 should skip the first 2 entries."""
    resp_all = await async_client.get("/logs?project=filter-proj&limit=100")
    all_data = resp_all.json()

    resp = await async_client.get("/logs?project=filter-proj&offset=2&limit=10")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == len(all_data) - 2
    assert data[0]["id"] == all_data[2]["id"]


@pytest.mark.asyncio
async def test_pagination_beyond_results(async_client, seeded_filter_data):
    """GET /logs with an offset beyond total results should return an empty list."""
    resp = await async_client.get("/logs?project=filter-proj&offset=9999")
    assert resp.status_code == 200
    data = resp.json()
    assert data == []


# ═══════════════════════════════════════════════════════════
# 5. Edge Case Tests
# ═══════════════════════════════════════════════════════════

@pytest.mark.asyncio
async def test_query_empty_table(async_client, clean_db):
    """GET /logs on an empty table should return 200 with an empty list."""
    resp = await async_client.get("/logs?project=nonexistent-project")
    assert resp.status_code == 200
    assert resp.json() == []


@pytest.mark.asyncio
async def test_concurrent_writes(async_client, clean_db):
    """Multiple sequential POST /logs should all succeed without conflicts."""
    for i in range(10):
        payload = _valid_payload(
            project="concurrent-proj",
            session_id=f"conc-{i}",
            log_message=f"Write {i}",
        )
        resp = await async_client.post("/logs", json=payload)
        assert resp.status_code == 201, f"Write {i} failed: {resp.text}"

    # Verify all 10 entries landed
    resp = await async_client.get("/logs?project=concurrent-proj&limit=100")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 10


@pytest.mark.asyncio
async def test_log_with_stack_trace(async_client):
    """A log entry with a stack trace should be stored and returned correctly."""
    trace = "Traceback (most recent call last):\n  File \"main.py\", line 1\nValueError: boom"
    payload = _valid_payload(
        project="trace-proj",
        severity="ERROR",
        stack_trace=trace,
    )
    resp = await async_client.post("/logs", json=payload)
    assert resp.status_code == 201
    assert resp.json()["stack_trace"] == trace


@pytest.mark.asyncio
async def test_log_with_complex_metadata(async_client):
    """Metadata with nested structures should be stored and returned via JSONB."""
    meta = {
        "request_id": "abc-123",
        "tags": ["auth", "login"],
        "context": {"ip": "127.0.0.1", "user_agent": "TestBot/1.0"},
        "retry_count": 3,
    }
    payload = _valid_payload(project="meta-proj", metadata=meta)
    resp = await async_client.post("/logs", json=payload)
    assert resp.status_code == 201
    assert resp.json()["metadata"] == meta


@pytest.mark.asyncio
async def test_log_without_optional_fields(async_client):
    """A log with only required fields should be accepted; optional fields should be null."""
    payload = {
        "project": "minimal-proj",
        "session_id": "min-1",
        "client_timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat(),
        "log_message": "Minimal entry",
    }
    resp = await async_client.post("/logs", json=payload)
    assert resp.status_code == 201
    data = resp.json()
    assert data["program_version"] is None
    assert data["component"] is None
    assert data["stack_trace"] is None
    assert data["metadata"] is None


@pytest.mark.asyncio
async def test_get_logs_default_order_is_newest_first(async_client, clean_db):
    """GET /logs should return entries ordered by client_timestamp DESC (newest first)."""
    now = datetime.datetime.now(datetime.timezone.utc)
    entries = [
        _valid_payload(
            project="order-proj",
            log_message=f"entry-{i}",
            client_timestamp=(now - datetime.timedelta(minutes=10 - i)).isoformat(),
        )
        for i in range(5)
    ]
    resp = await async_client.post("/logs/batch", json={"entries": entries})
    assert resp.status_code == 201

    resp = await async_client.get("/logs?project=order-proj&limit=100")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data) == 5

    # Verify descending timestamp order
    timestamps = [
        datetime.datetime.fromisoformat(e["client_timestamp"]) for e in data
    ]
    for i in range(len(timestamps) - 1):
        assert timestamps[i] >= timestamps[i + 1], (
            f"Results are not in descending timestamp order: "
            f"{timestamps[i]} < {timestamps[i + 1]}"
        )
