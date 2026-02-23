"""
Phase 5 Tests: Cleanup Tooling, Documentation & Deployment
==========================================================

Tests cover:
  1. DELETE /logs endpoint — validation, filtering, deletion logic
  2. CLI cleanup script — existence, syntax, argument parsing
  3. Documentation files — existence and correctness
  4. Docker configuration — resource limits, deploy config
  5. Deployment verification basics
"""

import os
import sys
import asyncio
import datetime
import subprocess

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from testcontainers.postgres import PostgresContainer
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import text

from logserver.main import app
from logserver.database import get_db
from logserver.models import LogSeverity


# ═══════════════════════════════════════════════════════════
# Fixtures
# ═══════════════════════════════════════════════════════════

PROJECT_ROOT = os.path.join(os.path.dirname(__file__), "..")


@pytest.fixture(scope="module")
def postgres_container():
    """Spin up one PostgreSQL container shared across all tests in this module."""
    with PostgresContainer("postgres:15-alpine") as postgres:
        yield postgres


@pytest.fixture(scope="module")
def db_url_and_env(postgres_container):
    """Build the database URL and an env dict for Alembic."""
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
    result = subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        env=env,
        capture_output=True,
        text=True,
        cwd=PROJECT_ROOT,
    )
    assert result.returncode == 0, (
        f"Alembic migration failed: {result.stderr}\nOutput: {result.stdout}"
    )


@pytest.fixture(autouse=True)
def setup_app(run_migrations, db_url_and_env):
    """Override FastAPI's get_db to route to the test database."""
    db_url, _ = db_url_and_env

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
# 1. DELETE /logs Endpoint Tests
# ═══════════════════════════════════════════════════════════

