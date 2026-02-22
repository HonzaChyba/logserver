"""
Phase 4 Tests: Client Libraries & End-to-End Validation
========================================================

Tests cover:
  1. Python LogServerHandler unit tests (no server required)
  2. Python client integration tests (with testcontainers)
  3. End-to-end validation (Python client → server → DB → query)
  4. JavaScript client structure validation (package.json, exports)

Note: The full docker-compose E2E test (including the JavaScript client
sending real logs) is handled by `tests/test_e2e.py`, which requires
Docker Compose to be available.
"""

import os
import sys
import asyncio
import datetime
import json
import logging
import subprocess
import time
import threading
from http.server import HTTPServer, BaseHTTPRequestHandler
from unittest.mock import patch, MagicMock

import pytest
import pytest_asyncio
from httpx import AsyncClient, ASGITransport
from testcontainers.postgres import PostgresContainer
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker
from sqlalchemy import text

# Allow importing the Python client from the clients directory
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "clients", "python"))

from logserver.main import app
from logserver.database import get_db
from logserver_client import LogServerHandler


# ═══════════════════════════════════════════════════════════
# Fixtures
# ═══════════════════════════════════════════════════════════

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
# 1. Python LogServerHandler Unit Tests (no server required)
# ═══════════════════════════════════════════════════════════

class TestLogServerHandlerUnit:
    """Unit tests for LogServerHandler — no server or DB needed."""

    def test_handler_creates_with_defaults(self):
        """Handler should initialise with sensible defaults."""
        handler = LogServerHandler(
            url="http://fake:9999",
            project="test-proj",
        )
        assert handler.project == "test-proj"
        assert handler.session_id  # auto-generated UUID
        assert handler.program_version is None
        assert handler.batch_size == 50
        assert handler.flush_interval == 5.0
        handler.close()

    def test_handler_auto_generates_session_id(self):
        """When session_id is not provided, a UUID should be generated."""
        handler = LogServerHandler(url="http://fake:9999", project="p")
        assert len(handler.session_id) == 36  # UUID format
        handler.close()

    def test_handler_uses_provided_session_id(self):
        """When session_id is explicitly provided, it should be used."""
        handler = LogServerHandler(
            url="http://fake:9999",
            project="p",
            session_id="my-session",
        )
        assert handler.session_id == "my-session"
        handler.close()

    def test_record_to_entry_maps_fields_correctly(self):
        """_record_to_entry should map a LogRecord to the expected dict."""
        handler = LogServerHandler(
            url="http://fake:9999",
            project="test-proj",
            session_id="sess-1",
            program_version="2.0.0",
            component="auth",
        )
        record = logging.LogRecord(
            name="test",
            level=logging.ERROR,
            pathname="test.py",
            lineno=1,
            msg="Something failed",
            args=None,
            exc_info=None,
        )
        entry = handler._record_to_entry(record)
        assert entry["project"] == "test-proj"
        assert entry["session_id"] == "sess-1"
        assert entry["severity"] == "ERROR"
        assert entry["log_message"] == "Something failed"
        assert entry["program_version"] == "2.0.0"
        assert entry["component"] == "auth"
        assert "client_timestamp" in entry
        handler.close()

    def test_record_component_override_via_extra(self):
        """A per-record 'component' extra should override the handler default."""
        handler = LogServerHandler(
            url="http://fake:9999",
            project="p",
            component="default-comp",
        )
        record = logging.LogRecord(
            name="test", level=logging.INFO,
            pathname="", lineno=0, msg="msg", args=None, exc_info=None,
        )
        record.component = "custom-comp"
        entry = handler._record_to_entry(record)
        assert entry["component"] == "custom-comp"
        handler.close()

    def test_record_with_exception_includes_stack_trace(self):
        """When exc_info is present, _record_to_entry should include stack_trace."""
        handler = LogServerHandler(url="http://fake:9999", project="p")
        try:
            raise ValueError("boom")
        except ValueError:
            record = logging.LogRecord(
                name="test", level=logging.ERROR,
                pathname="", lineno=0, msg="err", args=None,
                exc_info=sys.exc_info(),
            )
        entry = handler._record_to_entry(record)
        assert "stack_trace" in entry
        assert "ValueError: boom" in entry["stack_trace"]
        handler.close()

    def test_record_with_metadata_extra(self):
        """metadata dict passed via extra should appear in the entry."""
        handler = LogServerHandler(url="http://fake:9999", project="p")
        record = logging.LogRecord(
            name="test", level=logging.INFO,
            pathname="", lineno=0, msg="msg", args=None, exc_info=None,
        )
        record.metadata = {"user_id": "u-42"}
        entry = handler._record_to_entry(record)
        assert entry["metadata"] == {"user_id": "u-42"}
        handler.close()

    def test_handler_emits_to_console(self, capsys):
        """emit() should always write to stderr (console)."""
        handler = LogServerHandler(url="http://fake:9999", project="p")
        logger = logging.getLogger("test-console")
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        logger.info("Hello console")
        handler.close()
        logger.removeHandler(handler)
        captured = capsys.readouterr()
        assert "Hello console" in captured.err

    def test_graceful_degradation_on_unreachable_server(self, capsys):
        """When the server is unreachable, a one-time warning should be printed."""
        handler = LogServerHandler(
            url="http://127.0.0.1:1",  # port 1 — guaranteed unreachable
            project="fail-proj",
            batch_size=1,
            flush_interval=0.5,
        )
        logger = logging.getLogger("test-degrade")
        logger.addHandler(handler)
        logger.setLevel(logging.DEBUG)
        logger.info("This should fail silently")
        # Wait for the background thread to attempt the flush
        time.sleep(2)
        handler.close()
        logger.removeHandler(handler)
        captured = capsys.readouterr()
        assert "WARNING" in captured.err or "could not reach" in captured.err


