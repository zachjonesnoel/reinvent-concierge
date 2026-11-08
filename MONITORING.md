# Monitoring re:Invent Concierge with New Relic

Two APM entities, one distributed trace per chat turn:

| Entity | Agent | What it sees |
| --- | --- | --- |
| `reinvent-concierge-web` | Node.js 14.x, preloaded with `NODE_OPTIONS=--import newrelic/esm-loader.mjs --require newrelic` | Web transactions per route, the AgentCore call, DynamoDB and KMS calls, the OAuth token endpoint, Node runtime (event loop, GC, heap), custom events `ConciergeChat` and `ConciergeEnvironment` |
| `reinvent-concierge-agent` | Python 14.x in the AgentCore runtime, AI monitoring on | The `/invocations` transaction, Strands agent and tool spans, Bedrock LLM calls (model, latency, tokens, prompts and responses), Events API and party-list calls (httpx) |

```
Browser
  └─ POST /api/chat                         reinvent-concierge-web
       ├─ DynamoDB GetItem / PutItem, KMS    (session, chat history)
       └─ External: bedrock-agentcore …/invocations
            └─ WebTransaction /invocations   reinvent-concierge-agent   (joins via traceparent, or the _trace copy in the body)
                 └─ Strands agent
                      ├─ LLM: Bedrock ConverseStream (one per model turn)
                      └─ Tool: search_sessions, venue_guide, find_parties, …
                           └─ External: api.awsevents.com / conferenceparties.com
```

Setup notes:

- The license key lives only in Secrets Manager (`reinvent-concierge/newrelic-license-key`). `deploy.sh` passes it
  to the Web Function revision; the AgentCore runtime reads it at start (its role has `GetSecretValue` on that one
  secret via `app/concierge/newrelic-secret-policy.json`).
- AgentCore's built-in OpenTelemetry wrapper is off (`instrumentation.enableOtel: false`) so the two tracers don't
  patch the same libraries. AgentCore's CloudWatch GenAI tracing is therefore off too; New Relic replaces it.
- AI monitoring records prompt and response content (`NEW_RELIC_AI_MONITORING_RECORD_CONTENT_ENABLED=true`). Your
  chats include your schedule; set it to `false` in `agentcore/agentcore.json` to keep only metadata and tokens.
