#!/bin/bash
# Deploys infra/grafana.bicep (Grafana, the market recorder, the database-login job), then seeds the dashboards
# in grafana/dashboards/ through Grafana's API.
#
#   infra/deploy-grafana.sh                     add dashboards that Grafana does not have yet
#   infra/deploy-grafana.sh --reset-dashboards  also overwrite the ones it has with the repository's version
#
# Dashboards live in Grafana, where people and agents edit them, so a plain deploy never overwrites one.
# Passwords are read from files (mode 0600) in $SOL_SECRETS, default ~/.config/sol-aaa:
#   grafana-admin-password  postgres-admin-password  grafana-pg-password  market-pg-password
# After changing a database password, or on first deployment, also run:
#   az containerapp job start --subscription SOP1 -g hack-rg -n sol-aaa-grafana-dbgrant
set -euo pipefail
umask 077
cd "$(dirname "$0")/.."
secrets=${SOL_SECRETS:-$HOME/.config/sol-aaa}
reset=false
[[ "${1:-}" == --reset-dashboards ]] && reset=true
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

python3 grafana/build_dashboards.py
jq -n --rawfile admin "$secrets/grafana-admin-password" --rawfile postgres "$secrets/postgres-admin-password" \
  --rawfile grafana "$secrets/grafana-pg-password" --rawfile market "$secrets/market-pg-password" '
  def secret: {value: rtrimstr("\n")};
  {"$schema": "https://schema.management.azure.com/schemas/2019-04-01/deploymentParameters.json#",
   contentVersion: "1.0.0.0",
   parameters: {grafanaAdminPassword: ($admin | secret), postgresAdminPassword: ($postgres | secret),
                grafanaPgPassword: ($grafana | secret), marketPgPassword: ($market | secret)}}' > "$work/parameters.json"
url=$(az deployment group create --subscription SOP1 --resource-group hack-rg --name sol-aaa-grafana \
  --template-file infra/grafana.bicep --parameters "@$work/parameters.json" --only-show-errors \
  --query properties.outputs.grafanaUrl.value --output tsv)
echo "Deployed: $url"

# curl reads the credentials from a config file, so they never appear in argv.
printf 'user = "admin:%s"\n' "$(cat "$secrets/grafana-admin-password")" > "$work/curl"
api() { curl -sS --fail-with-body --max-time 30 -K "$work/curl" -H 'Content-Type: application/json' "$@"; }

for _ in $(seq 60); do
  [[ $(api "$url/api/org" 2>/dev/null | jq -r '.id // empty' 2>/dev/null) ]] && break
  sleep 5
done
for file in grafana/dashboards/*.json; do
  uid=$(jq -r .uid "$file")
  if $reset || ! api -o /dev/null "$url/api/dashboards/uid/$uid" 2>/dev/null; then
    jq '{dashboard: (. + {id: null}), overwrite: true}' "$file" | api -d @- "$url/api/dashboards/db" | jq -r '"Seeded \(.uid): \(.status)"'
  else
    echo "Kept $uid as it is in Grafana"
  fi
done
api -X PUT -d '{"homeDashboardUID": "sol-monitor"}' "$url/api/org/preferences" | jq -r .message
