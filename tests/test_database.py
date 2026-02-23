import os
import sys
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
        [sys.executable, "-m", "alembic", "upgrade", "head"],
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

@pytest.mark.asyncio
async def test_log_severity_enum_exists(postgres_container, db_environment):
    """Verify that the 'log_severity' PostgreSQL ENUM type was created by the migration."""
    host = db_environment["POSTGRES_HOST"]
    port = db_environment["POSTGRES_PORT"]
    user = db_environment["POSTGRES_USER"]
    password = db_environment["POSTGRES_PASSWORD"]
    dbname = db_environment["POSTGRES_DB"]

    db_url = f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{dbname}"
    engine = create_async_engine(db_url)

    async with engine.connect() as conn:
        result = await conn.execute(text("""
            SELECT typname FROM pg_type WHERE typname = 'log_severity';
        """))
        row = result.scalar()
        assert row == "log_severity", "PostgreSQL ENUM type 'log_severity' does not exist."

        # Verify ENUM labels match expected values
        result = await conn.execute(text("""
            SELECT enumlabel FROM pg_enum
            JOIN pg_type ON pg_enum.enumtypid = pg_type.oid
            WHERE pg_type.typname = 'log_severity'
            ORDER BY pg_enum.enumsortorder;
        """))
        labels = [row[0] for row in result.fetchall()]
        assert labels == ["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"], \
            f"ENUM labels mismatch. Expected ['DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL'], got {labels}"

    await engine.dispose()


@pytest.mark.asyncio
async def test_logs_table_column_structure(postgres_container, db_environment):
    """Verify that the logs table columns match the schema from the development plan."""
    host = db_environment["POSTGRES_HOST"]
    port = db_environment["POSTGRES_PORT"]
    user = db_environment["POSTGRES_USER"]
    password = db_environment["POSTGRES_PASSWORD"]
    dbname = db_environment["POSTGRES_DB"]

    db_url = f"postgresql+asyncpg://{user}:{password}@{host}:{port}/{dbname}"
    engine = create_async_engine(db_url)

    async with engine.connect() as conn:
        result = await conn.execute(text("""
            SELECT column_name, data_type, udt_name, is_nullable, column_default
            FROM information_schema.columns
            WHERE table_name = 'logs'
            ORDER BY ordinal_position;
        """))
        columns = {row[0]: {
            "data_type": row[1],
            "udt_name": row[2],
            "is_nullable": row[3],
            "column_default": row[4]
        } for row in result.fetchall()}

        # Verify all expected columns exist
        expected_columns = [
            "id", "project", "session_id", "client_timestamp", "received_at",
            "program_version", "component", "severity", "log_message",
            "stack_trace", "metadata"
        ]
        for col in expected_columns:
            assert col in columns, f"Column '{col}' missing from logs table. Found: {list(columns.keys())}"

        # Verify key column properties
        assert columns["id"]["data_type"] == "bigint", "id should be BIGSERIAL (bigint)"
        assert columns["id"]["column_default"] is not None, "id should have an auto-increment default"

        assert columns["project"]["is_nullable"] == "NO", "project must be NOT NULL"
        assert columns["session_id"]["is_nullable"] == "NO", "session_id must be NOT NULL"
        assert columns["client_timestamp"]["is_nullable"] == "NO", "client_timestamp must be NOT NULL"
        assert columns["log_message"]["is_nullable"] == "NO", "log_message must be NOT NULL"
        assert columns["severity"]["is_nullable"] == "NO", "severity must be NOT NULL"

        assert columns["received_at"]["is_nullable"] == "NO", "received_at must be NOT NULL"
        assert columns["received_at"]["column_default"] is not None, "received_at should have a DEFAULT (now())"

        assert columns["program_version"]["is_nullable"] == "YES", "program_version should be nullable"
        assert columns["component"]["is_nullable"] == "YES", "component should be nullable"
        assert columns["stack_trace"]["is_nullable"] == "YES", "stack_trace should be nullable"
        assert columns["metadata"]["is_nullable"] == "YES", "metadata should be nullable"

        # Verify severity uses the ENUM type
        assert columns["severity"]["udt_name"] == "log_severity", \
            f"severity should use 'log_severity' ENUM, got '{columns['severity']['udt_name']}'"

        # Verify metadata is JSONB
        assert columns["metadata"]["udt_name"] == "jsonb", \
            f"metadata should be JSONB, got '{columns['metadata']['udt_name']}'"

        # Verify client_timestamp is timezone-aware
        assert "tz" in columns["client_timestamp"]["udt_name"], \
            f"client_timestamp should be TIMESTAMPTZ, got '{columns['client_timestamp']['udt_name']}'"

    await engine.dispose()