class TestDeleteLogsEndpoint:
    """Tests for the DELETE /logs cleanup endpoint."""

    @pytest.mark.asyncio
    async def test_delete_without_filters_returns_400(self, async_client):
        """DELETE /logs without any filter parameters should return 400."""
        resp = await async_client.delete("/logs")
        assert resp.status_code == 400
        assert "at least one filter" in resp.json()["detail"].lower()

    @pytest.mark.asyncio
    async def test_delete_by_project(self, async_client, clean_db):
        """DELETE /logs?project=... should delete only logs for that project."""
        # Seed two projects
        entries = [
            _valid_payload(project="proj-del-A", log_message=f"A-{i}")
            for i in range(3)
        ] + [
            _valid_payload(project="proj-del-B", log_message=f"B-{i}")
            for i in range(2)
        ]
        resp = await async_client.post("/logs/batch", json={"entries": entries})
        assert resp.status_code == 201

        # Delete project A
        resp = await async_client.delete("/logs?project=proj-del-A")
        assert resp.status_code == 200
        assert resp.json()["deleted"] == 3

        # Verify project B is untouched
        resp = await async_client.get("/logs?project=proj-del-B")
        assert len(resp.json()) == 2

        # Verify project A is gone
        resp = await async_client.get("/logs?project=proj-del-A")
        assert len(resp.json()) == 0

    @pytest.mark.asyncio
    async def test_delete_by_session_id(self, async_client, clean_db):
        """DELETE /logs?session_id=... should delete only logs for that session."""
        entries = [
            _valid_payload(project="proj-s", session_id="sess-keep", log_message="keep"),
            _valid_payload(project="proj-s", session_id="sess-del", log_message="delete me"),
        ]
        resp = await async_client.post("/logs/batch", json={"entries": entries})
        assert resp.status_code == 201

        resp = await async_client.delete("/logs?session_id=sess-del")
        assert resp.status_code == 200
        assert resp.json()["deleted"] == 1

        # Verify only sess-keep remains
        resp = await async_client.get("/logs?project=proj-s")
        data = resp.json()
        assert len(data) == 1
        assert data[0]["session_id"] == "sess-keep"

    @pytest.mark.asyncio
    async def test_delete_by_before(self, async_client, clean_db):
        """DELETE /logs?before=... should delete only logs before the given datetime."""
        now = datetime.datetime.now(datetime.timezone.utc)
        entries = [
            _valid_payload(
                project="proj-time",
                log_message="old",
                client_timestamp=(now - datetime.timedelta(hours=2)).isoformat(),
            ),
            _valid_payload(
                project="proj-time",
                log_message="recent",
                client_timestamp=now.isoformat(),
            ),
        ]
        resp = await async_client.post("/logs/batch", json={"entries": entries})
        assert resp.status_code == 201

        # Delete logs before 1 hour ago
        before_ts = (now - datetime.timedelta(hours=1)).isoformat()
        resp = await async_client.delete(f"/logs?before={before_ts}")
        assert resp.status_code == 200
        assert resp.json()["deleted"] == 1

        # Verify only the recent log remains
        resp = await async_client.get("/logs?project=proj-time")
        data = resp.json()
        assert len(data) == 1
        assert data[0]["log_message"] == "recent"

    @pytest.mark.asyncio
    async def test_delete_combined_filters(self, async_client, clean_db):
        """DELETE /logs with multiple filters should AND them together."""
        now = datetime.datetime.now(datetime.timezone.utc)
        entries = [
            _valid_payload(
                project="proj-combo",
                session_id="s1",
                log_message="old-s1",
                client_timestamp=(now - datetime.timedelta(hours=3)).isoformat(),
            ),
            _valid_payload(
                project="proj-combo",
                session_id="s1",
                log_message="new-s1",
                client_timestamp=now.isoformat(),
            ),
            _valid_payload(
                project="proj-combo",
                session_id="s2",
                log_message="old-s2",
                client_timestamp=(now - datetime.timedelta(hours=3)).isoformat(),
            ),
        ]
        resp = await async_client.post("/logs/batch", json={"entries": entries})
        assert resp.status_code == 201

        # Delete only old logs from session s1
        before_ts = (now - datetime.timedelta(hours=1)).isoformat()
        resp = await async_client.delete(f"/logs?project=proj-combo&session_id=s1&before={before_ts}")
        assert resp.status_code == 200
        assert resp.json()["deleted"] == 1

        # Verify: new-s1 and old-s2 remain
        resp = await async_client.get("/logs?project=proj-combo&limit=100")
        data = resp.json()
        assert len(data) == 2
        messages = {d["log_message"] for d in data}
        assert messages == {"new-s1", "old-s2"}

    @pytest.mark.asyncio
    async def test_delete_nonexistent_returns_zero(self, async_client, clean_db):
        """DELETE /logs for a non-existent project should return 0 deleted."""
        resp = await async_client.delete("/logs?project=nonexistent-project-xyz")
        assert resp.status_code == 200
        assert resp.json()["deleted"] == 0

    @pytest.mark.asyncio
    async def test_delete_invalid_before_datetime(self, async_client):
        """DELETE /logs?before=invalid should return 422."""
        resp = await async_client.delete("/logs?before=not-a-datetime")
        assert resp.status_code == 422


# ═══════════════════════════════════════════════════════════
# 2. CLI Cleanup Script Tests
# ═══════════════════════════════════════════════════════════

