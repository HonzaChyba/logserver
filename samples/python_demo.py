#!/usr/bin/env python3
"""
Sample Python script demonstrating the logserver-client library.

Usage:
    python samples/python_demo.py [--url URL]

The script emits log messages at all severity levels, including one with
an exception stack trace and one with custom metadata.
"""

import argparse
import logging
import sys
import os
import time

# Allow importing from the clients directory without installing
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "clients", "python"))

from logserver_client import LogServerHandler


def main():
    parser = argparse.ArgumentParser(description="Log server Python demo")
    parser.add_argument("--url", default="http://localhost:8089", help="Log server URL")
    args = parser.parse_args()

    # ── Set up logging ───────────────────────────────────────────

    handler = LogServerHandler(
        url=args.url,
        project="python-demo",
        program_version="1.0.0",
        component="demo-script",
        batch_size=10,          # small batch for demo purposes
        flush_interval=2.0,     # short interval so we see results quickly
    )

    logger = logging.getLogger("demo")
    logger.setLevel(logging.DEBUG)
    logger.addHandler(handler)

    # ── Emit some logs ───────────────────────────────────────────

    logger.debug("Application initialising — debug level")
    logger.info("Application started successfully")
    logger.warning("Disk usage is at 85%%")
    logger.error("Failed to connect to external API")

    try:
        result = 1 / 0
    except ZeroDivisionError:
        logger.exception("Caught an unhandled exception")

    logger.critical("System is shutting down unexpectedly")

    # Log with custom metadata
    logger.info(
        "User login successful",
        extra={"metadata": {"user_id": "u-42", "ip": "192.168.1.100"}},
    )

    # Give the background thread time to flush
    time.sleep(3)

    # Graceful shutdown
    handler.close()
    print("\n✅ Python demo complete — check the log server for entries.")


if __name__ == "__main__":
    main()
