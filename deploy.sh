#!/usr/bin/env bash
# Deploy re:Invent Concierge: the AgentCore Runtime agent, then the Lambda Web Function in front of it.
#
#   ./deploy.sh
#
# Any attendee with an AWS Builder ID can sign in.
set -euo pipefail

cd "$(dirname "$0")"
REGION="${AWS_REGION:-us-east-1}"
FUNCTION_NAME="${FUNCTION_NAME:-reinvent-concierge}"
STACK_NAME="${FUNCTION_NAME}-web"
EVENT_ID="${DEFAULT_EVENT_ID:-reinvent2026}"
NR_SECRET="${NEW_RELIC_SECRET:-reinvent-concierge/newrelic-license-key}"

# Account-specific files are gitignored. Render them from the committed templates the first time, using the
# account you are deploying to. Existing local copies are left untouched.
ACCOUNT_ID="$(aws sts get-caller-identity --query Account --output text)"
render() { sed -e "s/<AWS_ACCOUNT_ID>/$ACCOUNT_ID/g" -e "s/<AWS_REGION>/$REGION/g" "$1" > "$2"; }
[ -f agentcore/aws-targets.json ] || render agentcore/aws-targets.example.json agentcore/aws-targets.json
[ -f app/concierge/newrelic-secret-policy.json ] || render app/concierge/newrelic-secret-policy.example.json app/concierge/newrelic-secret-policy.json

# New Relic license key: kept only in Secrets Manager. On the first deploy, provide it once:
# typed at a hidden prompt, or as NEW_RELIC_LICENSE_KEY in the environment (CI). Enter skips monitoring.
echo "==> 0/4 New Relic license key"
if aws secretsmanager describe-secret --region "$REGION" --secret-id "$NR_SECRET" >/dev/null 2>&1; then
  echo "    using existing secret $NR_SECRET"
else
  NR_INPUT="${NEW_RELIC_LICENSE_KEY:-}"
  if [ -z "$NR_INPUT" ] && [ -t 0 ]; then
    read -rsp "    New Relic Ingest - License key (input hidden; Enter to deploy without monitoring): " NR_INPUT
    echo
  fi
  if [ -n "$NR_INPUT" ]; then
    NR_FILE="$(mktemp)"; chmod 600 "$NR_FILE"
    trap 'rm -f "$NR_FILE"' EXIT
    printf '%s' "$NR_INPUT" > "$NR_FILE"   # via a private file, so the key never appears in the process list
    aws secretsmanager create-secret --region "$REGION" --name "$NR_SECRET" \
      --description "New Relic license key for re:Invent Concierge" --secret-string "file://$NR_FILE" >/dev/null
    rm -f "$NR_FILE"
    echo "    stored in Secrets Manager as $NR_SECRET"
  else
    echo "    no key given: deploying without New Relic"
  fi
  unset NR_INPUT
fi

# Model choice: set MODEL_ID to override what agentcore.json says (default: Amazon Nova 2 Lite), e.g.
#   MODEL_ID=us.anthropic.claude-sonnet-5-5 ./deploy.sh
# The choice is written into agentcore/agentcore.json so later `agentcore deploy` runs keep it.
if [ -n "${MODEL_ID:-}" ]; then
  MODEL_ID="$MODEL_ID" python3 - <<'PY'
import json, os
path = "agentcore/agentcore.json"
with open(path) as f:
    spec = json.load(f)
model = os.environ["MODEL_ID"]
for rt in spec["runtimes"]:
    env = rt.setdefault("envVars", [])
    for e in env:
        if e["name"] == "MODEL_ID":
            e["value"] = model
            break
    else:
        env.append({"name": "MODEL_ID", "value": model})
with open(path, "w") as f:
    json.dump(spec, f, indent=2)
    f.write("\n")
