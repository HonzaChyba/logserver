# Debugging with log PostgreSQL server

I deployed a PosgreSQL server where are logs from each session of the app stored. Use this database when debugging the app. When ever your are debugging some issue,
use the PostgreSQL MCP server "@ahmetkca/mcp-server-postgres" running under the name logserver-db to access the logs. Below

## Tips for Agents

1. **Always filter by `project`** — this is the most important filter for
   multi-tenant log queries. Project name is defined in the .env file. 
2. **Use `session_id`** to narrow down to a specific execution run. The session_id is generated as a UUID4 every time the app starts. You can find it in the terminal logs by looking for the `[logserver-client]` prefix. If it's not in the logs, you can infer the latest session from the database. 
3. **The `metadata` column is JSONB** — use `@>` for containment queries,
   `->` / `->>` for key access.
4. **Results are indexed** — queries filtering on `project`, `session_id`,
   `severity`, and `client_timestamp` will be fast.
5. **Timestamps are `TIMESTAMPTZ`** — always use timezone-aware timestamps
   in queries (e.g., `NOW()`, ISO 8601 strings with offset).
6. **Traceability Workflow:**
   - **`component`** usually corresponds to a source file or module path (e.g., `src.auth.login`). Use this to know where to look.
   - **`program_version`** usually contains a Git commit hash (e.g., `8f3a3c1`). If you are investigating an old log, use `git checkout <version>` to see the exact code that was running.


## Database Schema Reference

The `logs` table has the following structure:

| Column             | Type           | Description                              |
|--------------------|----------------|------------------------------------------|
| `id`               | `BIGSERIAL`    | Auto-incrementing primary key            |
| `project`          | `VARCHAR(128)` | Project or application identifier        |
| `session_id`       | `VARCHAR(128)` | Session or execution run identifier      |
| `client_timestamp` | `TIMESTAMPTZ`  | When the log was generated (client-side) |
| `received_at`      | `TIMESTAMPTZ`  | When the server received the log         |
| `program_version`  | `VARCHAR(64)`  | Application version string               |
| `component`        | `VARCHAR(128)` | Module, component, or context            |
| `severity`         | `log_severity` | ENUM: DEBUG, INFO, WARNING, ERROR, CRITICAL |
| `log_message`      | `TEXT`         | The log message content                  |
| `stack_trace`      | `TEXT`         | Exception stack trace (if any)           |
| `metadata`         | `JSONB`        | Arbitrary key-value metadata             |

### Indexes

- `ix_logs_project_time` — `(project, client_timestamp DESC)`
- `ix_logs_session_time` — `(session_id, client_timestamp DESC)`
- `ix_logs_project_sev_time` — `(project, severity, client_timestamp DESC)`
- `ix_logs_metadata_gin` — GIN index on `metadata` for JSONB queries


## Example Ready-to-Use SQL Queries

Once the MCP server is connected, you can run these queries directly.

### Show all ERROR logs from a project in the most recent session

```sql
SELECT
    client_timestamp,
    severity,
    component,
    log_message,
    stack_trace
FROM logs
WHERE project = 'my-app'
  AND severity = 'ERROR'
  AND session_id = (
      SELECT session_id
      FROM logs
      WHERE project = 'my-app'
      ORDER BY client_timestamp DESC
      LIMIT 1
  )
ORDER BY client_timestamp ASC;
```

### Show all logs from a specific session ordered by timestamp

```sql
SELECT
    client_timestamp,
    severity,
    component,
    log_message,
    stack_trace,
    metadata
FROM logs
WHERE session_id = 'YOUR_SESSION_ID'
ORDER BY client_timestamp ASC;
```

### Show the most recent sessions for a project

```sql
SELECT
    session_id,
    MIN(client_timestamp) AS started_at,
    MAX(client_timestamp) AS ended_at,
    COUNT(*)              AS log_count,
    COUNT(*) FILTER (WHERE severity = 'ERROR')    AS errors,
    COUNT(*) FILTER (WHERE severity = 'CRITICAL') AS criticals
FROM logs
WHERE project = 'my-app'
GROUP BY session_id
ORDER BY started_at DESC
LIMIT 10;
```


### Search logs by metadata (JSONB)

```sql
-- Find logs where metadata contains a specific key/value
SELECT client_timestamp, severity, log_message, metadata
FROM logs
WHERE project = 'my-app'
  AND metadata @> '{"user_id": "u-42"}'
ORDER BY client_timestamp DESC
LIMIT 20;
```
