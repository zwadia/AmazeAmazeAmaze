targetScope = 'resourceGroup'

// FreeHand harness as a manually triggered Container Apps Job. Deploying it never starts an execution.
param jobName string = 'sol-aaa-freehand'
param location string = 'westus3'
param containerAppsEnvironmentName string = 'sol-aaa-cae'
param identityName string = 'sol-aaa-freehand'
param registryServer string = 'solaaa12221ecb.azurecr.io'
@description('Full registry image reference pinned by digest.')
param image string
param spaceRaceApiUrl string = 'https://space-race.durableintel.com'
@description('Blob container URL for durable mission state: the stateUrl output of freehand-state.bicep.')
param missionStateUrl string = 'https://solaaafh12221ecb.blob.${az.environment().suffixes.storage}/mission-state'
@secure()
@minLength(1)
param anthropicApiKey string
@secure()
@minLength(1)
param spaceRaceApiToken string
@description('Grafana server-admin password: FreeHand maintains the dashboards.')
@secure()
@minLength(1)
param grafanaAdminPassword string
param grafanaUrl string = 'https://sol-aaa-grafana.proudtree-9efc0023.westus3.azurecontainerapps.io'
@description('Longest a single execution may run, in seconds.')
param replicaTimeout int = 10800

resource environment 'Microsoft.App/managedEnvironments@2025-01-01' existing = {
  name: containerAppsEnvironmentName
}

resource identity 'Microsoft.ManagedIdentity/userAssignedIdentities@2023-01-31' existing = {
  name: identityName
}

resource job 'Microsoft.App/jobs@2025-01-01' = {
  name: jobName
  location: location
  tags: {
    createdBy: 'freehand'
  }
  identity: {
    type: 'UserAssigned'
    userAssignedIdentities: {
      '${identity.id}': {}
    }
  }
  properties: {
    environmentId: environment.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      manualTriggerConfig: {
        parallelism: 1
        replicaCompletionCount: 1
      }
      replicaTimeout: replicaTimeout
      replicaRetryLimit: 0
      identitySettings: [
        {
          identity: identity.id
          lifecycle: 'All'
        }
      ]
      registries: [
        {
          server: registryServer
          identity: identity.id
        }
      ]
      secrets: [
        {
          name: 'anthropic-api-key'
          value: anthropicApiKey
        }
        {
          name: 'spacerace-api-token'
          value: spaceRaceApiToken
        }
        {
          name: 'grafana-admin-password'
          value: grafanaAdminPassword
        }
      ]
    }
    template: {
      containers: [
        {
          name: 'freehand'
          image: image
          resources: {
            cpu: json('1.0')
            memory: '2Gi'
          }
          env: [
            {
              name: 'ANTHROPIC_API_KEY'
              secretRef: 'anthropic-api-key'
            }
            {
              name: 'SPACERACE_API_TOKEN'
              secretRef: 'spacerace-api-token'
            }
            {
              name: 'SPACERACE_API_URL'
              value: spaceRaceApiUrl
            }
            {
              name: 'SPACERACE_COMPANY_ID'
              value: 'co-36922'
            }
            {
              name: 'AZURE_CLIENT_ID'
              value: identity.properties.clientId
            }
            {
              name: 'GRAFANA_URL'
              value: grafanaUrl
            }
            {
              name: 'GRAFANA_USER'
              value: 'admin'
            }
            {
              name: 'GRAFANA_PASSWORD'
              secretRef: 'grafana-admin-password'
            }
            {
              name: 'MISSION_STATE_URL'
              value: missionStateUrl
            }
          ]
        }
      ]
    }
  }
}

output jobId string = job.id