PY
fi
echo "==> 1/4 Deploying the agent to AgentCore Runtime (model: $(python3 -c 'import json;print(next(e["value"] for r in json.load(open("agentcore/agentcore.json"))["runtimes"] for e in r.get("envVars",[]) if e["name"]=="MODEL_ID"))'))"
agentcore deploy --yes
RUNTIME_ARN="$(agentcore status --type agent --json | python3 -c '
import json, sys
def find(o):
    if isinstance(o, dict):
        for k, v in o.items():
            if isinstance(v, str) and ":runtime/" in v and v.startswith("arn:"):
                return v
            r = find(v)
            if r: return r
    elif isinstance(o, list):
        for v in o:
            r = find(v)
            if r: return r
print(find(json.load(sys.stdin)) or "")')"
[ -n "$RUNTIME_ARN" ] || { echo "Could not find the runtime ARN in 'agentcore status'"; exit 1; }
echo "    runtime: $RUNTIME_ARN"

echo "==> 2/4 Deploying web support resources (KMS key, DynamoDB table, execution role)"
aws cloudformation deploy --region "$REGION" --stack-name "$STACK_NAME" --template-file web/infra.yaml \
  --capabilities CAPABILITY_IAM --parameter-overrides FunctionName="$FUNCTION_NAME" --no-fail-on-empty-changeset
out() { aws cloudformation describe-stacks --region "$REGION" --stack-name "$STACK_NAME" --query "Stacks[0].Outputs[?OutputKey=='$1'].OutputValue" --output text; }
ROLE_ARN="$(out ExecutionRoleArn)"; TABLE="$(out TableName)"; KEY_ARN="$(out KmsKeyArn)"

echo "==> 3/4 Installing web dependencies"
(cd web && npm ci --omit=dev --no-audit --no-fund)

echo "==> 4/4 Deploying the Lambda Web Function"
# New Relic APM: the license key lives only in Secrets Manager; the AgentCore runtime reads it itself,
# the Web Function gets it as an (encrypted-at-rest) revision environment variable.
NR_ENV=()
if NR_KEY="$(aws secretsmanager get-secret-value --region "$REGION" --secret-id "$NR_SECRET" --query SecretString --output text 2>/dev/null)"; then
  NR_ENV=(
    --env "NEW_RELIC_LICENSE_KEY=$NR_KEY"
    --env "NEW_RELIC_APP_NAME=reinvent-concierge-web"
    --env "NODE_OPTIONS=--import newrelic/esm-loader.mjs --require newrelic"
    --env "NEW_RELIC_DISTRIBUTED_TRACING_ENABLED=true"
    --env "NEW_RELIC_DISTRIBUTED_TRACING_SAMPLER_ROOT=always_on"
    --env "NEW_RELIC_APPLICATION_LOGGING_FORWARDING_ENABLED=true"
    --env "NEW_RELIC_LABELS=service:reinvent-concierge;tier:web;platform:lambda-web-functions"
    --env "NEW_RELIC_LOG=stdout"
    --env "NEW_RELIC_LOG_LEVEL=info"
  )
  echo "    New Relic: enabled (secret $NR_SECRET)"
else
  echo "    New Relic: secret $NR_SECRET not found, deploying without APM"
fi
unset NR_KEY
aws lambda-web deploy --region "$REGION" --name "$FUNCTION_NAME" --code web --create \
  ${NR_ENV[@]+"${NR_ENV[@]}"} \
  --execution-role-arn "$ROLE_ARN" \
  --timeout-seconds 300 \
  --max-concurrency-per-environment 50 \
  --rate-limit 100 --max-environments 3 \
  --env "TABLE_NAME=$TABLE" --env "KMS_KEY_ID=$KEY_ARN" \
  --env "AGENT_RUNTIME_ARN=$RUNTIME_ARN" --env "AGENT_REGION=$REGION" \
  --env "DEFAULT_EVENT_ID=$EVENT_ID"

DOMAIN="$(aws lambda-web get-web-function-endpoint --region "$REGION" --function-name "$FUNCTION_NAME" --endpoint-name dev --query domainName --output text)"
echo
echo "re:Invent Concierge is live at: https://$DOMAIN"
