# Follow the FreeHand job's logs: the newest running execution, or the one named (e.g. `just logs sol-aaa-freehand-oxx5alz`)
logs execution="":
    #!/usr/bin/env bash
    set -euo pipefail
    sub=$(az account show --subscription SOP1 --query id -o tsv)
    base="https://management.azure.com/subscriptions/$sub/resourceGroups/hack-rg/providers/Microsoft.App/jobs/sol-aaa-freehand"
    api="api-version=2024-10-02-preview"
    ex="{{execution}}"
    if [ -z "$ex" ]; then
      # Finished executions keep no logs, so only running ones can be followed.
      running=$(az rest --method get --url "$base/executions?$api" \
        --query "reverse(sort_by(value[?properties.status=='Running'], &properties.startTime))[].name" -o tsv)
      [ -n "$running" ] || { echo "No execution is running, and finished ones keep no logs." >&2; exit 1; }
      ex=$(head -n1 <<<"$running")
      others=$(tail -n +2 <<<"$running" | tr '\n' ' ')
      [ -z "$others" ] || echo "Also running (pass one as the argument to follow it): $others" >&2
    fi
    rep=$(az rest --method get --url "$base/executions/$ex/replicas?$api" --query "value[0].name" -o tsv)
    [ -n "$rep" ] || { echo "No replica for $ex: it has finished and its logs are gone." >&2; exit 1; }
    echo "Following $ex ($rep). Ctrl-C to stop." >&2
    tok=$(az rest --method post --url "$base/getAuthToken?$api" --query properties.token -o tsv)
    printf 'Authorization: Bearer %s\n' "$tok" | curl -sSN -H @- \
      "https://westus3.azurecontainerapps.dev/subscriptions/$sub/resourceGroups/hack-rg/jobs/sol-aaa-freehand/executions/$ex/replicas/$rep/containers/freehand/logstream?follow=true&output=text&tailLines=200"