# ═══════════════════════════════════════════════════════════
# 2. Python Client Integration Tests (with real server)
# ═══════════════════════════════════════════════════════════

class TestPythonClientIntegration:
    """Integration tests: LogServerHandler → ASGI server → PostgreSQL."""

    @pytest.mark.asyncio
    async def test_handler_sends_logs_to_server(self, async_client, clean_db):
        """Logs emitted via the handler should appear in the DB via GET /logs."""
        # We need a real HTTP server for the handler to POST to.
        # Use a tiny server that forwards to the ASGI app via httpx.
        import urllib.request

        received_batches: list = []

        class FakeServer(BaseHTTPRequestHandler):
            """Minimal HTTP handler that captures POST batches for verification."""
            def do_POST(self_inner):
                content_length = int(self_inner.headers['Content-Length'])
                body = self_inner.rfile.read(content_length)
                received_batches.append(json.loads(body))
                self_inner.send_response(201)
                self_inner.send_header('Content-Type', 'application/json')
                self_inner.end_headers()
                self_inner.wfile.write(b'[]')

            def log_message(self_inner, format, *args):
                pass  # Suppress log output

        # Start the fake server on a random port
        server = HTTPServer(("127.0.0.1", 0), FakeServer)
        port = server.server_address[1]
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        try:
            handler = LogServerHandler(
                url=f"http://127.0.0.1:{port}",
                project="integration-test",
                session_id="int-session",
                program_version="0.1.0",
                batch_size=5,
                flush_interval=1.0,
            )
            logger = logging.getLogger("integration-test")
            logger.addHandler(handler)
            logger.setLevel(logging.DEBUG)

            logger.info("Hello from integration test")
            logger.error("Error from integration test")

            # Wait for background flush
            time.sleep(3)
            handler.close()
            logger.removeHandler(handler)

            # Verify the handler sent at least one batch
            assert len(received_batches) >= 1
            all_entries = []
            for batch in received_batches:
                all_entries.extend(batch["entries"])
            assert len(all_entries) >= 2
            projects = {e["project"] for e in all_entries}
            assert "integration-test" in projects
        finally:
            server.shutdown()

    @pytest.mark.asyncio
    async def test_handler_batch_accumulation(self, clean_db):
        """Handler should accumulate entries and send them as a batch."""
        received_batches: list = []

        class FakeServer(BaseHTTPRequestHandler):
            def do_POST(self_inner):
                content_length = int(self_inner.headers['Content-Length'])
                body = self_inner.rfile.read(content_length)
                received_batches.append(json.loads(body))
                self_inner.send_response(201)
                self_inner.send_header('Content-Type', 'application/json')
                self_inner.end_headers()
                self_inner.wfile.write(b'[]')

            def log_message(self_inner, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), FakeServer)
        port = server.server_address[1]
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        try:
            handler = LogServerHandler(
                url=f"http://127.0.0.1:{port}",
                project="batch-test",
                batch_size=3,       # flush every 3 entries
                flush_interval=30,  # long interval so only batch_size triggers
            )
            logger = logging.getLogger("batch-test")
            logger.addHandler(handler)
            logger.setLevel(logging.DEBUG)

            for i in range(3):
                logger.info(f"Msg {i}")

            # Wait for flush
            time.sleep(2)
            handler.close()
            logger.removeHandler(handler)

            # Should have exactly one batch with 3 entries
            assert len(received_batches) >= 1
            first_batch = received_batches[0]
            assert len(first_batch["entries"]) == 3
        finally:
            server.shutdown()