class TestCleanupScript:
    """Tests for the scripts/cleanup_logs.py CLI tool."""

    def test_cleanup_script_exists(self):
        """The cleanup script file should exist."""
        script_path = os.path.join(PROJECT_ROOT, "scripts", "cleanup_logs.py")
        assert os.path.isfile(script_path), f"Missing: {script_path}"

    def test_cleanup_script_syntax(self):
        """The cleanup script should have valid Python syntax."""
        script_path = os.path.join(PROJECT_ROOT, "scripts", "cleanup_logs.py")
        result = subprocess.run(
            [sys.executable, "-m", "py_compile", script_path],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"Syntax error in cleanup_logs.py: {result.stderr}"

    def test_cleanup_script_help(self):
        """The cleanup script should have a --help option."""
        script_path = os.path.join(PROJECT_ROOT, "scripts", "cleanup_logs.py")
        result = subprocess.run(
            [sys.executable, script_path, "--help"],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"Help failed: {result.stderr}"
        assert "--project" in result.stdout
        assert "--session" in result.stdout
        assert "--older-than" in result.stdout
        assert "--before" in result.stdout
        assert "--dry-run" in result.stdout
        assert "--yes" in result.stdout

    def test_cleanup_script_no_filters_fails(self):
        """Running cleanup_logs.py without any filter should fail."""
        script_path = os.path.join(PROJECT_ROOT, "scripts", "cleanup_logs.py")
        result = subprocess.run(
            [sys.executable, script_path],
            capture_output=True,
            text=True,
        )
        assert result.returncode != 0, "Should fail without filters"


# ═══════════════════════════════════════════════════════════
# 3. Documentation Tests
# ═══════════════════════════════════════════════════════════

class TestDocumentation:
    """Tests for the existence and content of documentation files."""

    def test_agent_instructions_exists(self):
        """docs/agent_instructions.md should exist."""
        path = os.path.join(PROJECT_ROOT, "docs", "agent_instructions.md")
        assert os.path.isfile(path), f"Missing: {path}"

    def test_agent_instructions_content(self):
        """agent_instructions.md should contain essential MCP configuration details."""
        path = os.path.join(PROJECT_ROOT, "docs", "agent_instructions.md")
        with open(path) as f:
            content = f.read()

        # Must mention the MCP server package
        assert "server-postgres" in content, "Should reference the PostgreSQL MCP server"

        # Must contain example SQL queries
        assert "SELECT" in content, "Should contain example SQL queries"

        # Must reference logserver database
        assert "logserver" in content, "Should reference the logserver database"

    def test_python_client_instructions_exists(self):
        """docs/python_client.md should exist."""
        path = os.path.join(PROJECT_ROOT, "docs", "python_client.md")
        assert os.path.isfile(path), f"Missing: {path}"

    def test_python_client_instructions_content(self):
        """python_client.md should cover the Python LogServerHandler details."""
        path = os.path.join(PROJECT_ROOT, "docs", "python_client.md")
        with open(path) as f:
            content = f.read()

        assert "LogServerHandler" in content, "Should document the Python LogServerHandler"
        assert "batch_size" in content, "Should document batch_size setting"
        assert "flush_interval" in content, "Should document flush_interval setting"
        assert "min_level" in content, "Should document min_level filtering"
        assert "graceful" in content.lower() or "degradation" in content.lower(), "Should describe graceful degradation"

    def test_javascript_client_instructions_exists(self):
        """docs/javascript_client.md should exist."""
        path = os.path.join(PROJECT_ROOT, "docs", "javascript_client.md")
        assert os.path.isfile(path), f"Missing: {path}"

    def test_javascript_client_instructions_content(self):
        """javascript_client.md should cover the JS createLogger details."""
        path = os.path.join(PROJECT_ROOT, "docs", "javascript_client.md")
        with open(path) as f:
            content = f.read()

        assert "createLogger" in content, "Should document the JavaScript createLogger"
        assert "batchSize" in content, "Should document JS batchSize setting"
        assert "flushInterval" in content, "Should document JS flushInterval setting"
        assert "graceful" in content.lower() or "degradation" in content.lower(), "Should describe graceful degradation"


# ═══════════════════════════════════════════════════════════
# 4. Docker Configuration Tests
# ═══════════════════════════════════════════════════════════

class TestDockerConfiguration:
    """Tests for docker-compose.yml resource limits and deployment config."""

    def _read_compose(self) -> str:
        path = os.path.join(PROJECT_ROOT, "docker-compose.yml")
        with open(path) as f:
            return f.read()

    def test_compose_has_resource_limits(self):
        """docker-compose.yml should define memory and CPU limits."""
        content = self._read_compose()
        assert "deploy:" in content, "Should have deploy section"
        assert "resources:" in content, "Should have resources section"
        assert "limits:" in content, "Should have limits section"
        assert "memory:" in content, "Should have memory limits"
        assert "cpus:" in content, "Should have CPU limits"

    def test_compose_postgres_memory_limit(self):
        """PostgreSQL should have a memory limit defined."""
        content = self._read_compose()
        # The memory limit for postgres should be present
        assert "512M" in content or "512m" in content, (
            "PostgreSQL should have a 512M memory limit"
        )

    def test_compose_api_memory_limit(self):
        """API service should have a memory limit defined."""
        content = self._read_compose()
        assert "256M" in content or "256m" in content, (
            "API service should have a 256M memory limit"
        )

    def test_compose_no_deprecated_version(self):
        """docker-compose.yml should not use the deprecated 'version' key."""
        content = self._read_compose()
        lines = content.strip().split("\n")
        # Check that the first non-empty, non-comment line isn't 'version:'
        for line in lines:
            stripped = line.strip()
            if stripped and not stripped.startswith("#"):
                assert not stripped.startswith("version:"), (
                    "docker-compose.yml should not use the deprecated 'version' key"
                )
                break

    def test_compose_valid_yaml(self):
        """docker-compose.yml should be valid YAML."""
        import yaml
        path = os.path.join(PROJECT_ROOT, "docker-compose.yml")
        with open(path) as f:
            parsed = yaml.safe_load(f)
        assert "services" in parsed, "Should have 'services' key"
        assert "postgres" in parsed["services"], "Should have 'postgres' service"
        assert "api" in parsed["services"], "Should have 'api' service"

    def test_compose_healthcheck(self):
        """PostgreSQL service should have a healthcheck defined."""
        content = self._read_compose()
        assert "healthcheck:" in content, "PostgreSQL should have a healthcheck"
        assert "pg_isready" in content, "Healthcheck should use pg_isready"


# ═══════════════════════════════════════════════════════════
# 5. Deployment Readiness Tests
# ═══════════════════════════════════════════════════════════

class TestDeploymentReadiness:
    """Structural checks that the project is ready for deployment."""

    def test_dockerfile_exists(self):
        """Dockerfile should exist."""
        assert os.path.isfile(os.path.join(PROJECT_ROOT, "Dockerfile"))

    def test_env_file_exists(self):
        """The .env file should exist with required keys."""
        env_path = os.path.join(PROJECT_ROOT, ".env")
        assert os.path.isfile(env_path)
        with open(env_path) as f:
            content = f.read()
        required_keys = [
            "POSTGRES_HOST", "POSTGRES_PORT", "POSTGRES_DB",
            "POSTGRES_USER", "POSTGRES_PASSWORD", "FASTAPI_PORT",
        ]
        for key in required_keys:
            assert key in content, f"Missing {key} in .env"

    def test_alembic_ini_exists(self):
        """alembic.ini should exist."""
        assert os.path.isfile(os.path.join(PROJECT_ROOT, "alembic.ini"))

    def test_startup_script_exists(self):
        """scripts/startup.sh should exist."""
        assert os.path.isfile(os.path.join(PROJECT_ROOT, "scripts", "startup.sh"))

    def test_swagger_endpoint_wired(self):
        """The FastAPI app should have /docs endpoint available."""
        from logserver.main import app as fastapi_app
        routes = [r.path for r in fastapi_app.routes]
        assert "/docs" in routes or "/docs/" in routes, (
            "The /docs (Swagger UI) route should be available"
        )

    @pytest.mark.asyncio
    async def test_delete_endpoint_registered(self, async_client):
        """The DELETE /logs endpoint should be registered and respond."""
        # Without params it should return 400 (not 404 or 405)
        resp = await async_client.delete("/logs")
        assert resp.status_code == 400, (
            f"Expected 400 (missing filters), got {resp.status_code}"
        )

    def test_all_documentation_files_present(self):
        """All required documentation files should exist."""
        expected = [
            "docs/agent_instructions.md",
            "docs/python_client.md",
            "docs/javascript_client.md",
            "docs/development_plan.md",
        ]
        for rel_path in expected:
            full_path = os.path.join(PROJECT_ROOT, rel_path)
            assert os.path.isfile(full_path), f"Missing: {rel_path}"
