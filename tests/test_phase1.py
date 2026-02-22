import os
import pytest
from pathlib import Path

# The root of the project is two levels above the tests directory
PROJECT_ROOT = Path(__file__).resolve().parent.parent

def test_directory_structure():
    """Verify that the expected directory structure exists."""
    expected_directories = [
        "src/logserver",
        "src/logserver/routes",
        "migrations",
        "clients/python",
        "clients/javascript",
        "tests",
        "scripts",
        "docs",
    ]
    
    for relative_path in expected_directories:
        dir_path = PROJECT_ROOT / relative_path
        assert dir_path.exists(), f"Directory missing: {relative_path}"
        assert dir_path.is_dir(), f"Not a directory: {relative_path}"

def test_required_files():
    """Verify that all the required configuration and source files exist."""
    expected_files = [
        "src/logserver/__init__.py",
        "src/logserver/main.py",
        "src/logserver/models.py",
        "src/logserver/schemas.py",
        "src/logserver/database.py",
        "src/logserver/routes/logs.py",
        "src/logserver/routes/health.py",
        "pyproject.toml",
        "docker-compose.yml",
        "Dockerfile",
        ".env",
        "scripts/startup.sh",
    ]
    
    for relative_path in expected_files:
        file_path = PROJECT_ROOT / relative_path
        assert file_path.exists(), f"File missing: {relative_path}"
        assert file_path.is_file(), f"Not a file: {relative_path}"

def test_env_file_contents():
    """Verify that the .env file contains the required defaults."""
    env_file = PROJECT_ROOT / ".env"
    with open(env_file, "r") as f:
        content = f.read()
        
    required_keys = [
        "POSTGRES_HOST",
        "POSTGRES_PORT",
        "POSTGRES_DB",
        "POSTGRES_USER",
        "POSTGRES_PASSWORD",
        "FASTAPI_PORT",
    ]
    
    for key in required_keys:
        assert f"{key}=" in content, f"Missing {key} in .env file"

def test_pyproject_toml_dependencies():
    """Verify pyproject.toml contains all required runtime and dev/test dependencies."""
    import tomllib

    pyproject_path = PROJECT_ROOT / "pyproject.toml"
    with open(pyproject_path, "rb") as f:
        config = tomllib.load(f)

    # Extract dependency base names (lowercase, strip version specifiers)
    def base_names(deps):
        names = []
        for d in deps:
            name = d.split("[")[0].split(">")[0].split("<")[0].split("=")[0].split("~")[0].split("!")[0].strip().lower()
            names.append(name)
        return names

    # Runtime dependencies
    runtime_deps = base_names(config.get("project", {}).get("dependencies", []))
    required_runtime = ["fastapi", "uvicorn", "sqlalchemy", "asyncpg", "alembic"]
    for dep in required_runtime:
        assert dep in runtime_deps, f"Missing runtime dependency in pyproject.toml: {dep}"

    # Dev/test dependencies
    dev_deps = base_names(
        config.get("project", {}).get("optional-dependencies", {}).get("dev", [])
    )
    required_dev = ["pytest", "pytest-asyncio", "testcontainers", "httpx"]
    for dep in required_dev:
        assert dep in dev_deps, f"Missing dev/test dependency in pyproject.toml: {dep}"

def test_docker_compose_postgres_running():
    """Verify that docker-compose has correctly configured the postgres container."""
    import subprocess
    
    try:
        # Check if docker-compose configuration is valid
        result = subprocess.run(
            ["docker", "compose", "config"],
            cwd=PROJECT_ROOT,
            capture_output=True,
            text=True,
            check=True
        )
        assert "postgres:" in result.stdout
        assert "api:" in result.stdout
    except subprocess.CalledProcessError as e:
        pytest.fail(f"docker-compose config failed: {e.stderr}")