- Sampling: every chat is traced in full (`distributed_tracing.sampler.root=always_on` on the web tier, and the
  agent follows its parent's decision). Static files, `/healthz` and AgentCore's `/ping` polls are ignored so they
  don't crowd out real requests. For a busier app, go back to adaptive sampling.
- The AgentCore SDK runs streaming entrypoints on a separate worker event loop. `nr_bootstrap.py` carries the
  request's transaction across (a middleware captures it, `bind_stream` re-enters it), otherwise Strands, tool and
  Bedrock calls would run outside any transaction and AI monitoring would record nothing.
- Python agent spans use `traceId` (not `trace.id`) when you query a trace by id.
- Web Functions keep an environment running between requests, so the agent's normal harvest cycle works. On
  scale-down Lambda allows about 1 second after `SIGTERM`; the server flushes the agent then. Data from an
  environment that dies abruptly can still be lost.

## What to watch, and why

### 1. The chat experience (web tier)

A chat turn is a long, streamed request, so transaction duration alone misleads (a good answer can take 30
seconds). `ConciergeChat` records one event per turn with the numbers that matter:

| Signal | NRQL | Why |
| --- | --- | --- |
| Time to first token | `FROM ConciergeChat SELECT percentile(time_to_first_token_ms, 50, 95) TIMESERIES` | What you feel on your phone. |
| Turn duration | `FROM ConciergeChat SELECT percentile(duration_ms, 50, 95) TIMESERIES` | Whole answer, tools included. |
| Failed turns | `FROM ConciergeChat SELECT percentage(count(*), WHERE error != '') TIMESERIES` | Agent unavailable, Bedrock errors, auth failures. |
| Tools per turn | `FROM ConciergeChat SELECT average(tool_calls), uniques(tools)` | Prompt or model regressions show up as tool loops. |
| Sign-in health | `FROM ConciergeChat SELECT percentage(count(*), WHERE auth_retried IS TRUE)` and `FROM Transaction SELECT count(*) WHERE appName = 'reinvent-concierge-web' AND name LIKE '%/auth/complete' FACET http.statusCode` | Expired Builder ID sessions, failed paste-backs. |
| Abandoned turns | `FROM ConciergeChat SELECT percentage(count(*), WHERE client_aborted IS TRUE)` | People giving up while waiting. |

### 2. The Web Function itself (new kind of Lambda)

A Web Function is a long-running Node server that Lambda scales by environments, not a function per invocation.
Watch it like a small server fleet:

| Signal | Where | Why |
| --- | --- | --- |
| Cold starts and startup time | `FROM ConciergeEnvironment SELECT count(*), percentile(startupMs, 95) TIMESERIES` | Each event is a new environment. Scale-to-zero means the first chat after a quiet spell pays this. |
| Event loop delay, heap, GC | APM → Node VMs | One event loop serves up to 50 concurrent requests per environment (`maxConcurrencyPerEnvironment`). Lag here delays every stream. |
| Memory | APM → Node VMs, and CloudWatch `EnvironmentMaxMemoryUsage` | Each environment has 2 GB, shared by all concurrent streams. |
| Concurrency | CloudWatch `EnvironmentConcurrentRequests` (Max) | Against the 50-per-environment setting. |
| Environments | CloudWatch `AWS/Lambda/Web/Usage` `EndpointActiveEnvironments` (Max) | Against `maxEnvironments` = 3. |
| Throttles | CloudWatch `EndpointRequestThrottles`, `EndpointActiveEnvironmentThrottles`, `AccountRequestThrottles` | 429s from the platform before your code runs: APM never sees them. |
| Platform 5xx | CloudWatch `HTTPResponseStatusClass5XX / ExecutedRequests` | Includes errors Lambda returns itself (timeouts, crashes). |
| Cost drivers | CloudWatch `EnvironmentCPUTime`, `EnvironmentActiveTime` (Sum) | Billing is CPU time plus memory over environment lifetime. |

The CloudWatch rows aren't in New Relic yet. Bring them in with the AWS CloudWatch Metric Streams integration
(it streams the `AWS/Lambda/Web` and `AWS/Lambda/Web/Usage` namespaces along with the rest), or alarm on them in
CloudWatch. These metrics are sparse: treat missing data as "not breaching".

### 3. The agent and the model (AI monitoring)

| Signal | NRQL | Why |
| --- | --- | --- |
| LLM calls, latency, errors by model | `FROM LlmChatCompletionSummary SELECT count(*), percentile(duration, 95), percentage(count(*), WHERE error IS TRUE) FACET response.model TIMESERIES` | Catches throttling and access problems, like this account's Bedrock Marketplace payment block. |
| Tokens | `FROM ConciergeChat SELECT sum(input_tokens), sum(output_tokens) FACET model TIMESERIES` | Cost. A simple turn already uses about 8,600 input tokens (system prompt, 15 tool definitions, tool results), and history resume adds up to 20 turns. New Relic's Bedrock hook doesn't read usage from the streaming Converse API, so the counts come from Strands (also on the agent transaction as `agent.input_tokens` and `agent.output_tokens`). |
| Tokens per conversation | `FROM ConciergeChat SELECT sum(total_tokens) FACET id LIMIT 20` | Finds runaway chats. |
| Tool calls and failures | `FROM LlmTool SELECT count(*), filter(count(*), WHERE error IS TRUE), percentile(duration, 95) FACET name` | Which tools the model leans on, which are slow and which fail. `input` and `output` hold the arguments and results. |
| Agent runs | `FROM LlmAgent SELECT count(*), percentile(duration, 95)` | One per turn, named `reinvent-concierge`. |
| Events API health | `FROM Span SELECT count(*), percentile(duration.ms, 95) WHERE appName = 'reinvent-concierge-agent' AND http.url LIKE '%api.awsevents.com%' FACET http.statusCode` | 401 means the token expired, 403 not registered, 429 throttled (quotas are per attendee per minute). |
| Party list | same, with `conferenceparties.com` | A third-party page that can change layout or go down. |
| Agent logs in context | Logs, filtered by `entity.name = 'reinvent-concierge-agent'` | Log forwarding is on, so errors link to the trace. |

## Alerts worth having

| Alert | Condition | Threshold |
| --- | --- | --- |
| Chat failures | `FROM ConciergeChat SELECT percentage(count(*), WHERE error != '')` | > 20% for 10 minutes |
| Slow first token | `FROM ConciergeChat SELECT percentile(time_to_first_token_ms, 95)` | > 15000 for 15 minutes |
| Model errors | `FROM LlmChatCompletionSummary SELECT count(*) WHERE error IS TRUE` | > 3 in 5 minutes |
| Events API auth failures | `FROM Span SELECT count(*) WHERE http.url LIKE '%api.awsevents.com%' AND http.statusCode IN (401, 403)` | > 5 in 10 minutes |
| Platform throttling (CloudWatch) | `EndpointActiveEnvironmentThrottles` or `EndpointRequestThrottles` Sum | > 0 for 5 minutes |
| Platform 5xx (CloudWatch) | `HTTPResponseStatusClass5XX` Sum | > 5 in 5 minutes |

Low traffic makes percentage alerts noisy: for a personal app, prefer counts, or add a minimum-volume filter.

## Dashboard

`newrelic-dashboard.json` holds the panels above for account 8237500, in NerdGraph `dashboardCreate` input format.
