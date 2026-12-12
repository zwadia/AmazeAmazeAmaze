# Agent instructions

## Azure

You may create any Azure resource that the access below allows, such as databases, queues, storage, containers, and AI endpoints. You don't need to ask first.

- Pass `--subscription SOP1 --resource-group hack-rg` to every command that accepts them, and deploy to `westus3`.
- Leave the worker's existing resources alone unless the task is about the worker. They are listed under "Existing resources" below. Never remove a `do-not-delete-worker` lock unless the user asks you to.
- Give new workloads a user-assigned managed identity and grant it data-plane roles scoped to the resource it uses. Prefer Entra authentication over keys. Never write secrets, keys, or connection strings to the repository or to `.env.example`.
- Tag each resource you create with `createdBy=freehand`. Delete resources you no longer need.
- If a provider isn't registered, stop and report which provider is needed. You can't register it.

@docs/azure-hack-rg.md