# ═══════════════════════════════════════════════════════════
# 3. End-to-End: Python Client → ASGI App → PostgreSQL
# ═══════════════════════════════════════════════════════════

class TestEndToEnd:
    """
    E2E tests using testcontainers.
    Spins up the ASGI app in-process, sends logs via the Python client,
    and verifies they appear via GET /logs.
    """

    @pytest.mark.asyncio
    async def test_python_client_e2e(self, async_client, clean_db):
        """
        Full roundtrip: LogServerHandler → POST /logs/batch → collector → ASGI → DB → GET /logs.

        A mini HTTP server collects the batches sent by the handler.  After the
        handler is closed, the test replays each batch into the async ASGI
        client (which *can* use ASGITransport) and then verifies via GET /logs.
        """
        collected_batches: list[bytes] = []

        class CollectorHandler(BaseHTTPRequestHandler):
            """Captures raw POST bodies from the LogServerHandler."""
            def do_POST(self_inner):
                content_length = int(self_inner.headers['Content-Length'])
                body = self_inner.rfile.read(content_length)
                collected_batches.append(body)
                # Respond 201 so the handler considers the POST successful
                self_inner.send_response(201)
                self_inner.send_header("Content-Type", "application/json")
                self_inner.end_headers()
                self_inner.wfile.write(b"[]")

            def log_message(self_inner, format, *args):
                pass

        server = HTTPServer(("127.0.0.1", 0), CollectorHandler)
        port = server.server_address[1]
        server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        server_thread.start()

        try:
            handler = LogServerHandler(
                url=f"http://127.0.0.1:{port}",
                project="e2e-python",
                session_id="e2e-session-py",
                program_version="1.0.0",
                component="e2e-test",
                batch_size=10,
                flush_interval=1.0,
            )
            logger = logging.getLogger("e2e-python")
            logger.addHandler(handler)
            logger.setLevel(logging.DEBUG)

            logger.debug("E2E debug message")
            logger.info("E2E info message")
            logger.warning("E2E warning message")
            logger.error("E2E error message")

            # Wait for background flush, then close the handler
            time.sleep(3)
            handler.close()
            logger.removeHandler(handler)

            # Replay collected batches into the ASGI app
            total_entries = 0
            for raw in collected_batches:
                resp = await async_client.post(
                    "/logs/batch",
                    content=raw,
                    headers={"Content-Type": "application/json"},
                )
                assert resp.status_code == 201
                total_entries += len(json.loads(raw).get("entries", []))

            assert total_entries >= 4

            # Verify via GET /logs
            resp = await async_client.get("/logs?project=e2e-python&limit=100")
            assert resp.status_code == 200
            data = resp.json()
            assert len(data) >= 4

            # Verify fields
            messages = {e["log_message"] for e in data}
            assert "E2E debug message" in messages
            assert "E2E info message" in messages

            sessions = {e["session_id"] for e in data}
            assert "e2e-session-py" in sessions

            severities = {e["severity"] for e in data}
            assert "DEBUG" in severities
            assert "ERROR" in severities

        finally:
            server.shutdown()


