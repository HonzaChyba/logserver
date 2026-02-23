# JavaScript Client — `logserver-client`

The JavaScript client enables your applications to seamlessly send structured logs to the Unified Logging Server. It wraps standard console methods for dual output (console + HTTP) and degrades gracefully.

## Installation

The client natively supports installation via a Git path with `npm` (npm v8.x+):

```bash
# Install via git subdirectory using npm
npm install git+https://github.com/organization/logserver.git#path:clients/javascript
```

*Note: Replace `organization/logserver.git` with your remote repository URL. The `#path:clients/javascript` syntax requires modern npm versions.*

## Basic Usage (ESM)

The client supports both ESM and CommonJS.

```javascript
import { createLogger } from 'logserver-client';

const logger = createLogger({
    url: 'http://localhost:8089',
    project: 'my-app',
    programVersion: '1.0.0',
});

logger.debug('Initialising application');
logger.info('Server started on port 3000');
logger.warn('High memory usage detected');
logger.error('Failed to fetch configuration');
logger.critical('Fatal error — shutting down');

// Always flush on exit
await logger.flush();
logger.close();
```

## Basic Usage (CommonJS)

```javascript
const { createLogger } = require('logserver-client');

const logger = createLogger({
    url: 'http://localhost:8089',
    project: 'my-app',
    programVersion: '1.0.0',
});

logger.info('Application started');
```

## Configuration Options

| Parameter        | Type     | Default           | Description |
|------------------|----------|-------------------|-------------|
| `url`            | `string` | *(required)*      | Base URL of the log server |
| `project`        | `string` | *(required)*      | Project identifier |
| `sessionId`      | `string` | auto UUID          | Session identifier |
| `programVersion` | `string` | `undefined`       | Version of the host application |
| `component`      | `string` | `undefined`       | Default component name |
| `batchSize`      | `number` | `50`              | Entries to accumulate before flushing |
| `flushInterval`  | `number` | `5000`            | Max milliseconds between auto-flushes |

## Custom Metadata

```javascript
logger.info('User login successful', {
    user_id: 'u-99',
    ip: '10.0.0.42',
    tags: ['auth', 'login'],
});
```

## Available Methods

| Method       | Severity    |
|-------------|-------------|
| `logger.debug()`    | `DEBUG`     |
| `logger.info()`     | `INFO`      |
| `logger.warn()`     | `WARNING`   |
| `logger.error()`    | `ERROR`     |
| `logger.critical()` | `CRITICAL`  |
| `logger.flush()`    | *(manual flush)* |
| `logger.close()`    | *(cleanup)* |

## Session ID Auto-Printing

The logger automatically prints the `sessionId` to the console upon initialization and closure:

```text
[logserver-client] Session started: 58675793-f90b-4444-9505-b40e2f6cfe23
...
[logserver-client] Session ended: 58675793-f90b-4444-9505-b40e2f6cfe23
```

## Graceful Degradation

If the log server is unreachable, the client will:
- Emit a **one-time warning** to `console.error`.
- Continue logging to the **console only**.
- **Never block** the host application (uses non-awaited `fetch`).
- **Never throw exceptions**.

---

## Best Practices: Traceability

To maximize the effectiveness of AI agents during debugging, follow these two conventions:

### 1. Component = Source File (or Module)

Always identify *where* a log originated. This allows agents to immediately jump to the correct file. Set the `component` via the configuration or when instantiating local instances.

```javascript
const logger = createLogger({ ..., component: 'auth-service' });
```

### 2. Version = Git Commit Hash

By using the Git commit hash as the `programVersion`, the agent can checkout the exact state of the code that produced the log. 

If running in a Node context, use `dotenv` to load the version:
```javascript
import { createLogger } from 'logserver-client';
import dotenv from 'dotenv';
dotenv.config();

const logger = createLogger({
    // ...
    programVersion: process.env.PROGRAM_VERSION || "unknown",
});
```

*Tip: A small script, typically running as a git-hook or start script, should automatically write `PROGRAM_VERSION=$(git rev-parse --short HEAD)` to the target project's `.env` file.*

---

## Express.js Integration

```javascript
import { createLogger } from 'logserver-client';

const logger = createLogger({
    url: 'http://localhost:8089',
    project: 'my-express-app',
    programVersion: '1.0.0',
});

// Use in middleware
app.use((req, res, next) => {
    logger.info(`${req.method} ${req.path}`, {
        ip: req.ip,
        userAgent: req.headers['user-agent'],
    });
    next();
});

// Flush on shutdown
process.on('SIGTERM', async () => {
    await logger.flush();
    logger.close();
    process.exit(0);
});
```
