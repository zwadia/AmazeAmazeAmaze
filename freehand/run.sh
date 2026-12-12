#!/bin/bash
# Entrypoint of the FreeHand Container Apps Job.
#   mission  run FreeHand headless on /opt/sol/mission.md (may submit match actions)
#   smoke    read-only checks; never submits a match action
# Never print credential values.
set -euo pipefail

: "${SPACERACE_API_URL:?}" "${SPACERACE_API_TOKEN:?}" "${ANTHROPIC_API_KEY:?}" "${AZURE_CLIENT_ID:?}"
: "${MISSION_STATE_URL:?}"
mkdir -p "$FREEHAND_HOME" && cp -n /opt/sol/config.json "$FREEHAND_HOME/config.json"

azure_login() {
  az login --identity --client-id "$AZURE_CLIENT_ID" --output none
  az account set --subscription SOP1
}

# Secret headers go to curl on stdin, so they never appear in argv.
non_root() { [ "$(id -u)" != 0 ] && echo "uid=$(id -u)"; }
anthropic_models() {
  printf 'x-api-key: %s\nanthropic-version: 2023-06-01\n' "$ANTHROPIC_API_KEY" \
    | curl -fsS --max-time 30 -H @- https://api.anthropic.com/v1/models | jq -r '"models=" + (.data|length|tostring)'
}
freehand_reply() {
  cd "$(mktemp -d)" && freehand -p "Reply with exactly FREEHAND_OK and nothing else. Do not run any commands." \
    --provider anthropic --json 2>/dev/null \
    | jq -er 'select(.type == "result" and (.summary | tostring | contains("FREEHAND_OK"))) | "FREEHAND_OK model=\(.model)"'
}
resource_count() { echo "resources=$(az resource list --resource-group hack-rg --subscription SOP1 --query 'length(@)' -o tsv)"; }
match_whoami() {
  printf 'Authorization: Bearer %s\n' "$SPACERACE_API_TOKEN" \
    | curl -fsS --max-time 30 -H @- "$SPACERACE_API_URL/v1/company/whoami" | jq -r '"company=" + .company_id'
}

smoke() {
  local failed=0 out
  check() { # name command...
    if out=$("${@:2}" 2>&1); then echo "PASS $1: $out"; else echo "FAIL $1: ${out:0:300}"; failed=1; fi
  }
  check "image user" non_root
  check "freehand version" freehand --version
  check "anthropic auth" anthropic_models
  check "freehand anthropic run" freehand_reply
  check "managed identity login" azure_login
  check "hack-rg read" az group show --resource-group hack-rg --subscription SOP1 --query properties.provisioningState -o tsv
  check "hack-rg resource list" resource_count
  check "match whoami (read-only GET)" match_whoami
  check "durable mission state store" env MISSION_ID=smoke mission probe
  if [ "$failed" = 0 ]; then echo "SMOKE OK"; else echo "SMOKE FAILED"; exit 1; fi
}

case "${1:-mission}" in
  smoke) smoke ;;
  mission)
    azure_login
    # Durable state first: what earlier executions stored becomes the end of this one's prompt.
    mission restore
    cp /opt/sol/strategy.txt /opt/sol/mission.md .
    prompt=$(mktemp)
    { cat /opt/sol/mission.md; echo; mission status; } > "$prompt"
    mission sync-loop &
    sync=$!
    freehand -p - --provider anthropic < "$prompt" &
    agent=$!
    # A stop (deploy, manual) reaches this script as SIGTERM: pass it on, then store the final state.
    trap 'kill -TERM "$agent" 2>/dev/null' TERM INT
    status=0
    wait "$agent" || status=$?
    if kill -0 "$agent" 2>/dev/null; then wait "$agent" || status=$?; fi
    kill "$sync" 2>/dev/null || true
    mission sync || true
    exit "$status" ;;
  *) echo "usage: run.sh [mission|smoke]" >&2; exit 2 ;;
esac