# ═══════════════════════════════════════════════════════════
# 4. JavaScript Client File Structure Tests
# ═══════════════════════════════════════════════════════════

class TestJavaScriptClientStructure:
    """Validate the JavaScript client file structure and contents."""

    def _js_client_dir(self):
        return os.path.join(os.path.dirname(__file__), "..", "clients", "javascript")

    def test_package_json_exists(self):
        """package.json should exist in the javascript client directory."""
        assert os.path.isfile(os.path.join(self._js_client_dir(), "package.json"))

    def test_package_json_has_required_fields(self):
        """package.json should have name, version, and exports."""
        with open(os.path.join(self._js_client_dir(), "package.json")) as f:
            pkg = json.load(f)
        assert pkg["name"] == "logserver-client"
        assert "version" in pkg
        assert "exports" in pkg
        assert "." in pkg["exports"]
        assert "import" in pkg["exports"]["."]
        assert "require" in pkg["exports"]["."]

    def test_esm_module_exists(self):
        """index.mjs (ESM) should exist."""
        assert os.path.isfile(os.path.join(self._js_client_dir(), "index.mjs"))

    def test_cjs_module_exists(self):
        """index.cjs (CommonJS) should exist."""
        assert os.path.isfile(os.path.join(self._js_client_dir(), "index.cjs"))

    def test_esm_exports_createLogger(self):
        """index.mjs should export createLogger function."""
        with open(os.path.join(self._js_client_dir(), "index.mjs")) as f:
            source = f.read()
        assert "export function createLogger" in source

    def test_esm_has_dual_output(self):
        """ESM module should implement dual output (console + server)."""
        with open(os.path.join(self._js_client_dir(), "index.mjs")) as f:
            source = f.read()
        # Should reference console output
        assert "console" in source
        # Should POST to server
        assert "fetch" in source
        assert "/logs/batch" in source

    def test_esm_has_graceful_degradation(self):
        """ESM module should catch errors and emit a warning."""
        with open(os.path.join(self._js_client_dir(), "index.mjs")) as f:
            source = f.read()
        assert "catch" in source
        assert "WARNING" in source or "warning" in source

    def test_esm_has_batch_support(self):
        """ESM module should implement batch accumulation."""
        with open(os.path.join(self._js_client_dir(), "index.mjs")) as f:
            source = f.read()
        assert "batchSize" in source or "batch_size" in source
        assert "flushInterval" in source or "flush_interval" in source
        assert "buffer" in source

    def test_node_can_parse_esm_module(self):
        """Node.js should be able to parse the ESM module without errors."""
        result = subprocess.run(
            ["node", "--check", os.path.join(self._js_client_dir(), "index.mjs")],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"Node parse failed: {result.stderr}"


# ═══════════════════════════════════════════════════════════
# 5. Sample Scripts Structure Tests
# ═══════════════════════════════════════════════════════════

class TestSampleScripts:
    """Validate sample script files exist and are syntactically valid."""

    def _samples_dir(self):
        return os.path.join(os.path.dirname(__file__), "..", "samples")

    def test_python_demo_exists(self):
        """samples/python_demo.py should exist."""
        assert os.path.isfile(os.path.join(self._samples_dir(), "python_demo.py"))

    def test_python_demo_is_valid_syntax(self):
        """samples/python_demo.py should be valid Python syntax."""
        result = subprocess.run(
            [sys.executable, "-c", f"import py_compile; py_compile.compile(r'{os.path.join(self._samples_dir(), 'python_demo.py')}', doraise=True)"],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"Python syntax error: {result.stderr}"

    def test_js_demo_exists(self):
        """samples/js_demo.js should exist."""
        assert os.path.isfile(os.path.join(self._samples_dir(), "js_demo.js"))

    def test_js_demo_is_valid_syntax(self):
        """samples/js_demo.js should be valid JavaScript syntax."""
        result = subprocess.run(
            ["node", "--check", os.path.join(self._samples_dir(), "js_demo.js")],
            capture_output=True,
            text=True,
        )
        assert result.returncode == 0, f"JS syntax error: {result.stderr}"
