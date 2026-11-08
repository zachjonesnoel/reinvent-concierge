// Calls the AgentCore Runtime with the attendee's Builder ID access token.
// The runtime's inbound JWT authorizer validates it (issuer = the Events API's
// Cognito pool, client_id = the shared public client), so no AWS credentials are
// involved on this hop. Responses stream back as server-sent events.

import { traceHeaders } from './telemetry.js';

const REGION = process.env.AGENT_REGION || process.env.AWS_REGION || 'us-east-1';
const RUNTIME_ARN = process.env.AGENT_RUNTIME_ARN;
const LOCAL_URL = process.env.AGENT_URL; // e.g. http://localhost:8091/invocations for local dev

function invocationUrl() {
  if (LOCAL_URL) return LOCAL_URL;
  if (!RUNTIME_ARN) throw new Error('AGENT_RUNTIME_ARN is not configured');
  return `https://bedrock-agentcore.${REGION}.amazonaws.com/runtimes/${encodeURIComponent(RUNTIME_ARN)}/invocations?qualifier=DEFAULT`;
}

export class AgentAuthError extends Error {}

/** Yields parsed events from the agent: {type: 'text'|'tool'|'calendar'|'error'|'done', ...}. */
export async function* invokeAgent({ accessToken, runtimeSessionId, prompt, history, eventId, signal }) {
  const resp = await fetch(invocationUrl(), {
    method: 'POST',
    signal,
    headers: {
      Authorization: `Bearer ${accessToken}`,
      'Content-Type': 'application/json',
      Accept: 'text/event-stream',
      'X-Amzn-Bedrock-AgentCore-Runtime-Session-Id': runtimeSessionId,
    },
    // Trace context also travels in the body, in case AgentCore doesn't forward trace headers to the container.
    body: JSON.stringify({ prompt, ...(eventId && { eventId }), ...(history?.length && { history }), _trace: traceHeaders() }),
  });
  if (resp.status === 401 || resp.status === 403) {
    const detail = await resp.text().catch(() => '');
    throw new AgentAuthError(`AgentCore rejected the token (${resp.status}) ${detail.slice(0, 200)}`);
  }
  if (!resp.ok || !resp.body) {
    const detail = await resp.text().catch(() => '');
    throw new Error(`AgentCore returned ${resp.status}: ${detail.slice(0, 300)}`);
  }

  const decoder = new TextDecoder();
  let buffer = '';
  for await (const chunk of resp.body) {
    buffer += decoder.decode(chunk, { stream: true });
    let idx;
    while ((idx = buffer.indexOf('\n')) >= 0) {
      const line = buffer.slice(0, idx).replace(/\r$/, '');
      buffer = buffer.slice(idx + 1);
      if (!line.startsWith('data:')) continue;
      const payload = line.slice(5).trim();
      if (!payload) continue;
      let event;
      try {
        event = JSON.parse(payload);
      } catch {
        event = payload;
      }
      yield typeof event === 'string' ? { type: 'text', data: event } : event;
    }
  }
}
