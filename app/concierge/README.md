# re:Invent Concierge agent

The AgentCore Runtime agent (Python, Strands) behind the concierge web app. The web tier calls it with the attendee's
AWS Builder ID access token. The runtime's inbound JWT authorizer validates that token, and the tools call the AWS Events
API as that attendee.

## Layout

| File | What it does |
| --- | --- |
| `main.py` | Entrypoint (`@app.entrypoint`), system prompt, and the tools the model can call |
| `events_api.py` | Events API client. Ids are percent-encoded in paths. The attendee's token is only sent to `api.awsevents.com` |
| `catalog.py` | Session catalog (cached 20 minutes), keyword search and TF-IDF similarity |
| `venues.py` | Venue data, transit estimates and directions |
| `parties.py` | Evening events from the community list (cached 30 minutes) |
| `guide.py` | HTML navigation guide. All values are escaped |
| `ics.py` | iCalendar (RFC 5545) export |
| `nr_bootstrap.py` | New Relic setup. Must be imported before the other modules |
| `model/load.py` | Model selection |
| `tests/` | Smoke scripts that call the live Events API. No sign-in needed for the public event |

## Configuration

| Variable | Default | Purpose |
| --- | --- | --- |
| `MODEL_ID` | `us.amazon.nova-2-lite-v1:0` | Bedrock model. Set in `agentcore/agentcore.json` |
| `DEFAULT_EVENT_ID` | `reinvent2026` | Event used when the request names none |
| `ALLOWED_SUBJECTS` | unset (open to any Builder ID) | Optional comma-separated Builder ID `sub` values allowed to use the agent |
| `EVENTS_API_BASE` | `https://api.awsevents.com` | Events API base URL |
| `PARTIES_URL` | conferenceparties.com re:Invent 2026 page | Source for evening events |
| `NEW_RELIC_LICENSE_KEY_SECRET` | set by `agentcore.json` | Secrets Manager id for the New Relic key. Unset means monitoring is off |

## Run locally

```bash
uv sync
PORT=8091 uv run python main.py
# in another terminal
curl -s localhost:8091/invocations -H 'Content-Type: application/json' \
  -d '{"prompt": "What should I see on Tuesday about serverless?", "eventId": "reinvent2026"}'
```

Smoke tests (they call the live catalog):

```bash
uv run python tests/smoke_tools.py Summit-NYC-2026
uv run python tests/smoke_parties.py
uv run python tests/smoke_guide.py
```

Behind a TLS-inspecting proxy, point Python at your system roots with `SSL_CERT_FILE` or `AWS_CA_BUNDLE`.
