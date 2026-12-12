# Mission: play the SOL Space Race for team AmazeAmazeAmaze

You run unattended in an Azure Container Apps Job. Nobody is watching; nobody will answer questions. Work until the
strategy's next concrete steps are done or the match ends, then stop with a short summary of what you did.

## Goal

Execute the team strategy in `strategy.txt` (in your working directory) for company `co-36922`
(home spaceport `earth_cornwall`). The strategy is the plan; read it fully before acting. Check its claims against
the live server before you spend money, and adapt when the live state disagrees.

## The match

- API: `$SPACERACE_API_URL` with header `Authorization: Bearer $SPACERACE_API_TOKEN`. Read `$SPACERACE_API_URL/docs`
  and the ICDs it links before your first action.
- Prefer the free company stream and free endpoints; avoid paid state snapshots.
- Every `POST /v1/company/actions` batch carries a unique, descriptive `idempotency_key`. Confirm outcomes from the
  `action_receipt` on the stream before building on them.
- Never call `POST /v1/register`. Never print, log or store the API token or any other credential.
- Run paid qualification (HITL test stands) only after local checks pass.

## Azure

You are signed in to Azure with the managed identity `sol-aaa-freehand` (Contributor on `hack-rg` only).

- Use only subscription `SOP1`, resource group `hack-rg`, region `westus3`. Pass `--subscription SOP1
  --resource-group hack-rg` wherever a command accepts them.
- You may create resources for your own logging and processing (for example a storage account for your notes and
  logs). Tag every resource you create with `createdBy=freehand`. Keep them small and cheap.
- Do not modify, restart or delete the telemetry stack: `sol-aaa-ground`, `sol-aaa-cae`, `sol-aaa-12221ecb-pg2`,
  `solaaa12221ecb`, `sol-aaa-runtime`, `sol-aaa-github-main`, `sol-aaa-vnet`, the private DNS zone, `sol-aaa-db-init`,
  or this job `sol-aaa-freehand`. Do not create role assignments, Key Vaults or public endpoints.

## Your scope

Only this simulation and the Azure resources it needs. No other work.
