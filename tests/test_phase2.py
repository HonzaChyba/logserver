import os
import pytest
import pytest_asyncio
import subprocess
from testcontainers.postgres import PostgresContainer

from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy import text

@pytest_asyncio.fixture(scope="session")
def postgres_container():
    with PostgresContainer("postgres:15-alpine") as postgres:
        yield postgres

@pytest_asyncio.fixture(scope="session")
def db_environment(postgres_container):
    env = os.environ.copy()
    env["POSTGRES_HOST"] = postgres_container.get_container_host_ip()
    env["POSTGRES_PORT"] = str(postgres_container.get_exposed_port(5432))
    env["POSTGRES_USER"] = postgres_container.username
    env["POSTGRES_PASSWORD"] = postgres_container.password
    env["POSTGRES_DB"] = postgres_container.dbname
    return env

@pytest.mark.asyncio
async def test_database_migrations_and_schema(postgres_container, db_environment):
    """Verify that migrations run cleanly on a fresh database and create the expected schema."""
    # Run alembic upgrade head using subprocess, with overridden environment variables
    # so that src.logserver.config.settings is populated with the testcontainer's db config
    project_root = os.path.join(os.path.dirname(__file__), "..")
    result = subprocess.run(
        ["alembic", "upgrade", "head"],
        env=db_environment,
        capture_output=True,
        text=True,
        cwd=project_root
    )
    assert result.returncode == 0, f"Alembic migration failed: {result.stderr}\nOutput: {result.stdout}"

    # Verify the table and indexes
    host = db_environment["POSTGRES_HOST"]
    port = db_environment["POSTGRES_PORT"]
    user = db_environment["POSTGRES_USER"]
    password = db_environment["POSTGRES_PASSWORD"]
    dbname = db_environment["POSTGRES_DB"]
    
    db_url = f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{dbname}"
    engine = create_async_engine(db_url)
    
    async with engine.connect() as conn:
        # 1. Verify table exists
        result = await conn.execute(text("SELECT to_regclass('public.logs');"))
        table_exists = result.scalar() is not None
        assert table_exists, "Table 'logs' does not exist in the database."
        
        # 2. Verify indexes exist
        result = await conn.execute(text("""
            SELECT indexname 
            FROM pg_indexes 
            WHERE tablename = 'logs';
        """))
        indexes = [row[0] for row in result.fetchall()]
        
        expected_indexes = [
            "logs_pkey",
            "ix_logs_metadata_gin",
            "ix_logs_project_sev_time",
            "ix_logs_project_time",
            "ix_logs_session_time"
        ]
        
        for idx in expected_indexes:
            assert idx in indexes, f"Expected index '{idx}' not found on 'logs'. Actual: {indexes}"
            
    await engine.dispose()
