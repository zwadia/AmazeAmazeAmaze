# Azure resource group `hack-rg` reference

The FreeHand agent runs on the host as Gavin's user. It uses Gavin's `az login` session, so it has the same Azure access that he does.

## Scope

| Property | Value |
| --- | --- |
| Subscription | `SOP1` |
| Resource group | `hack-rg` |
| Region | `westus3` |
| Principal | Gavin's Entra guest user. Get its object ID with `az ad signed-in-user show --query id -o tsv`. |
| Access outside `hack-rg` | None. The principal cannot create resource groups, register resource providers, or create subscription budgets. |

## Role assignments on `hack-rg`

| Role | Grants |
| --- | --- |
| Owner | Create, update, and delete any resource whose provider is registered (see the next section). List keys and connection strings. Assign roles within `hack-rg`. Push to and pull from `solaaa12221ecb`, which uses legacy (non-ABAC) registry permissions. |
| Storage Blob Data Contributor | Read and write blobs with `--auth-mode login` |
| Storage Queue Data Contributor | Send, receive, and delete queue messages with `--auth-mode login` |
| Storage Table Data Contributor | Read and write table entities with `--auth-mode login` |
| Storage File Data Privileged Contributor | Read and write Azure Files shares with Entra auth |
| Cognitive Services OpenAI Contributor | Call Azure OpenAI deployments with Entra auth |
| Cognitive Services User | Call other Azure AI Services endpoints with Entra auth |
| Azure Kubernetes Service RBAC Cluster Admin | Act as cluster admin in AKS clusters that use Azure RBAC |
| Virtual Machine Administrator Login | Log in to VMs as administrator with Entra ID |

Owner grants no data-plane access by itself, so the data-plane roles above are assigned separately. New role assignments can take up to 10 minutes to take effect.

Two services grant data-plane access per resource, so it must be granted after each resource is created:

- **Cosmos DB for NoSQL.** Grant Built-in Data Contributor to the principal:

  ```bash
  az cosmosdb sql role assignment create -g hack-rg -a <account> \
    --role-definition-id 00000000-0000-0000-0000-000000000002 \
    --principal-id "$(az ad signed-in-user show --query id -o tsv)" --scope /
  ```

- **PostgreSQL Flexible Server.** Use password authentication, or make the principal the Microsoft Entra administrator:

  ```bash
  az postgres flexible-server microsoft-entra-admin create -g hack-rg -s <server> -t User \
    -u "$(az ad signed-in-user show --query userPrincipalName -o tsv)" \
    -i "$(az ad signed-in-user show --query id -o tsv)"
  ```

## Services you can create

These resource providers are registered in `SOP1`.

| Need | Service | Provider |
| --- | --- | --- |
| Relational database | Azure Database for PostgreSQL Flexible Server | `Microsoft.DBforPostgreSQL` |
| Document or NoSQL database | Cosmos DB (NoSQL, MongoDB, Cassandra, Gremlin, and Table APIs) | `Microsoft.DocumentDB` |
| Message queue | Storage Queues | `Microsoft.Storage` |
| Event fan-out | Cosmos DB change feed | `Microsoft.DocumentDB` |
| Self-hosted broker or cache (RabbitMQ, NATS, Redis, Valkey) | Container App in `sol-aaa-cae` with internal TCP ingress | `Microsoft.App` |
| Object, file, and key-value storage | Blob Storage, Azure Files, Table Storage | `Microsoft.Storage` |
| Containers | Container Apps and Container Apps Jobs | `Microsoft.App` |
| Kubernetes | AKS | `Microsoft.ContainerService` |
| Virtual machines | Azure VMs | `Microsoft.Compute` |
| Container images | Container Registry | `Microsoft.ContainerRegistry` |
| AI models | Azure OpenAI and Azure AI Services accounts | `Microsoft.CognitiveServices` |
| Workload identity | User-assigned managed identities | `Microsoft.ManagedIdentity` |
| Networking | VNets, subnets, private endpoints, private DNS zones, NAT gateways, public IPs | `Microsoft.Network` |
| Logs and metrics | Log Analytics, Application Insights, alerts | `Microsoft.OperationalInsights`, `microsoft.insights`, `Microsoft.AlertsManagement` |

Region quotas and SKU capacity in `westus3` can still reject a deployment even when its provider is registered.

## Services you cannot create yet

These providers are not registered. Only a subscription owner can register them, with `az provider register --namespace <provider> --wait`.

| Service | Provider |
| --- | --- |
| Service Bus | `Microsoft.ServiceBus` |
| Event Hubs | `Microsoft.EventHub` |
| Event Grid | `Microsoft.EventGrid` |
| Azure Cache for Redis | `Microsoft.Cache` |
| Key Vault | `Microsoft.KeyVault` |
| App Service and Azure Functions | `Microsoft.Web` |
| Azure SQL | `Microsoft.Sql` |
| Azure Database for MySQL | `Microsoft.DBforMySQL` |

## Existing resources

The telemetry worker deployment uses these resources:

