"""Start the New Relic Python agent. Import this module before anything else in main.py.

The agent must install its import hooks before strands, botocore or httpx are
imported, or those libraries go uninstrumented (no AI monitoring, no external
spans). The license key isn't needed for that step, only for connecting, so we
initialize first and then read the key from Secrets Manager (the runtime's role
is granted GetSecretValue on that one secret via additionalPolicies).

Configuration comes from NEW_RELIC_* environment variables (see agentcore.json).
With neither NEW_RELIC_LICENSE_KEY nor NEW_RELIC_LICENSE_KEY_SECRET set (local
development), the agent stays off.
"""

from __future__ import annotations

import logging
import os

log = logging.getLogger(__name__)

SECRET_ID = os.environ.get("NEW_RELIC_LICENSE_KEY_SECRET")
ENABLED = bool(os.environ.get("NEW_RELIC_LICENSE_KEY") or SECRET_ID)

if ENABLED:
    import newrelic.agent

    newrelic.agent.initialize()

    if not os.environ.get("NEW_RELIC_LICENSE_KEY"):
        try:
            import boto3
            from newrelic.core.config import default_host

            key = boto3.client("secretsmanager").get_secret_value(SecretId=SECRET_ID)["SecretString"].strip()
            settings = newrelic.agent.global_settings()
            settings.license_key = key
            settings.host = default_host(key)  # EU keys use a different collector
        except Exception:  # never let monitoring stop the agent from starting
            log.exception("New Relic license key unavailable; monitoring disabled")
            ENABLED = False

    if ENABLED:
        newrelic.agent.register_application(timeout=5.0)


def annotate(event_id: str, session_id: str | None, tools: list[str] | None = None,
             usage: dict | None = None, model_id: str | None = None) -> None:
    """Attach request context to the current transaction; llm.* attributes also land on AI monitoring events."""
    if not ENABLED:
        return
    import newrelic.agent

    attrs = [("event.id", event_id), ("llm.conversation_id", session_id or "local")]
    if tools is not None:
        attrs += [("agent.tool_calls", len(tools)), ("agent.tools", ",".join(sorted(set(tools)))[:255])]
    if usage:
        attrs += [("agent.input_tokens", usage.get("inputTokens", 0)), ("agent.output_tokens", usage.get("outputTokens", 0)),
                  ("agent.total_tokens", usage.get("totalTokens", 0)), ("agent.model", model_id or "unknown")]
    newrelic.agent.add_custom_attributes(attrs)


def continue_trace(headers: dict | None) -> None:
    """Join the web tier's distributed trace from headers it put in the payload.

    AgentCore may not forward traceparent/newrelic HTTP headers to the container, so the web tier
    also sends them in the request body. If the headers did arrive, the agent has already accepted
    them and this call is a no-op.
    """
    if not ENABLED or not isinstance(headers, dict):
        return
    import newrelic.agent

    clean = {k: str(v) for k, v in headers.items() if k.lower() in ("traceparent", "tracestate", "newrelic")}
    if clean:
        newrelic.agent.accept_distributed_trace_headers(clean, transport_type="HTTPS")


# ---- Keeping the request's transaction across the AgentCore SDK's worker loop -------------------
#
# BedrockAgentCoreApp runs async-generator entrypoints on a separate worker event loop in another
# thread. New Relic tracks the active transaction per thread/task, so without help every Strands,
# tool and Bedrock call would run outside the /invocations transaction (no spans, no AI events).
# The SDK does copy contextvars into the worker, so a middleware stores the request's trace in one
# and bind_stream() re-enters it around each step of the stream.

import contextvars

_request_trace: contextvars.ContextVar = contextvars.ContextVar("nr_request_trace", default=None)


class TraceCaptureMiddleware:
    """ASGI middleware: remember the current trace for the worker loop, and drop health-check noise."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if not ENABLED or scope.get("type") != "http":
            return await self.app(scope, receive, send)
        import newrelic.agent
        from newrelic.api.time_trace import current_trace

        if scope.get("path") == "/ping":
            newrelic.agent.ignore_transaction()  # AgentCore polls this constantly
            return await self.app(scope, receive, send)
        token = _request_trace.set(current_trace())
        try:
            return await self.app(scope, receive, send)
        finally:
            _request_trace.reset(token)


async def bind_stream(agen):
    """Iterate an async generator with each step running inside the request's New Relic transaction."""
    trace = _request_trace.get() if ENABLED else None
    if trace is None:
        async for item in agen:
            yield item
        return
    from newrelic.core.context import ContextOf

    iterator = agen.__aiter__()
    while True:
        with ContextOf(trace=trace, strict=False):
            try:
                item = await iterator.__anext__()
            except StopAsyncIteration:
                return
        yield item
