#!/usr/bin/env node
/**
 * Sample JavaScript script demonstrating the logserver-client library.
 *
 * Usage:
 *   node samples/js_demo.js [--url URL]
 *
 * The script emits log messages at all severity levels, including one
 * with custom metadata.
 */

import { createLogger } from '../clients/javascript/index.mjs';

const url = process.argv.includes('--url')
    ? process.argv[process.argv.indexOf('--url') + 1]
    : 'http://localhost:8089';

const logger = createLogger({
    url,
    project: 'js-demo',
    programVersion: '1.0.0',
    component: 'demo-script',
    batchSize: 10,
    flushInterval: 2000,
});

// ── Emit some logs ──────────────────────────────────────────────

logger.debug('Application initialising — debug level');
logger.info('Application started successfully');
logger.warn('Memory usage is above 80%');
logger.error('Failed to fetch remote configuration');
logger.critical('Unexpected fatal error — shutting down');

// Log with custom metadata
logger.info('User login successful', {
    user_id: 'u-99',
    ip: '10.0.0.42',
    tags: ['auth', 'login'],
});

// Flush and close
await logger.flush();
logger.close();

console.log('\n✅ JavaScript demo complete — check the log server for entries.');
