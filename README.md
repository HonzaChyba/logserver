# Unified Logging Server

A robust, centralized log aggregation system designed to aid **AI Development Agents** (via the [Model Context Protocol](https://modelcontextprotocol.io/)) and human developers in debugging complex, multi-tenant applications.

It consists of:
1. **The Server:** A FastAPI + PostgreSQL backend running in Docker that receives, structures, and indexes log data.
2. **Client Libraries:** Native Python and JavaScript client libraries that make sending structured logs effortless.
3. **MCP Integration:** A configuration setup allowing AI agents (like Cursor, Windsurf, or Gemini) to query the logs via the `@modelcontextprotocol/server-postgres` package.

## Documentation

The documentation is split into guides tailored for different audiences and tasks:

- 🤖 **[Agent Instructions (MCP Configuration)](docs/agent_instructions.md)** — How to configure an AI agent to read the logs, including ready-to-use SQL queries and database schema reference.
- 🐍 **[Python Client Guide](docs/python_client.md)** — Installation and usage instructions for the Python `LogServerHandler`.
- 🟨 **[JavaScript Client Guide](docs/javascript_client.md)** — Installation and usage instructions for the JavaScript `createLogger`.
- 🏗️ **[Development Plan](docs/internal/development_plan.md)** — Architecture overview and the phased implementation checklist.

## Quick Start (Server)

**Prerequisites:** [Docker](https://docs.docker.com/get-docker/) and [Docker Compose](https://docs.docker.com/compose/install/) installed.

```bash
# 1. Clone the repository
git clone https://github.com/HonzaChyba/logserver.git
cd logserver

# 2. Create your .env file from the template
cp .env.example .env

# 3. Build and start the services (PostgreSQL + FastAPI)
docker-compose up -d --build

# 4. Check health and Swagger UI
curl http://localhost:8089/health
# Open http://localhost:8089/docs in your browser
```

## Quick Start (Clients)

You can install the client libraries directly from this repository into your own projects.

**Python:**
```bash
pip install git+https://github.com/HonzaChyba/logserver.git#subdirectory=clients/python
```
```python
import logging
from logserver_client import LogServerHandler

handler = LogServerHandler(
    url="http://localhost:8089",
    project="my-app",
    program_version="1.0.0",
)
logging.getLogger().addHandler(handler)
logging.info("Application started")
```

**JavaScript:**
```bash
npm install git+https://github.com/HonzaChyba/logserver.git#path:clients/javascript
```
```javascript
import { createLogger } from 'logserver-client';

const logger = createLogger({
    url: 'http://localhost:8089',
    project: 'my-app',
    programVersion: '1.0.0',
});
logger.info('Application started');
```

## Cleanup Tools

The server comes with tools to purge old logs and manage database size:

1. **REST API:** `DELETE /logs?project=my-app&before=2024-01-01T00:00:00Z`
2. **CLI Script:** `python scripts/cleanup_logs.py --project my-app --older-than 30`

See the [Python Client Guide](docs/python_client.md) or [JavaScript Client Guide](docs/javascript_client.md) for full API reference.

## Contributing & Testing

To run the test suite locally:

```bash
# Set up virtual environment
python3 -m venv venv
source venv/bin/activate
pip install -e ".[dev]"

# Run tests (requires Docker for testcontainers)
pytest
```

## License

MIT
