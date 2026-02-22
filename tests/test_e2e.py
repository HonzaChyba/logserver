"""
End-to-End Test: Docker Compose Stack + Client Libraries
=========================================================

This test validates the full stack deployment:
  1. Starts docker-compose (PostgreSQL + FastAPI API)
  2. Waits for GET /health to return 200
  3. Runs the Python sample script (samples/python_demo.py)
  4. Runs the JavaScript sample script (samples/js_demo.js)
  5. Queries GET /logs to verify logs from both clients are present
  6. Tears down the stack

Requirements:
  - Docker and docker-compose must be available.
  - Ports 8089 and 5433 must be free.

Usage:
    pytest tests/test_e2e.py -v
"""

import os
import sys
import subprocess
import time
import json

import pytest

try:
    import httpx
    HAS_HTTPX = True
except ImportError:
    HAS_HTTPX = False

PROJECT_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
COMPOSE_FILE = os.path.join(PROJECT_ROOT, "docker-compose.yml")
API_URL = "http://localhost:8089"
HEALTH_URL = f"{API_URL}/health"
LOGS_URL = f"{API_URL}/logs"

MAX_STARTUP_WAIT = 60  # seconds


def docker_compose_available() -> bool:
    """Check if docker-compose CLI is available."""
    try:
        subprocess.run(
            ["docker", "compose", "version"],
            capture_output=True, text=True, timeout=10,
        )
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass
    try:
        subprocess.run(
            ["docker-compose", "version"],
            capture_output=True, text=True, timeout=10,
        )
        return True
    except (FileNotFoundError, subprocess.TimeoutExpired):
        return False


def compose_cmd(*args: str) -> list[str]:
    """Return the docker-compose command with given arguments."""
    # Try `docker compose` (v2) first, fall back to `docker-compose` (v1)
    try:
        subprocess.run(
            ["docker", "compose", "version"],
            capture_output=True, timeout=5, check=True,
        )
        return ["docker", "compose", "-f", COMPOSE_FILE, *args]
    except (FileNotFoundError, subprocess.CalledProcessError, subprocess.TimeoutExpired):
        return ["docker-compose", "-f", COMPOSE_FILE, *args]


def wait_for_health(url: str, timeout: int = MAX_STARTUP_WAIT) -> bool:
    """Poll the health endpoint until it returns 200 or timeout is reached."""
    import urllib.request
    import urllib.error
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            req = urllib.request.Request(url)
            with urllib.request.urlopen(req, timeout=3) as resp:
                if resp.status == 200:
                    return True
        except Exception:
            pass
        time.sleep(2)
    return False


# ═══════════════════════════════════════════════════════════
# Fixtures
# ═══════════════════════════════════════════════════════════

@pytest.fixture(scope="module")
def compose_stack():
    """Start docker-compose, yield, then tear down."""
    if not docker_compose_available():
        pytest.skip("docker-compose is not available")

    # Ensure a clean start
    subprocess.run(compose_cmd("down", "-v"), cwd=PROJECT_ROOT, capture_output=True)

    # Start the stack
    result = subprocess.run(
        compose_cmd("up", "-d", "--build"),
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
    )
    if result.returncode != 0:
        pytest.fail(f"docker-compose up failed:\n{result.stderr}\n{result.stdout}")

    # Wait for health
    if not wait_for_health(HEALTH_URL):
        # Capture logs for debugging
        logs = subprocess.run(
            compose_cmd("logs"), cwd=PROJECT_ROOT, capture_output=True, text=True
        )
        subprocess.run(compose_cmd("down", "-v"), cwd=PROJECT_ROOT, capture_output=True)
        pytest.fail(
            f"API did not become healthy within {MAX_STARTUP_WAIT}s.\n"
            f"Docker logs:\n{logs.stdout}\n{logs.stderr}"
        )

    yield API_URL

    # Tear down
    subprocess.run(compose_cmd("down", "-v"), cwd=PROJECT_ROOT, capture_output=True)


# ═══════════════════════════════════════════════════════════
# E2E Tests
# ═══════════════════════════════════════════════════════════

class TestDockerComposeE2E:

    def test_health_endpoint(self, compose_stack):
        """The health endpoint should return 200 with database connected."""
        import urllib.request
        with urllib.request.urlopen(f"{compose_stack}/health", timeout=5) as resp:
            assert resp.status == 200
            data = json.loads(resp.read())
            assert data["database"] == "connected"

    def test_python_sample_script(self, compose_stack):
        """Running the Python sample script should succeed and create logs."""
        result = subprocess.run(
            [
                sys.executable,
                os.path.join(PROJECT_ROOT, "samples", "python_demo.py"),
                "--url", compose_stack,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=PROJECT_ROOT,
        )
        assert result.returncode == 0, (
            f"Python demo failed:\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )

        # Verify logs appeared
        import urllib.request
        req = urllib.request.Request(f"{compose_stack}/logs?project=python-demo&limit=100")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
        assert len(data) >= 5, f"Expected >= 5 Python demo logs, got {len(data)}"

    def test_javascript_sample_script(self, compose_stack):
        """Running the JavaScript sample script should succeed and create logs."""
        # Check node is available
        try:
            subprocess.run(["node", "--version"], capture_output=True, timeout=5, check=True)
        except (FileNotFoundError, subprocess.CalledProcessError):
            pytest.skip("Node.js is not available")

        result = subprocess.run(
            [
                "node",
                os.path.join(PROJECT_ROOT, "samples", "js_demo.js"),
                "--url", compose_stack,
            ],
            capture_output=True,
            text=True,
            timeout=30,
            cwd=PROJECT_ROOT,
        )
        assert result.returncode == 0, (
            f"JS demo failed:\nstdout: {result.stdout}\nstderr: {result.stderr}"
        )

        # Verify logs appeared
        import urllib.request
        req = urllib.request.Request(f"{compose_stack}/logs?project=js-demo&limit=100")
        with urllib.request.urlopen(req, timeout=5) as resp:
            data = json.loads(resp.read())
        assert len(data) >= 5, f"Expected >= 5 JS demo logs, got {len(data)}"

    def test_both_clients_present_in_database(self, compose_stack):
        """After running both sample scripts, logs from both projects should be queryable."""
        import urllib.request

        # Query for python-demo
        req = urllib.request.Request(f"{compose_stack}/logs?project=python-demo&limit=100")
        with urllib.request.urlopen(req, timeout=5) as resp:
            py_data = json.loads(resp.read())

        # Query for js-demo
        req = urllib.request.Request(f"{compose_stack}/logs?project=js-demo&limit=100")
        with urllib.request.urlopen(req, timeout=5) as resp:
            js_data = json.loads(resp.read())

        assert len(py_data) >= 1, "No Python demo logs found"
        assert len(js_data) >= 1, "No JS demo logs found"

        # Verify correct fields
        py_entry = py_data[0]
        assert py_entry["project"] == "python-demo"
        assert "session_id" in py_entry
        assert "client_timestamp" in py_entry
        assert "received_at" in py_entry
        assert py_entry["severity"] in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
