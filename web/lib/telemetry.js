// New Relic APM for the web tier. The agent itself is preloaded through NODE_OPTIONS
// (`--import newrelic/esm-loader.mjs --require newrelic`, set by deploy.sh) so it can
// instrument http, fetch and the AWS SDK before they load. This module only exposes the
// API, and every call is a no-op where no license key is configured (local development).

import { createRequire } from 'node:module';

const require = createRequire(import.meta.url);
const nr = process.env.NEW_RELIC_LICENSE_KEY ? require('newrelic') : null;

export const enabled = Boolean(nr);

export function nameTransaction(name) {
  nr?.setTransactionName(name);
}

/** Drop the current transaction (static files, health checks) so it doesn't crowd out real requests. */
export function ignoreTransaction() {
  nr?.getTransaction().ignore();
}

export function addAttributes(attrs) {
  nr?.addCustomAttributes(attrs);
}

export function recordEvent(type, attrs) {
  nr?.recordCustomEvent(type, attrs);
}

/** W3C traceparent/tracestate + newrelic headers for the current transaction, to hand to the agent. */
export function traceHeaders() {
  if (!nr) return undefined;
  const headers = {};
  nr.getTransaction().insertDistributedTraceHeaders(headers);
  return Object.keys(headers).length ? headers : undefined;
}

/** Send buffered data before the environment goes away (Lambda allows about 1 second after SIGTERM). */
export function flush(timeout = 800) {
  return new Promise((resolve) => (nr ? nr.shutdown({ collectPendingData: true, timeout }, () => resolve()) : resolve()));
}
