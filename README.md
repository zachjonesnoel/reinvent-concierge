# re:Invent Concierge

An AI concierge for AWS re:Invent built on the [AWS Events API](https://docs.aws.amazon.com/events/latest/devguide/what-is-events-api.html).
Ask about sessions, find more like the ones you like, get around the venues, plan a realistic day, and export it
as calendar invites (`.ics`) for Google, Outlook or Apple Calendar.

![Architecture](docs/architecture.png)

```
Browser (phone/laptop)
   │  HTTPS, opaque session cookie
   ▼
Lambda Web Function  (web/, Node.js 24)
   │  • chat UI + Builder ID sign-in (PKCE, paste-back)
   │  • tokens stored server-side: DynamoDB + KMS envelope encryption
   │  • refreshes the access token, streams chat (SSE)
   │  Authorization: Bearer <Builder ID access token>
   ▼
AgentCore Runtime  (app/concierge/, Python, Strands, Amazon Nova on Bedrock by default)
   │  • inbound JWT authorizer validates the Builder ID token
   │    (issuer: Events API Cognito pool, client 7vmom55m1qstvq8i71ph127bfq)
   │  • Authorization header allowlisted through to the agent
   ▼
api.awsevents.com  (catalog, your schedule, reservations, favorites)
```

## What the agent can do

| Tool | Purpose |
| --- | --- |
| `search_sessions` | Keyword search plus filters: day, venue, type, level, time window, speaker, reservable, not full |
| `get_session_details` | Abstract, speakers, tags, venue notes |
| `find_similar_sessions` | TF-IDF + tag-overlap similarity to a session you liked, or to interests you describe |
| `venue_guide` | The six 2026 venues (address, official map number, nearest Monorail station, tips, rooms in use) and step-by-step directions between any two places (walk / shuttle / Monorail) with Google and Apple Maps links |
| `navigation_guide` | A personal day guide page: schematic campus map with your route, leave-by times (with the 10-minute early-arrival rule), directions for every move, map links, venue cards. Opens from the chat; kept 14 days; printable/offline |
| `find_parties` | Evening events (parties, receptions, dinners, meetups) from the community list at [conferenceparties.com](https://conferenceparties.com/reinvent2026/), filtered by day, start time, keywords and venue, with RSVP links and directions from where you'll be. Party ids can go into `export_calendar` and `navigation_guide` |
| `check_itinerary` | Validates a plan: overlaps, too-tight transfers between venues, free gaps |
| `get_my_schedule` | Your reservations, favorites and personal time |
| `export_calendar` | `.ics` with sessions from a plan, and optionally your reservations/favorites/personal time |
| `add_favorites`, `remove_favorite`, `reserve_sessions`, `cancel_reservation`, `add_personal_time` | Schedule changes. The agent must get your explicit "yes" first |

The Events API has no server-side search, so the agent walks the full catalog once (cached for 20 minutes) and
searches it locally. A cached catalog is only served to a different attendee after a cheap access check with that
attendee's own token.

## Chat history

Every exchange is saved server-side per Builder ID (DynamoDB, KMS envelope-encrypted, kept 90 days), so chats follow
you between phone and laptop. The history drawer lists them; reloading the page reopens the chat you were in. When a
chat continues after its AgentCore session ended (30 minutes idle, or on another device), the web tier sends the last
20 messages and the agent resumes from them. Calendar files and navigation guides are tied to your Builder ID too and
kept 30 days. Links in the chat open in a new tab so the conversation stays put.

## Signing in (paste-back)

The Events API only accepts loopback redirect URIs (`http://localhost:8484-8489/callback`). Hosted callbacks,
including AgentCore Identity's, are rejected with `redirect_mismatch`. So the hosted app:

1. starts the authorization request with `redirect_uri=http://localhost:8489/callback` and keeps the PKCE verifier server-side;
2. you sign in with your Builder ID and your browser lands on that localhost address, which won't load. That's expected;
3. you paste that address into the app, which exchanges the code and stores the tokens encrypted.

Works on a phone too. The code is single-use, expires in about 5 minutes, and is useless without the verifier held by
the server. Refresh tokens last up to 30 days (or until the Builder ID session ends), after which you sign in again.
Note that the Events API docs describe sign-in as running on the attendee's machine; this hosted paste-back flow is
outside that documented usage.

Any attendee with an AWS Builder ID can sign in.

## Repository layout

| Path | What it is |
| --- | --- |
| `web/` | Lambda Web Function: chat UI, Builder ID sign-in, server-side sessions, SSE streaming to the agent |
| `app/concierge/` | AgentCore Runtime agent (Python, Strands): tools, schedule logic, calendar and guide generation |
| `agentcore/` | AgentCore project config (`agentcore.json`) and the CDK app that deploys it |
| `deploy.sh` | One-step deploy of the agent, the web support stack and the Lambda Web Function |
| `web/infra.yaml` | KMS key, DynamoDB table and execution role for the web tier |
| `MONITORING.md`, `newrelic-dashboard.json` | New Relic alerts and dashboard |
| `docs/` | Architecture diagram and a sample navigation guide |

## Deploy

Prereqs: AWS CLI v2 with `aws lambda-web` and credentials for the target account, AgentCore CLI (`agentcore`), Node.js 24,
`uv`, and Bedrock access to the model in `agentcore/agentcore.json` (`MODEL_ID`, default `us.amazon.nova-2-lite-v1:0`,
Amazon Nova 2 Lite).

The first run of `deploy.sh` writes two account-specific files from the committed `*.example` templates:
`agentcore/aws-targets.json` and `app/concierge/newrelic-secret-policy.json`. Both are gitignored. Existing copies are kept.

```bash
./deploy.sh
# or choose a different Bedrock model for this deploy:
MODEL_ID=us.anthropic.claude-sonnet-5-5 ./deploy.sh
```

This deploys the AgentCore Runtime (CDK, stack `AgentCore-reinventguide-default`), the web support stack
(`reinvent-concierge-web`: KMS key, DynamoDB table, execution role), and the Lambda Web Function
`reinvent-concierge`, then prints its URL.

Model choice: `./deploy.sh` uses the `MODEL_ID` in `agentcore/agentcore.json` (Nova by default). Set `MODEL_ID=...` when
running it to switch; the value is written back to `agentcore.json`. You can also edit `MODEL_ID` there and run
`agentcore deploy --yes`. Anthropic models (`us.anthropic.claude-*`) need Anthropic access enabled for your account in Bedrock.

## Local development

```bash
# Agent (port 8091), against a public catalog so no sign-in is needed
cd app/concierge && PORT=8091 uv run python main.py
# Web tier with an in-memory store and a dev-only sign-in shortcut
cd web && STORE=memory DEV_LOGIN=1 DEFAULT_EVENT_ID=Summit-NYC-2026 AGENT_URL=http://localhost:8091/invocations node index.js
# then POST /auth/dev-login from the page (e.g. in devtools) and reload http://localhost:3000
```

Tests: `cd web && npm test` (add `LIVE=1` to also check the OAuth server accepts the redirect URI) and
`cd app/concierge && uv run python tests/smoke_tools.py Summit-NYC-2026`.

Behind a TLS-inspecting proxy, point Python/Node at your system roots (`SSL_CERT_FILE`, `AWS_CA_BUNDLE`,
`NODE_EXTRA_CA_CERTS`).

## Security

- **Sign-in:** PKCE, with the verifier held server-side. Tokens are encrypted with a KMS data key (encryption context bound to the app) before they reach DynamoDB. The browser holds only an opaque `HttpOnly`, `Secure`, `SameSite=Lax` session cookie.
- **Requests:** cross-site POSTs are refused by an `Origin` check. Event ids and chat ids are validated before they reach the agent or the Events API. Event ids are percent-encoded in every Events API path.
- **Output:** the chat renderer escapes HTML before it formats Markdown, and links are limited to `https://`. Generated guide pages send a `default-src 'none'` CSP and never run scripts.
- **Agent:** the agent calls the Events API only as the signed-in attendee, using their own token. Schedule changes need an explicit "yes" in the chat.
- **Secrets:** the New Relic license key lives only in Secrets Manager. Nothing secret is committed. Local `.env` files are gitignored.
- **Known limits:** New Relic AI monitoring is set to record prompt and response content (`NEW_RELIC_AI_MONITORING_RECORD_CONTENT_ENABLED=true`). Turn it off in `agentcore/agentcore.json` if attendee chats shouldn't leave AWS. Evening events come from a third-party page and are treated as data, but the model could still be steered by them. Keep schedule changes behind the confirmation rule.

## Clean up

```bash
aws lambda-web delete-web-function --function-name reinvent-concierge
aws cloudformation delete-stack --stack-name reinvent-concierge-web
agentcore remove agent --name concierge && agentcore deploy --yes   # or delete stack AgentCore-reinventguide-default
```

## Caveats

- Evening events are scraped from a third-party, community-maintained page (cached 30 minutes). Many need an RSVP or invite, some hide the address until you register, and details change; the agent treats listing text strictly as data. If the site's layout changes, `find_parties` reports an error instead of returning partial data. Set `PARTIES_URL` to point elsewhere.

- Venue data follows the official re:Invent 2026 venues page and campus map. Transit times and walking steps are estimates written for this project; shuttle stop locations aren't published yet, so the guide points to onsite signage and the AWS Events app. The campus map in the guide is a schematic, not to scale.
- Seat availability is a coarse band and changes quickly. A reservation can fail per session (full, clash, closed).
- `agentcore/cdk` pins `aws-cdk-lib` to `2.273.0` because AgentCore CLI 0.19's bundled toolkit reads cloud assembly
  schema 54 at most. Unpin after upgrading the CLI (`npm install -g @aws/agentcore@latest`).
# reinvent-concierge