| Resource | Type | Delete lock |
| --- | --- | --- |
| `sol-aaa-ground` | Container App (the worker) | Yes |
| `sol-aaa-cae` | Container Apps environment | Yes |
| `sol-aaa-12221ecb-pg2` | PostgreSQL Flexible Server, database `spacerace` | Yes |
| `solaaa12221ecb` | Container Registry | Yes |
| `sol-aaa-runtime` | Managed identity used by the worker at runtime | Yes |
| `sol-aaa-github-main` | Managed identity used by the GitHub Actions deployment | Yes |
| `sol-aaa-vnet` | Virtual network | Yes |
| `sol-aaa.private.postgres.database.azure.com` | Private DNS zone for PostgreSQL, with its VNet link | Yes |
| `sol-aaa-db-init` | Container Apps Job that initializes the database | No |

Each locked resource has a `CanNotDelete` lock named `do-not-delete-worker`. The lock blocks deleting the resource and its child resources, such as PostgreSQL databases, subnets, DNS record sets, and the DNS VNet link. Updates still succeed, so CI can keep deploying new images to `sol-aaa-ground`. Owner can remove the lock, so it guards against accidental deletion only, not deliberate deletion.

To retire the worker, list the locks with `az lock list -g hack-rg -o table`, then remove each one with `az lock delete --ids <lock-id>`.

## FreeHand harness

| Resource | Type | Purpose |
| --- | --- | --- |
| `sol-aaa-freehand` | Container Apps Job (manual trigger) in `sol-aaa-cae` | Runs the FreeHand agent on `freehand/mission.md`. Updating it does not start an execution by itself; CI restarts the mission (see below). |
| `sol-aaa-freehand` | User-assigned managed identity | The job's Azure identity: Contributor on `hack-rg`, AcrPull on `solaaa12221ecb`, Storage Blob Data Contributor on `solaaafh12221ecb` |
| `solaaafh12221ecb` | Storage account (`infra/freehand-state.bicep`), container `mission-state`, Entra auth only | Durable mission state, one folder per mission: the action ledger and receipts (`ledger.jsonl`), the agent's checkpoint (`checkpoint.md`), the stream cursor and its work files (`work.tgz`). A new execution restores it and resumes from it. |

The job's two secrets (`anthropic-api-key`, `spacerace-api-token`) were set once through Azure. On every green push to `main` that touches `freehand/**` (and on a manual run of the workflow), CI (`.github/workflows/freehand.yml`) points the job at the new image, runs a read-only smoke execution, and only if it passes stops the running mission and starts a new one. Only the default mission is restarted; executions started with their own command or arguments are never stopped. It never sends secret values. It signs in as `sol-aaa-github-main`, which holds Container Apps Jobs Contributor on the job and Managed Identity Operator on the `sol-aaa-freehand` identity. Its federated credentials accept both GitHub subject formats for `main`: `repo:zwadia/AmazeAmazeAmaze:ref:refs/heads/main` and the ID-based `repo:zwadia@207924/AmazeAmazeAmaze@1494266687:ref:refs/heads/main` that this repository's tokens carry.

Start a run with `az containerapp job start --subscription SOP1 -g hack-rg -n sol-aaa-freehand`. That runs the mission, which may submit match actions. For read-only checks, start an execution whose container arguments are `smoke`, keeping the rest of the template:

```bash
job=$(az containerapp job show --subscription SOP1 -g hack-rg -n sol-aaa-freehand --query id -o tsv)
body=$(az containerapp job show --subscription SOP1 -g hack-rg -n sol-aaa-freehand --query properties.template -o json \
  | jq -c '{containers: [.containers[0] | .args = ["smoke"]]}')
az rest --method post --url "https://management.azure.com$job/start?api-version=2025-01-01" --body "$body"
```

## Dashboards

| Resource | Type | Purpose |
| --- | --- | --- |
| `sol-aaa-grafana` | Container App in `sol-aaa-viz-cae` (public HTTPS, login required) | Grafana with the Vega panel plugin. Dashboards: Orbital Services Monitor, Mission Control, SOL fleet. |
| `sol-aaa-viz-cae` | Container Apps environment with external ingress, subnet `viz` of `sol-aaa-vnet` | Hosts Grafana; `sol-aaa-cae` is internal-only |
| `solaaaviz…` | Storage account, file share `grafana` | Grafana's own database, so dashboards edited in Grafana persist |
| `sol-aaa-market` | Container App in `sol-aaa-cae`, no ingress | Records the public market feeds (`market/recorder.py`) into schema `market`. Holds no team token. |
| `sol-aaa-grafana-dbgrant` | Container Apps Job (manual) | Creates the database logins `grafana_ro` (read-only) and `market_rw` (owns schema `market`) |

Deploy with `infra/deploy-grafana.sh` (`infra/grafana.bicep`). It seeds the dashboards from `grafana/dashboards/` through Grafana's API and never overwrites one that exists unless run with `--reset-dashboards`. Grafana holds the live copy of each dashboard.

The FreeHand job receives `GRAFANA_URL`, `GRAFANA_USER` and `GRAFANA_PASSWORD` (Grafana server admin), so FreeHand agents can create, change and delete anything in Grafana.

The PostgreSQL server allows 25 connections and reserves 15 of them. `grafana_ro` and `market_rw` are members of `pg_use_reserved_connections` and hold at most two connections and one short-lived connection.
