# Python Client — `logserver-client`

The Python client enables your applications to seamlessly send structured logs to the Unified Logging Server. It relies solely on the standard library.

## Installation

You can install the client directly from this Git repository into your project using `pip`:

```bash
# Install via pip using the repository URL
pip install git+https://github.com/organization/logserver.git#subdirectory=clients/python
```

*Note: Replace `organization/logserver.git` with your remote repository URL.*

## Basic Usage

```python
import logging
from logserver_client import LogServerHandler

# Create the handler
handler = LogServerHandler(
    url="http://localhost:8089",   # Log server URL
    project="my-app",             # Your project name
    program_version="1.2.0",      # Your app version
)

# Add it to a logger
logger = logging.getLogger("my-app")
logger.setLevel(logging.DEBUG)
logger.addHandler(handler)

# Start logging normally
logger.debug("Initialising application")
# Using __name__ ensures the 'component' identifies the source file/module path
logger.info("Server started", extra={"component": __name__})
logger.warning("High memory usage detected")
logger.error("Failed to connect to payment API")
logger.critical("Database connection lost")
```

## Configuration Options

| Parameter         | Type   | Default           | Description |
|-------------------|--------|-------------------|-------------|
| `url`             | `str`  | *(required)*      | Base URL of the log server |
| `project`         | `str`  | *(required)*      | Project identifier |
| `session_id`      | `str`  | auto UUID4        | Session identifier; auto-generated if omitted |
| `program_version` | `str`  | `None`            | Version of the host application |
| `component`       | `str`  | `None`            | Default component name |
| `min_level`       | `int`  | `logging.DEBUG`   | Minimum level for server delivery |
| `batch_size`      | `int`  | `50`              | Entries to accumulate before flushing |
| `flush_interval`  | `float`| `5.0`             | Max seconds between auto-flushes |
| `console_format`  | `str`  | sensible default  | Custom format string for console output |

## Custom Metadata

You can attach arbitrary JSON-serializable keys and values to the log via `metadata` in `extra`:

```python
logger.info(
    "User login successful",
    extra={"metadata": {"user_id": "u-42", "ip": "192.168.1.100"}},
)
```

## Exception Logging

Use `logger.exception()` inside a `try/except` block to capture the stack trace automatically:

```python
try:
    result = perform_risky_operation()
except Exception:
    logger.exception("Operation failed")
```

## Minimum Log Level Filtering

If you only want `WARNING` and above to be passed to the logging server but want `DEBUG` in the console:

```python
handler = LogServerHandler(
    url="http://localhost:8089",
    project="my-app",
    min_level=logging.WARNING, # Only warnings/errors to server
)
# Make sure the base logger catches everything
logger.setLevel(logging.DEBUG) 
```

## Batch Settings

The client buffers log records and sends them in batches to improve performance.

```python
# Configure smaller batches for dev (flush faster)
handler = LogServerHandler(
    url="http://localhost:8089",
    project="my-app",
    batch_size=10,          # flush every 10 entries
    flush_interval=2.0,     # or every 2 seconds, whichever comes first
)
```

## Graceful Shutdown

To ensure the last batch of logs is flushed prior to termination:

```python
# The handler registers an atexit hook automatically.
# You can also call close() explicitly:
import atexit
atexit.register(handler.close)
```

## Session ID Auto-Printing

To assist with debugging and observability, the handler automatically prints the 
`session_id` to `stderr` upon initialization and closure:

```text
[logserver-client] Session started: 58cba98e-659b-4d83-8d12-cd2ad6479b10
...
[logserver-client] Session ended: 58cba98e-659b-4d83-8d12-cd2ad6479b10
```

This allows agents and developers to quickly identify the relevant `session_id` 
from the console output.

## Graceful Degradation

If the log server is unreachable, the handler will:
1. Emit a **one-time warning** to stderr.
2. Continue logging to the **console only**.
3. **Never block** the host application.
4. **Never raise exceptions** — your application keeps running.

---

## Best Practices: Traceability

To maximize the effectiveness of AI agents during debugging, follow these two conventions:

### 1. Component = Source File (or Module)

Always identify *where* a log originated. This allows agents to immediately jump to the correct file.

Use `__name__` as the component:
```python
logger.info("Task completed", extra={"component": __name__})
# In the DB this will look like: src.services.auth
```

### 2. Version = Git Commit Hash

By using the Git commit hash as the `program_version`, the agent can checkout the exact state of the code that produced the log.

Load the version from an environment variable:
```python
import os
from dotenv import load_dotenv

load_dotenv()
version = os.getenv("PROGRAM_VERSION", "unknown")

handler = LogServerHandler(..., program_version=version)
```

*Tip: A small script, typically running as a git-hook or start script, should automatically write `PROGRAM_VERSION=$(git rev-parse --short HEAD)` to the target project's `.env` file.*

---

## Django Integration

```python
# settings.py
LOGGING = {
    "version": 1,
    "handlers": {
        "logserver": {
            "()": "logserver_client.LogServerHandler",
            "url": "http://localhost:8089",
            "project": "my-django-app",
            "program_version": "2.1.0",
            "component": "django",
        },
        "console": {
            "class": "logging.StreamHandler",
        },
    },
    "root": {
        "handlers": ["logserver", "console"],
        "level": "INFO",
    },
}
```

## FastAPI Integration

```python
import logging
from logserver_client import LogServerHandler

handler = LogServerHandler(
    url="http://localhost:8089",
    project="my-fastapi-app",
    program_version="1.0.0",
)
logging.getLogger("uvicorn").addHandler(handler)
logging.getLogger("my-app").addHandler(handler)
```
