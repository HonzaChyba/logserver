/**
 * logserver-client — CommonJS wrapper.
 *
 * This file dynamically imports the ESM module so that CommonJS consumers
 * can `require('logserver-client')`.  Because the import is async, the
 * recommended pattern is:
 *
 *   const { createLogger } = await import('logserver-client');
 *
 * Or use the promise-based helper exposed below:
 *
 *   const { createLogger } = require('logserver-client');
 *   // createLogger is available synchronously after Node ≥ 22 with require(esm)
 */

'use strict';

// Node 22+ supports require(esm) natively.
// For older versions we re-export via a dynamic import wrapper.
let _mod;

try {
    // Attempt synchronous require of the ESM module (Node >= 22)
    _mod = require('./index.mjs');
} catch {
    // Fallback: not supported — consumers should use dynamic import instead.
    _mod = null;
}

if (_mod) {
    module.exports = _mod;
} else {
    // Provide an async loader for older Node versions.
    module.exports = {
        async load() {
            const m = await import('./index.mjs');
            return m;
        },
    };
}
