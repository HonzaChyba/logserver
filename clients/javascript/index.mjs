/**
 * logserver-client — JavaScript logging transport for the Unified Logging Server.
 *
 * Features:
 *   • Dual output: wraps console methods AND sends logs to the server via HTTP POST.
 *   • Fire-and-forget: uses non-awaited fetch, never blocks the host application.
 *   • Graceful degradation: catches errors, emits a one-time warning, falls back to console-only.
 *   • Batch support: accumulates entries and flushes at configurable intervals or buffer sizes.
 *
 * Usage (ESM):
 *   import { createLogger } from 'logserver-client';
 *
 *   const logger = createLogger({
 *     url: 'http://localhost:8089',
 *     project: 'my-app',
 *     programVersion: '1.0.0',
 *   });
 *
 *   logger.info('Application started');
 *   logger.error('Something went wrong', { userId: 42 });
 *
 *   // Before exit:
 *   await logger.flush();
 *   logger.close();
 */

import { randomUUID } from 'node:crypto';

const SEVERITY_MAP = {
    debug: 'DEBUG',
    info: 'INFO',
    warn: 'WARNING',
    error: 'ERROR',
    critical: 'CRITICAL',
};

/**
 * Create a logger instance.
 *
 * @param {Object} options
 * @param {string} options.url         - Base URL of the log server (e.g. "http://localhost:8089").
 * @param {string} options.project     - Project identifier.
 * @param {string} [options.sessionId] - Session identifier (auto-generated if omitted).
 * @param {string} [options.programVersion] - Version string of the host application.
 * @param {string} [options.component] - Default component name.
 * @param {number} [options.batchSize=50]      - Max entries before auto-flush.
 * @param {number} [options.flushInterval=5000] - Auto-flush interval in ms.
 * @returns {Object} logger with debug, info, warn, error, critical, flush, close methods.
 */
export function createLogger(options) {
    const {
        url,
        project,
        sessionId = randomUUID(),
        programVersion = null,
        component = null,
        batchSize = 50,
        flushInterval = 5000,
    } = options;

    const baseUrl = url.replace(/\/+$/, '');
    let buffer = [];
    let warned = false;
    let closed = false;
    let timer = null;
    console.log(`[logserver-client] Session started: ${sessionId}`);

    // ── Internal helpers ──────────────────────────────────────────

    function buildEntry(severity, message, metadata) {
        const entry = {
            project,
            session_id: sessionId,
            client_timestamp: new Date().toISOString(),
            severity,
            log_message: typeof message === 'string' ? message : JSON.stringify(message),
        };
        if (programVersion) entry.program_version = programVersion;
        if (component) entry.component = component;
        if (metadata && typeof metadata === 'object') entry.metadata = metadata;
        return entry;
    }

    async function sendBatch(entries) {
        if (!entries.length) return;
        try {
            const res = await fetch(`${baseUrl}/logs/batch`, {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({ entries }),
            });
            if (!res.ok && !warned) {
                warned = true;
                console.error(
                    `[logserver-client] WARNING: server returned ${res.status}. Falling back to console-only.`
                );
            }
        } catch (err) {
            if (!warned) {
                warned = true;
                console.error(
                    `[logserver-client] WARNING: could not reach log server at ${baseUrl}: ${err.message}. Falling back to console-only.`
                );
            }
        }
    }

    function scheduleFlush() {
        if (timer || closed) return;
        timer = setTimeout(() => {
            timer = null;
            flush();
        }, flushInterval);
    }

    function enqueue(entry) {
        buffer.push(entry);
        if (buffer.length >= batchSize) {
            flush();
        } else {
            scheduleFlush();
        }
    }

    // ── Public API ────────────────────────────────────────────────

    function log(level, message, metadata) {
        const severity = SEVERITY_MAP[level] || 'INFO';

        // Console output (always)
        const consoleFn = level === 'critical' ? console.error : (console[level] || console.log);
        if (metadata) {
            consoleFn(`[${severity}] ${message}`, metadata);
        } else {
            consoleFn(`[${severity}] ${message}`);
        }

        // Queue for server delivery
        if (!closed) {
            enqueue(buildEntry(severity, message, metadata));
        }
    }

    function flush() {
        if (timer) {
            clearTimeout(timer);
            timer = null;
        }
        if (buffer.length === 0) return Promise.resolve();
        const batch = buffer;
        buffer = [];
        return sendBatch(batch);
    }

    function close() {
        closed = true;
        if (timer) {
            clearTimeout(timer);
            timer = null;
        }
        console.log(`[logserver-client] Session ended: ${sessionId}`);
    }

    return {
        debug: (msg, meta) => log('debug', msg, meta),
        info: (msg, meta) => log('info', msg, meta),
        warn: (msg, meta) => log('warn', msg, meta),
        error: (msg, meta) => log('error', msg, meta),
        critical: (msg, meta) => log('critical', msg, meta),
        flush,
        close,
        /** Expose for testing */
        get sessionId() { return sessionId; },
    };
}
