#!/usr/bin/env python3
"""
Seed Script: Populates the Log Server with 100,000 variety logs.
Uses the LogServerHandler to demonstrate high-volume ingestion.
"""

import sys
import os
import random
import time
import logging
import uuid
from datetime import datetime, timedelta

# Add clients/python to path to import logserver_client
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "clients", "python"))
from logserver_client import LogServerHandler

# Configuration
LOG_SERVER_URL = "http://localhost:8089"
TOTAL_LOGS = 100_000
BATCH_SIZE = 1000  # Large batches for speed
PROJECTS = ["frontier-api", "nexus-worker", "orbit-ui", "data-pipeline"]
COMPONENTS = ["database", "auth", "cache", "renderer", "executor", "network"]
SEVERITIES = [
    (logging.DEBUG, 0.4),    # 40% Debug
    (logging.INFO, 0.4),     # 40% Info
    (logging.WARNING, 0.1),  # 10% Warning
    (logging.ERROR, 0.08),   # 8% Error
    (logging.CRITICAL, 0.02) # 2% Critical
]

ERROR_MESSAGES = [
    "Connection timeout to upstream service",
    "Database constraint violation: duplicate key",
    "Out of memory error in worker pool",
    "Signature verification failed",
    "File not found: /var/lib/data/config.json",
    "Invalid token provided by client"
]

def get_random_severity():
    r = random.random()
    cumulative = 0
    for level, weight in SEVERITIES:
        cumulative += weight
        if r <= cumulative:
            return level
    return logging.INFO

def seed():
    print(f"🚀 Starting seed of {TOTAL_LOGS} logs to {LOG_SERVER_URL}...")
    start_time = time.time()

    # We'll create handlers for each project to simulate multiple sources
    handlers = {}
    loggers = {}

    for project in PROJECTS:
        handler = LogServerHandler(
            url=LOG_SERVER_URL,
            project=project,
            program_version="2.4.1",
            batch_size=BATCH_SIZE,
            flush_interval=1.0
        )
        logger = logging.getLogger(project)
        logger.setLevel(logging.DEBUG)
        logger.addHandler(handler)
        
        handlers[project] = handler
        loggers[project] = logger

    # Generate logs
    for i in range(TOTAL_LOGS):
        project = random.choice(PROJECTS)
        logger = loggers[project]
        severity = get_random_severity()
        component = random.choice(COMPONENTS)
        
        # Metadata variety
        metadata = {
            "req_id": str(uuid.uuid4())[:8],
            "cpu_usage": random.uniform(5, 95),
            "mem_mb": random.randint(128, 4096),
            "tags": random.sample(["prod", "stable", "v2", "experimental", "k8s"], k=2)
        }

        extra = {"metadata": metadata, "component": component}

        if severity >= logging.ERROR:
            msg = random.choice(ERROR_MESSAGES)
            # Simulate exception logging for some errors
            if random.random() > 0.5:
                try:
                    raise RuntimeError(f"Simulated {msg}")
                except RuntimeError:
                    logger.exception(msg, extra=extra)
            else:
                logger.log(severity, msg, extra=extra)
        else:
            if i % 1000 == 0:
                logger.info(f"Heartbeat signal from {component}", extra=extra)
            elif i % 250 == 0:
                logger.warning(f"Performance threshold reached on {component}", extra=extra)
            else:
                logger.log(severity, f"Processing message chunk {i} on {component}", extra=extra)

        if i > 0 and i % 10000 == 0:
            print(f"  ✅ Progress: {i}/{TOTAL_LOGS} logs queued...")

    print("🏁 All logs queued. Flushing handlers...")
    
    # Close handlers to ensure all buffers are sent
    for handler in handlers.values():
        handler.close()

    end_time = time.time()
    duration = end_time - start_time
    print(f"\n✨ Seeding complete! Injected {TOTAL_LOGS} records in {duration:.2f} seconds.")
    print(f"📈 Average speed: {TOTAL_LOGS / duration:.0f} logs/sec")

if __name__ == "__main__":
    seed()
