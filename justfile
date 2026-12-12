# Follow the FreeHand job's logs: every running execution merged into one stream, or only the one named (e.g. `just logs sol-aaa-freehand-oxx5alz`)
logs execution="":
    #!/usr/bin/env bash
    set -euo pipefail
    sub=$(az account show --subscription SOP1 --query id -o tsv)
    base="https://management.azure.com/subscriptions/$sub/resourceGroups/hack-rg/providers/Microsoft.App/jobs/sol-aaa-freehand"
    api="api-version=2024-10-02-preview"
    executions="{{execution}}"
    backlog=200
    if [ -z "$executions" ]; then
      # Finished executions keep no logs, so only running ones can be followed.
      executions=$(az rest --method get --url "$base/executions?$api" \
        --query "sort_by(value[?properties.status=='Running'], &properties.startTime)[].name" -o tsv)
      [ -n "$executions" ] || { echo "No execution is running, and finished ones keep no logs." >&2; exit 1; }
      backlog=20
    fi
    tok=$(az rest --method post --url "$base/getAuthToken?$api" --query properties.token -o tsv)
    trap 'trap - INT TERM; kill 0' INT TERM
    following=0
    for ex in $executions; do
      rep=$(az rest --method get --url "$base/executions/$ex/replicas?$api" --query "value[0].name" -o tsv)
      [ -n "$rep" ] || { echo "No replica for $ex: it has finished and its logs are gone." >&2; continue; }
      # Each line is prefixed with the execution's suffix, e.g. [i56z5tz].
      tag=${ex##*-}
      echo "Following $ex as [$tag]" >&2
      printf 'Authorization: Bearer %s\n' "$tok" | curl -sSN -H @- \
        "https://westus3.azurecontainerapps.dev/subscriptions/$sub/resourceGroups/hack-rg/jobs/sol-aaa-freehand/executions/$ex/replicas/$rep/containers/freehand/logstream?follow=true&output=text&tailLines=$backlog" \
        | sed -u "s/^/[$tag] /" &
      following=$((following + 1))
    done
    [ "$following" -gt 0 ] || exit 1
    echo "Ctrl-C to stop." >&2
    wait
