#!/usr/bin/env python3
"""
CLI tool for cleaning up logs directly from PostgreSQL.

This script connects directly to the database and does NOT require the
FastAPI server to be running.  It reads connection settings from the
project .env file or from environment variables.

Usage examples:
    # Delete all logs for a specific project
    python scripts/cleanup_logs.py --project my-app

    # Delete logs older than 30 days
    python scripts/cleanup_logs.py --older-than 30

    # Delete logs for a specific session
    python scripts/cleanup_logs.py --session abc-123

    # Delete logs for a project older than 7 days
    python scripts/cleanup_logs.py --project my-app --older-than 7

    # Dry-run (show what would be deleted without actually deleting)
    python scripts/cleanup_logs.py --project my-app --dry-run

    # Skip confirmation prompt
    python scripts/cleanup_logs.py --project my-app --yes
"""

from __future__ import annotations

import argparse
import datetime
import os
import sys

try:
    import psycopg2
except ImportError:
    print(
        "ERROR: psycopg2 is required for the cleanup script.\n"
        "Install it with: pip install psycopg2-binary",
        file=sys.stderr,
    )
    sys.exit(1)


def load_env(env_path: str = ".env") -> dict[str, str]:
    """Read key=value pairs from a .env file."""
    env: dict[str, str] = {}
    if not os.path.isfile(env_path):
        return env
    with open(env_path) as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            if "=" in line:
                key, value = line.split("=", 1)
                env[key.strip()] = value.strip()
    return env


def get_connection_params() -> dict[str, str]:
    """Resolve PostgreSQL connection parameters from env vars / .env file."""
    # Try project root .env first, then fall back to environment variables
    env = load_env(os.path.join(os.path.dirname(__file__), "..", ".env"))

    return {
        "host": os.environ.get("POSTGRES_HOST", env.get("POSTGRES_HOST", "localhost")),
        "port": os.environ.get("POSTGRES_PORT", env.get("POSTGRES_PORT", "5433")),
        "dbname": os.environ.get("POSTGRES_DB", env.get("POSTGRES_DB", "logserver")),
        "user": os.environ.get("POSTGRES_USER", env.get("POSTGRES_USER", "postgres")),
        "password": os.environ.get("POSTGRES_PASSWORD", env.get("POSTGRES_PASSWORD", "postgres")),
    }


def build_query(
    project: str | None,
    session_id: str | None,
    older_than_days: int | None,
    before: str | None,
    dry_run: bool,
) -> tuple[str, list]:
    """Build the DELETE (or SELECT COUNT) query with filters."""
    conditions: list[str] = []
    params: list = []

    if project:
        conditions.append("project = %s")
        params.append(project)

    if session_id:
        conditions.append("session_id = %s")
        params.append(session_id)

    if older_than_days is not None:
        cutoff = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(days=older_than_days)
        conditions.append("client_timestamp < %s")
        params.append(cutoff)

    if before:
        before_dt = datetime.datetime.fromisoformat(before)
        conditions.append("client_timestamp < %s")
        params.append(before_dt)

    if not conditions:
        print("ERROR: At least one filter must be provided.", file=sys.stderr)
        sys.exit(1)

    where_clause = " AND ".join(conditions)

    if dry_run:
        sql = f"SELECT COUNT(*) FROM logs WHERE {where_clause}"
    else:
        sql = f"DELETE FROM logs WHERE {where_clause}"

    return sql, params


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Clean up logs from the PostgreSQL database directly.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=(
            "Examples:\n"
            "  %(prog)s --project my-app\n"
            "  %(prog)s --older-than 30\n"
            "  %(prog)s --project my-app --older-than 7 --dry-run\n"
            "  %(prog)s --session abc-123 --yes\n"
        ),
    )
    parser.add_argument("--project", type=str, help="Delete logs for this project")
    parser.add_argument("--session", type=str, help="Delete logs for this session ID")
    parser.add_argument(
        "--older-than",
        type=int,
        metavar="DAYS",
        help="Delete logs older than N days",
    )
    parser.add_argument(
        "--before",
        type=str,
        metavar="ISO_DATETIME",
        help="Delete logs with client_timestamp before this ISO 8601 datetime",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show how many logs would be deleted without actually deleting them",
    )
    parser.add_argument(
        "--yes", "-y",
        action="store_true",
        help="Skip the confirmation prompt",
    )

    args = parser.parse_args()

    if not any([args.project, args.session, args.older_than is not None, args.before]):
        parser.error("At least one filter (--project, --session, --older-than, --before) is required.")

    conn_params = get_connection_params()

    # ── First, show a preview ──────────────────────────────────────
    preview_sql, preview_params = build_query(
        project=args.project,
        session_id=args.session,
        older_than_days=args.older_than,
        before=args.before,
        dry_run=True,
    )

    try:
        conn = psycopg2.connect(**conn_params)
    except psycopg2.OperationalError as e:
        print(f"ERROR: Could not connect to PostgreSQL: {e}", file=sys.stderr)
        sys.exit(1)

    try:
        with conn.cursor() as cur:
            cur.execute(preview_sql, preview_params)
            count = cur.fetchone()[0]

        filters_desc = []
        if args.project:
            filters_desc.append(f"project = '{args.project}'")
        if args.session:
            filters_desc.append(f"session_id = '{args.session}'")
        if args.older_than is not None:
            filters_desc.append(f"older than {args.older_than} days")
        if args.before:
            filters_desc.append(f"before {args.before}")

        print(f"Filters: {', '.join(filters_desc)}")
        print(f"Matching logs: {count}")

        if count == 0:
            print("Nothing to delete.")
            return

        if args.dry_run:
            print(f"[DRY RUN] Would delete {count} log(s).")
            return

        # ── Confirm ────────────────────────────────────────────────
        if not args.yes:
            answer = input(f"Delete {count} log(s)? [y/N] ").strip().lower()
            if answer not in ("y", "yes"):
                print("Aborted.")
                return

        # ── Execute the deletion ───────────────────────────────────
        delete_sql, delete_params = build_query(
            project=args.project,
            session_id=args.session,
            older_than_days=args.older_than,
            before=args.before,
            dry_run=False,
        )

        with conn.cursor() as cur:
            cur.execute(delete_sql, delete_params)
            deleted = cur.rowcount
        conn.commit()

        print(f"✅ Deleted {deleted} log(s).")

    finally:
        conn.close()


if __name__ == "__main__":
    main()
